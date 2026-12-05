from contextlib import asynccontextmanager
import logging
import os

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, inspect, text
from sqlalchemy.orm import Session

from app.api import (
    assets,
    auth,
    budgets,
    dashboard,
    inventory,
    lifecycle,
    locations,
    movements,
    notifications,
    replacement,
    reports,
    service_history,
    settings as settings_api,
    spare_parts,
    tickets,
    users,
)
from app.core.config import BASE_DIR, settings
from app.core.database import Base, SessionLocal, engine, get_db, normalize_database_url
from app.core.deps import get_user_from_token
from app.core.observability import SecurityHeadersAndLoggingMiddleware, app_logger, log_structured, monitor
from app.core.ws import ws_manager
from app.services.scheduler import alert_scheduler
from app.services.seed import seed_demo_data


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.validate_production_security()
    # Ensure storage directories exist
    _ = settings.upload_path
    _ = settings.qr_path
    # Ensure Alembic migrations are tracked & applied on Render deployments
    if os.getenv("RENDER") and "alembic_version" not in inspect(engine).get_table_names():
        from alembic import command
        from alembic.config import Config

        alembic_cfg = Config(str(BASE_DIR / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
        command.upgrade(alembic_cfg, "head")
    # Ensure tables exist and database is initialized with official CMRL assets
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        from app.models.asset import Asset
        has_legacy = db.query(Asset).filter(Asset.asset_id.like("CMRL-IT-%")).first() is not None
        asset_count = db.query(func.count(Asset.id)).scalar() or 0
        if asset_count == 0 or has_legacy or settings.AUTO_SEED_DEMO:
            seed_demo_data(db, force=(asset_count == 0 or has_legacy))
    finally:
        db.close()
    await alert_scheduler.start()
    try:
        yield
    finally:
        await alert_scheduler.stop()


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Chennai Metro Rail Limited (CMRL) IT Asset Management & Monitoring System",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(SecurityHeadersAndLoggingMiddleware)


@app.exception_handler(Exception)
async def safe_unhandled_exception_handler(request: Request, exc: Exception):
    req_id = getattr(request.state, "request_id", "unknown")
    monitor.record_failure("SERVER", f"Unhandled {type(exc).__name__} on {request.url.path}")
    log_structured(
        app_logger,
        logging.ERROR,
        "Unhandled server error",
        request_id=req_id,
        path=request.url.path,
        error=type(exc).__name__,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected internal error occurred.", "request_id": req_id},
    )

# Mount static storage for QR images and uploaded attachments
app.mount("/static/uploads", StaticFiles(directory=str(settings.upload_path)), name="uploads")
app.mount("/static/qrcodes", StaticFiles(directory=str(settings.qr_path)), name="qrcodes")

# Register API routers
app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(assets.router)
app.include_router(tickets.router)
app.include_router(movements.router)
app.include_router(inventory.router)
app.include_router(locations.router)
app.include_router(reports.router)
app.include_router(users.router)
app.include_router(notifications.router)
app.include_router(settings_api.router)
app.include_router(service_history.router)
app.include_router(spare_parts.router)
app.include_router(lifecycle.router)
app.include_router(budgets.router)
app.include_router(replacement.router)


@app.get("/api/health")
def health_check(db: Session = Depends(get_db)):
    dialect = db.bind.dialect.name if db.bind is not None else (
        "postgresql" if normalize_database_url(settings.DATABASE_URL).startswith("postgresql") else "sqlite"
    )
    try:
        db.execute(text("SELECT 1"))
        inspector = inspect(db.get_bind())
        tables = inspector.get_table_names()
        alembic_rev = None
        if "alembic_version" in tables:
            alembic_rev = db.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar()
    except Exception as exc:
        monitor.record_failure("DATABASE", f"Health check failed: {type(exc).__name__}")
        raise HTTPException(
            status_code=503,
            detail={"status": "unhealthy", "service": "cmrl-itam-api", "database": dialect, "database_connected": False},
        ) from exc
    return {
        "status": "healthy",
        "service": "cmrl-itam-api",
        "environment": settings.APP_ENV,
        "database": dialect,
        "database_connected": True,
        "tables_count": len(tables),
        "alembic_revision": alembic_rev,
    }


@app.get("/api/ready")
def readiness_check(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        tables = set(inspect(db.get_bind()).get_table_names())
        required = {"users", "roles", "assets", "system_settings"}
        missing = sorted(required - tables)
        if missing:
            raise RuntimeError(f"Missing tables: {', '.join(missing)}")
    except Exception as exc:
        monitor.record_failure("DATABASE", f"Readiness check failed: {type(exc).__name__}")
        raise HTTPException(
            status_code=503,
            detail={"status": "not_ready", "database_connected": False},
        ) from exc
    return {"status": "ready", "database_connected": True}


@app.websocket("/ws/live")
async def websocket_live_endpoint(websocket: WebSocket, token: str | None = Query(default=None)):
    if token:
        db = SessionLocal()
        try:
            user = get_user_from_token(token, db)
        finally:
            db.close()
        if not user:
            await websocket.close(code=1008)
            return
    else:
        await websocket.close(code=1008)
        return

    await ws_manager.connect(websocket)
    try:
        while True:
            # Keep connection alive; echo ping/pong if client sends heartbeat
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text('{"type":"PONG"}')
    except WebSocketDisconnect:
        await ws_manager.disconnect(websocket)
    except Exception:
        await ws_manager.disconnect(websocket)


# Mount frontend production build if available (must be registered last)
FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"
if (FRONTEND_DIST / "index.html").exists():
    if (FRONTEND_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="frontend-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_frontend(full_path: str):
        if full_path.startswith(("api", "static", "ws", "docs", "redoc", "openapi.json")):
            raise HTTPException(status_code=404, detail="Not Found")
        target_file = FRONTEND_DIST / full_path
        if target_file.is_file():
            return FileResponse(target_file)
        return FileResponse(FRONTEND_DIST / "index.html")


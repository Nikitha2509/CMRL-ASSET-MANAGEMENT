from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import bearer_scheme, get_current_user
from app.core.rate_limit import login_rate_limiter
from app.core.security import (
    build_otpauth_uri,
    create_access_token,
    decode_access_token,
    generate_mfa_secret,
    hash_password,
    validate_password_strength,
    verify_password,
    verify_totp_code,
)
from app.models.core import RevokedToken, User
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    MfaDisableRequest,
    MfaSetupResponse,
    MfaVerifyRequest,
    TokenResponse,
    UserOut,
)
from app.services.lifecycle import log_audit

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    identifier = payload.username.strip()
    ip_addr = _client_ip(request)
    ip_key = f"ip:{ip_addr}"
    acct_key = f"acct:{ip_addr}:{identifier.lower()}"

    ip_ok, ip_retry = login_rate_limiter.check(
        ip_key, settings.LOGIN_RATE_LIMIT_IP_MAX, settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS
    )
    if not ip_ok:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many login attempts from this address. Try again in {ip_retry} seconds.",
            headers={"Retry-After": str(ip_retry)},
        )

    acct_ok, acct_retry = login_rate_limiter.check(
        acct_key, settings.LOGIN_RATE_LIMIT_ACCOUNT_MAX, settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS
    )
    if not acct_ok:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed login attempts for this account. Try again in {acct_retry} seconds.",
            headers={"Retry-After": str(acct_retry)},
        )

    now = datetime.now(timezone.utc)
    user = (
        db.query(User)
        .options(joinedload(User.role), joinedload(User.department), joinedload(User.location))
        .filter(or_(User.username == identifier, User.email == identifier))
        .first()
    )

    if user and user.locked_until:
        locked_until = user.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if locked_until > now:
            mins_left = max(1, int((locked_until - now).total_seconds() // 60) + 1)
            log_audit(
                db,
                user=user,
                action="LOGIN_LOCKED",
                entity_type="USER",
                entity_id=user.employee_id,
                summary=f"Blocked login for locked account {user.username}",
                ip_address=ip_addr,
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail=f"Account temporarily locked after repeated failed attempts. Try again in {mins_left} minute(s) or contact IT Administrator.",
            )

    if not user or not verify_password(payload.password, user.password_hash):
        login_rate_limiter.record(ip_key, settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS)
        login_rate_limiter.record(acct_key, settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS)
        if user:
            user.failed_login_attempts = int(user.failed_login_attempts or 0) + 1
            if user.failed_login_attempts >= settings.ACCOUNT_LOCKOUT_THRESHOLD:
                user.locked_until = now + timedelta(minutes=settings.ACCOUNT_LOCKOUT_MINUTES)
                log_audit(
                    db,
                    user=user,
                    action="ACCOUNT_LOCKED",
                    entity_type="USER",
                    entity_id=user.employee_id,
                    summary=f"Account {user.username} locked for {settings.ACCOUNT_LOCKOUT_MINUTES}m after {user.failed_login_attempts} failed attempts",
                    ip_address=ip_addr,
                )
            else:
                log_audit(
                    db,
                    user=user,
                    action="LOGIN_FAILED",
                    entity_type="USER",
                    entity_id=user.employee_id,
                    summary=f"Failed password attempt ({user.failed_login_attempts}/{settings.ACCOUNT_LOCKOUT_THRESHOLD}) for {user.username}",
                    ip_address=ip_addr,
                )
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username/email or password",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled. Contact CMRL IT Administrator.",
        )

    actual_role = user.role.name.upper() if user.role else ""
    if payload.expected_role:
        expected = payload.expected_role.strip().upper()
        allowed_for_tab = {"VIEWER", "FINANCE"} if expected in {"USER", "VIEWER"} else {expected}
        if actual_role not in allowed_for_tab:
            log_audit(
                db,
                user=user,
                action="LOGIN_ROLE_MISMATCH",
                entity_type="USER",
                entity_id=user.employee_id,
                summary=f"Blocked login for {user.username}: tab '{expected}' does not match role '{actual_role}'",
                ip_address=ip_addr,
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Selected login tab ({expected.replace('_', ' ').title()}) does not match your assigned role ({actual_role.replace('_', ' ')}). Please switch to the correct role tab.",
            )

    if user.mfa_enabled:
        if not payload.otp_code:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="MFA verification code required for this account.",
                headers={"X-MFA-Required": "true"},
            )
        if not verify_totp_code(user.mfa_secret, payload.otp_code):
            login_rate_limiter.record(acct_key, settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS)
            user.failed_login_attempts = int(user.failed_login_attempts or 0) + 1
            if user.failed_login_attempts >= settings.ACCOUNT_LOCKOUT_THRESHOLD:
                user.locked_until = now + timedelta(minutes=settings.ACCOUNT_LOCKOUT_MINUTES)
            log_audit(
                db,
                user=user,
                action="LOGIN_MFA_FAILED",
                entity_type="USER",
                entity_id=user.employee_id,
                summary=f"Invalid MFA verification code for {user.username}",
                ip_address=ip_addr,
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid MFA verification code.",
                headers={"X-MFA-Required": "true"},
            )

    login_rate_limiter.clear_key(acct_key)
    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    log_audit(
        db,
        user=user,
        action="USER_LOGIN",
        entity_type="USER",
        entity_id=user.employee_id,
        summary=f"User {user.username} logged into CMRL ITAM",
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(user)

    token = create_access_token(
        subject=str(user.id),
        extra_claims={
            "role": user.role.name,
            "username": user.username,
            "tv": int(user.token_version or 1),
        },
    )
    return TokenResponse(
        access_token=token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserOut.model_validate(user),
    )


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return UserOut.model_validate(current_user)


@router.post("/logout")
def logout_current_session(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    if credentials and credentials.credentials:
        try:
            payload = decode_access_token(credentials.credentials)
            jti = payload.get("jti")
            exp_ts = payload.get("exp")
            if jti and db.query(RevokedToken.id).filter(RevokedToken.jti == jti).first() is None:
                exp_dt = datetime.fromtimestamp(int(exp_ts), tz=timezone.utc) if exp_ts else now + timedelta(hours=12)
                db.add(RevokedToken(jti=jti, user_id=current_user.id, expires_at=exp_dt))
        except Exception:
            pass
    # Clean up expired revoked tokens
    db.query(RevokedToken).filter(RevokedToken.expires_at < now).delete()
    log_audit(
        db,
        user=current_user,
        action="USER_LOGOUT",
        entity_type="USER",
        entity_id=current_user.employee_id,
        summary=f"User {current_user.username} signed out and revoked current token",
        ip_address=_client_ip(request),
    )
    db.commit()
    return {"message": "Signed out and session token revoked"}


@router.post("/logout-all")
def logout_all_sessions(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    current_user.token_version = int(current_user.token_version or 1) + 1
    log_audit(
        db,
        user=current_user,
        action="USER_LOGOUT_ALL",
        entity_type="USER",
        entity_id=current_user.employee_id,
        summary=f"Revoked all active sessions for {current_user.username}",
        ip_address=_client_ip(request),
    )
    db.commit()
    return {"message": "All active sessions have been revoked"}


@router.post("/change-password", response_model=TokenResponse)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New password must differ from current password")

    strength_err = validate_password_strength(payload.new_password)
    if strength_err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=strength_err)

    now = datetime.now(timezone.utc)
    current_user.password_hash = hash_password(payload.new_password)
    current_user.password_changed_at = now
    current_user.must_change_password = False
    current_user.token_version = int(current_user.token_version or 1) + 1
    log_audit(
        db,
        user=current_user,
        action="PASSWORD_CHANGED",
        entity_type="USER",
        entity_id=current_user.employee_id,
        summary=f"User {current_user.username} changed password and rotated session tokens",
        ip_address=_client_ip(request),
    )
    db.commit()
    db.refresh(current_user)

    new_token = create_access_token(
        subject=str(current_user.id),
        extra_claims={
            "role": current_user.role.name,
            "username": current_user.username,
            "tv": int(current_user.token_version or 1),
        },
    )
    return TokenResponse(
        access_token=new_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserOut.model_validate(current_user),
    )


@router.post("/mfa/setup", response_model=MfaSetupResponse)
def setup_mfa(current_user: User = Depends(get_current_user)):
    secret = generate_mfa_secret()
    uri = build_otpauth_uri(current_user.username, secret)
    return MfaSetupResponse(secret=secret, otpauth_uri=uri)


@router.post("/mfa/enable", response_model=UserOut)
def enable_mfa(
    payload: MfaVerifyRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_totp_code(payload.secret, payload.otp_code):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid 6-digit authenticator code")
    current_user.mfa_secret = payload.secret.strip().upper()
    current_user.mfa_enabled = True
    log_audit(
        db,
        user=current_user,
        action="MFA_ENABLED",
        entity_type="USER",
        entity_id=current_user.employee_id,
        summary=f"Enabled TOTP MFA for {current_user.username}",
        ip_address=_client_ip(request),
    )
    db.commit()
    db.refresh(current_user)
    return UserOut.model_validate(current_user)


@router.post("/mfa/disable", response_model=UserOut)
def disable_mfa(
    payload: MfaDisableRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.password, current_user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password verification failed")
    if current_user.mfa_enabled and payload.otp_code and not verify_totp_code(current_user.mfa_secret, payload.otp_code):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid authenticator code")
    current_user.mfa_enabled = False
    current_user.mfa_secret = None
    log_audit(
        db,
        user=current_user,
        action="MFA_DISABLED",
        entity_type="USER",
        entity_id=current_user.employee_id,
        summary=f"Disabled TOTP MFA for {current_user.username}",
        ip_address=_client_ip(request),
    )
    db.commit()
    db.refresh(current_user)
    return UserOut.model_validate(current_user)

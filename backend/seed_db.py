"""Standalone database seeding utility for CMRL ITAM."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.core.database import Base, SessionLocal, engine
from app.services.seed import seed_demo_data


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        force = "--force" in sys.argv or "-f" in sys.argv
        seeded = seed_demo_data(db, force=force)
        if seeded:
            print("Successfully seeded CMRL ITAM data.")
        else:
            print("Database already contains data; pass --force to re-seed.")
    finally:
        db.close()


if __name__ == "__main__":
    main()

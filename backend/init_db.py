import time

from sqlalchemy import text

from app import create_app
from models import db
from seed import seed_initial_data


def init_database() -> None:
    app = create_app()
    with app.app_context():
        for attempt in range(1, 21):
            try:
                db.session.execute(text("SELECT 1"))
                break
            except Exception as exc:
                print(f"[init_db] Waiting for database ({attempt}/20): {exc}")
                time.sleep(2)
        else:
            raise RuntimeError("Database connection failed after 20 attempts")

        # Advisory lock prevents race conditions if multiple workers start concurrently
        db.session.execute(text("SELECT pg_advisory_lock(424242)"))
        try:
            db.create_all()
            inserted = seed_initial_data()
            print(f"[init_db] Tables ready. Seeded {inserted} prescriptions.")
        finally:
            db.session.execute(text("SELECT pg_advisory_unlock(424242)"))
            db.session.commit()


if __name__ == "__main__":
    init_database()

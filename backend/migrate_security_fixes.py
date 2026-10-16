"""
Non-destructive schema migration for the security hardening release.

- users.locked_until (DATETIME NULL) for time-based brute-force lockout
- pii_files.encrypted_data widened to LONGTEXT (TEXT truncates at 64 KB)
- Clears permanent auto-locks left behind by the old lockout logic

Safe to run multiple times.
"""
import sys
import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

# Add parent directory to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

load_dotenv()

from db.session import PII_DATABASE_URL, MYSQL_DATABASE_PII, mysql_connect_args


def column_exists(conn, table: str, column: str) -> bool:
    return conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = :db AND TABLE_NAME = :t AND COLUMN_NAME = :c"
    ), {"db": MYSQL_DATABASE_PII, "t": table, "c": column}).scalar() > 0


def migrate():
    engine = create_engine(PII_DATABASE_URL, connect_args=mysql_connect_args())

    with engine.connect() as conn:
        if not column_exists(conn, "users", "locked_until"):
            print("Adding users.locked_until...")
            conn.execute(text("ALTER TABLE users ADD COLUMN locked_until DATETIME NULL"))
        else:
            print("users.locked_until already present.")

        print("Widening pii_files.encrypted_data to LONGTEXT...")
        conn.execute(text("ALTER TABLE pii_files MODIFY encrypted_data LONGTEXT NOT NULL"))

        # The previous code set is_locked=True permanently after 5 failures and nothing
        # else ever sets it, so these accounts were auto-locked, not admin-locked.
        result = conn.execute(text(
            "UPDATE users SET is_locked = 0, failed_login_attempts = 0, locked_until = NULL "
            "WHERE is_locked = 1 AND failed_login_attempts >= 5"
        ))
        print(f"Released {result.rowcount} permanently auto-locked account(s).")

        conn.commit()

    engine.dispose()


if __name__ == "__main__":
    try:
        migrate()
        print("Migration complete!")
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)

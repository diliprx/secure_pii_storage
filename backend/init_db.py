"""
Database initialization script
Creates databases and tables
"""
import sys
import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

# Add parent directory to path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

load_dotenv()

from db.session import SERVER_URL, MYSQL_DATABASE_PII, MYSQL_DATABASE_KEYS, mysql_connect_args

# Privileged accounts are provisioned only by the developer. There are no built-in
# default passwords: take them from the environment, or ask at a hidden prompt.
def _seed_password(env_var: str, label: str):
    value = os.getenv(env_var)
    if value:
        return value
    if not sys.stdin.isatty():
        print(f"[SKIP] {env_var} not set and no terminal to ask - not creating the {label} account. "
              f"Use manage_accounts.py later.")
        return None
    import getpass
    return getpass.getpass(f"Password for the new {label} account (hidden): ") or None


def create_databases():
    """Create databases if they don't exist"""
    engine = create_engine(SERVER_URL, connect_args=mysql_connect_args())
    
    with engine.connect() as conn:
        # Create PII database
        conn.execute(text(f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DATABASE_PII}`"))
        conn.commit()
        print(f"[OK] Database '{MYSQL_DATABASE_PII}' created/verified")
        
        # Create Keys database
        conn.execute(text(f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DATABASE_KEYS}`"))
        conn.commit()
        print(f"[OK] Database '{MYSQL_DATABASE_KEYS}' created/verified")
    
    engine.dispose()


def create_tables():
    """Create all tables"""
    from db.session import pii_engine, keys_engine, PIIDeclarativeBase, KeysDeclarativeBase
    from db import pii_db, key_db
    
    # Create PII database tables
    PIIDeclarativeBase.metadata.create_all(bind=pii_engine)
    print("[OK] PII database tables created")
    
    # Create Keys database tables
    KeysDeclarativeBase.metadata.create_all(bind=keys_engine)
    print("[OK] Keys database tables created")


def create_default_admin():
    """Create default admin user"""
    from db.session import PIISessionLocal
    from db.pii_db import User, UserRole
    from utils.jwt_handler import get_password_hash
    
    db = PIISessionLocal()
    try:
        # Check if admin exists
        admin = db.query(User).filter(User.email == "admin@vault.com").first()
        admin_password = None if admin else _seed_password("DEFAULT_ADMIN_PASSWORD", "admin")
        if not admin and admin_password:
            admin = User(
                email="admin@vault.com",
                username="Admin User",
                hashed_password=get_password_hash(admin_password),
                role=UserRole.ADMIN,
                is_active=True
            )
            db.add(admin)
            db.commit()
            print("[OK] Default admin user created: admin@vault.com (password from DEFAULT_ADMIN_PASSWORD)")
        # Check if auditor exists
        auditor = db.query(User).filter(User.email == "auditor@vault.com").first()
        auditor_password = None if auditor else _seed_password("DEFAULT_AUDITOR_PASSWORD", "auditor")
        if not auditor and auditor_password:
            auditor = User(
                email="auditor@vault.com",
                username="Security Auditor",
                hashed_password=get_password_hash(auditor_password),
                role=UserRole.AUDITOR,
                is_active=True
            )
            db.add(auditor)
            db.commit()
            print("[OK] Default auditor user created: auditor@vault.com (password from DEFAULT_AUDITOR_PASSWORD)")
        else:
            print("[OK] Auditor user already exists")

    except Exception as e:

        print(f"[ERROR] Error creating admin: {e}")
        db.rollback()
    finally:
        db.close()


if __name__ == "__main__":
    print("Initializing SECURE-VAULT databases...")
    print("-" * 50)
    
    try:
        create_databases()
        create_tables()
        create_default_admin()
        print("-" * 50)
        print("[OK] Database initialization complete!")
    except Exception as e:
        print(f"[ERROR] Error: {e}")
        sys.exit(1)

"""
Database session management for dual database setup
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
import os
from urllib.parse import quote_plus
from dotenv import load_dotenv

load_dotenv()

# Database URLs
MYSQL_USER = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_PORT = os.getenv("MYSQL_PORT", "3306")
MYSQL_DATABASE_PII = os.getenv("MYSQL_DATABASE_PII", "pii_db")
MYSQL_DATABASE_KEYS = os.getenv("MYSQL_DATABASE_KEYS", "key_storage_db")

# Set MYSQL_SSL=true for hosted MySQL (TiDB Cloud, Aiven, PlanetScale...) that requires TLS
MYSQL_SSL = os.getenv("MYSQL_SSL", "false").strip().lower() in ("1", "true", "yes")


def mysql_connect_args() -> dict:
    """PyMySQL connect args; enables verified TLS when MYSQL_SSL is set"""
    if not MYSQL_SSL:
        return {}
    import ssl
    import certifi
    return {"ssl": ssl.create_default_context(cafile=certifi.where())}


# Connection strings (credentials are URL-encoded so special characters are safe)
_CREDS = f"{quote_plus(MYSQL_USER)}:{quote_plus(MYSQL_PASSWORD)}"
SERVER_URL = f"mysql+pymysql://{_CREDS}@{MYSQL_HOST}:{MYSQL_PORT}"
PII_DATABASE_URL = f"{SERVER_URL}/{MYSQL_DATABASE_PII}"
KEYS_DATABASE_URL = f"{SERVER_URL}/{MYSQL_DATABASE_KEYS}"

# Create engines
pii_engine = create_engine(
    PII_DATABASE_URL,
    connect_args=mysql_connect_args(),
    pool_pre_ping=True,
    pool_recycle=3600,
    echo=False  # Set to True for SQL query logging
)

keys_engine = create_engine(
    KEYS_DATABASE_URL,
    connect_args=mysql_connect_args(),
    pool_pre_ping=True,
    pool_recycle=3600,
    echo=False
)

# Session makers
PIISessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=pii_engine)
KeysSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=keys_engine)

# Base classes for models
PIIDeclarativeBase = declarative_base()
KeysDeclarativeBase = declarative_base()


def get_pii_db():
    """Dependency to get PII database session"""
    db = PIISessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_keys_db():
    """Dependency to get Keys database session"""
    db = KeysSessionLocal()
    try:
        yield db
    finally:
        db.close()

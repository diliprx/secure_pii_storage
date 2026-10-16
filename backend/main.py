"""
SECURE-VAULT FastAPI Application
Main entry point for the backend API
"""
import os
from dotenv import load_dotenv

# Load environment variables
env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
load_dotenv(env_path)  # real environment variables (e.g. from the host) take precedence

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from routes import auth, vault, admin
from utils.logger import setup_logger
from utils.rate_limit import limiter

# Initialize logger
logger = setup_logger()

# Environment
environment = os.getenv("ENVIRONMENT", "development")

# Refuse to run in production with keys that would make stored data unsafe or unrecoverable
if environment == "production":
    _master = os.getenv("MASTER_ENCRYPTION_KEY", "")
    _secret = os.getenv("SECRET_KEY", "")
    if len(_master) != 64 or any(c not in "0123456789abcdefABCDEF" for c in _master):
        raise RuntimeError("MASTER_ENCRYPTION_KEY must be set to 64 hex characters in production")
    if len(_secret) < 32 or "change" in _secret.lower():
        raise RuntimeError("SECRET_KEY must be a strong random value (32+ chars) in production")

# Initialize FastAPI app
app = FastAPI(
    title="SECURE-VAULT API",
    description="Secure PII Management System API",
    version="1.0.0",
    docs_url="/docs" if environment == "development" else None,
    redoc_url="/redoc" if environment == "development" else None,
)

# Rate limiting (shared limiter; per-route limits are declared in the route modules)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# =========================
# ✅ FIXED CORS CONFIGURATION
# =========================
cors_origins_str = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:5173,http://localhost:5174,http://localhost:4173"
)

cors_origins = [origin.strip() for origin in cors_origins_str.split(",") if origin.strip()]

print(f"DIAGNOSTIC: ENVIRONMENT is '{environment}'")
print(f"DIAGNOSTIC: CORS_ORIGINS allowed: {cors_origins}")

# 🔥 ALWAYS USE EXPLICIT ORIGINS (NO "*")
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,   # ✅ FIXED
    allow_credentials=True,       # ✅ REQUIRED for auth
    allow_methods=["*"],
    allow_headers=["*"],
)

# =========================
# ROUTES
# =========================
app.include_router(auth.router, prefix="/auth", tags=["Authentication"])
app.include_router(vault.router, prefix="/api/vault", tags=["Vault"])
app.include_router(admin.router, prefix="/api/admin", tags=["Admin"])

# =========================
# HEALTH CHECKS
# =========================
@app.get("/")
async def root():
    return {
        "status": "ok",
        "message": "SECURE-VAULT API is running",
        "version": "1.0.0",
        "environment": environment
    }

@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "SECURE-VAULT API",
        "environment": environment,
    }

# =========================
# ENTRY POINT
# =========================
if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(
        "main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=port,
        reload=True
    )
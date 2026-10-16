"""
Authentication routes - Login, Register, Password Reset
"""
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from pydantic import BaseModel, EmailStr
from typing import Optional
from datetime import datetime, timedelta

from db.session import get_pii_db
from db.pii_db import User, UserRole, LoginAttempt, PasswordResetOTP, AuditLog
from utils.jwt_handler import verify_password, get_password_hash, create_access_token, decode_access_token, SECRET_KEY
from utils.validation import validate_email_format, validate_password_strength, sanitize_input
from utils.logger import setup_logger
from utils.rate_limit import limiter
from slowapi.util import get_remote_address
from utils.geoip import get_location_from_ip
import base64
import hashlib
import hmac
import math
import secrets
import threading
import time

router = APIRouter()
security = HTTPBearer()
logger = setup_logger()

# Brute-force protection
MAX_FAILED_LOGIN_ATTEMPTS = 5
LOCKOUT_DURATION = timedelta(minutes=15)

# CAPTCHA configuration
CAPTCHA_TTL = timedelta(minutes=2)
CAPTCHA_LENGTH = 6
# Ambiguous glyphs (0/O, 1/I/L) removed so the image is readable
CAPTCHA_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


class RegisterRequest(BaseModel):
    email: str
    password: str
    username: str
    captcha: str
    captcha_id: Optional[str] = None


class LoginRequest(BaseModel):
    email: str
    password: str
    captcha: str
    captcha_id: Optional[str] = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


class RegisterResponse(BaseModel):
    success: bool
    message: str
    access_token: Optional[str] = None


# --- CAPTCHA helpers ---

# Burned CAPTCHA nonces: jti -> unix expiry. Process-local; entries are pruned
# once the token would have expired anyway.
_used_captcha_jtis: dict = {}
_used_captcha_lock = threading.Lock()


def _captcha_code_hash(jti: str, code: str) -> str:
    """HMAC the answer so the (unencrypted) JWT never carries the plaintext code"""
    return hmac.new(SECRET_KEY.encode(), f"{jti}:{code}".encode(), hashlib.sha256).hexdigest()


def _burn_captcha_jti(jti: str, exp: Optional[int]) -> bool:
    """Mark a CAPTCHA nonce as used. Returns False if it was already used."""
    now = time.time()
    with _used_captcha_lock:
        for used_jti, used_exp in list(_used_captcha_jtis.items()):
            if used_exp < now:
                del _used_captcha_jtis[used_jti]
        if jti in _used_captcha_jtis:
            return False
        _used_captcha_jtis[jti] = float(exp) if exp else now + CAPTCHA_TTL.total_seconds()
        return True


def verify_captcha(captcha_id: Optional[str], captcha_input: Optional[str]) -> bool:
    """Validate a CAPTCHA answer. Each captcha_id can be checked exactly once."""
    if not captcha_id or not captcha_input:
        return False

    payload = decode_access_token(captcha_id)
    if not payload or payload.get("sub") != "captcha":
        return False

    jti = payload.get("jti")
    code_hash = payload.get("ch")
    if not jti or not code_hash:
        return False

    # Burn before comparing so a wrong guess also consumes the challenge
    if not _burn_captcha_jti(jti, payload.get("exp")):
        return False

    expected = _captcha_code_hash(jti, captcha_input.strip().upper())
    return hmac.compare_digest(expected, code_hash)


# Stroke font for CAPTCHA glyphs: each character is a list of polylines on a
# 10 x 14 grid (y grows downward). Rendering glyphs as jittered paths means the
# SVG never contains the answer as text that a bot could read from the markup.
_CAPTCHA_GLYPHS = {
    "A": [[(0, 14), (5, 0), (10, 14)], [(2.5, 8), (7.5, 8)]],
    "B": [[(0, 0), (0, 14), (7, 14), (10, 11), (10, 9), (7, 7), (0, 7)], [(0, 0), (7, 0), (9, 2), (9, 5), (7, 7)]],
    "C": [[(10, 2), (8, 0), (2, 0), (0, 2), (0, 12), (2, 14), (8, 14), (10, 12)]],
    "D": [[(0, 0), (0, 14), (6, 14), (10, 10), (10, 4), (6, 0), (0, 0)]],
    "E": [[(10, 0), (0, 0), (0, 14), (10, 14)], [(0, 7), (7, 7)]],
    "F": [[(10, 0), (0, 0), (0, 14)], [(0, 7), (7, 7)]],
    "G": [[(10, 2), (8, 0), (2, 0), (0, 2), (0, 12), (2, 14), (8, 14), (10, 12), (10, 8), (5, 8)]],
    "H": [[(0, 0), (0, 14)], [(10, 0), (10, 14)], [(0, 7), (10, 7)]],
    "J": [[(3, 0), (10, 0)], [(8, 0), (8, 12), (6, 14), (2, 14), (0, 12)]],
    "K": [[(0, 0), (0, 14)], [(10, 0), (0, 8)], [(3, 6), (10, 14)]],
    "M": [[(0, 14), (0, 0), (5, 8), (10, 0), (10, 14)]],
    "N": [[(0, 14), (0, 0), (10, 14), (10, 0)]],
    "P": [[(0, 14), (0, 0), (7, 0), (10, 3), (10, 5), (7, 8), (0, 8)]],
    "Q": [[(2, 0), (8, 0), (10, 2), (10, 12), (8, 14), (2, 14), (0, 12), (0, 2), (2, 0)], [(6, 10), (10, 14)]],
    "R": [[(0, 14), (0, 0), (7, 0), (10, 3), (10, 5), (7, 8), (0, 8)], [(5, 8), (10, 14)]],
    "S": [[(10, 2), (8, 0), (2, 0), (0, 2), (0, 5), (2, 7), (8, 7), (10, 9), (10, 12), (8, 14), (2, 14), (0, 12)]],
    "T": [[(0, 0), (10, 0)], [(5, 0), (5, 14)]],
    "U": [[(0, 0), (0, 12), (2, 14), (8, 14), (10, 12), (10, 0)]],
    "V": [[(0, 0), (5, 14), (10, 0)]],
    "W": [[(0, 0), (2.5, 14), (5, 6), (7.5, 14), (10, 0)]],
    "X": [[(0, 0), (10, 14)], [(10, 0), (0, 14)]],
    "Y": [[(0, 0), (5, 7), (10, 0)], [(5, 7), (5, 14)]],
    "Z": [[(0, 0), (10, 0), (0, 14), (10, 14)]],
    "2": [[(0, 2), (2, 0), (8, 0), (10, 2), (10, 5), (0, 14), (10, 14)]],
    "3": [[(0, 2), (2, 0), (8, 0), (10, 2), (10, 5), (8, 7), (4, 7)], [(8, 7), (10, 9), (10, 12), (8, 14), (2, 14), (0, 12)]],
    "4": [[(8, 14), (8, 0), (0, 10), (10, 10)]],
    "5": [[(10, 0), (0, 0), (0, 6), (7, 6), (10, 9), (10, 12), (8, 14), (2, 14), (0, 12)]],
    "6": [[(9, 1), (7, 0), (3, 0), (0, 3), (0, 12), (2, 14), (8, 14), (10, 12), (10, 9), (8, 7), (2, 7), (0, 9)]],
    "7": [[(0, 0), (10, 0), (4, 14)]],
    "8": [[(2, 7), (0, 5), (0, 2), (2, 0), (8, 0), (10, 2), (10, 5), (8, 7), (2, 7), (0, 9), (0, 12), (2, 14), (8, 14), (10, 12), (10, 9), (8, 7)]],
    "9": [[(10, 5), (8, 7), (2, 7), (0, 5), (0, 2), (2, 0), (8, 0), (10, 2), (10, 11), (7, 14), (3, 14), (1, 13)]],
}


def _render_captcha_svg(text: str) -> str:
    """Render the CAPTCHA as distorted vector strokes and return it as a base64 data URI"""
    rng = secrets.SystemRandom()
    width, height = 200, 60
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#f1f5f9"/>',
    ]

    # Background noise lines
    for _ in range(6):
        parts.append(
            f'<line x1="{rng.randint(0, width)}" y1="{rng.randint(0, height)}" '
            f'x2="{rng.randint(0, width)}" y2="{rng.randint(0, height)}" '
            f'stroke="#{rng.randint(0x55, 0xAA):02x}{rng.randint(0x55, 0xAA):02x}{rng.randint(0x55, 0xAA):02x}" '
            f'stroke-width="{rng.uniform(0.8, 2):.1f}"/>'
        )

    # Glyphs: per-character scale, rotation, offset, and per-point jitter
    step = width / (len(text) + 1)
    for i, ch in enumerate(text):
        scale = rng.uniform(1.8, 2.15)
        cx = step * (i + 1) + rng.uniform(-3, 3)
        cy = height / 2 + rng.uniform(-3, 3)
        angle = math.radians(rng.uniform(-20, 20))
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        color = f"#{rng.randint(0x10, 0x50):02x}{rng.randint(0x10, 0x50):02x}{rng.randint(0x10, 0x60):02x}"

        segments = []
        for stroke in _CAPTCHA_GLYPHS[ch]:
            points = []
            for gx, gy in stroke:
                # Centre the 10x14 glyph, jitter, scale, rotate, translate
                px = (gx - 5 + rng.uniform(-0.6, 0.6)) * scale
                py = (gy - 7 + rng.uniform(-0.6, 0.6)) * scale
                points.append((cx + px * cos_a - py * sin_a, cy + px * sin_a + py * cos_a))
            segments.append("M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in points))

        parts.append(
            f'<path d="{" ".join(segments)}" fill="none" stroke="{color}" '
            f'stroke-width="{rng.uniform(2.4, 3.2):.1f}" stroke-linecap="round" stroke-linejoin="round"/>'
        )

    # Foreground noise dots
    for _ in range(30):
        parts.append(
            f'<circle cx="{rng.randint(0, width)}" cy="{rng.randint(0, height)}" '
            f'r="{rng.uniform(0.5, 1.5):.1f}" fill="#64748b"/>'
        )

    parts.append("</svg>")
    svg = "".join(parts)
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


@router.get("/captcha")
@limiter.limit("30/minute")
async def get_captcha(request: Request):
    """Generate a new single-use CAPTCHA challenge (rendered as an image)"""
    text = ''.join(secrets.choice(CAPTCHA_ALPHABET) for _ in range(CAPTCHA_LENGTH))
    jti = secrets.token_urlsafe(16)
    captcha_id = create_access_token(
        data={"sub": "captcha", "jti": jti, "ch": _captcha_code_hash(jti, text)},
        expires_delta=CAPTCHA_TTL
    )
    return {"captcha_image": _render_captcha_svg(text), "captcha_id": captcha_id}


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_pii_db)
) -> User:
    """Dependency to get current authenticated user"""
    token = credentials.credentials
    payload = decode_access_token(token)

    if payload is None:
        logger.warning(f"Token validation failed for token: {token[:10]}...")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials"
        )

    user_id_str: str = payload.get("sub")
    if user_id_str is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload: missing sub"
        )

    try:
        user_id = int(user_id_str)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload: invalid sub format"
        )

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive"
        )

    if user.is_locked:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is locked"
        )

    return user


@router.post("/register", response_model=RegisterResponse)
@limiter.limit("10/minute")
async def register(
    register_data: RegisterRequest,
    request: Request,
    db: Session = Depends(get_pii_db),
    client_ip: str = Depends(get_remote_address)
):
    """User registration endpoint"""
    try:
        # Validate CAPTCHA
        if not verify_captcha(register_data.captcha_id, register_data.captcha):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired CAPTCHA"
            )

        # Validate and sanitize input
        email = sanitize_input(register_data.email.lower())
        username = sanitize_input(register_data.username, max_length=255)
        password = register_data.password

        # Validate email
        if not validate_email_format(email):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid email format"
            )

        # Validate password
        is_valid, error_msg = validate_password_strength(password)
        if not is_valid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=error_msg
            )

        # Check if user exists
        existing_user = db.query(User).filter(User.email == email).first()
        if existing_user:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email already registered"
            )

        # Create new user
        hashed_password = get_password_hash(password)
        new_user = User(
            email=email,
            username=username,
            hashed_password=hashed_password,
            role=UserRole.USER,
            is_active=True,
            is_locked=False
        )

        db.add(new_user)
        db.commit()
        db.refresh(new_user)

        # Create access token
        access_token = create_access_token(data={"sub": new_user.id, "role": new_user.role.value})

        logger.info(f"New user registered: {email}")

        return RegisterResponse(
            success=True,
            message="Registration successful",
            access_token=access_token
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Registration error: {str(e)}")
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Registration failed"
        )


@router.post("/login", response_model=LoginResponse)
@limiter.limit("5/minute")
async def login(
    login_data: LoginRequest,
    request: Request,
    db: Session = Depends(get_pii_db),
    client_ip: str = Depends(get_remote_address)
):

    """User login endpoint"""
    try:
        # Get client IP and location early
        location = await get_location_from_ip(client_ip)
        email = sanitize_input(login_data.email.lower())

        # Initialize login attempt record early to catch all failures
        login_attempt = LoginAttempt(
            email=email,
            ip_address=client_ip or "Unknown",
            location=location or "Unknown",
            success=False,
            user_agent=request.headers.get("user-agent", "Unknown")
        )

        # Validate CAPTCHA
        if not verify_captcha(login_data.captcha_id, login_data.captcha):
            db.add(login_attempt)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired CAPTCHA"
            )

        # Find user
        user = db.query(User).filter(User.email == email).first()

        if not user:
            db.add(login_attempt)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials"
            )

        # Check if account is locked by an administrator
        if user.is_locked:
            db.add(login_attempt)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is locked. Please contact administrator."
            )

        # Check temporary brute-force lockout
        now = datetime.utcnow()
        if user.locked_until:
            if user.locked_until > now:
                db.add(login_attempt)
                db.commit()
                minutes_left = max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Account temporarily locked due to too many failed attempts. Try again in {minutes_left} minute(s)."
                )
            # Lockout window has expired - start a fresh attempt counter
            user.locked_until = None
            user.failed_login_attempts = 0

        # Verify password
        if not verify_password(login_data.password, user.hashed_password):
            # Increment failed attempts
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= MAX_FAILED_LOGIN_ATTEMPTS:
                user.locked_until = now + LOCKOUT_DURATION
                logger.warning(f"Account {email} temporarily locked until {user.locked_until.isoformat()}Z")
            db.add(login_attempt)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials"
            )

        # Successful login
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login = now
        login_attempt.success = True

        db.add(login_attempt)
        db.commit()

        # Create access token
        access_token = create_access_token(data={"sub": user.id, "role": user.role.value})

        logger.info(f"User logged in: {email}")

        return LoginResponse(
            access_token=access_token,
            token_type="bearer",
            user={
                "id": user.id,
                "email": user.email,
                "username": user.username,
                "role": user.role.value,
                "lastLogin": user.last_login.isoformat() + "Z" if user.last_login else None
            }
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Login error: {str(e)}")
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Login failed"
        )


@router.post("/logout")
async def logout(
    current_user: User = Depends(get_current_user)
):
    """Logout endpoint (token invalidation handled client-side for JWT)"""
    logger.info(f"User logged out: {current_user.email}")
    return {"message": "Logged out successfully"}


@router.get("/me")
async def get_current_user_info(
    current_user: User = Depends(get_current_user)
):
    """Get current user information"""
    return {
        "id": current_user.id,
        "email": current_user.email,
        "username": current_user.username,
        "role": current_user.role.value,
        "lastLogin": current_user.last_login.isoformat() + "Z" if current_user.last_login else None,
        "isActive": current_user.is_active
    }


@router.get("/history")
async def get_login_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_pii_db)
):
    """Get login history for current user"""
    try:
        # Get the 50 most recent attempts instead of 20
        attempts = db.query(LoginAttempt).filter(
            LoginAttempt.email == current_user.email
        ).order_by(LoginAttempt.timestamp.desc()).limit(50).all()
        
        result = []
        for i, attempt in enumerate(attempts):
            activity = []
            if attempt.success:
                # Find end time (next login or now)
                end_time = datetime.utcnow()
                if i > 0:
                    end_time = attempts[i-1].timestamp
                
                # Fetch logs in this time window
                try:
                    session_logs = db.query(AuditLog).filter(
                        AuditLog.email == current_user.email,
                        AuditLog.timestamp >= attempt.timestamp,
                        AuditLog.timestamp < end_time
                    ).order_by(AuditLog.timestamp.asc()).all()
                    activity = [log.description for log in session_logs]
                except Exception as audit_err:
                    logger.error(f"Error fetching audit logs for attempt: {str(audit_err)}")
                    activity = ["Error loading activity"]

            result.append({
                "id": str(attempt.id),
                "timestamp": attempt.timestamp.isoformat() + "Z",
                "status": "success" if attempt.success else "failed",
                "ip_address": attempt.ip_address,
                "location": attempt.location,
                "activity": activity
            })
            
        return {"history": result}
    except Exception as e:
        logger.error(f"Error fetching history: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Failed to fetch history: {str(e)}")

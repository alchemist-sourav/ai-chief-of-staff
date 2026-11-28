import hashlib
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, Tuple
import jwt
from fastapi import HTTPException, status
from passlib.hash import bcrypt
from app.core.config import get_settings

settings = get_settings()

ALGORITHM = "HS256"


def create_access_token(
    user_id: str,
    email: str,
    expires_delta: Optional[timedelta] = None,
) -> str:
    """Create a signed JWT access token for user authentication."""
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    payload = {
        "sub": user_id,
        "email": email,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> Dict[str, Any]:
    """Decode and validate a signed JWT access token."""
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired. Please authenticate again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid authentication token: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _prehash_password(password: str) -> str:
    """Compute canonical SHA-256 hex digest of UTF-8 encoded password.

    Standardized Pre-hashing Construction:
    Bcrypt has a hard maximum input length limit of 72 bytes. Input longer than 72 bytes
    is silently truncated by standard bcrypt implementations, meaning characters beyond byte 72
    do not contribute to password security.

    To overcome this safely and support passwords of arbitrary length (including multibyte UTF-8):
    1. The password is encoded as UTF-8 bytes.
    2. A SHA-256 cryptographic digest is computed, producing 32 bytes (64 hex characters).
    3. The 64-character ASCII hex string is passed to bcrypt (cost factor 12).

    This guarantees:
    - Fixed 64-byte input to bcrypt (strictly under the 72-byte limit).
    - Preserves total entropy of passwords longer than 72 bytes.
    - Accurately differentiates passwords that only differ after byte 72.
    - Multibyte Unicode / emojis are properly digested without truncation.
    """
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    """Hash a password using SHA-256 pre-hashing followed by bcrypt."""
    prehash = _prehash_password(password)
    return bcrypt.hash(prehash)


def verify_and_check_rehash(plain_password: str, hashed_password: str) -> Tuple[bool, bool]:
    """Verify a plain password against a bcrypt hash and check if it needs migration.

    Returns:
        (is_valid, needs_upgrade):
        - is_valid: True if password matches the hash.
        - needs_upgrade: True if verified via legacy raw-bcrypt and should be upgraded
          to SHA-256 pre-hashed bcrypt on successful login.
    """
    try:
        # 1. Primary check: SHA-256 pre-hash verification (new standard)
        prehash = _prehash_password(plain_password)
        if bcrypt.verify(prehash, hashed_password):
            return True, False

        # 2. Backward compatibility fallback: legacy raw bcrypt check
        # Legacy bcrypt passwords could only be up to 72 bytes
        plain_bytes = plain_password.encode("utf-8")
        if len(plain_bytes) <= 72 and bcrypt.verify(plain_password, hashed_password):
            # Matched legacy hash; signal that user hash should be upgraded
            return True, True

        return False, False
    except Exception:
        return False, False


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain password against a bcrypt hash."""
    is_valid, _ = verify_and_check_rehash(plain_password, hashed_password)
    return is_valid

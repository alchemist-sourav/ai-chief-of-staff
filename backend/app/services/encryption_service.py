"""Authenticated encryption for sensitive data at rest.

Provides Fernet-based encryption/decryption for OAuth tokens,
ensuring confidentiality and integrity without exposing
plaintext secrets in logs or error messages.
"""

import base64
import os
from typing import Optional

from cryptography.fernet import Fernet
from app.core.config import get_settings

settings = get_settings()


def _get_fernet() -> Fernet:
    """Create a Fernet instance from the configured encryption key.

    The GOOGLE_TOKEN_ENCRYPTION_KEY environment variable must be
    a 32-byte base64-encoded value (44-character base64 string).

    Raises:
        ValueError: If the encryption key is not set or is invalid.
    """
    key_str: Optional[str] = settings.GOOGLE_TOKEN_ENCRYPTION_KEY
    if not key_str or not key_str.strip():
        msg = (
            "GOOGLE_TOKEN_ENCRYPTION_KEY must be set in environment "
            "variables. Generate with: python -c \"import base64, os; "
            "print(base64.urlsafe_b64encode(os.urandom(32)).decode())\""
        )
        raise ValueError(msg)

    key = key_str.strip()
    # Validate that the key is a proper Fernet key (44-char url-safe base64)
    try:
        decoded = base64.urlsafe_b64decode(key + "==" if len(key) % 4 else key)
        if len(decoded) != 32:
            raise ValueError("Invalid encryption key length")
    except Exception as exc:
        raise ValueError(
            "GOOGLE_TOKEN_ENCRYPTION_KEY must be a 32-byte base64-encoded value "
            f"(got {len(key) if key else 0} chars). "
            "Generate with: python -c \"import base64, os; "
            "print(base64.urlsafe_b64encode(os.urandom(32)).decode())\""
        ) from exc

    return Fernet(key.encode())


def encrypt_token(plaintext: str) -> str:
    """Encrypt a token string using Fernet authenticated encryption.

    Args:
        plaintext: The token value to encrypt (access token or refresh token).

    Returns:
        base64-encoded encrypted string safe for JSON/database storage.
    """
    fernet = _get_fernet()
    encrypted_bytes = fernet.encrypt(plaintext.encode("utf-8"))
    return encrypted_bytes.decode("ascii")


def decrypt_token(ciphertext: str) -> str:
    """Decrypt a token string using Fernet authenticated encryption.

    Args:
        ciphertext: The encrypted token value from database/storage.

    Returns:
        The original plaintext token string.

    Raises:
        Exception: If decryption fails (corrupted or wrong key).
    """
    fernet = _get_fernet()
    decrypted_bytes = fernet.decrypt(ciphertext.encode("ascii"))
    return decrypted_bytes.decode("utf-8")
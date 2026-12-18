#!/usr/bin/env python3
"""
Local-only password reset script for AI Chief of Staff.

This script resets a user's password using the application's actual
password hashing function. It connects to the same canonical database
used by FastAPI and updates only the specified user's password.

Usage:
    python -m backend.scripts.reset_password <email>

The script will prompt for the new password securely using getpass.
"""

import sys
import asyncio
import argparse
import getpass
from pathlib import Path

# Add backend to path so we can import app modules
BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.user import User


def _validate_password_policy(password: str) -> None:
    """Validate password against the application's password policy.

    The policy matches RegisterRequest: min 8, max 128 characters.
    """
    min_len = 8
    max_len = 128
    if len(password) < min_len:
        raise ValueError(f"Password must be at least {min_len} characters")
    if len(password) > max_len:
        raise ValueError(f"Password must be at most {max_len} characters")


async def reset_password(email: str, new_password: str) -> bool:
    """
    Reset the password for a user with the given email.

    Args:
        email: The email of the user to update.
        new_password: The new plaintext password to set.

    Returns:
        True if the user was found and password updated, False otherwise.
    """
    settings = get_settings()

    # Create engine using the same canonical database URL as FastAPI
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(
        bind=engine,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )

    try:
        async with async_session() as session:
            # Find the user by email
            result = await session.execute(select(User).where(User.email == email))
            user = result.scalars().first()

            if not user:
                print(f"Error: No user found with email '{email}'", file=sys.stderr)
                return False

            # Hash the new password using the application's actual hashing function
            new_hash = hash_password(new_password)

            # Update only the hashed_password field
            user.hashed_password = new_hash

            # Commit the transaction
            await session.commit()

            print(f"Successfully updated password for user: {email}")
            return True
    except SQLAlchemyError as e:
        print(f"Database error: {e}", file=sys.stderr)
        raise
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(
        description="Reset a user's password in the AI Chief of Staff database.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    python -m backend.scripts.reset_password user@example.com
    python -m backend.scripts.reset_password --email user@example.com

The script will prompt for the new password securely (input hidden).
        """,
    )
    parser.add_argument(
        "email",
        nargs="?",
        help="Email address of the user whose password to reset",
    )
    parser.add_argument(
        "-e", "--email",
        dest="email_opt",
        help="Email address of the user (alternative to positional argument)",
    )

    args = parser.parse_args()

    email = args.email or args.email_opt
    if not email:
        parser.error("Email address is required. Provide as positional argument or with --email.")

    # Prompt for new password securely
    try:
        new_password = getpass.getpass(prompt="Enter new password: ")
        if not new_password:
            print("Error: Password cannot be empty", file=sys.stderr)
            sys.exit(1)

        # Confirm password
        confirm_password = getpass.getpass(prompt="Confirm new password: ")
        if new_password != confirm_password:
            print("Error: Passwords do not match", file=sys.stderr)
            sys.exit(1)

        # Validate against application password policy
        try:
            _validate_password_policy(new_password)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)

    except KeyboardInterrupt:
        print("\nAborted by user", file=sys.stderr)
        sys.exit(1)
    except EOFError:
        print("\nError: Could not read password input", file=sys.stderr)
        sys.exit(1)

    # Run the password reset
    try:
        success = asyncio.run(reset_password(email, new_password))
        if not success:
            sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
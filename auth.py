"""Accounts: passwords and login sessions.

Neither a password nor a session token is ever stored, only hashes of them, so
someone who steals the database cannot log in with what they find.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

import ledger

SESSION_LENGTH = timedelta(days=30)

# scrypt is slow and memory-hungry on purpose: a login barely notices, but
# guessing millions of passwords becomes expensive.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 5


def hash_password(password: str) -> str:
    # The random salt gives two people with the same password different hashes.
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P
    )
    # Keep the settings with the hash, so raising them later breaks no old login.
    return f"{SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    n, r, p, salt, digest = stored.split("$")
    attempt = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p)
    )
    return hmac.compare_digest(attempt, bytes.fromhex(digest))


# Checked when the username does not exist, so that case takes just as long.
# Otherwise a fast "no" would reveal which usernames are real.
_DUMMY_HASH = hash_password(secrets.token_hex(16))


def sign_up(conn, username: str, password: str) -> int:
    password_hash = hash_password(password)
    with conn.transaction():  # user, wallet and password are saved together
        user_id = ledger.create_user(conn, username)
        conn.execute(
            "UPDATE users SET password_hash = %s WHERE id = %s",
            (password_hash, user_id),
        )
    return user_id


def find_login(conn, username: str, password: str) -> int | None:
    """Return the user id if the username and password match, otherwise None."""
    row = conn.execute(
        "SELECT id, password_hash FROM users WHERE username = %s", (username,)
    ).fetchone()
    user_id, stored = row or (None, None)
    matches = check_password(password, stored or _DUMMY_HASH)
    return user_id if stored and matches else None


def _hash_token(token: str) -> bytes:
    # A fast hash is fine here: unlike a password, the token is 32 random bytes,
    # far too many possibilities to guess.
    return hashlib.sha256(token.encode()).digest()


def start_session(conn, user_id: int, now: datetime) -> str:
    """Create a session and return its token, which goes in the user's cookie."""
    token = secrets.token_urlsafe(32)
    with conn.transaction():
        conn.execute(
            "DELETE FROM sessions WHERE user_id = %s AND expires_at <= %s",
            (user_id, now),
        )
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
            (_hash_token(token), user_id, now + SESSION_LENGTH),
        )
    return token


def session_user(conn, token: str, now: datetime) -> tuple[int, str] | None:
    """Return (user id, username) for a live session, otherwise None."""
    return conn.execute(
        """SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = %s AND s.expires_at > %s""",
        (_hash_token(token), now),
    ).fetchone()


def end_session(conn, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = %s", (_hash_token(token),))

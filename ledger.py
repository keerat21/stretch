"""The coin ledger: the only code allowed to move coins.

Two ideas keep it correct:

1. Lock first, then check. Every function locks the user's wallet row
   (SELECT ... FOR UPDATE) before reading the balance. If two requests arrive
   together, the second waits, then sees the balance the first one left behind.
2. All or nothing. The wallet update and the ledger entry share one database
   transaction, so a crash can never save one without the other.
"""
import math
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

DAILY_COINS = 10
MAX_COINS_PER_VIDEO = 10
WALLET_CAP = 100
MIN_STARTING_VIEWS = 100
PAYOUT_MULTIPLIER = 3
SETTLE_AFTER = timedelta(days=7)
APP_TIMEZONE = ZoneInfo("Asia/Kolkata")  # decides when a new "day" starts


class LedgerError(Exception):
    """Base class for requests the ledger refuses."""


class NotFound(LedgerError):
    pass


class NotEnoughCoins(LedgerError):
    pass


class VideoLimitReached(LedgerError):
    pass


class OwnVideo(LedgerError):
    pass


class RequestKeyReused(LedgerError):
    pass


def calculate_payout(coins: int, start_views: int, final_views: int) -> int:
    """3 x coins x log10(growth), rounded down to a whole coin."""
    start = max(start_views, MIN_STARTING_VIEWS)
    if final_views <= start:
        return 0
    raw = PAYOUT_MULTIPLIER * coins * math.log10(final_views / start)
    return math.floor(raw + 1e-9)  # stops 29.999999999 becoming 29


def create_user(conn, username: str) -> int:
    with conn.transaction():
        user_id = conn.execute(
            "INSERT INTO users (username) VALUES (%s) RETURNING id", (username,)
        ).fetchone()[0]
        conn.execute("INSERT INTO wallets (user_id) VALUES (%s)", (user_id,))
    return user_id


def get_balance(conn, user_id: int) -> int:
    row = conn.execute(
        "SELECT balance FROM wallets WHERE user_id = %s", (user_id,)
    ).fetchone()
    if row is None:
        raise NotFound(f"user {user_id} has no wallet")
    return row[0]


def _lock_wallet(conn, user_id: int) -> int:
    """Lock the wallet until the transaction ends, and return its balance."""
    row = conn.execute(
        "SELECT balance FROM wallets WHERE user_id = %s FOR UPDATE", (user_id,)
    ).fetchone()
    if row is None:
        raise NotFound(f"user {user_id} has no wallet")
    return row[0]


def _move_coins(conn, user_id, kind, amount, now, stretch_id=None, grant_date=None):
    """Write the ledger entry and update the wallet. Call inside a transaction."""
    conn.execute(
        """INSERT INTO ledger_entries
               (user_id, kind, amount, stretch_id, grant_date, created_at)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (user_id, kind, amount, stretch_id, grant_date, now),
    )
    conn.execute(
        "UPDATE wallets SET balance = balance + %s WHERE user_id = %s",
        (amount, user_id),
    )


def grant_daily_coins(conn, user_id: int, now: datetime) -> int:
    """Give today's free coins. Returns how many were added (0 if already given)."""
    today = now.astimezone(APP_TIMEZONE).date()
    with conn.transaction():
        balance = _lock_wallet(conn, user_id)
        already = conn.execute(
            """SELECT 1 FROM ledger_entries
               WHERE user_id = %s AND kind = 'daily_grant' AND grant_date = %s""",
            (user_id, today),
        ).fetchone()
        if already:
            return 0
        amount = min(DAILY_COINS, WALLET_CAP - balance)
        _move_coins(conn, user_id, "daily_grant", amount, now, grant_date=today)
        return amount


def stretch_video(conn, user_id: int, video_id: int, coins: int,
                  request_key: UUID, now: datetime) -> int:
    """Spend coins on a video and return the stretch id.

    The app makes a new request_key for each tap and reuses it when retrying,
    so a retry returns the original stretch instead of charging again.
    """
    if not 1 <= coins <= MAX_COINS_PER_VIDEO:
        raise ValueError(f"coins must be between 1 and {MAX_COINS_PER_VIDEO}")

    with conn.transaction():
        balance = _lock_wallet(conn, user_id)  # must come before every check

        earlier = conn.execute(
            """SELECT id, video_id, coins FROM stretches
               WHERE user_id = %s AND request_key = %s""",
            (user_id, request_key),
        ).fetchone()
        if earlier:
            if earlier[1:] != (video_id, coins):
                raise RequestKeyReused("this request key belongs to another stretch")
            return earlier[0]

        video = conn.execute(
            "SELECT creator_id, organic_views FROM videos WHERE id = %s", (video_id,)
        ).fetchone()
        if video is None:
            raise NotFound(f"video {video_id} does not exist")
        creator_id, views = video
        if creator_id == user_id:
            raise OwnVideo("you cannot stretch your own video")

        already_spent = conn.execute(
            """SELECT COALESCE(SUM(coins), 0) FROM stretches
               WHERE user_id = %s AND video_id = %s""",
            (user_id, video_id),
        ).fetchone()[0]
        if already_spent + coins > MAX_COINS_PER_VIDEO:
            raise VideoLimitReached(f"limit is {MAX_COINS_PER_VIDEO} coins per video")
        if coins > balance:
            raise NotEnoughCoins(f"balance is {balance}, tried to spend {coins}")

        stretch_id = conn.execute(
            """INSERT INTO stretches (user_id, video_id, coins, views_at_stretch,
                                      request_key, created_at, settles_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (user_id, video_id, coins, views, request_key, now, now + SETTLE_AFTER),
        ).fetchone()[0]
        _move_coins(conn, user_id, "stretch", -coins, now, stretch_id=stretch_id)
        return stretch_id


def settle_next(conn, now: datetime) -> int | None:
    """Pay out one stretch that is due. Returns its id, or None if none are due.

    SKIP LOCKED lets several workers run at once: each takes a different stretch.
    Views are read when this runs, so run it often (every few minutes).
    """
    with conn.transaction():
        row = conn.execute(
            """SELECT s.id, s.user_id, s.coins, s.views_at_stretch, v.organic_views
               FROM stretches s JOIN videos v ON v.id = s.video_id
               WHERE s.settled_at IS NULL AND s.settles_at <= %s
               ORDER BY s.settles_at, s.id
               LIMIT 1
               FOR UPDATE OF s SKIP LOCKED""",
            (now,),
        ).fetchone()
        if row is None:
            return None
        stretch_id, user_id, coins, start_views, final_views = row

        balance = _lock_wallet(conn, user_id)
        earned = calculate_payout(coins, start_views, final_views)
        paid = min(earned, WALLET_CAP - balance)  # coins above the cap are lost
        conn.execute(
            """UPDATE stretches SET settled_at = %s, final_views = %s, payout = %s
               WHERE id = %s""",
            (now, final_views, paid, stretch_id),
        )
        _move_coins(conn, user_id, "payout", paid, now, stretch_id=stretch_id)
        return stretch_id


def settle_all_due(conn, now: datetime) -> int:
    count = 0
    while settle_next(conn, now) is not None:
        count += 1
    return count


def find_mismatches(conn) -> list[tuple[int, int, int]]:
    """Audit: (user_id, wallet, ledger total) wherever the two disagree."""
    return conn.execute(
        """SELECT w.user_id, w.balance, COALESCE(SUM(l.amount), 0)::int
           FROM wallets w LEFT JOIN ledger_entries l ON l.user_id = w.user_id
           GROUP BY w.user_id, w.balance
           HAVING w.balance <> COALESCE(SUM(l.amount), 0)"""
    ).fetchall()

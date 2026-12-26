"""Tests run against a real PostgreSQL, because row locks cannot be faked."""
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

import ledger

DB = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://stretch:stretch@127.0.0.1:5432/stretch_test"
)
NOW = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
SCHEMA = (Path(__file__).parent / "schema.sql").read_text()


@pytest.fixture
def conn():
    with psycopg.connect(DB, autocommit=True) as c:
        # The next lines wipe the database, so refuse anything but a test one.
        assert c.info.dbname.endswith("_test"), "refusing to wipe a non-test database"
        c.execute("DROP SCHEMA public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(SCHEMA)
        yield c
        assert ledger.find_mismatches(c) == []  # checked after every single test


def new_user(conn, name, days_of_coins=1):
    user = ledger.create_user(conn, name)
    for d in range(days_of_coins):
        ledger.grant_daily_coins(conn, user, NOW - timedelta(days=d))
    return user


def new_video(conn, creator, views=100):
    return conn.execute(
        """INSERT INTO videos (creator_id, title, cloudinary_id, organic_views)
           VALUES (%s, 't', gen_random_uuid(), %s) RETURNING id""",
        (creator, views),
    ).fetchone()[0]


def set_views(conn, video, views):
    conn.execute("UPDATE videos SET organic_views = %s WHERE id = %s", (views, video))


def at_the_same_time(calls):
    """Run each call on its own connection, released together by a barrier."""
    barrier = threading.Barrier(len(calls))
    results = [None] * len(calls)

    def worker(i, call):
        with psycopg.connect(DB, autocommit=True) as c:
            barrier.wait()
            try:
                results[i] = call(c)
            except Exception as e:
                results[i] = e

    threads = [threading.Thread(target=worker, args=x) for x in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


# --- Double spending -------------------------------------------------------

def test_same_coins_cannot_be_spent_twice_at_once(conn):
    creator, user = new_user(conn, "creator"), new_user(conn, "user")
    videos = [new_video(conn, creator) for _ in range(20)]
    results = at_the_same_time([
        lambda c, v=v: ledger.stretch_video(c, user, v, 10, uuid4(), NOW) for v in videos
    ])
    assert sum(isinstance(r, int) for r in results) == 1
    assert sum(isinstance(r, ledger.NotEnoughCoins) for r in results) == 19
    assert ledger.get_balance(conn, user) == 0


def test_same_tap_sent_many_times_at_once_charges_once(conn):
    creator, user = new_user(conn, "creator"), new_user(conn, "user")
    video, key = new_video(conn, creator), uuid4()
    results = at_the_same_time(
        [lambda c: ledger.stretch_video(c, user, video, 4, key, NOW)] * 20
    )
    assert len(set(results)) == 1 and isinstance(results[0], int)
    assert ledger.get_balance(conn, user) == 6


def test_video_limit_holds_under_simultaneous_requests(conn):
    creator, user = new_user(conn, "creator"), new_user(conn, "user", days_of_coins=10)
    video = new_video(conn, creator)
    results = at_the_same_time(
        [lambda c: ledger.stretch_video(c, user, video, 3, uuid4(), NOW)] * 20
    )
    assert sum(isinstance(r, int) for r in results) == 3
    assert sum(isinstance(r, ledger.VideoLimitReached) for r in results) == 17
    assert ledger.get_balance(conn, user) == 91


def test_daily_coins_given_once_under_simultaneous_requests(conn):
    user = ledger.create_user(conn, "user")
    results = at_the_same_time([lambda c: ledger.grant_daily_coins(c, user, NOW)] * 20)
    assert sorted(results) == [0] * 19 + [10]
    assert ledger.get_balance(conn, user) == 10


def test_many_settlement_workers_pay_each_stretch_once(conn):
    creator = new_user(conn, "creator")
    users = [new_user(conn, f"u{i}") for i in range(10)]
    video = new_video(conn, creator, views=100)
    for u in users:
        ledger.stretch_video(conn, u, video, 5, uuid4(), NOW)
    set_views(conn, video, 1000)
    later = NOW + ledger.SETTLE_AFTER
    results = at_the_same_time([lambda c: ledger.settle_all_due(c, later)] * 8)
    assert sum(results) == 10
    assert [ledger.get_balance(conn, u) for u in users] == [20] * 10  # 10 - 5 + 15


# --- Rules -----------------------------------------------------------------

@pytest.mark.parametrize("coins, start, final, expected", [
    (10, 100, 1_000, 30),        # 10x growth
    (10, 100, 1_000_000, 120),   # 10,000x growth
    (10, 500_000, 1_000_000, 9), # joined late
    (10, 1, 100, 0),             # starting views count as at least 100
    (10, 1_000, 1_000, 0),       # no growth
    (10, 1_000, 900, 0),         # views removed
])
def test_payout_formula(coins, start, final, expected):
    assert ledger.calculate_payout(coins, start, final) == expected


def test_wallet_never_goes_above_cap_from_grants(conn):
    user = new_user(conn, "user", days_of_coins=12)
    assert ledger.get_balance(conn, user) == 100


def test_payout_is_clipped_at_wallet_cap(conn):
    creator, user = new_user(conn, "creator"), new_user(conn, "user", days_of_coins=10)
    video = new_video(conn, creator, views=100)
    stretch = ledger.stretch_video(conn, user, video, 10, uuid4(), NOW)
    set_views(conn, video, 1_000_000)
    ledger.settle_all_due(conn, NOW + ledger.SETTLE_AFTER)
    assert ledger.get_balance(conn, user) == 100
    assert conn.execute(
        "SELECT payout FROM stretches WHERE id = %s", (stretch,)
    ).fetchone()[0] == 10


def test_nothing_settles_early(conn):
    creator, user = new_user(conn, "creator"), new_user(conn, "user")
    ledger.stretch_video(conn, user, new_video(conn, creator), 5, uuid4(), NOW)
    early = NOW + ledger.SETTLE_AFTER - timedelta(seconds=1)
    assert ledger.settle_all_due(conn, early) == 0


def test_new_day_starts_at_midnight_in_india(conn):
    user = ledger.create_user(conn, "user")
    before = datetime(2026, 12, 25, 18, 29, tzinfo=timezone.utc)  # 23:59 IST
    assert ledger.grant_daily_coins(conn, user, before) == 10
    assert ledger.grant_daily_coins(conn, user, before + timedelta(minutes=1)) == 10


def test_cannot_stretch_own_video(conn):
    user = new_user(conn, "user")
    with pytest.raises(ledger.OwnVideo):
        ledger.stretch_video(conn, user, new_video(conn, user), 1, uuid4(), NOW)


def test_request_key_cannot_be_reused_for_something_else(conn):
    creator, user = new_user(conn, "creator"), new_user(conn, "user")
    video, key = new_video(conn, creator), uuid4()
    ledger.stretch_video(conn, user, video, 2, key, NOW)
    with pytest.raises(ledger.RequestKeyReused):
        ledger.stretch_video(conn, user, video, 3, key, NOW)


@pytest.mark.parametrize("coins", [-5, 0, 11])
def test_bad_coin_amounts_are_refused(conn, coins):
    creator, user = new_user(conn, "creator"), new_user(conn, "user")
    with pytest.raises(ValueError):
        ledger.stretch_video(conn, user, new_video(conn, creator), coins, uuid4(), NOW)


# --- Safety nets -----------------------------------------------------------

def test_crash_halfway_changes_nothing(conn, monkeypatch):
    creator, user = new_user(conn, "creator"), new_user(conn, "user")
    video = new_video(conn, creator)
    real = ledger._move_coins

    def crash_after_moving(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("power cut")

    monkeypatch.setattr(ledger, "_move_coins", crash_after_moving)
    with pytest.raises(RuntimeError):
        ledger.stretch_video(conn, user, video, 5, uuid4(), NOW)
    assert ledger.get_balance(conn, user) == 10
    assert conn.execute("SELECT count(*) FROM stretches").fetchone()[0] == 0


@pytest.mark.parametrize("sql", [
    "UPDATE ledger_entries SET amount = 99", "DELETE FROM ledger_entries",
])
def test_ledger_history_cannot_be_changed(conn, sql):
    new_user(conn, "user")
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute(sql)

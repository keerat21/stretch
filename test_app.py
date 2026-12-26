"""Tests for the web API, against the same real PostgreSQL as test_ledger.py."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

import auth
import ledger
import uploads
from app import app
from test_ledger import DB, conn  # conn is the fixture that wipes the database
from test_ledger import new_user, new_video

KEERAT = {"username": "keerat", "password": "correct horse"}


@pytest.fixture
def client(conn, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB)
    # https, because the login cookie is only sent over a secure connection.
    # `with` runs the startup and shutdown code.
    with TestClient(app, base_url="https://testserver") as c:
        yield c


def test_health_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_reports_database_down(client, monkeypatch):
    def no_connection():
        raise PoolTimeout("no connection")

    monkeypatch.setattr(app.state.pool, "connection", no_connection)
    assert client.get("/health").status_code == 503


def test_server_refuses_to_start_without_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(KeyError):
        with TestClient(app):
            pass


# --- Accounts --------------------------------------------------------------


def test_sign_up_logs_you_in_and_makes_a_wallet(client, conn):
    response = client.post("/signup", json=KEERAT)
    assert response.status_code == 201
    assert ledger.get_balance(conn, response.json()["id"]) == 0
    assert client.get("/me").json() == {**response.json(), "balance": 10}


def test_cookie_has_its_protections(client):
    cookie = client.post("/signup", json=KEERAT).headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "secure" in cookie
    assert "samesite=lax" in cookie


def test_username_is_taken_whatever_the_capitals(client):
    client.post("/signup", json=KEERAT)
    response = client.post("/signup", json={**KEERAT, "username": "KEERAT"})
    assert response.status_code == 409


@pytest.mark.parametrize("change", [
    {"username": "ab"},
    {"username": "has space"},
    {"password": "short"},
])
def test_bad_sign_ups_are_refused(client, change):
    assert client.post("/signup", json={**KEERAT, **change}).status_code == 422


def test_log_in(client):
    client.post("/signup", json=KEERAT)
    client.cookies.clear()
    assert client.get("/me").status_code == 401
    assert client.post("/login", json={**KEERAT, "username": "Keerat"}).status_code == 200
    assert client.get("/me").json()["username"] == "keerat"


def test_wrong_password_and_unknown_user_look_the_same(client):
    client.post("/signup", json=KEERAT)
    client.cookies.clear()
    wrong = client.post("/login", json={**KEERAT, "password": "wrong horse"})
    unknown = client.post("/login", json={**KEERAT, "username": "nobody"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert client.get("/me").status_code == 401


def test_account_without_a_password_cannot_be_logged_in_to(client, conn):
    ledger.create_user(conn, "keerat")
    assert client.post("/login", json=KEERAT).status_code == 401


def test_logging_out_kills_the_session_even_for_a_copied_cookie(client):
    client.post("/signup", json=KEERAT)
    copied = client.cookies["session"]
    assert client.post("/logout").status_code == 204
    assert "session" not in client.cookies
    client.cookies.set("session", copied)
    assert client.get("/me").status_code == 401


def test_session_expires(client, conn):
    user_id = client.post("/signup", json=KEERAT).json()["id"]
    long_ago = datetime.now(timezone.utc) - auth.SESSION_LENGTH - timedelta(seconds=1)
    client.cookies.clear()
    client.cookies.set("session", auth.start_session(conn, user_id, long_ago))
    assert client.get("/me").status_code == 401


def test_database_holds_no_password_or_token(client, conn):
    client.post("/signup", json=KEERAT)
    saved = str(conn.execute("SELECT * FROM users, sessions").fetchall())
    assert KEERAT["password"] not in saved
    assert client.cookies["session"] not in saved


# --- Posting a video -------------------------------------------------------
# These never contact Cloudinary. The secret is fake, so the tests can sign
# receipts the way Cloudinary would.


@pytest.fixture
def poster(client, monkeypatch):
    """A logged-in client with uploads set up."""
    monkeypatch.setenv("CLOUDINARY_CLOUD_NAME", "demo")
    monkeypatch.setenv("CLOUDINARY_API_KEY", "key123")
    monkeypatch.setenv("CLOUDINARY_API_SECRET", "abcd")
    client.post("/signup", json=KEERAT)
    return client


def upload(client, title="My robot"):
    """Ask to upload, then return what the browser sends after Cloudinary replies."""
    public_id = client.post("/uploads").json()["fields"]["public_id"]
    receipt = uploads._sign({"public_id": public_id, "version": "1"}, "abcd")
    return {"title": title, "public_id": public_id, "version": 1, "signature": receipt}


@pytest.mark.parametrize("params, expected", [
    ({"timestamp": "1315060510"}, "a21ad0f63beb4de2e5575204b79ab90bffb02c10"),
    ({"timestamp": "1315060510", "public_id": "sample_image",
      "eager": "w_400,h_300,c_pad|w_260,h_200,c_crop"},
     "bfd09f95f331f558cbd1320e67aa8d488770583e"),
])
def test_signature_matches_the_examples_in_cloudinarys_docs(params, expected):
    assert uploads._sign(params, "abcd") == expected


def test_upload_permission_covers_every_setting_and_hides_the_secret(poster):
    response = poster.post("/uploads")
    fields = response.json()["fields"]
    signed = {k: v for k, v in fields.items() if k not in ("api_key", "signature")}
    assert fields["signature"] == uploads._sign(signed, "abcd")
    assert signed["overwrite"] == "false"
    assert "abcd" not in {response.json()["url"], *fields.values()}


def test_post_a_video(poster, conn):
    body = upload(poster, title="  My robot ")
    response = poster.post("/videos", json=body)
    assert response.status_code == 201
    row = conn.execute(
        "SELECT creator_id, title, cloudinary_id, organic_views FROM videos WHERE id = %s",
        (response.json()["id"],),
    ).fetchone()
    assert row == (poster.get("/me").json()["id"], "My robot", body["public_id"], 0)


@pytest.mark.parametrize("change", [
    {"signature": "0" * 40},
    {"signature": "\u00e9"},
    {"version": 2},
])
def test_faked_receipts_are_refused(poster, conn, change):
    response = poster.post("/videos", json={**upload(poster), **change})
    assert response.status_code == 400
    assert conn.execute("SELECT count(*) FROM videos").fetchone()[0] == 0


def test_cannot_post_someone_elses_upload(poster):
    body = upload(poster)
    poster.post("/signup", json={**KEERAT, "username": "copycat"})
    assert poster.post("/videos", json=body).status_code == 400


def test_one_upload_is_posted_once(poster):
    body = upload(poster)
    assert poster.post("/videos", json=body).status_code == 201
    assert poster.post("/videos", json=body).status_code == 409


def test_blank_title_is_refused(poster):
    assert poster.post("/videos", json=upload(poster, title="   ")).status_code == 422


def test_posting_needs_a_login(poster):
    body = upload(poster)
    poster.post("/logout")
    assert poster.post("/uploads").status_code == 401
    assert poster.post("/videos", json=body).status_code == 401


def test_uploads_without_settings_say_so(poster, monkeypatch):
    monkeypatch.delenv("CLOUDINARY_API_SECRET")
    assert poster.post("/uploads").status_code == 503


# --- Daily coins and the feed ----------------------------------------------


def test_opening_the_app_twice_gives_the_daily_coins_once(client):
    client.post("/signup", json=KEERAT)
    assert client.get("/me").json()["balance"] == 10
    assert client.get("/me").json()["balance"] == 10


@pytest.fixture
def three_videos(client, conn, monkeypatch):
    """Oldest to newest: an old hit, one stretched this week, one never stretched."""
    monkeypatch.setenv("CLOUDINARY_CLOUD_NAME", "demo")
    creator = new_user(conn, "maker")
    old_hit, rising, fresh = (new_video(conn, creator) for _ in range(3))
    now = datetime.now(timezone.utc)
    for name, video, coins, days_ago in [
        ("a", old_hit, 10, 8), ("b", old_hit, 10, 8),
        ("a", rising, 3, 1), ("b", rising, 4, 0),
    ]:
        row = conn.execute("SELECT id FROM users WHERE username = %s", (name,)).fetchone()
        fan = row[0] if row else new_user(conn, name, days_of_coins=2)
        when = now - timedelta(days=days_ago)
        ledger.stretch_video(conn, fan, video, coins, uuid4(), when)
    return old_hit, rising, fresh


def test_trending_ranks_by_coins_from_the_last_week(client, three_videos):
    old_hit, rising, fresh = three_videos
    videos = client.get("/feed").json()  # trending is the default
    # The old hit has the most coins ever but none this week, so newest wins the tie.
    assert [v["id"] for v in videos] == [rising, fresh, old_hit]
    assert [v["coins_this_week"] for v in videos] == [7, 0, 0]
    assert [v["coins_total"] for v in videos] == [7, 0, 20]


def test_new_tab_ranks_by_age(client, three_videos):
    videos = client.get("/feed", params={"tab": "new"}).json()
    assert [v["id"] for v in videos] == list(reversed(three_videos))


def test_unknown_tab_is_refused(client):
    assert client.get("/feed", params={"tab": "v.id; DROP TABLE users"}).status_code == 422


def test_feed_works_logged_out_and_empty(client):
    assert client.get("/feed").json() == []


def test_posted_video_appears_in_the_feed(poster):
    body = upload(poster)
    poster.post("/videos", json=body)
    [video] = poster.get("/feed").json()
    assert video["title"] == "My robot"
    assert video["creator"] == "keerat"
    assert video["playback_url"] == (
        f"https://res.cloudinary.com/demo/video/upload/du_60/{body['public_id']}.mp4"
    )


# --- Stretching a video ----------------------------------------------------


@pytest.fixture
def fan(client):
    """A logged-in client with today's 10 coins."""
    client.post("/signup", json=KEERAT)
    client.get("/me")
    return client


def stretch(client, video, coins=3, key=None):
    body = {"coins": coins, "request_key": str(key or uuid4())}
    return client.post(f"/videos/{video}/stretch", json=body)


def test_stretch_a_video(fan, conn):
    video = new_video(conn, new_user(conn, "maker"))
    response = stretch(fan, video, coins=3)
    assert response.status_code == 201
    assert response.json()["balance"] == 7
    row = conn.execute(
        "SELECT video_id, coins FROM stretches WHERE id = %s", (response.json()["id"],)
    ).fetchone()
    assert row == (video, 3)


def test_same_tap_sent_twice_charges_once(fan, conn):
    video, key = new_video(conn, new_user(conn, "maker")), uuid4()
    first, retry = stretch(fan, video, key=key), stretch(fan, video, key=key)
    assert retry.status_code == 201
    assert retry.json() == first.json()
    assert fan.get("/me").json()["balance"] == 7


def test_cannot_stretch_your_own_video_through_the_api(fan, conn):
    video = new_video(conn, fan.get("/me").json()["id"])
    assert stretch(fan, video).status_code == 403
    assert fan.get("/me").json()["balance"] == 10


def test_stretching_a_missing_video(fan):
    assert stretch(fan, 999).status_code == 404


def test_refused_stretches_cost_nothing(fan, conn):
    maker = new_user(conn, "maker")
    one, two = new_video(conn, maker), new_video(conn, maker)
    key = uuid4()
    assert stretch(fan, one, coins=6, key=key).status_code == 201
    assert stretch(fan, one, coins=5).status_code == 409  # over 10 on one video
    assert stretch(fan, two, coins=5).status_code == 409  # only 4 coins left
    assert stretch(fan, two, coins=1, key=key).status_code == 409  # key already used
    assert fan.get("/me").json()["balance"] == 4


@pytest.mark.parametrize("change", [
    {"coins": 0}, {"coins": 11}, {"request_key": "not-a-uuid"},
])
def test_bad_stretch_requests_are_refused(fan, conn, change):
    video = new_video(conn, new_user(conn, "maker"))
    body = {"coins": 3, "request_key": str(uuid4()), **change}
    assert fan.post(f"/videos/{video}/stretch", json=body).status_code == 422


def test_stretching_needs_a_login(client, conn):
    video = new_video(conn, new_user(conn, "maker"))
    assert stretch(client, video).status_code == 401

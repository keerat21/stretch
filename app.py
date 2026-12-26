"""The web API. It turns HTTP requests into database calls.

It never moves coins itself: that is only ever done by ledger.py.
"""
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel, Field, StringConstraints

import auth
import ledger
import uploads

# Secure cookies are only sent over HTTPS. On by default, so forgetting the
# setting is safe; .env turns it off for local http.
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "true").lower() != "false"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Open the connection pool when the server starts, close it when it stops.

    Opening a connection is slow, so the pool keeps some open for reuse.
    autocommit means a transaction exists only where ledger.py asks for one,
    so its coins are really saved by the time its function returns.
    """
    with ConnectionPool(
        os.environ["DATABASE_URL"],  # no default: fail at startup if it is missing
        min_size=1,
        max_size=10,
        timeout=5,  # seconds a request waits for a free connection
        kwargs={"autocommit": True},
        check=ConnectionPool.check_connection,  # replace dead connections
    ) as pool:
        app.state.pool = pool
        yield


app = FastAPI(title="Stretch", lifespan=lifespan)


def get_conn(request: Request):
    """Lend one connection to a request, and take it back afterwards."""
    with request.app.state.pool.connection() as conn:
        yield conn


# Endpoints write `conn: Conn` and FastAPI calls get_conn for them.
Conn = Annotated[psycopg.Connection, Depends(get_conn)]


# Plain `def`, not `async def`: psycopg's calls block, and FastAPI runs plain
# functions in threads so one slow query cannot freeze every other request.
@app.get("/health")
def health(request: Request):
    """Is the server up, and can it reach the database?"""
    try:
        with request.app.state.pool.connection() as conn:
            conn.execute("SELECT 1")
    except (PoolTimeout, psycopg.OperationalError):
        raise HTTPException(503, "database unavailable")
    return {"status": "ok"}


# --- Accounts --------------------------------------------------------------


class SignUp(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_]{3,20}$")
    password: str = Field(min_length=8, max_length=128)


class LogIn(BaseModel):
    username: str = Field(max_length=20)
    password: str = Field(max_length=128)


class User(BaseModel):
    id: int
    username: str


def get_current_user(conn: Conn, session: Annotated[str | None, Cookie()] = None) -> User:
    """Find who is asking from their session cookie, or refuse with a 401."""
    row = auth.session_user(conn, session, datetime.now(timezone.utc)) if session else None
    if row is None:
        raise HTTPException(401, "please log in")
    return User(id=row[0], username=row[1])


# An endpoint that takes `user: CurrentUser` only runs for logged-in people.
# Always use user.id from here, never an id sent by the browser: that can be faked.
CurrentUser = Annotated[User, Depends(get_current_user)]


def _log_in(conn, response: Response, user_id: int) -> None:
    token = auth.start_session(conn, user_id, datetime.now(timezone.utc))
    response.set_cookie(
        "session",
        token,
        max_age=int(auth.SESSION_LENGTH.total_seconds()),
        httponly=True,  # page scripts cannot read it, so injected code cannot steal it
        secure=COOKIE_SECURE,
        samesite="lax",  # other sites cannot make a logged-in browser send POSTs
    )


@app.post("/signup", status_code=201)
def sign_up(body: SignUp, response: Response, conn: Conn) -> User:
    username = body.username.lower()  # so Keerat and keerat are one person
    try:
        user_id = auth.sign_up(conn, username, body.password)
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "that username is taken")
    _log_in(conn, response, user_id)
    return User(id=user_id, username=username)


@app.post("/login")
def log_in(body: LogIn, response: Response, conn: Conn) -> User:
    username = body.username.lower()
    user_id = auth.find_login(conn, username, body.password)
    if user_id is None:
        # One message for both cases, so it does not reveal which names exist.
        raise HTTPException(401, "wrong username or password")
    _log_in(conn, response, user_id)
    return User(id=user_id, username=username)


@app.post("/logout", status_code=204)
def log_out(
    response: Response, conn: Conn, session: Annotated[str | None, Cookie()] = None
) -> None:
    if session:
        auth.end_session(conn, session)  # a copied cookie stops working too
    response.delete_cookie("session")


class Me(User):
    balance: int


@app.get("/me")
def me(user: CurrentUser, conn: Conn) -> Me:
    """Who am I, and how many coins do I have? The app asks this when it opens.

    That makes it the place to give the daily coins. Asking twice is harmless:
    the ledger gives them once a day however often it is called.
    """
    ledger.grant_daily_coins(conn, user.id, datetime.now(timezone.utc))
    return Me(**user.model_dump(), balance=ledger.get_balance(conn, user.id))


# --- Posting a video -------------------------------------------------------


class UploadPermission(BaseModel):
    url: str
    fields: dict[str, str]


class NewVideo(BaseModel):
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    # These three are copied from Cloudinary's reply to the upload.
    public_id: str = Field(max_length=200)
    version: int
    signature: str = Field(max_length=200)


class Video(BaseModel):
    id: int
    title: str


@app.exception_handler(uploads.UploadsNotSetUp)
def uploads_not_set_up(request: Request, error: uploads.UploadsNotSetUp):
    return JSONResponse({"detail": "video uploads are not set up"}, status_code=503)


@app.post("/uploads")
def allow_upload(user: CurrentUser) -> UploadPermission:
    """Step 1: the browser asks to upload, then sends the file to Cloudinary."""
    return UploadPermission(**uploads.allow_upload(user.id, datetime.now(timezone.utc)))


@app.post("/videos", status_code=201)
def post_video(body: NewVideo, user: CurrentUser, conn: Conn) -> Video:
    """Step 2: the browser brings back Cloudinary's receipt and we save the video."""
    if not uploads.is_real_upload(user.id, body.public_id, body.version, body.signature):
        raise HTTPException(400, "that upload could not be verified")
    try:
        video_id = conn.execute(
            """INSERT INTO videos (creator_id, title, cloudinary_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (user.id, body.title, body.public_id),
        ).fetchone()[0]
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "that upload is already posted")
    return Video(id=video_id, title=body.title)


# --- Stretching a video ----------------------------------------------------


class NewStretch(BaseModel):
    coins: int = Field(ge=1, le=ledger.MAX_COINS_PER_VIDEO)
    # The browser makes one per tap and sends the same one again if it retries.
    request_key: UUID


class Stretch(BaseModel):
    id: int
    balance: int  # so the button can show the new balance straight away


@app.post("/videos/{video_id}/stretch", status_code=201)
def post_stretch(
    video_id: int, body: NewStretch, user: CurrentUser, conn: Conn
) -> Stretch:
    """Spend coins on a video. The ledger checks the rules and moves the coins."""
    try:
        stretch_id = ledger.stretch_video(
            conn,
            user.id,
            video_id,
            body.coins,
            body.request_key,
            datetime.now(timezone.utc),
        )
    except ledger.NotFound as e:
        raise HTTPException(404, str(e))
    except ledger.OwnVideo as e:
        raise HTTPException(403, str(e))
    except ledger.LedgerError as e:  # the rest: valid request, but not possible now
        raise HTTPException(409, str(e))
    return Stretch(id=stretch_id, balance=ledger.get_balance(conn, user.id))


# --- Feed ------------------------------------------------------------------

TRENDING_WINDOW = timedelta(days=7)
FEED_SIZE = 50

# The user's choice only picks one of these. It never becomes part of the SQL
# itself, which would let someone inject their own.
FEED_ORDER = {
    "trending": "coins_this_week DESC, v.created_at DESC, v.id DESC",
    "new": "v.created_at DESC, v.id DESC",
}


class FeedVideo(BaseModel):
    id: int
    title: str
    creator: str
    playback_url: str
    coins_this_week: int
    coins_total: int


@app.get("/feed")
def feed(conn: Conn, tab: Literal["trending", "new"] = "trending") -> list[FeedVideo]:
    """Anyone can watch, so a shared link works without an account."""
    # LEFT JOIN keeps videos nobody has stretched yet. A plain JOIN drops them.
    rows = conn.execute(
        f"""SELECT v.id, v.title, u.username, v.cloudinary_id,
                   COALESCE(SUM(s.coins) FILTER (WHERE s.created_at > %s), 0)
                       AS coins_this_week,
                   COALESCE(SUM(s.coins), 0) AS coins_total
            FROM videos v
            JOIN users u ON u.id = v.creator_id
            LEFT JOIN stretches s ON s.video_id = v.id
            GROUP BY v.id, u.username
            ORDER BY {FEED_ORDER[tab]}
            LIMIT %s""",
        (datetime.now(timezone.utc) - TRENDING_WINDOW, FEED_SIZE),
    ).fetchall()
    return [
        FeedVideo(
            id=id,
            title=title,
            creator=creator,
            playback_url=uploads.playback_url(cloudinary_id),
            coins_this_week=week,
            coins_total=total,
        )
        for id, title, creator, cloudinary_id, week, total in rows
    ]

# Stretch

A short-video platform where people spend limited coins to decide what trends.
Built so far: the database, the coin ledger, the web API, and a website with the feed, login and posting videos.

## Run the tests

You need Python 3.10+ and Docker.

```
docker compose up -d --wait
pip install -r requirements.txt
pytest -v
```

The tests wipe their database each time, and refuse to run on one whose name
doesn't end in `_test`.

## Run the server

First time only: make a development database, separate from the one the tests
wipe, and load the tables. In PowerShell:

```
Copy-Item .env.example .env
docker compose exec db createdb -U stretch stretch
Get-Content schema.sql | docker compose exec -T db psql -U stretch -d stretch
```

To post videos, make a free Cloudinary account and put its cloud name, API key
and API secret in `.env`. Everything else works without them.

Then start it, and open http://127.0.0.1:8000/docs to try the API:

```
python -m uvicorn app:app --reload --env-file .env
```

## Run the website

You need Node 22+. Keep the server above running, then in a second terminal:

```
cd web
npm install
npm run dev
```

Open http://127.0.0.1:5173. `npm test` runs the website's tests, and
`npm run build` also checks the types.

## Files

| File | What it does |
|---|---|
| `schema.sql` | Tables, plus rules the database enforces itself |
| `ledger.py` | The only code that moves coins |
| `app.py` | The web API |
| `auth.py` | Passwords and login sessions |
| `uploads.py` | Signs video uploads to Cloudinary and checks its receipts |
| `web/src/` | The React website: `App.tsx` knows who is logged in, `Feed.tsx` is the feed, `VideoCard.tsx` is one video |
| `test_app.py` | Tests for the web API |
| `test_ledger.py` | Tests, including 20 requests hitting one wallet at once |

## Coin rules

- 10 free coins a day (a new day starts at midnight India time)
- At most 10 coins per person per video, and 100 in a wallet
- You can't stretch your own video
- After 7 days: coins back = 3 x coins x log10(final views / starting views),
  rounded down, with starting views counted as at least 100

Coins can't be bought, sold or cashed out.

## Known limits

- Viewers see only the first 60 seconds of a video, but the full file is stored.
  Files that are uploaded but never posted also stay on Cloudinary.
- The feed shows 50 videos and adds up coins each time it loads. That is fine for
  a small launch. Later, add pages and save the totals.
- Login attempts aren't limited yet, so passwords can be guessed by brute force.
  Fix before launch.
- A forgotten password can't be reset, because we don't collect emails.
- Payouts use the view count at the moment settlement runs, so a late job sees
  later views. Fix: save a view count when each stretch falls due.
- One person with two accounts can still stretch their own video.

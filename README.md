# Stretch

A short-video platform where people spend limited coins to decide what trends.
This is step 1: the database and the coin ledger.

## Run the tests

You need Python 3.10+ and Docker.

```
docker compose up -d --wait
pip install -r requirements.txt
pytest -v
```

The tests wipe their database each time, and refuse to run on one whose name
doesn't end in `_test`.

## Files

| File | What it does |
|---|---|
| `schema.sql` | Tables, plus rules the database enforces itself |
| `ledger.py` | The only code that moves coins |
| `test_ledger.py` | Tests, including 20 requests hitting one wallet at once |

## Coin rules

- 10 free coins a day (a new day starts at midnight India time)
- At most 10 coins per person per video, and 100 in a wallet
- You can't stretch your own video
- After 7 days: coins back = 3 x coins x log10(final views / starting views),
  rounded down, with starting views counted as at least 100

Coins can't be bought, sold or cashed out.

## Known limits

- Payouts use the view count at the moment settlement runs, so a late job sees
  later views. Fix: save a view count when each stretch falls due.
- One person with two accounts can still stretch their own video.

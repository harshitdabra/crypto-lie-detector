# Crypto Lie Detector

Crypto projects say things like "our supply is fixed at 1,000,000 tokens". This site takes the claim, checks the real number, and shows how close it was.

- 10% off or less: matches
- up to 30% off: partly matches
- more than 30% off: doesn't match
- not enough to go on: can't verify

I review every claim before it goes up, and the project gets 5 working days to reply first.

## Run it

You need Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python scripts/init_db.py    # sets up the database
python scripts/seed_demo.py  # optional, adds made-up demo claims
python scripts/dev.py
```

Then open http://127.0.0.1:8000.

Settings are in `.env.example`. Adding and approving claims is done with `scripts/admin.py`, and the commands are listed at the top of that file.

## Automatic checks

A daily job (`.github/workflows/find-claims.yml`) reads news feeds, spots claims that can be measured on-chain (supply, hard caps, total burns, treasury holdings, TVL), measures them and adds them to the review queue. Nothing goes public until I approve it on `/admin.html`, and never before the project's reply window ends.

Projects with published treasury or burn addresses can be listed in `data/watchlist.json`:

```json
{"projects": [{"name": "Example", "symbol": "EXM", "chain": "ethereum", "token": "0x...",
  "aliases": ["Example Labs"], "treasury": ["0x..."], "burn": ["0x..."], "tvl_ref": "example"}]}
```

Try it locally without saving anything: `python scripts/auto_run.py --dry-run --show`.

## Test it

The second command needs Node 20+.

```bash
pytest
npm test
```

## License

MIT

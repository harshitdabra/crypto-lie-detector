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

## Test it

The second command needs Node 20+.

```bash
pytest
npm test
```

## License

MIT

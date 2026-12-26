# Crypto Lie Detector

Crypto projects make public claims all the time: "our supply is fixed", "the
treasury holds 500,000 tokens", "we have 50,000 active wallets". This project
takes those claims word for word, measures the same number on-chain, and
publishes a verdict with the proof.

Nothing goes public on its own. Every verdict is reviewed and approved by a
person, and every project gets time to reply first.

## How a verdict is decided

The gap between the claimed number and the measured number decides the verdict.

| Verdict | Gap |
|---|---|
| Matches | 10% or less |
| Partly matches | above 10%, up to 30% |
| Doesn't match | above 30% |
| Can't verify | the number can't be measured on-chain with enough certainty |

Each verdict also gets a confidence level: high, medium or low. Both limits are
settings, so they can be tuned without touching the code.

## Fairness rules built into the code

- Verdict text can never use the words fraud, scam, fake or lie. The API refuses it and tests check it.
- A verdict says whether a number matches. It never judges the people behind a project.
- A claim can't be approved until the project was contacted and its reply window (5 working days) has passed, or it has replied.
- Approval also needs a measured value, a method, a summary, a confidence level and at least one evidence link.
- Editing an approved claim takes it off the site until it is approved again.
- Every step is written to an audit log.

## What's inside

- `backend/`: Python API (Starlette). Verdict math, wording rules, approval rules, admin routes.
- `db/schema.sql`: the full PostgreSQL schema.
- `public/`: the website. Plain HTML, CSS and JavaScript, with no npm packages to keep it small and safe.
- `api/index.py`: the entry point Vercel runs.
- `scripts/`: set up the database, add demo data, run admin steps, check for secrets.
- `tests/`: Python and JavaScript tests.

## Run it on your computer

You need Python 3.11 or newer and Node 20 or newer.

```bash
python -m venv .venv
source .venv/bin/activate          # on Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env               # then set ADMIN_TOKEN in .env
export $(grep -v '^#' .env | xargs)
python scripts/seed_demo.py        # optional: adds three made-up demo claims
python scripts/dev.py
```

Open http://127.0.0.1:8000. Demo claims are clearly marked DEMO. Remove them
with `python scripts/seed_demo.py --remove`.

## Add and approve a claim

Admin steps use the API with your admin token. The helper script needs no extra packages.

```bash
export CLD_API_URL=http://127.0.0.1:8000
export ADMIN_TOKEN=your-long-token

python scripts/admin.py create claim.json        # add a claim (starts unapproved)
python scripts/admin.py edit 1 changes.json      # add the measured value, method, summary, evidence
python scripts/admin.py contact 1                # starts the 5 working day reply window
python scripts/admin.py approve 1                # only works once every rule is met
python scripts/admin.py unapprove 1              # takes it off the site
```

A `claim.json` looks like this:

```json
{
  "slug": "example-project-supply",
  "project_name": "Example Project",
  "claim_quote": "Our total supply is 1,000,000 tokens.",
  "source_url": "https://example.com/announcement",
  "claim_date": "2026-01-15",
  "metric_label": "Total token supply",
  "metric_unit": "tokens",
  "claimed_value": 1000000,
  "chain": "ethereum"
}
```

For token supply and wallet balance claims on EVM chains, set `metric` to
`erc20_total_supply` or `erc20_balance`, add `token_address` (and
`holder_address` for balances), set `RPC_URL_<CHAIN>` on the server, then run
`python scripts/admin.py measure 1`.

## Deploy to Vercel

1. Create a PostgreSQL database. Any hosted PostgreSQL works and a free tier is enough.
2. Run the schema once: `DATABASE_URL=postgresql://... python scripts/init_db.py`
3. Import this repo in Vercel. No build command is needed.
4. In Project Settings > Environment Variables add:
   - `DATABASE_URL`: your PostgreSQL connection string
   - `ADMIN_TOKEN`: a long random token (`python -c "import secrets; print(secrets.token_urlsafe(48))"`)
   - `TRUST_PROXY`: `1`
5. Deploy. Turn on Vercel's firewall rate limiting for extra protection.

All settings are listed in `.env.example`.

## Tests

```bash
pytest -q                                  # Python tests on SQLite
TEST_DATABASE_URL=postgresql://... pytest  # the same tests on PostgreSQL
npm test                                   # website tests
pip-audit -r requirements.txt              # known security problems in packages
python scripts/secret_scan.py              # checks for keys or passwords before a commit
```

GitHub Actions runs all of these on every push, plus a full secret scan and
code scanning. See `SECURITY.md` for how the app is protected.

## License

MIT

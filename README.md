# Crypto Claim Check

The repository is still named `crypto-lie-detector`, but the site shows the name Crypto Claim Check.

Crypto projects and news reports share figures like "the supply is fixed at 1,000,000 tokens". This site takes the figure, reads the same number on-chain, and shows how close the two are, with links to both.

- 10% off or less: data matches the claim
- up to 30% off: data partly matches the claim
- more than 30% off: data doesn't match the claim
- not enough to go on: can't verify

Results only describe numbers. Every page shows the quote and its source, the method, the time of the reading, the raw figures, links to the on-chain record, a disclaimer, and a link to ask for a correction or takedown.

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

A daily job (`.github/workflows/find-claims.yml`, asked for several times from the night before because GitHub often starts free scheduled runs late; the first start after midnight UTC does the work and the rest stop at once) reads news feeds, spots claims that can be measured (supply, circulating supply, hard caps, total burns, treasury holdings, TVL, and fees, revenue or trading volume over a stated window such as "monthly revenue of $2M") and measures them. A few free news feeds are always read, plus any in `CLAIM_FEEDS`. It also reads each top project's own blog and governance forum (`backend/finder/official.py`, the top `OFFICIAL_SOURCE_COINS`, default 60), but only on the domain its market listing gives as its homepage: reposts, shared blogging hosts, social posts and aggregators are never read, and forum posts count only when the forum marks the writer as staff, a moderator or an admin. Every claim links to the exact post it came from. Fees, revenue and volume come from the same free DeFi data service as TVL (`TVL_API_URL`, no key), and like TVL they wait for review instead of publishing by themselves, because only one tracker reads them. Every on-chain figure is read from two separate public nodes: if they give different numbers the claim is dropped, and if only one answers the claim waits for review. A circulating supply claim is compared with the figure both market-data listings show, only when they agree within 1%, and only a match goes out by itself. The site then decides on its own what to publish (`backend/autopublish.py`). A result goes public by itself only if all of this is true:

- it is one direct reading from a token contract or wallet (not a sum of wallets, not TVL)
- confidence is high, which means the project is on the watchlist (filled automatically, or listed by hand), it is named in the claim, and the figure is exact
- there is a link to the claim and a link to the on-chain record (set `EXPLORER_URL_<CHAIN>`)
- the gap is under 200% (`AUTO_MAX_GAP_PCT`), the reading is within 7 days of the claim, and no text uses words about intent
- a result that says a figure is off was read again on a later day and both readings agree

Every day it also runs a supply check that needs no news (`backend/finder/supply.py`). For each of the top 2000 coins (`SUPPLY_TOP_SIZE`) that lives on one chain, it takes the maximum and total supply from two public market-data listings (`TOP_COINS_URLS` and `SUPPLY_CHECK_URL`), keeps a figure only when both listings agree within 1%, checks on-chain that the contract is the right token, and reads its total supply. Only one kind of gap is saved: supply in the contract above the maximum both listings show. Gaps against a listed total are counted but not saved, because listings count burned and locked tokens differently. The contract is read again on a later day before a gap goes public.

Free public endpoints for Ethereum, BNB Chain, Base, Arbitrum, Polygon, Optimism, Avalanche, Solana and Tron are built in, with a second one per chain in case the first fails, so no RPC secrets are needed (`RPC_URL_<CHAIN>` still wins when set). Tokens on several chains are added up across every chain they are on; because a bridged copy can be counted twice, a gap for them is never saved, and only a match goes on the board.

Tokens whose contract matches both listings go on the public verified-supply board (`#/supply`), refreshed every day with links to both listings and the contract.

Each single-chain token from that check is also read for what its contract can do (`backend/finder/powers.py`), using only free public endpoints and no keys: on EVM chains the deployed code (and the code behind an upgradeable proxy) is checked for functions that create new tokens, pause transfers or block addresses, and `owner()` shows whether no one, one wallet or another contract controls it; on Solana the mint and freeze authority and the top 10 accounts' share of supply are read. On the EVM chains the largest holders are added up from the token's own transfer records (`backend/finder/holders.py`): the first runs read the whole history from a free public node, a block range at a time, and later runs only read new blocks. The work is kept between runs in the free workflow cache, with a time limit per run (`HOLDER_SCAN_MINUTES`, default 20). The list is only shown when all balances together come to the contract's total supply and each of the 10 largest matches what two separate nodes report. Issuer-backed tokens, stablecoins and tokens with more than 3 million transfers or 400,000 holders are left out, and the page says so. The results go on the Token watch page (`#/watch`) with no verdict, since a power in the code says nothing about whether it will be used.

Each daily run also saves its counts (numbers only) for the home page, and keeps each token's rank, price, market cap, fully diluted value and circulating, total and maximum supply from the day of the check. The home page shows what the run checked and three plain lists: the large tokens with the biggest share of supply not circulating yet, tokens whose contract can create new tokens under one wallet's control, and contracts whose code can be changed. Every token has a profile page (`#/token/<chain>/<address>`) that puts its supply, contract controls, market figures and checked claims in one place.

Everything else stays private, with the reason shown on `/admin.html`. Reviewing it there is optional.

Anyone can use the form on a result's page. A correction or takedown request hides the page straight away until you look at it on `/admin.html`. Set `AUTO_PUBLISH=0` on the site to stop automatic publishing at any time.

The watchlist fills itself on every run: the top 250 coins by market value (`TOP_COINS_URLS`, `COIN_PLATFORMS_URL`) that live on one chain are added, and each contract is checked on-chain before a claim about it is measured (its symbol must match). Nothing has to be added by hand. Projects with published treasury or burn addresses can still be listed in `data/watchlist.json`, and those entries always win:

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

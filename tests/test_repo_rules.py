"""Checks on the code and repo itself."""

import os
import re

from backend.db import Database, _to_pyformat

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXT_EXT = {".py", ".js", ".mjs", ".html", ".css", ".md", ".sql", ".yml", ".yaml", ".json", ".txt", ".toml", ".example"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".pytest_cache", ".venv", "venv"}

# His rule: the public site and README don't name where data comes from.
DATA_SOURCE_NAMES = [
    "dune", "etherscan", "coingecko", "coinmarketcap", "defillama", "glassnode", "nansen", "arkham",
    "alchemy", "infura", "quicknode", "moralis", "chainalysis", "messari", "token terminal",
    "tokenterminal", "flipside", "covalent", "the graph", "bitquery", "ankr", "cryptoquant", "santiment",
]


def repo_files():
    for root, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            path = os.path.join(root, n)
            if os.path.splitext(n)[1] in TEXT_EXT or n in ("LICENSE", ".gitignore", ".env.example", "vercel.json"):
                yield path


def test_no_em_dashes_anywhere():
    for path in repo_files():
        text = open(path, encoding="utf-8").read()
        assert "\u2014" not in text, f"em dash in {path}"


def test_no_data_source_names_in_public_files():
    targets = [os.path.join(ROOT, "README.md")]
    for root, _, names in os.walk(os.path.join(ROOT, "public")):
        targets += [os.path.join(root, n) for n in names]
    for path in targets:
        text = open(path, encoding="utf-8").read().lower()
        for name in DATA_SOURCE_NAMES:
            assert not re.search(rf"\b{re.escape(name)}\b", text), f"{name} named in {path}"


def test_frontend_never_uses_inner_html():
    for root, _, names in os.walk(os.path.join(ROOT, "public")):
        for n in names:
            if n.endswith(".js"):
                text = open(os.path.join(root, n), encoding="utf-8").read()
                for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
                    assert bad not in text, f"{bad} in {n}"


def test_sql_never_formats_values():
    """f-strings in SQL may only insert fixed column names, never values."""
    path = os.path.join(ROOT, "backend", "repository.py")
    text = open(path, encoding="utf-8").read()
    for line in text.splitlines():
        if re.search(r'f"(SELECT|DELETE|UPDATE|INSERT)', line):
            assert "{assignments}" in line or "join(cols)" in line or "join(':'" in line, line


def test_placeholder_conversion():
    assert _to_pyformat("SELECT * FROM t WHERE a = :a AND b LIKE '50%'") == (
        "SELECT * FROM t WHERE a = %(a)s AND b LIKE '50%%'"
    )
    assert _to_pyformat("SELECT '12:30'::text") == "SELECT '12:30'::text"


def test_schema_runs_twice():
    db = Database("sqlite:///:memory:")
    db.init_schema()
    db.init_schema()
    assert db.fetch_one("SELECT COUNT(*) AS n FROM claims")["n"] == 0


def test_env_example_has_no_real_values():
    text = open(os.path.join(ROOT, ".env.example"), encoding="utf-8").read()
    for line in text.splitlines():
        if line.startswith("ADMIN_TOKEN="):
            assert line.strip() == "ADMIN_TOKEN="

"""Checks on the code and repo itself."""

import hashlib
import os
import re

from backend.db import Database, _to_pyformat

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXT_EXT = {".py", ".js", ".mjs", ".html", ".css", ".md", ".sql", ".yml", ".yaml", ".json", ".txt", ".toml", ".example"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".pytest_cache", ".venv", "venv"}

# Public pages should not name third-party providers. Names are stored as short SHA-256 hashes.
PROVIDER_HASHES = {
    "03cf4e842bc9cdd3", "06e387dae8db628a", "0e3c379d15fb6f52", "16b9f2912007922f", "187d035394c577c5",
    "1e85036e17dde535", "354bbd11b6d00e41", "490f8a19944e7271", "5016bcd3c6b3a1d4", "71cb02ed8285bbc0",
    "79bfd27d41a93063", "871420b031e0d5ea", "924b68a85ca13710", "a8c4698e5a8652cf", "ab906be12ca6d9f2",
    "be91d8b50aa16c96", "d0290ac9ebe29334", "d4ecaccd39209c42", "dbab471f2e280f0f", "e15de53c14fe360f",
    "e3286fe88221be2f", "f037d623fe11aeca", "f2cc90117e9fd313",
}


def names_provider(text):
    """True if any single word or pair of words in the text is on the list."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    phrases = words + [" ".join(pair) for pair in zip(words, words[1:])]
    return any(hashlib.sha256(p.encode()).hexdigest()[:16] in PROVIDER_HASHES for p in phrases)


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


def test_no_provider_names_in_public_files():
    targets = [os.path.join(ROOT, p) for p in ("README.md", ".env.example", ".github/workflows/find-claims.yml")]
    for folder in ("public", "data", os.path.join("backend", "finder"), os.path.join("backend", "measure")):
        for root, _, names in os.walk(os.path.join(ROOT, folder)):
            targets += [os.path.join(root, n) for n in names if not n.endswith(".pyc")]
    for path in targets:
        text = open(path, encoding="utf-8").read()
        assert not names_provider(text), f"provider named in {path}"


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


def test_finder_job_is_read_only_on_github():
    text = open(os.path.join(ROOT, ".github", "workflows", "find-claims.yml"), encoding="utf-8").read()
    assert "permissions:\n  contents: read" in text
    assert "persist-credentials: false" in text
    assert "--show" not in text  # drafts never go into public logs

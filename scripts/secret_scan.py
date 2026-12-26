"""Look for things that look like secrets before you commit.

    python scripts/secret_scan.py            # scans tracked and new files
Exits with 1 if anything is found. CI also runs a full secret scanner.
"""

import os
import re
import subprocess
import sys

PATTERNS = {
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    "Slack token": re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}\b"),
    "Stripe live key": re.compile(r"\bsk_live_[A-Za-z0-9]{16,}\b"),
    "database URL with password": re.compile(r"postgres(?:ql)?://[^\s:/@]+:[^\s@]{6,}@"),
    "API key in URL": re.compile(r"https://[^\s\"']*(?:api[-_]?key|apikey|token)=[A-Za-z0-9_\-]{16,}", re.I),
    "hex private key": re.compile(r"(?<![0-9a-fA-F])0x[0-9a-fA-F]{64}(?![0-9a-fA-F])"),
}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache"}
ALLOW_MARKER = "secret-scan: allow"


def files() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            capture_output=True, text=True, check=True,
        ).stdout.split("\n")
        return [f for f in out if f]
    except (OSError, subprocess.CalledProcessError):
        found = []
        for root, dirs, names in os.walk("."):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            found += [os.path.join(root, n) for n in names]
        return found


def main() -> int:
    hits = []
    for path in files():
        if os.path.basename(path) in (".env",):
            hits.append((path, 0, ".env file must not be committed"))
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                lines = fh.readlines()
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(lines, 1):
            if ALLOW_MARKER in line:
                continue
            for name, pattern in PATTERNS.items():
                if pattern.search(line):
                    hits.append((path, n, name))
    for path, n, name in hits:
        print(f"{path}:{n}: looks like a {name}")
    if hits:
        return 1
    print("No secrets found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

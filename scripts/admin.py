"""Command line for the admin steps. Uses only the Python standard library.

Set two environment variables first:
    CLD_API_URL   for example https://your-site.vercel.app (or http://127.0.0.1:8000)
    ADMIN_TOKEN   the same long token you set on the server

Commands:
    python scripts/admin.py list
    python scripts/admin.py show 3
    python scripts/admin.py create claim.json
    python scripts/admin.py edit 3 changes.json
    python scripts/admin.py contact 3 [YYYY-MM-DD]
    python scripts/admin.py measure 3
    python scripts/admin.py approve 3
    python scripts/admin.py unapprove 3
    python scripts/admin.py delete 3
"""

import json
import os
import sys
import urllib.error
import urllib.request


def call(method: str, path: str, body: dict | None = None):
    base = os.environ.get("CLD_API_URL", "http://127.0.0.1:8000").rstrip("/")
    token = os.environ.get("ADMIN_TOKEN", "")
    if not token:
        sys.exit("Set ADMIN_TOKEN first.")
    if not (base.startswith("https://") or base.startswith("http://127.0.0.1") or base.startswith("http://localhost")):
        sys.exit("CLD_API_URL must use https (http is only allowed for localhost).")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            raw = resp.read()
            return json.loads(raw) if raw else {"ok": True}
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}", file=sys.stderr)
        print(exc.read().decode(errors="replace"), file=sys.stderr)
        sys.exit(1)


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv: list[str]) -> None:
    if not argv:
        sys.exit(__doc__)
    cmd, args = argv[0], argv[1:]
    routes = {
        "list": lambda: call("GET", "/api/admin/claims"),
        "show": lambda: call("GET", f"/api/admin/claims/{int(args[0])}"),
        "create": lambda: call("POST", "/api/admin/claims", load(args[0])),
        "edit": lambda: call("PATCH", f"/api/admin/claims/{int(args[0])}", load(args[1])),
        "contact": lambda: call(
            "POST", f"/api/admin/claims/{int(args[0])}/contact",
            {"contacted_on": args[1]} if len(args) > 1 else {},
        ),
        "measure": lambda: call("POST", f"/api/admin/claims/{int(args[0])}/measure", {}),
        "approve": lambda: call("POST", f"/api/admin/claims/{int(args[0])}/approve", {}),
        "unapprove": lambda: call("POST", f"/api/admin/claims/{int(args[0])}/unapprove", {}),
        "delete": lambda: call("DELETE", f"/api/admin/claims/{int(args[0])}"),
    }
    if cmd not in routes:
        sys.exit(__doc__)
    try:
        result = routes[cmd]()
    except (IndexError, ValueError):
        sys.exit(__doc__)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])

"""Launch both local demo scenarios side by side (v0.15.0).

Two isolated workspaces, two ports, one command:

  * Scenario A - populated ("Company A"): a fresh database seeded with the
    full demo workspace via `demo-seed --org-name "Company A"`.
  * Scenario B - clean slate: an empty database; the app initialises its
    schema on first request, so the dashboard shows the true day-one state.

Databases live under the system temp directory (grc-automator-demo/), fully
isolated from any real workspace. Servers started here run in this terminal;
Ctrl+C stops them. Delete the temp folder (or pass --reset) to start over.

Stdlib only - no new dependencies (same rule as the rest of the tooling).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _health(port: int, timeout: float = 2.0) -> bool:
    """True when a GRC server answers /api/health on the given port."""
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/health", timeout=timeout
        ) as response:
            return json.load(response).get("status") == "ok"
    except Exception:
        return False


def _seed_populated(db: Path, org: str) -> None:
    env = {**os.environ, "GRC_DB_PATH": str(db)}
    print(f"Seeding '{org}' workspace into {db} ...")
    result = subprocess.run(
        [sys.executable, "-m", "src.cli", "demo-seed", "--org-name", org],
        cwd=REPO_ROOT,
        env=env,
    )
    if result.returncode != 0:
        sys.exit("demo-seed failed - see the output above")


def _start_server(db: Path, port: int) -> subprocess.Popen:
    env = {**os.environ, "GRC_DB_PATH": str(db), "GRC_WEB_PORT": str(port)}
    return subprocess.Popen(
        [sys.executable, "-m", "src.cli", "serve"], cwd=REPO_ROOT, env=env
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the populated and clean-slate demo scenarios side by side."
    )
    parser.add_argument("--port-a", type=int, default=8090,
                        help="Port for the populated scenario (default 8090)")
    parser.add_argument("--port-b", type=int, default=8092,
                        help="Port for the clean-slate scenario (default 8092)")
    parser.add_argument("--org", default="Company A",
                        help='Organisation name for the populated scenario (default "Company A")')
    parser.add_argument("--reset", action="store_true",
                        help="Delete both demo databases first (fresh start)")
    parser.add_argument("--no-browser", action="store_true",
                        help="Do not open browser tabs")
    args = parser.parse_args()

    demo_dir = Path(tempfile.gettempdir()) / "grc-automator-demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    db_a = demo_dir / "company_a.db"
    db_b = demo_dir / "clean_slate.db"

    if args.reset:
        for db in (db_a, db_b):
            db.unlink(missing_ok=True)
        print(f"Reset: removed demo databases under {demo_dir}")

    # Scenario A: seed only when its database is missing.
    if not _health(args.port_a) and not db_a.exists():
        _seed_populated(db_a, args.org)

    children: list[subprocess.Popen] = []
    for db, port, label in (
        (db_a, args.port_a, f"'{args.org}' (populated)"),
        (db_b, args.port_b, "clean slate (blank)"),
    ):
        if _health(port):
            print(f"Port {port} already serving - reusing it for {label}")
            continue
        children.append(_start_server(db, port))
        print(f"Started {label} on http://localhost:{port}")

    # Wait until both ports answer.
    deadline = time.time() + 20
    for port in (args.port_a, args.port_b):
        while not _health(port) and time.time() < deadline:
            time.sleep(0.5)
        if not _health(port):
            sys.exit(f"Server on port {port} did not come up - check the logs above")

    if not args.no_browser:
        webbrowser.open(f"http://localhost:{args.port_a}")
        webbrowser.open(f"http://localhost:{args.port_b}")

    print()
    print("Demo scenarios open:")
    print(f"  http://localhost:{args.port_a}  -> {args.org} (populated demo workspace)")
    print(f"  http://localhost:{args.port_b}  -> clean slate (blank workspace)")

    if not children:
        print("Both servers were already running; nothing to manage here.")
        return 0

    print("Press Ctrl+C to stop the servers started by this command.")
    try:
        while any(child.poll() is None for child in children):
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nStopping demo servers ...")
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
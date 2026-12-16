"""Start a loopback-only single-user research journal."""

import argparse
import os
import subprocess
import sys
from pathlib import Path


def default_journal():
    local = Path(
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("XDG_DATA_HOME")
        or Path.home() / ".local" / "share"
    )
    return local / "JapanEquityResearch" / "forecasts.sqlite3"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8516)
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    env = os.environ.copy()
    env.setdefault("JER_FORECAST_DB", str(default_journal()))
    env["JER_LOCAL_APP"] = "1"
    print(f"Local journal at {env['JER_FORECAST_DB']}", flush=True)
    return subprocess.call(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            "app.py",
            "--server.address=127.0.0.1",
            f"--server.port={args.port}",
            f"--server.headless={str(args.headless).lower()}",
        ],
        env=env,
        cwd=Path(__file__).resolve().parent,
    )


if __name__ == "__main__":
    raise SystemExit(main())

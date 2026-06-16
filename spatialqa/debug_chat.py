"""Debug /chat without browser — fixed question, hits full server → agent → tools chain.

Usage:
    python -m spatialqa.debug_chat
    python -m spatialqa.debug_chat -m "全市有多少座清真寺"

Set breakpoints in server.py (chat), agent.py (run_agent), tools/*.py, then F5
with launch config "SpatialQA Debug Question".
"""

from __future__ import annotations

import argparse
import json
import sys

from dotenv import load_dotenv

load_dotenv()


def main() -> None:
    parser = argparse.ArgumentParser(description="POST /chat in-process (no browser)")
    parser.add_argument(
        "-m",
        "--message",
        default="全市有多少座清真寺",
        help="Question to send to /chat",
    )
    args = parser.parse_args()

    # Import after load_dotenv so .env is applied
    from fastapi.testclient import TestClient
    from spatialqa.server import app

    client = TestClient(app)
    resp = client.post("/chat", json={"message": args.message, "stream": False})

    if resp.status_code != 200:
        print(f"HTTP {resp.status_code}: {resp.text}", file=sys.stderr)
        sys.exit(1)

    data = resp.json()
    print("=== answer ===")
    print(data.get("answer", ""))
    print("\n=== tool_calls ===")
    print(json.dumps(data.get("tool_calls", []), ensure_ascii=False, indent=2))
    print("\n=== full response ===")
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()

"""Initialize mock data into local PostGIS.

Usage: python -m spatialqa.mock_db
"""

import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def main():
    sql_path = Path(__file__).parent.parent / "mock" / "init_db.sql"
    if not sql_path.exists():
        print(f"ERROR: {sql_path} not found")
        sys.exit(1)

    host = os.getenv("PG_HOST", "localhost")
    port = os.getenv("PG_PORT", "5432")
    db = os.getenv("PG_DB", "spatialqa")
    user = os.getenv("PG_USER", "postgres")
    password = os.getenv("PG_PASSWORD", "spatialqa")

    env = os.environ.copy()
    env["PGPASSWORD"] = password

    cmd = ["psql", "-h", host, "-p", port, "-U", user, "-d", db, "-f", str(sql_path)]
    print(f"Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, env=env, capture_output=True, text=True)
    print(result.stdout)
    if result.stderr:
        print(result.stderr)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()

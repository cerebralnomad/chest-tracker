#!/usr/bin/env python3
"""
List chests credited to different names in the daily and monthly databases.
Read-only: nothing is changed.

    python3 check_names.py            (this month)
    python3 check_names.py 2026-12
"""

import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path


def read_chests(path):
    """{(timestamp, chest type): player name}"""
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return {
            (timestamp, chest_type): name
            for name, chest_type, timestamp in conn.execute(
                "SELECT player_name, chest_type, timestamp FROM chests"
            )
        }
    finally:
        conn.close()


def main():
    month = sys.argv[1] if len(sys.argv) > 1 else f"{datetime.now():%Y-%m}"
    databases = Path(__file__).resolve().parent / "databases"
    monthly_path = databases / f"monthly_{month}.db"
    if not monthly_path.exists():
        sys.exit(f"Not found: {monthly_path}")

    monthly = read_chests(monthly_path)
    differences = Counter()
    for path in sorted(databases.glob(f"daily_{month}-*.db")):
        day = path.stem.replace("daily_", "")
        for chest, name in read_chests(path).items():
            if chest in monthly and monthly[chest] != name:
                differences[(day, name, monthly[chest])] += 1

    if not differences:
        print(f"No name differences found for {month}.")
    for (day, daily_name, monthly_name), count in sorted(differences.items()):
        print(f"{day}: {count} chest(s) - daily '{daily_name}', monthly '{monthly_name}'")


if __name__ == "__main__":
    main()

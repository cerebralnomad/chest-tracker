#!/usr/bin/env python3
"""
Rebuild the reports for a past day from the saved databases.

    python3 rebuild_reports.py 2026-12-20

Rewrites that day's daily report, and the weekly report, weekly chest type
summary and monthly report for the week and month containing it. The
databases are only read. Close the tracker first.
"""

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

from database_manager import DatabaseManager
from html_generator import HTMLGenerator
from members_manager import MembersManager


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 rebuild_reports.py YYYY-MM-DD")
    try:
        day = datetime.strptime(sys.argv[1], "%Y-%m-%d")
    except ValueError:
        sys.exit(f"Not a valid date: {sys.argv[1]} (expected YYYY-MM-DD)")

    # Work from the project folder, wherever this was run from
    project = Path(__file__).resolve().parent
    databases = project / "databases"
    monday = day - timedelta(days=day.weekday())  # weeks run Monday-Sunday
    needed = [
        databases / f"daily_{day:%Y-%m-%d}.db",
        databases / f"weekly_{monday:%Y-W%W}.db",
        databases / f"monthly_{day:%Y-%m}.db",
        databases / "members.db",
        project / "config.json",
    ]

    missing = [str(p.relative_to(project)) for p in needed if not p.exists()]
    if missing:
        sys.exit("Nothing was changed. Missing: " + ", ".join(missing))

    os.chdir(project)
    config = json.loads((project / "config.json").read_text(encoding="utf-8"))
    db = DatabaseManager(session_date=day)
    members = MembersManager()
    generator = HTMLGenerator(db, config)

    for path in (
        generator.generate_daily_report(),
        generator.generate_weekly_report(members),
        generator.generate_weekly_chest_types_report(),
        generator.generate_monthly_report(),
    ):
        print(f"Rebuilt {path}")


if __name__ == "__main__":
    main()

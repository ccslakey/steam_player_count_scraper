"""
backfill.py
-----------
For every game we've seen in our snapshots, fetch its full monthly history
from steamcharts.com/app/{app_id} and store it under data/games/{app_id}.json

Run AFTER scraper.py has produced at least one dated snapshot so there are
app_ids to work from.

Usage:
    python backfill.py                  # backfill all known games
    python backfill.py --app-id 730     # single game (useful for testing)
    python backfill.py --limit 10       # only process first N games
"""

import argparse
import json
import os
import time
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone
import ipdb
# ── Config ────────────────────────────────────────────────────────────────────

DATA_DIR      = "data"
GAMES_DIR     = os.path.join(DATA_DIR, "games")
ALL_JSON      = os.path.join(DATA_DIR, "all.json")
APP_URL       = "https://steamcharts.com/app/{app_id}"

# Be polite — pause between requests so we don't hammer the server.
# Increase this if you start getting 429 / 503 responses.
DELAY_SECONDS = 2.0

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    )
}

# ── Helpers ───────────────────────────────────────────────────────────────────

def _read_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

# ── Step 1: Collect known app_ids from existing snapshots ─────────────────────

def collect_app_ids() -> dict[str, str]:
    """
    Walk all.json and return a dict of {app_id: game_name}.
    This is the universe of games we have ever seen in the top chart.
    """
    all_data = _read_json(ALL_JSON, default={})
    if not all_data:
        raise RuntimeError(
            f"No data found at {ALL_JSON}. "
            "Run scraper.py first to generate at least one snapshot."
        )
    ipdb.set_trace()
    games: dict[str, str] = {}
    for date_str, entries in all_data.items():
        for entry in entries:
            app_id = entry.get("app_id")
            name   = entry.get("name", "Unknown")
            if app_id and app_id not in games:
                games[app_id] = name

    return games

# ── Step 2: Scrape the monthly history table for one game ─────────────────────

def fetch_game_history(app_id: str) -> list[dict]:
    """
    Fetch steamcharts.com/app/{app_id} and parse the monthly history table.

    The table columns are:
        Month | Avg. Players | Gain | % Gain | Peak Players

    Returns a list of monthly records, newest-first (as on the site).
    Returns an empty list if the table can't be found.
    """
    url = APP_URL.format(app_id=app_id)
    response = requests.get(url, headers=HEADERS, timeout=15)

    # 404 = game removed from Steam; 429/503 = rate limited
    if response.status_code == 404:
        print(f"    [404] App {app_id} not found — skipping")
        return []
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    # The history table has id="chart-data" or lives inside .app-stat
    # steamcharts uses a <table> with class "common-table"
    table = soup.find("table", class_="common-table")
    if not table:
        print(f"    [WARN] No history table found for app {app_id}")
        return []

    records = []
    rows = table.find("tbody").find_all("tr")
    # print(rows[0])
    for row in rows:
        cols = row.find_all("td")
        if len(cols) < 5:
            continue

        # ipdb.set_trace()

        month_str    = cols[0].get_text(strip=True)  # e.g. "February 2024"
        avg_players  = _parse_pct(cols[1].get_text(strip=True))
        gain         = _parse_pct(cols[2].get_text(strip=True))
        gain_pct     = _parse_pct(cols[3].get_text(strip=True))
        peak_players = _parse_number(cols[4].get_text(strip=True))

        # Normalise the month string to YYYY-MM for easy sorting/joining
        month_key = _month_to_key(month_str)

        records.append({
            "month":        month_key,
            "month_label":  month_str,
            "avg_players":  avg_players,
            "gain":         gain,
            "gain_pct":     gain_pct,
            "peak_players": peak_players,
        })

    return records


def _parse_number(text: str):
    """Strip commas and cast to int; return None on failure."""
    try:
        return int(text.replace(",", "").replace("+", "").strip())
    except (ValueError, AttributeError):
        return None

def _parse_pct(text: str):
    """Parse a string like '+12.34%' or '-5.00%' into a float."""
    try:
        return float(text.replace("%", "").replace("+", "").strip())
    except (ValueError, AttributeError):
        return None

def _month_to_key(label: str) -> str | None:
    """Convert 'February 2024' → '2024-02'. Returns None if unparseable."""
    for fmt in ("%B %Y", "%b %Y"):
        try:
            return datetime.strptime(label.strip(), fmt).strftime("%Y-%m")
        except ValueError:
            continue
    return None

# ── Step 3: Persist one game's history ───────────────────────────────────────

def save_game_history(app_id: str, name: str, history: list[dict]) -> None:
    """
    Write (or merge) history into data/games/{app_id}.json.

    If a file already exists we merge by month key so re-runs are idempotent
    and don't clobber anything.
    """
    path = os.path.join(GAMES_DIR, f"{app_id}.json")

    existing = _read_json(path, default={"app_id": app_id, "name": name, "history": []})

    # Build a month-keyed dict so merging is safe
    merged: dict[str, dict] = {r["month"]: r for r in existing.get("history", []) if r.get("month")}
    for record in history:
        if record.get("month"):
            merged[record["month"]] = record

    # Sort newest-first (matches steamcharts display order)
    sorted_history = sorted(merged.values(), key=lambda r: r["month"], reverse=True)

    payload = {
        "app_id":       app_id,
        "name":         name,
        "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "history":      sorted_history,
    }
    _write_json(path, payload)

# ── Main ──────────────────────────────────────────────────────────────────────

def run(target_app_id: str | None = None, limit: int | None = None):
    os.makedirs(GAMES_DIR, exist_ok=True)

    if target_app_id:
        # Single-game mode (great for testing)
        games = {target_app_id: target_app_id}
    else:
        print("Collecting known app IDs from snapshots …")
        games = collect_app_ids()
        print(f"  Found {len(games)} unique games across all snapshots\n")

    items = list(games.items())
    if limit:
        items = items[:limit]

    success = skipped = failed = 0

    for i, (app_id, name) in enumerate(items, 1):
        print(f"[{i}/{len(items)}] {name} (app_id={app_id})")

        # Skip if we already have fresh data (fetched today)
        path = os.path.join(GAMES_DIR, f"{app_id}.json")
        existing = _read_json(path)
        if existing:
            last = existing.get("last_updated", "")
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            if last.startswith(today):
                print(f"    [SKIP] Already fetched today")
                skipped += 1
                continue

        try:
            history = fetch_game_history(app_id)
            if history:
                save_game_history(app_id, name, history)
                print(f"    ✔ Saved {len(history)} monthly records → {path}")
                success += 1
            else:
                print(f"    [WARN] No history returned — file not written")
                failed += 1
        except requests.HTTPError as e:
            print(f"    [ERROR] HTTP {e.response.status_code} — skipping")
            failed += 1
        except Exception as e:
            print(f"    [ERROR] {e} — skipping")
            failed += 1

        # Polite delay between requests (skip after last item)
        if i < len(items):
            time.sleep(DELAY_SECONDS)

    print(f"\n── Backfill complete ──────────────────────────────")
    print(f"  ✔ Success : {success}")
    print(f"  ⏭ Skipped : {skipped}  (already fetched today)")
    print(f"  ✘ Failed  : {failed}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backfill per-game monthly history from steamcharts.")
    parser.add_argument("--app-id", type=str, help="Backfill a single app ID (for testing)")
    parser.add_argument("--limit",  type=int, help="Only process the first N games")
    args = parser.parse_args()

    run(target_app_id=args.app_id, limit=args.limit)

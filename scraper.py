import requests
from bs4 import BeautifulSoup
import json
import os
from datetime import datetime, timezone
import time
import ipdb
# ── Config ────────────────────────────────────────────────────────────────────

BASE_URL = "https://steamcharts.com/top"
DATA_DIR = "data"
DATE_DIR = "data/date"

HEADERS = {
    # Polite browser-like UA so we don't get immediately blocked
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    )
}

# ── Scraper ───────────────────────────────────────────────────────────────────
def fetch_top_games(pages: int = 1) -> list[dict]:
    """
    Scrape the top games table across one or more pages.

    Each page contains ~25 games. Pass pages=4 to get ~100 games, etc.
    Ranks are re-assigned sequentially across pages so they stay accurate.
    """
    all_games = []

    for page in range(1, pages + 1):
        url = BASE_URL if page == 1 else f"{BASE_URL}/p.{page}"
        print(f"  Fetching page {page}: {url}")
        response = requests.get(url, headers=HEADERS, timeout=15)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        table = soup.find("table", id="top-games")

        if not table:
            raise RuntimeError("Could not find #top-games table — page structure may have changed.")

        rows = table.find("tbody").find_all("tr")
        
        for row in rows:
            cols = row.find_all("td")
            if len(cols) < 5:
                continue

            # Grab the app ID from the game link so we can build a detail URL later
            link_tag = cols[1].find("a")
            app_id = None
            if link_tag and "/app/" in link_tag.get("href", ""):
                app_id = link_tag["href"].split("/app/")[1].strip("/")

            def clean(td):
                return td.get_text(strip=True).replace(",", "").replace('.','')

            all_games.append({
                # "rank":            int(clean(cols[0].replace('.',''))) if clean(cols[0]).isdigit() else None,
                "rank":            len(all_games) + 1,
                "name":            cols[1].get_text(strip=True),
                "app_id":          app_id,
                "current_players": _to_int(clean(cols[2])),
                "peak_last_30":     _to_int(clean(cols[4])),
                "hours_played":    _to_float(clean(cols[5])),
            })
                # Be polite between page requests
        if page < pages:
            time.sleep(1.5)
    return all_games


def _to_int(value: str):
    try:
        return int(value.replace(",", ""))
    except (ValueError, AttributeError):
        return None


def _to_float(value: str):
    try:
        return float(value.replace(",", ""))
    except (ValueError, AttributeError):
        return None


# ── Storage ───────────────────────────────────────────────────────────────────

def save_snapshot(games: list[dict], date_str: str) -> None:
    """
    Write one dated snapshot file and keep all.json + valid_dates.json in sync.

    data/
    ├── 2025-03-22.json   ← today's snapshot
    ├── all.json          ← every snapshot ever, keyed by date
    └── valid_dates.json  ← sorted list of dates we have data for
    """
    os.makedirs(DATA_DIR, exist_ok=True)

    snapshot = {"date": date_str, "data": games}

    # 1. Write the dated file
    dated_path = os.path.join(DATE_DIR, f"{date_str}.json")
    _write_json(dated_path, snapshot)
    print(f"  ✔ Wrote {dated_path}  ({len(games)} entries)")

    # 2. Update all.json
    all_path = os.path.join(DATA_DIR, "all.json")
    all_data = _read_json(all_path, default={})
    all_data[date_str] = games
    _write_json(all_path, all_data)

    # 3. Update valid_dates.json
    dates_path = os.path.join(DATA_DIR, "valid_dates.json")
    valid_dates = _read_json(dates_path, default=[])
    if date_str not in valid_dates:
        valid_dates.append(date_str)
        valid_dates.sort()
    _write_json(dates_path, valid_dates)


def _write_json(path: str, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def _read_json(path: str, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    # Use UTC date as the canonical key — keeps things consistent regardless
    # of where/when the script runs
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    print(f"Scraping Steam Charts top games for {today} …")

    games = fetch_top_games(pages=300)
    print(f"  Found {len(games)} entries")

    save_snapshot(games, today)
    print("Done.")


if __name__ == "__main__":
    main()

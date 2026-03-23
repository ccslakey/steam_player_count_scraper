# SteamCharts Analytics

A data pipeline and REST API that tracks, enriches, and analyzes Steam player counts across 7,500+ games. Built to surface insights that raw player counts alone can't tell you — retention patterns, anomalous spikes and drops, and long-term forecasts.

**Live API:** `https://your-deployment-url.com` *(coming soon)*

---

## What This Project Does

SteamCharts publishes monthly player count data for every game on Steam. This project:

1. **Scrapes and stores** that data historically (some games back to 2012) for 7,500+ games
2. **Enriches** each game with metadata from the Steam Store API and SteamSpy (genre, tags, review score, developer)
3. **Derives analytics** — retention ratios, anomaly detection, player count forecasts
4. **Exposes everything** via a REST API built for a React frontend to consume

The core thesis: player retention is a more honest signal of game quality than review scores. Reviews are noisy — subject to bombing, recency bias, and fake submissions. Player count trajectory doesn't lie.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         Data Sources                            │
│   SteamCharts (scraper)   Steam Store API   SteamSpy API        │
└───────────┬───────────────────┬──────────────────┬─────────────┘
            │                   │                  │
            ▼                   ▼                  ▼
┌─────────────────────────────────────────────────────────────────┐
│                       Pipelines (Python)                        │
│                                                                 │
│   scraper/          enrichment/          analytics/             │
│   steamcharts.py    steam_api.py         anomaly.py             │
│                     steamspy.py          forecast.py            │
│                                          ranking.py             │
└───────────────────────────┬─────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────┐
│                     PostgreSQL Database                         │
│                                                                 │
│        games          player_snapshots                          │
│        anomalies       forecasts                                │
└───────────────────────────┬─────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────┐
│                      FastAPI (REST API)                         │
│                                                                 │
│   /games     /games/{id}    /insights     /anomalies            │
└───────────────────────────┬─────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────┐
│                     React Frontend                              │
│            Game search · History charts · Anomaly flags         │
│            Forecast bands · Genre comparisons                   │
└─────────────────────────────────────────────────────────────────┘
```

---

## Architecture Decisions

### PostgreSQL over MongoDB
Player snapshot data is deeply relational — a snapshot belongs to a game, an anomaly belongs to a snapshot, a forecast belongs to a game. A document store would require denormalizing this on every write or doing expensive application-level joins on every read. PostgreSQL's window functions are also essential here: calculating monthly ranks across 7,500 games in a single query (`RANK() OVER (PARTITION BY snapshot_month ORDER BY peak_players DESC)`) is something a document store can't do without pulling the data into memory first.

### FastAPI over Django
This project is a pure API consumed by a React frontend — there are no server-rendered templates, forms, or an admin panel. Django's primary strengths are wasted in that configuration. FastAPI is async-native (important for a scraper hitting external APIs concurrently), generates OpenAPI documentation automatically, and has no overhead for features we don't need. Django REST Framework is a layer on top of a framework not designed for this pattern; FastAPI is designed for exactly this pattern.

### Z-score anomaly detection over ML
With monthly data, a trained ML model would be overfitting noise. The rolling z-score approach (`z = (current - rolling_mean) / rolling_std` over a 12-month window) is statistically sound, interpretable, and fast to run across thousands of games. It also has a meaningful floor: games with fewer than 6 months of history are excluded, since there isn't enough baseline to distinguish signal from normal variance. ML becomes worth considering if we add daily granularity and have enough labeled anomalies to train on.

### Two-tier forecasting (Prophet + Exponential Smoothing)
Not every game has enough data for the same model. Prophet handles seasonality well and produces confidence intervals out of the box, making it a good fit for games with 12+ months of history. For games with 6–11 months of data, simple exponential smoothing (via statsmodels) makes fewer assumptions and is more honest at low data volumes. Games under 6 months get no forecast — surfacing a fabricated confidence interval would be worse than surfacing nothing.

### SteamSpy for tags
The official Steam Store API returns genre classifications, but not the user-defined tags that are more granularly useful (e.g. "roguelite", "base-building", "boomer shooter"). SteamSpy provides these tags via a free API alongside owner estimates and review counts. The two APIs are used in combination: Steam Store for authoritative metadata (release date, price, developer), SteamSpy for community-derived tags and supplemental stats.

### Historical rank calculated, not scraped
SteamCharts publishes current rankings but not historical ones. Rather than treating this as missing data, we calculate `monthly_rank` as `RANK() OVER (PARTITION BY snapshot_month ORDER BY peak_players DESC)` across our dataset on import. This gives us a consistent relative ranking across all 160,000+ monthly snapshots. The important caveat — this is rank-among-scraped-games, not true Steam rank at that point in time — is noted wherever the metric is exposed in the API.

---

## Data Model

```
games
  id, steam_app_id, name, release_date, price_usd, is_free
  review_score, review_count, genres[], tags[]
  developer, publisher, last_metadata_fetch

player_snapshots
  id, game_id → games, snapshot_month
  avg_players, gain, gain_pct, peak_players
  hours_played, monthly_rank

anomalies
  id, game_id → games, snapshot_id → player_snapshots
  metric, z_score, direction (spike | drop), detected_at

forecasts
  id, game_id → games, forecast_month
  predicted_avg, confidence_low, confidence_high
  model_used, generated_at
```

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/games` | List games — filterable by name, genre, tag. Paginated. |
| GET | `/games/{app_id}` | Single game with full snapshot history |
| GET | `/games/{app_id}/anomalies` | Detected spikes and drops for a game |
| GET | `/games/{app_id}/forecast` | Player count forecast with confidence bands |
| GET | `/insights/top-movers` | Biggest gainers and losers this month |
| GET | `/insights/retention` | Games ranked by retention ratio (avg ÷ peak) |
| GET | `/insights/genre-health` | Aggregate player trends by genre |

Full OpenAPI docs available at `/docs` when running locally.

---

## Roadmap

### ✅ Phase 1 — Foundation (Complete)
- Scraper collecting monthly player data for 7,500+ games
- Historical data going back to 2012 for older titles
- Data stored as JSON on GitHub

### 🔄 Phase 2 — Data Pipeline (In Progress)
- [ ] PostgreSQL schema and initial import of all historical JSON
- [ ] Metadata enrichment via Steam Store API and SteamSpy
- [ ] Historical rank calculation via window function on import
- [ ] Monthly rank updated incrementally on each scrape run

### 🔲 Phase 3 — Analytics
- [ ] Anomaly detection: rolling z-score flagging significant spikes and drops
- [ ] Retention ratio: `avg_players / peak_players` per game per month
- [ ] Forecasting: Prophet for 12+ month histories, exponential smoothing for shorter
- [ ] Analytics jobs schedulable via cron, results persisted to DB

### 🔲 Phase 4 — API
- [ ] FastAPI project scaffold with routers per domain
- [ ] Core game and snapshot endpoints
- [ ] Insights endpoints (top movers, retention leaderboard, genre health)
- [ ] Deployed on Railway with managed Postgres

### 🔲 Phase 5 — Daily Cadence
- [ ] Adapt scraper to run daily using Steam API (`GetNumberOfCurrentPlayers`)
- [ ] Same `player_snapshots` table, daily date granularity
- [ ] Anomaly detection becomes significantly more useful at daily resolution

### 🔲 Phase 6 — Frontend
- [ ] React app consuming the API
- [ ] Game search and player history chart with anomaly markers
- [ ] Forecast visualization with confidence bands
- [ ] Genre comparison view

### 🔲 Phase 7 — Deeper Insights (Stretch)
- [ ] Competitor cannibalization: when a big game launches, which similar games lose players?
- [ ] Lifecycle stage classification: launch → peak → decay → long-tail
- [ ] Publisher portfolio analysis: how do catalogues perform relative to each other?
- [ ] Correlation study: does 30-day retention ratio predict 1-year survival better than review score?

---

## Local Setup

```bash
# clone and install dependencies
git clone https://github.com/your-username/steamcharts-analytics
cd steamcharts-analytics
pip install -r requirements.txt

# create database
createdb steamcharts
psql steamcharts -f db/schema.sql

# import existing JSON data
python import.py

# run the API
uvicorn api.main:app --reload
```

Requirements: Python 3.11+, PostgreSQL 17

---

## Stack

| Layer | Technology |
|-------|-----------|
| Scraping | Python, requests, BeautifulSoup |
| Database | PostgreSQL 17 |
| API | FastAPI |
| Analytics | pandas, Prophet, statsmodels |
| Frontend | React |
| Deployment | Railway |

---

## Data Sources

- **[SteamCharts](https://steamcharts.com)** — historical monthly player counts
- **[Steam Store API](https://store.steampowered.com/api/appdetails)** — game metadata
- **[SteamSpy](https://steamspy.com/api.php)** — user tags, owner estimates, supplemental stats

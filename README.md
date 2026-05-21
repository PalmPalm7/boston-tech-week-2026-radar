# boston-tech-week-2026-radar

Real-time heat & scarcity radar for [Boston Tech Week 2026](https://www.tech-week.com/calendar/boston). Better UI than Partiful.

## What it does

Every 30 minutes a GitHub Actions workflow:

1. Scrapes `tech-week.com/calendar/boston` for the full event list (titles, times, venues, hosts, tags, filters).
2. For each event, fetches the underlying Partiful / Luma / Eventbrite page to extract RSVP counts (`going`, `interested`, `waitlist`, `capacity`) and host details.
3. Best-effort scrapes public LinkedIn profile pages for host follower counts.
4. Scores each event on two axes:
   - **Heat** — capacity pressure, RSVP velocity, absolute size.
   - **Scarcity** — host prominence, backer/sponsor signals (a16z, YC, OpenAI, ...), exclusivity language, plus a qualitative score from Claude Haiku 4.5 reading the description.
5. Commits the result to `data/events.json` and writes a timestamped snapshot to `data/snapshots/`.

The Next.js app in `web/` reads `data/events.json` at build time and renders a sortable, filterable grid. Tags and filters from tech-week.com are preserved as-is.

## Layout

```
scraper/                 Python async scraper
  src/
    main.py              entry point
    tech_week.py         tech-week.com calendar discovery
    partiful.py          Partiful event detail
    luma.py              lu.ma event detail
    linkedin.py          best-effort public follower lookup
    scoring.py           heat + scarcity (heuristics + Claude)
    models.py            Pydantic types (mirror of web/lib/types.ts)
    utils.py             HTTP client with retries
  pyproject.toml

web/                     Next.js 15 + Tailwind 4 frontend
  app/
    page.tsx             main dashboard
    components/
      EventCard.tsx
      Filters.tsx
      ScoreBar.tsx
  lib/
    data.ts              server-only events.json loader
    format.ts            client-safe formatters
    types.ts             TS mirror of scraper models

data/                    canonical output
  events.json            latest snapshot, committed by the workflow
  snapshots/             history, one file per scrape

.github/workflows/
  scrape.yml             cron every 30 min
  web.yml                build check on PRs
```

## Setup

### 1. Add secrets

In the repo settings, add:

| Secret | Value | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | your Anthropic API key | Claude Haiku scarcity scoring |

The workflow uses the built-in `GITHUB_TOKEN` to commit `data/` back to the repo — no extra setup needed.

### 2. Deploy the web app

Connect the repo to Vercel and set the **Root Directory** to `web/`. Default settings work; no env vars needed. The page reads `../data/events.json` at build time, so each push to `main` (including the cron commits) triggers a Vercel rebuild.

### 3. Wait for the first scrape

The cron runs `*/30 * * * *`. You can also trigger it manually:

```
Actions → scrape → Run workflow
```

## Local dev

```bash
# Scraper
python -m venv .venv && source .venv/bin/activate
pip install -e ./scraper
ANTHROPIC_API_KEY=sk-ant-... python -m scraper.src.main

# Web
cd web
npm install
npm run dev          # http://localhost:3000
```

## Scoring model

### Heat (0-100)

```
heat = w1 * capacity_pressure + w2 * rsvp_velocity + w3 * absolute_size
```

- `capacity_pressure = going / capacity` (1.0 = full)
- `rsvp_velocity = tanh(Δgoing per hour / 10)` over the last 12h of snapshots
- `absolute_size = log10(going + 1) / 3` (1.0 ≈ 1000 attendees)

Weights shift depending on what data is available — capacity pressure dominates when known.

### Scarcity (0-100)

```
scarcity = 0.4 * host_prominence + 0.35 * backer_signal + 0.25 * exclusivity_language
```

When `ANTHROPIC_API_KEY` is set, Claude Haiku reads the description and produces a qualitative 0-100 score. The final scarcity is `0.6 * llm + 0.4 * heuristic`.

- `host_prominence`: max LinkedIn followers across hosts, log-scaled
- `backer_signal`: keyword hits for tier-1 funds, labs, and accelerators with diminishing returns
- `exclusivity_language`: regex matches for "invite-only", "application required", small fixed caps, etc.

### Composite

```
composite = 0.5 * heat + 0.5 * scarcity
```

## Limitations

- LinkedIn aggressively gates public profiles. Follower counts are best-effort; missing values reduce host prominence to 0 (rather than skewing the score).
- tech-week.com may rate-limit GitHub Actions egress IPs over time. If we start seeing 403s, the workflow logs the status and aborts before overwriting `events.json` with empty data.
- Cadence is 30 min; not actually sub-second "real-time".

## License

MIT

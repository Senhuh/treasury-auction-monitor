# Treasury auction monitor

When the US government needs to borrow, it auctions notes and bonds. This project tracks how strong
demand is at each auction, tests whether weak auctions move interest rates, and forecasts the next
one. It runs by itself through n8n and shows the results in a Streamlit dashboard.

![Dashboard](docs/dashboard.png)

## What it found

Based on 1,407 auctions from April 2008 to December 2026:

- **Yields rose more on weak-auction days**, by about 3.7 basis points compared with other auctions
  (95% range 2.6 to 4.8). This held in every check: earlier and later years, different cut-offs, and
  short and long maturities. Daily data can't show which one caused the other.
- **The later fall in yields isn't reliable.** Over the next five days yields fell about 3.3 basis
  points more after weak auctions, but no clear effect shows up before October 2018 or in
  maturities of 7 years and longer.
- **Demand is hard to forecast.** On auctions from 2021 on, the chosen model had 3.1% less squared
  error than guessing the past average (95% range -0.1% to 6.2%). That isn't a clear win.

## Try it

You need Python 3.11 or newer. The sample data is included, so the dashboard works straight away.

```
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # Mac or Linux
pip install -e ".[dev]"
streamlit run app/dashboard.py
```

To download the latest data, which takes under a minute and needs no API key:

```
auctions refresh
```

## Run it with Docker

This starts the API and the dashboard together. You need Docker, but not Python.

```
docker compose up --build -d
```

Open the dashboard at http://localhost:8501. It shows the sample data until you download the latest:

```
docker compose run --rm api auctions refresh
```

The results are kept in a Docker volume, so they survive restarts and rebuilds.
`docker compose down` stops everything, and adding `-v` also deletes the saved results.

## How it fits together

```
n8n (schedule) -> API -> download -> check -> score -> study and forecast -> DuckDB
      |                                                                        |
      +-> Discord alert or weekly summary              Streamlit <- CSV copies +
```

| Part | Where |
|---|---|
| Download and combine the sources | `src/treasury_auctions/sources.py` |
| Data checks | `src/treasury_auctions/quality.py` |
| Demand score | `src/treasury_auctions/scoring.py` |
| Effect on yields | `src/treasury_auctions/study.py` |
| Forecast | `src/treasury_auctions/model.py` |
| API for n8n | `src/treasury_auctions/api.py` |
| Dashboard | `app/dashboard.py` |

[How it works](docs/how-it-works.md) explains the method in plain language, including its limits.

## Run it on a schedule with n8n

1. Start the API with `auctions serve`, or with Docker as shown above.
2. In n8n, import `n8n/treasury_auctions.json`.
3. Open the **Settings** node and paste a Discord webhook URL. If n8n runs in Docker, also change
   `api_url` to `http://host.docker.internal:8000`. If the API itself isn't in Docker, start it with
   `--host 0.0.0.0` too.
4. Run it once by hand, then activate it.

It runs at 7 pm New York time on weekdays. Each new weak auction sends one alert, Fridays send a
summary, and a failure sends a warning. Alerts go out one at a time and are marked as sent only
after delivery, so a failed message is tried again on the next run, for up to a week.

If other machines can reach the API, set `AUCTIONS_API_KEY` before starting it, and add the same
value as an `X-API-Key` header in the n8n nodes that call it.

## Get involved

Good places to start:

- Add bills, which are sold more often and have shorter maturities.
- Add a Telegram or Slack version of the n8n workflow.
- Try a feature for days with big economic news, and see if it improves the forecast.
- Replace the highest-to-median gap with the real auction tail, if you know a free source.

Run `pytest` and `ruff check .` before opening a pull request. A new model input must be known the
day before the auction, and there are tests that check this.

## Data

Auction results come from [Fiscal Data](https://fiscaldata.treasury.gov/api-documentation/) and
[TreasuryDirect](https://www.treasurydirect.gov/). Yields come from the
[US Treasury](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/).

This is a research project, not investment advice.

## Licence

[MIT](LICENSE)

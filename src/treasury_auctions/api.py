"""A small web API, so n8n or anything else can run the pipeline and read the results."""

import os
import secrets
import threading
from datetime import date

import pandas as pd
import requests
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from . import config, pipeline, store
from .messages import describe, weekly_summary
from .quality import DataQualityError

busy = threading.Lock()


def check_key(x_api_key: str | None = Header(default=None)) -> None:
    """Require a key only when AUCTIONS_API_KEY is set."""
    expected = os.getenv("AUCTIONS_API_KEY")
    if expected and not secrets.compare_digest((x_api_key or "").encode(), expected.encode()):
        raise HTTPException(401, "Missing or wrong X-API-Key header")


app = FastAPI(title="Treasury auction monitor", dependencies=[Depends(check_key)])


class Alert(BaseModel):
    cusip: str
    auction_date: date


def _use_database():
    """Take the lock, because DuckDB allows one writer at a time."""
    if not busy.acquire(timeout=5):
        raise HTTPException(409, "A refresh is running. Try again in a minute.")
    try:
        with store.connect(config.DATA_DIR) as con:
            if not store.has_table(con, "auctions"):
                raise HTTPException(404, "No data yet. Call POST /refresh first.")
            yield con
    finally:
        busy.release()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/refresh")
def refresh() -> dict:
    """Download, check, score and forecast. Takes well under a minute."""
    if not busy.acquire(blocking=False):
        raise HTTPException(409, "A refresh is already running")
    try:
        return pipeline.refresh(config.DATA_DIR)
    except DataQualityError as error:
        raise HTTPException(422, f"Data check failed: {error}") from error
    except requests.RequestException as error:
        raise HTTPException(502, f"A Treasury source did not respond: {error}") from error
    finally:
        busy.release()


@app.get("/alerts")
def alerts(con=Depends(_use_database)) -> dict:
    """Recent weak auctions that have not been marked as sent."""
    waiting = store.pending_alerts(con)
    return {
        "count": len(waiting),
        "alerts": [
            {
                "cusip": row["cusip"],
                "auction_date": f"{row['auction_date']:%Y-%m-%d}",
                "message": describe(row),
            }
            for _, row in waiting.iterrows()
        ],
    }


@app.post("/alerts/sent")
def alert_sent(alert: Alert, con=Depends(_use_database)) -> dict:
    """Mark an alert as delivered, so it is not sent twice."""
    if not store.mark_sent(con, alert.cusip, alert.auction_date.isoformat()):
        raise HTTPException(404, "No such auction")
    return {"sent": True}


@app.get("/summary")
def summary(con=Depends(_use_database)) -> dict:
    """The last seven days and the auctions coming up, as ready-to-send text."""
    today = pd.Timestamp.now().normalize()
    text = weekly_summary(store.load(con, "auctions"), store.load(con, "forecast"), today)
    return {"message": text}

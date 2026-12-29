"""Run the steps in order: download, check, score, study, forecast, save."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from . import model, quality, scoring, sources, store, study
from .config import DATA_DIR, SCORE_WINDOW


def analyse(auctions: pd.DataFrame, yields: pd.DataFrame, upcoming: pd.DataFrame) -> dict:
    """Turn clean inputs into every result table. No network and no files."""
    quality.require(quality.check_auctions(auctions) + quality.check_yields(yields))
    events = study.add_yield_moves(scoring.score_auctions(auctions, SCORE_WINDOW), yields)
    features = model.build_features(events, yields, upcoming)
    predictions = model.walk_forward(features)
    board = model.scoreboard(predictions)
    chosen = model.choose_model(board)
    board["chosen"] = board["method"] == chosen
    status = pd.DataFrame(
        [
            {
                "updated_at": pd.Timestamp.now("UTC").strftime("%Y-%m-%d %H:%M UTC"),
                "auctions": len(auctions),
                "first_auction": f"{auctions['auction_date'].min():%Y-%m-%d}",
                "last_auction": f"{auctions['auction_date'].max():%Y-%m-%d}",
                "last_yield": f"{yields['date'].max():%Y-%m-%d}",
                "model": chosen,
            }
        ]
    )
    return {
        "auctions": events,
        "yields": yields,
        "upcoming": upcoming,
        "study": study.compare_weak(events),
        "stress_tests": study.stress_tests(events, yields),
        "predictions": predictions,
        "scoreboard": board,
        "forecast": model.forecast(features, predictions, chosen),
        "status": status,
    }


def download() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    with ThreadPoolExecutor(4) as pool:
        history = pool.submit(sources.fetch_history)
        recent = pool.submit(sources.fetch_recent)
        yields = pool.submit(sources.fetch_yields)
        upcoming = pool.submit(sources.fetch_upcoming)
        auctions = sources.merge_auctions(history.result(), recent.result())
        return auctions, yields.result(), upcoming.result()


def refresh(data_dir: Path = DATA_DIR) -> dict:
    """Update everything and report what changed. Safe to run as often as you like."""
    auctions, yields, upcoming = download()
    done = auctions[["cusip", "auction_date"]]
    upcoming = upcoming.merge(done, how="left", indicator=True, on=["cusip", "auction_date"])
    upcoming = upcoming[upcoming["_merge"] == "left_only"].drop(columns="_merge")

    with store.connect(data_dir) as con:
        before = set()
        if store.has_table(con, "auctions"):
            old = store.load(con, "auctions")
            before = set(zip(old["cusip"], pd.to_datetime(old["auction_date"])))
            if len(auctions) < len(old):
                raise quality.DataQualityError(
                    f"only {len(auctions)} auctions downloaded, but {len(old)} are already saved"
                )
        new = set(zip(auctions["cusip"], auctions["auction_date"])) - before
        tables = analyse(auctions, yields, upcoming)
        store.save(con, tables)
        try:
            store.write_csvs(tables, data_dir / "published")
            dashboard_updated = True
        except OSError:
            # The results are already saved. The next refresh will try the copies again.
            dashboard_updated = False
        pending = store.pending_alerts(con)
    return {
        "new_auctions": len(new),
        "total_auctions": len(auctions),
        "last_auction": f"{auctions['auction_date'].max():%Y-%m-%d}",
        "alerts_waiting": len(pending),
        "dashboard_updated": dashboard_updated,
    }

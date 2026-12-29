"""Keep everything in one DuckDB file, and publish CSV copies for the dashboard.

DuckDB allows one writer at a time, so the dashboard reads the CSV copies and never blocks
a refresh.
"""

import os
import time
from pathlib import Path

import duckdb
import pandas as pd

from .config import ALERT_MAX_AGE_DAYS, DATA_DIR

DATE_COLUMNS = {"auction_date", "date"}
TABLES = (
    "auctions",
    "yields",
    "upcoming",
    "study",
    "stress_tests",
    "predictions",
    "scoreboard",
    "forecast",
    "status",
)


def connect(data_dir: Path = DATA_DIR) -> duckdb.DuckDBPyConnection:
    data_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(data_dir / "auctions.duckdb"))
    con.execute(
        """CREATE TABLE IF NOT EXISTS alerts_sent (
            cusip VARCHAR, auction_date DATE, sent_at TIMESTAMP DEFAULT current_timestamp,
            PRIMARY KEY (cusip, auction_date))"""
    )
    return con


def has_table(con, name: str) -> bool:
    query = "SELECT count(*) FROM information_schema.tables WHERE table_name = ?"
    return con.execute(query, [name]).fetchone()[0] > 0


def save(con, tables: dict[str, pd.DataFrame]) -> None:
    """Replace the given tables together, so a failure leaves the old ones in place."""
    con.execute("BEGIN")
    try:
        for name, frame in tables.items():
            if name not in TABLES:
                raise ValueError(f"unknown table {name}")
            con.register("incoming", frame)
            con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM incoming")
            con.unregister("incoming")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def load(con, name: str) -> pd.DataFrame:
    if name not in TABLES:
        raise ValueError(f"unknown table {name}")
    return con.execute(f"SELECT * FROM {name}").df()


def _replace(source: Path, target: Path, attempts: int = 10, wait: float = 0.3) -> None:
    """Swap a file in, waiting briefly if Windows says another program has it open."""
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(wait)


def write_csvs(tables: dict[str, pd.DataFrame], folder: Path) -> None:
    """Write every file first and swap them in at the end, so readers see complete files."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, frame in tables.items():
        frame.to_csv(
            folder / f"{name}.tmp", index=False, float_format="%.6g", date_format="%Y-%m-%d"
        )
    for name in tables:
        _replace(folder / f"{name}.tmp", folder / f"{name}.csv")


def read_csvs(folder: Path) -> dict[str, pd.DataFrame]:
    tables = {}
    for name in TABLES:
        path = folder / f"{name}.csv"
        if path.exists():
            frame = pd.read_csv(path)
            for column in DATE_COLUMNS & set(frame.columns):
                frame[column] = pd.to_datetime(frame[column])
            tables[name] = frame
    return tables


def pending_alerts(con, today: pd.Timestamp | None = None) -> pd.DataFrame:
    """Recent weak auctions that nobody has been told about yet."""
    today = (today or pd.Timestamp.now()).normalize()
    return con.execute(
        """SELECT a.* FROM auctions a
           LEFT JOIN alerts_sent s
             ON a.cusip = s.cusip AND CAST(a.auction_date AS DATE) = s.auction_date
           WHERE a.label = 'weak' AND s.cusip IS NULL AND a.auction_date >= ?
           ORDER BY a.auction_date, a.tenor""",
        [today - pd.Timedelta(days=ALERT_MAX_AGE_DAYS)],
    ).df()


def mark_sent(con, cusip: str, auction_date: str) -> bool:
    """Record that an alert went out. Returns False if there is no such auction."""
    query = "SELECT count(*) FROM auctions WHERE cusip = ? AND CAST(auction_date AS DATE) = ?"
    if not con.execute(query, [cusip, auction_date]).fetchone()[0]:
        return False
    con.execute(
        "INSERT INTO alerts_sent (cusip, auction_date) VALUES (?, ?) ON CONFLICT DO NOTHING",
        [cusip, auction_date],
    )
    return True

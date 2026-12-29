"""Settings used across the project."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("AUCTIONS_DATA_DIR", ROOT / "data"))
SAMPLE_DIR = ROOT / "data" / "sample"

# Maturities, in years, that the Treasury sells as ordinary fixed-rate notes and bonds.
TENORS = (2, 3, 5, 7, 10, 20, 30)

# The buyer breakdown is published from 2008. Earlier rows are only used for the yield history.
FIRST_AUCTION_DATE = "2008-04-01"
FIRST_YIELD_YEAR = 2008

# An auction is compared with this many earlier auctions of the same maturity.
SCORE_WINDOW = 12

# Chosen before looking at any results, and not tuned afterwards.
WEAK_SCORE = -1.0
STRONG_SCORE = 1.0

# Auctions older than this never trigger an alert, so the first load stays quiet.
ALERT_MAX_AGE_DAYS = 7

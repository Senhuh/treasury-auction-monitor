"""Score how strong demand was at each auction, compared with recent auctions like it."""

import numpy as np
import pandas as pd

from .config import SCORE_WINDOW, STRONG_SCORE, WEAK_SCORE

PARTS = ("bid_to_cover", "dealer_share", "yield_spread_bp")


def add_measures(auctions: pd.DataFrame) -> pd.DataFrame:
    """Add buyer shares and the gap between the highest and median accepted yields."""
    out = auctions.copy()
    for group in ("dealer", "direct", "indirect"):
        out[f"{group}_share"] = out[f"{group}_accepted"] / out["competitive_accepted"]
    out["yield_spread_bp"] = (out["high_yield"] - out["median_yield"]) * 100
    return out


def score_auctions(auctions: pd.DataFrame, window: int = SCORE_WINDOW) -> pd.DataFrame:
    """Add a demand score and a weak, normal or strong label.

    Each measure is compared with the previous `window` auctions of the same maturity,
    never with later ones. The score is the average of three z-scores, signed so that
    higher always means stronger demand:
      + more bids per dollar sold
      - a larger share left with dealers, who are expected to bid at every auction
      - a wider gap between the highest and median accepted yields
    """
    out = add_measures(auctions).sort_values(["tenor", "auction_date", "cusip"])
    signs = dict(zip(PARTS, (1, -1, -1)))
    for part in PARTS:
        earlier = out.groupby("tenor")[part].shift(1)
        rolling = earlier.groupby(out["tenor"]).rolling(window, min_periods=window)
        mean = rolling.mean().droplevel(0)
        spread = rolling.std().droplevel(0)
        z = (out[part] - mean) / spread.where(spread > 1e-9)
        out[f"z_{part}"] = signs[part] * z.clip(-4, 4)
    z_columns = [f"z_{part}" for part in PARTS]
    out["score"] = out[z_columns].mean(axis=1, skipna=False)
    out["label"] = np.select(
        [out["score"].isna(), out["score"] <= WEAK_SCORE, out["score"] >= STRONG_SCORE],
        ["unscored", "weak", "strong"],
        default="normal",
    )
    return out.sort_values(["auction_date", "tenor"]).reset_index(drop=True)

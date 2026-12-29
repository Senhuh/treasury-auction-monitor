"""Checks that stop bad data before it reaches the results."""

import pandas as pd


class DataQualityError(ValueError):
    """Raised when downloaded data cannot be trusted."""


def check_auctions(auctions: pd.DataFrame) -> list[str]:
    """Return a list of problems, empty when the data looks right."""
    problems = []
    if auctions.empty:
        return ["no auctions"]
    if auctions.duplicated(["cusip", "auction_date"]).any():
        problems.append("the same auction appears twice")
    if not auctions["bid_to_cover"].between(1, 10).all():
        problems.append("a bid-to-cover ratio is outside 1 to 10")
    if not auctions["high_yield"].between(-1, 20).all():
        problems.append("a yield is outside -1% to 20%")
    if (auctions["high_yield"] < auctions["median_yield"]).any():
        problems.append("a highest accepted yield is below the median")
    buyers = auctions[["dealer_accepted", "direct_accepted", "indirect_accepted"]].sum(axis=1)
    known = auctions["dealer_accepted"].notna()
    gap = (buyers / auctions["competitive_accepted"] - 1).abs()
    if (gap[known] > 0.01).any():
        problems.append("buyer groups do not add up to the competitive total")
    return problems


def check_yields(yields: pd.DataFrame) -> list[str]:
    """Return a list of problems, empty when the data looks right."""
    problems = []
    if yields.empty:
        return ["no yields"]
    if yields.duplicated(["date", "tenor"]).any():
        problems.append("the same yield appears twice")
    if not yields["yield_pct"].between(-1, 20).all():
        problems.append("a yield is outside -1% to 20%")
    return problems


def require(problems: list[str]) -> None:
    if problems:
        raise DataQualityError("; ".join(problems))

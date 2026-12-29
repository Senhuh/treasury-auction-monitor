"""Event study: do yields move differently around weak auctions?"""

import numpy as np
import pandas as pd

# Trading days relative to the auction day: from the first to the second.
WINDOWS = {
    "auction day": (-1, 0),
    "next day": (0, 1),
    "next 5 days": (0, 5),
    "next 20 days": (0, 20),
}


def add_yield_moves(scored: pd.DataFrame, yields: pd.DataFrame) -> pd.DataFrame:
    """Add the change in the matching yield, in basis points, over each window."""
    out = scored.copy()
    for name in WINDOWS:
        out[name] = np.nan
    curve = yields.pivot(index="date", columns="tenor", values="yield_pct").sort_index()
    for tenor, rows in out.groupby("tenor"):
        if tenor not in curve:
            continue
        series = curve[tenor].dropna()
        position = series.index.get_indexer(rows["auction_date"])
        for name, (start, end) in WINDOWS.items():
            first, last = position + start, position + end
            valid = (position >= 0) & (first >= 0) & (last < len(series))
            move = np.full(len(rows), np.nan)
            values = series.to_numpy()
            move[valid] = (values[last[valid]] - values[first[valid]]) * 100
            out.loc[rows.index, name] = move
    return out


def month_bootstrap(months: pd.Series, statistic, draws: int = 2000, seed: int = 7) -> np.ndarray:
    """Resample whole months, because auctions in the same week share the same market news."""
    codes, unique = pd.factorize(months)
    order = np.argsort(codes, kind="stable")
    groups = np.split(order, np.cumsum(np.bincount(codes))[:-1])
    rng = np.random.default_rng(seed)
    results = []
    for _ in range(draws):
        picked = rng.integers(0, len(unique), len(unique))
        results.append(statistic(np.concatenate([groups[i] for i in picked])))
    return np.array(results)


def compare_weak(events: pd.DataFrame, draws: int = 2000) -> pd.DataFrame:
    """Average yield move after weak auctions minus all others, with a 95% interval."""
    rows = []
    for name in WINDOWS:
        data = events[events["label"] != "unscored"].dropna(subset=[name])
        weak = (data["label"] == "weak").to_numpy()
        move = data[name].to_numpy()

        def gap(index, weak=weak, move=move):
            chosen = weak[index]
            if chosen.all() or not chosen.any():
                return np.nan
            return move[index][chosen].mean() - move[index][~chosen].mean()

        samples = month_bootstrap(data["auction_date"].dt.to_period("M"), gap, draws)
        low, high = np.nanpercentile(samples, [2.5, 97.5])
        rows.append(
            {
                "window": name,
                "weak_auctions": int(weak.sum()),
                "other_auctions": int((~weak).sum()),
                "weak_mean_bp": move[weak].mean(),
                "other_mean_bp": move[~weak].mean(),
                "difference_bp": gap(np.arange(len(data))),
                "low_bp": low,
                "high_bp": high,
            }
        )
    return pd.DataFrame(rows)


def stress_tests(events: pd.DataFrame, yields: pd.DataFrame, draws: int = 1000) -> pd.DataFrame:
    """Try to break the main result by changing one choice at a time."""
    scored = events[events["label"] != "unscored"]
    middle = scored["auction_date"].quantile(0.5)
    versions = {
        "main result": scored,
        f"until {middle:%b %Y}": scored[scored["auction_date"] <= middle],
        f"after {middle:%b %Y}": scored[scored["auction_date"] > middle],
        "looser cut-off (-0.75)": scored.assign(
            label=np.where(scored["score"] <= -0.75, "weak", "")
        ),
        "stricter cut-off (-1.25)": scored.assign(
            label=np.where(scored["score"] <= -1.25, "weak", "")
        ),
        "short maturities (2 to 5 years)": scored[scored["tenor"] <= 5],
        "long maturities (7 to 30 years)": scored[scored["tenor"] >= 7],
    }
    rows = [compare_weak(data, draws).assign(check=name) for name, data in versions.items()]
    return pd.concat([*rows, against_similar_days(events, yields, draws)], ignore_index=True)


def against_similar_days(
    events: pd.DataFrame, yields: pd.DataFrame, draws: int = 1000
) -> pd.DataFrame:
    """Compare later moves with ordinary days that had a similar move on day zero.

    Yields often drift back after a jump. This separates that habit from the auction itself
    by matching each weak auction to the 20 non-auction days, in the same maturity and within
    a year either side, whose one-day move was closest.
    """
    curve = yields.pivot(index="date", columns="tenor", values="yield_pct").sort_index()
    auction_days = set(events["auction_date"])
    rows = []
    for name in ("next day", "next 5 days", "next 20 days"):
        end = WINDOWS[name][1]
        weak = events[events["label"] == "weak"].dropna(subset=["auction day", name])
        gaps = []
        for tenor, auction in weak.groupby("tenor"):
            series = curve[tenor].dropna() * 100
            days = pd.DataFrame({"zero": series.diff(), "later": series.shift(-end) - series})
            days = days[~days.index.isin(auction_days)].dropna()
            for row in auction.itertuples():
                near = days[abs(days.index - row.auction_date) <= pd.Timedelta(days=365)]
                day_zero = events.at[row.Index, "auction day"]
                match = near.loc[(near["zero"] - day_zero).abs().nsmallest(20).index]
                gaps.append(
                    {
                        "month": row.auction_date.to_period("M"),
                        "auction": events.at[row.Index, name],
                        "similar": match["later"].mean(),
                    }
                )
        gaps = pd.DataFrame(gaps)
        gap = (gaps["auction"] - gaps["similar"]).to_numpy()
        samples = month_bootstrap(gaps["month"], lambda index, gap=gap: gap[index].mean(), draws)
        low, high = np.percentile(samples, [2.5, 97.5])
        rows.append(
            {
                "check": "against ordinary days with a similar move",
                "window": name,
                "weak_auctions": len(gaps),
                "weak_mean_bp": gaps["auction"].mean(),
                "other_mean_bp": gaps["similar"].mean(),
                "difference_bp": gap.mean(),
                "low_bp": low,
                "high_bp": high,
            }
        )
    return pd.DataFrame(rows)

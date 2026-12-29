"""Forecast the demand score of the next auction and test the forecasts fairly.

Every input is known by the evening before the auction. Models are retrained once a year on
earlier auctions only. They are compared on 2014-2020, and the winner is then judged on
auctions from 2021 onwards, which played no part in choosing it.
"""

import numpy as np
import pandas as pd
from sklearn.compose import make_column_transformer
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import RidgeCV
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from .study import month_bootstrap

FIRST_TEST_YEAR = 2014
HOLDOUT_YEAR = 2021

NUMERIC = [
    "last_score",
    "last_3_scores",
    "last_dealer_z",
    "recent_market_score",
    "size_change",
    "reopening",
    "yield_level",
    "yield_change_5d",
    "yield_change_20d",
    "yield_volatility",
    "curve_slope",
    "quarter_end",
]
FEATURES = NUMERIC + ["tenor"]
BASELINES = ("past average", "always normal", "same as last time")


def build_features(scored: pd.DataFrame, yields: pd.DataFrame, upcoming=None) -> pd.DataFrame:
    """One row per auction, using only information available before the auction day."""
    frames = [scored]
    if upcoming is not None and not upcoming.empty:
        frames.append(upcoming.assign(score=np.nan, label="upcoming", z_dealer_share=np.nan))
    out = pd.concat(frames, ignore_index=True).sort_values(["auction_date", "tenor"])
    out["auction_date"] = out["auction_date"].astype("datetime64[ns]")

    by_tenor = out.groupby("tenor")
    out["last_score"] = by_tenor["score"].shift(1)
    out["last_3_scores"] = by_tenor["score"].transform(lambda s: s.shift(1).rolling(3).mean())
    out["last_dealer_z"] = by_tenor["z_dealer_share"].shift(1)
    usual_size = by_tenor["offering_amount"].transform(lambda s: s.shift(1).rolling(6).mean())
    out["size_change"] = out["offering_amount"] / usual_size - 1
    out["reopening"] = out["reopening"].astype(float)
    out["quarter_end"] = out["auction_date"].dt.month.isin([3, 6, 9, 12]).astype(float)

    # Average score of the last five auction days of any maturity, before this day.
    daily = out.dropna(subset=["score"]).groupby("auction_date")["score"].mean()
    market = daily.rolling(5).mean().rename("recent_market_score").reset_index()
    out = pd.merge_asof(out, market, on="auction_date", allow_exact_matches=False)

    curve = yields.pivot(index="date", columns="tenor", values="yield_pct").sort_index()
    curve.index = curve.index.astype("datetime64[ns]")
    level = curve.stack().rename("yield_level")
    parts = [
        level,
        (curve.diff(5) * 100).stack().rename("yield_change_5d"),
        (curve.diff(20) * 100).stack().rename("yield_change_20d"),
        (curve.diff() * 100).rolling(20).std().stack().rename("yield_volatility"),
    ]
    rates = pd.concat(parts, axis=1).reset_index()
    slope = (curve[10] - curve[2]).rename("curve_slope")
    rates = rates.merge(slope, left_on="date", right_index=True)
    rates["tenor"] = rates["tenor"].astype("int64")
    out["tenor"] = out["tenor"].astype("int64")
    return pd.merge_asof(
        out,
        rates.sort_values("date"),
        left_on="auction_date",
        right_on="date",
        by="tenor",
        allow_exact_matches=False,
    ).drop(columns="date")


def make_models() -> dict:
    """Three common model families, with cautious settings because the data is small."""

    def prepare():
        return make_column_transformer(
            (make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), NUMERIC),
            (OneHotEncoder(handle_unknown="ignore"), ["tenor"]),
        )

    return {
        "ridge regression": make_pipeline(
            prepare(), RidgeCV(alphas=np.logspace(-1, 4, 12), cv=TimeSeriesSplit(5))
        ),
        "random forest": make_pipeline(
            prepare(),
            RandomForestRegressor(300, min_samples_leaf=20, max_features=0.5, random_state=7),
        ),
        "gradient boosting": make_pipeline(
            prepare(),
            HistGradientBoostingRegressor(
                learning_rate=0.03,
                max_iter=150,
                max_leaf_nodes=6,
                min_samples_leaf=30,
                l2_regularization=10,
                random_state=7,
            ),
        ),
    }


def walk_forward(features: pd.DataFrame, first_year: int = FIRST_TEST_YEAR) -> pd.DataFrame:
    """Predict each year with models trained only on the years before it."""
    known = features.dropna(subset=["score", "last_score"]).copy()
    years = known["auction_date"].dt.year
    results = []
    for year in range(first_year, int(years.max()) + 1):
        train, test = known[years < year], known[years == year]
        if len(train) < 100 or test.empty:
            continue
        block = test[["cusip", "auction_date", "tenor", "score", "label"]].copy()
        block["past average"] = train["score"].mean()
        block["always normal"] = 0.0
        block["same as last time"] = test["last_score"]
        for name, model in make_models().items():
            block[name] = model.fit(train[FEATURES], train["score"]).predict(test[FEATURES])
        results.append(block)
    if not results:
        raise ValueError("not enough history to test the models")
    return pd.concat(results, ignore_index=True)


def scoreboard(predictions: pd.DataFrame, draws: int = 2000) -> pd.DataFrame:
    """Compare every method with guessing the past average, in both periods."""
    held_out = predictions["auction_date"].dt.year >= HOLDOUT_YEAR
    rows = []
    for period, data in (
        ("choosing", predictions[~held_out]),
        ("final test", predictions[held_out]),
    ):
        if data.empty:
            continue
        actual = data["score"].to_numpy()
        base = (actual - data["past average"].to_numpy()) ** 2
        for name in (*BASELINES, *make_models()):
            guess = data[name].to_numpy()
            error = (actual - guess) ** 2

            def improvement(index, error=error, base=base):
                return 1 - error[index].mean() / base[index].mean()

            samples = month_bootstrap(data["auction_date"].dt.to_period("M"), improvement, draws)
            low, high = np.percentile(samples, [2.5, 97.5])
            rows.append(
                {
                    "period": period,
                    "method": name,
                    "auctions": len(data),
                    "typical_error": np.abs(actual - guess).mean(),
                    "improvement": improvement(np.arange(len(data))),
                    "low": low,
                    "high": high,
                    "rank_correlation": (
                        data["score"].corr(data[name], method="spearman")
                        if data[name].nunique() > 1
                        else np.nan
                    ),
                }
            )
    return pd.DataFrame(rows)


def choose_model(board: pd.DataFrame) -> str:
    """Pick the trained model with the best result in the choosing period only."""
    candidates = board[(board["period"] == "choosing") & ~board["method"].isin(BASELINES)]
    return candidates.sort_values("improvement", ascending=False)["method"].iloc[0]


def forecast(features: pd.DataFrame, predictions: pd.DataFrame, method: str) -> pd.DataFrame:
    """Forecast announced auctions, with a range that held 80% of past test errors."""
    known = features.dropna(subset=["score", "last_score"])
    ahead = features[features["label"] == "upcoming"].copy()
    if ahead.empty:
        return pd.DataFrame(columns=["cusip", "auction_date", "tenor", "forecast", "low", "high"])
    model = make_models()[method].fit(known[FEATURES], known["score"])
    errors = predictions["score"] - predictions[method]
    ahead["forecast"] = model.predict(ahead[FEATURES])
    ahead["low"] = ahead["forecast"] + errors.quantile(0.1)
    ahead["high"] = ahead["forecast"] + errors.quantile(0.9)
    return ahead[["cusip", "auction_date", "tenor", "forecast", "low", "high"]]

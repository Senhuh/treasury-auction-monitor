"""The most important tests here check that nothing peeks at the future."""

import numpy as np
import pandas as pd
import pytest

from treasury_auctions import model, scoring, study


def test_scores_ignore_later_auctions(raw_auctions):
    cut = pd.Timestamp("2020-01-01")
    changed = raw_auctions.copy()
    later = changed["auction_date"] >= cut
    changed.loc[later, ["bid_to_cover", "dealer_accepted"]] *= 1.5
    before = scoring.score_auctions(raw_auctions).query("auction_date < @cut")["score"]
    after = scoring.score_auctions(changed).query("auction_date < @cut")["score"]
    pd.testing.assert_series_equal(before, after)


def test_more_bids_raise_the_score_and_more_dealers_lower_it(raw_auctions):
    last = raw_auctions.index[-1]

    def final_score(column, factor):
        changed = raw_auctions.copy()
        changed.loc[last, column] *= factor
        out = scoring.score_auctions(changed)
        return out[out["cusip"] == raw_auctions.at[last, "cusip"]]["score"].iloc[-1]

    usual = final_score("bid_to_cover", 1)
    assert final_score("bid_to_cover", 1.1) > usual
    assert final_score("dealer_accepted", 1.5) < usual


def test_first_auctions_have_no_score(raw_auctions):
    out = scoring.score_auctions(raw_auctions)
    first = out.sort_values("auction_date").groupby("tenor").head(12)
    assert (first["label"] == "unscored").all()


def test_yield_moves_use_the_right_days():
    dates = pd.bdate_range("2024-01-01", periods=30)
    yields = pd.DataFrame({"date": dates, "tenor": 10, "yield_pct": np.arange(30) ** 2 / 100})
    auction = pd.DataFrame({"auction_date": [dates[4], dates[28]], "tenor": 10})
    out = study.add_yield_moves(auction, yields)
    assert out.loc[0, "auction day"] == pytest.approx(16 - 9)
    assert out.loc[0, "next 5 days"] == pytest.approx(81 - 16)
    assert np.isnan(out.loc[1, "next 5 days"])


def test_study_finds_a_planted_effect_and_no_false_one():
    rng = np.random.default_rng(1)
    count = 600
    data = pd.DataFrame(
        {
            "auction_date": pd.date_range("2010-01-01", periods=count, freq="7D"),
            "label": rng.choice(["weak", "normal"], count, p=[0.2, 0.8]),
        }
    )
    for name in study.WINDOWS:
        data[name] = rng.normal(0, 5, count)
    data.loc[data["label"] == "weak", "auction day"] += 4
    out = study.compare_weak(data, draws=300).set_index("window")
    assert out.loc["auction day", "low_bp"] > 0
    assert out.loc["next 20 days", "low_bp"] < 0 < out.loc["next 20 days", "high_bp"]


def test_features_ignore_the_auction_itself_and_its_day(raw_auctions, sample):
    yields = sample["yields"]
    day = pd.Timestamp("2026-12-28")
    changed_auctions = raw_auctions.copy()
    changed_auctions.loc[changed_auctions["auction_date"] == day, "bid_to_cover"] = 1.5
    changed_yields = yields.copy()
    changed_yields.loc[changed_yields["date"] >= day, "yield_pct"] += 1

    def features(auctions, curve):
        out = model.build_features(scoring.score_auctions(auctions), curve)
        return out[out["auction_date"] == day][model.FEATURES].reset_index(drop=True)

    expected = features(raw_auctions, yields)
    assert len(expected) == 2
    pd.testing.assert_frame_equal(expected, features(changed_auctions, changed_yields))


def test_model_choice_ignores_the_final_test():
    board = pd.DataFrame(
        {
            "period": ["choosing", "choosing", "final test", "final test", "choosing"],
            "method": ["ridge regression", "random forest"] * 2 + ["always normal"],
            "improvement": [0.02, 0.01, -0.5, 0.9, 1.0],
        }
    )
    assert model.choose_model(board) == "ridge regression"

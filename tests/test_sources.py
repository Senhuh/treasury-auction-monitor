import pandas as pd
import pytest
import requests

from treasury_auctions import quality, sources


@pytest.mark.parametrize(
    "term, years",
    [
        ("10-Year", 10),
        ("29-Year 9-Month", 30),
        ("19-Year 11-Month", 20),
        ("26-Week", None),
        ("", None),
    ],
)
def test_tenor_years(term, years):
    assert sources.tenor_years(term) == years


def direct_row(**changes):
    row = {names[1]: "1" for names in sources.FIELDS.values()}
    row |= {
        "cusip": "A",
        "competitiveAuctionCloseDate": "2026-12-28T00:00:00",
        "originalSecurityTerm": "2-Year",
        "inflationProtected": "No",
        "floatingRate": "No",
        "reopening": "Yes",
    }
    return row | changes


def test_normalise_drops_other_securities_and_reads_blanks():
    rows = [
        direct_row(highYield=""),
        direct_row(cusip="TIPS", inflationProtected="Yes"),
        direct_row(cusip="FRN", floatingRate="Yes"),
    ]
    out = sources.normalise(rows, "direct")
    assert list(out["cusip"]) == ["A"]
    assert out["high_yield"].isna().all()
    assert out["reopening"].all()
    assert out["auction_date"].iloc[0] == pd.Timestamp("2026-12-28")


def test_normalise_accepts_no_rows():
    assert sources.normalise([], "direct").empty


def test_merge_prefers_the_fresher_feed_and_skips_unfinished_auctions():
    history = sources.normalise([direct_row(bidToCoverRatio="2.0")], "direct")
    recent = sources.normalise(
        [direct_row(bidToCoverRatio="2.5"), direct_row(cusip="B", bidToCoverRatio="")], "direct"
    )
    out = sources.merge_auctions(history, recent)
    assert list(out["bid_to_cover"]) == [2.5]


def test_parse_yields():
    text = 'Date,"1 Mo","2 Yr","10 Yr"\n12/28/2026,4.36,4.85,5.04\n12/24/2026,4.35,,5.04\n'
    out = sources.parse_yields(text)
    assert len(out) == 3
    assert out.iloc[0].to_dict() == {
        "date": pd.Timestamp("2026-12-24"),
        "tenor": 10,
        "yield_pct": 5.04,
    }


def fake_yield_site(monkeypatch, missing_year):
    class Reply:
        status_code = 404
        text = 'Date,"2 Yr"\n12/28/2026,4.85\n'

    def get(url, **_):
        if f"/{missing_year}/" in url:
            raise requests.HTTPError(response=Reply())
        return Reply()

    monkeypatch.setattr(sources, "_get", get)


def test_new_year_without_yields_is_not_an_error(monkeypatch):
    year = pd.Timestamp.now().year
    fake_yield_site(monkeypatch, year)
    assert len(sources.fetch_yields(year - 1, year)) == 1
    fake_yield_site(monkeypatch, year - 1)
    with pytest.raises(requests.HTTPError):
        sources.fetch_yields(year - 1, year)


def test_quality_checks(raw_auctions, sample):
    assert quality.check_auctions(raw_auctions) == []
    assert quality.check_yields(sample["yields"]) == []
    assert quality.check_auctions(pd.concat([raw_auctions, raw_auctions.tail(1)]))
    assert quality.check_auctions(raw_auctions.assign(bid_to_cover=50.0))
    assert quality.check_auctions(raw_auctions.assign(indirect_accepted=0.0))
    with pytest.raises(quality.DataQualityError):
        quality.require(["broken"])

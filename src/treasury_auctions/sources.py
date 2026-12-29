"""Download auctions and yields from official US Treasury sources. No API key is needed.

Two auction feeds are combined:
- Fiscal Data has the full history but can lag by weeks.
- TreasuryDirect has results within hours but caps how far back one request reaches.
"""

import io
import re
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import FIRST_AUCTION_DATE, FIRST_YIELD_YEAR, TENORS

FISCAL_URL = (
    "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"
    "/v1/accounting/od/auctions_query"
)
DIRECT_URL = "https://www.treasurydirect.gov/TA_WS/securities"
YIELD_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
    "/daily-treasury-rates.csv/{year}/all"
)

# our name: (Fiscal Data name, TreasuryDirect name)
FIELDS = {
    "cusip": ("cusip", "cusip"),
    "auction_date": ("auction_date", "competitiveAuctionCloseDate"),
    "original_term": ("original_security_term", "originalSecurityTerm"),
    "reopening": ("reopening", "reopening"),
    "inflation_linked": ("inflation_index_security", "inflationProtected"),
    "floating_rate": ("floating_rate", "floatingRate"),
    "offering_amount": ("offering_amt", "offeringAmount"),
    "bid_to_cover": ("bid_to_cover_ratio", "bidToCoverRatio"),
    "high_yield": ("high_yield", "highYield"),
    "median_yield": ("avg_med_yield", "medianYield"),
    "competitive_accepted": (
        "comp_accepted",
        "subtotalCompetitiveParAwardedInsideOfOfferingAmount",
    ),
    "dealer_accepted": ("primary_dealer_accepted", "primaryDealersCompetitiveParAwarded"),
    "direct_accepted": ("direct_bidder_accepted", "directBiddersCompetitiveParAwarded"),
    "indirect_accepted": ("indirect_bidder_accepted", "indirectBiddersCompetitiveParAwarded"),
}
NUMERIC = list(FIELDS)[6:]


def _session() -> requests.Session:
    session = requests.Session()
    retry = Retry(total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers["User-Agent"] = "treasury-auction-monitor"
    return session


def _get(url: str, **params) -> requests.Response:
    with _session() as session:
        response = session.get(url, params=params, timeout=60)
    response.raise_for_status()
    return response


def tenor_years(term: str) -> int | None:
    """Turn a label such as '29-Year 9-Month' into the nearest standard maturity, 30."""
    match = re.fullmatch(r"(\d+)-Year(?: (\d+)-Month)?", str(term).strip())
    if not match:
        return None
    years = int(match[1]) + int(match[2] or 0) / 12
    nearest = min(TENORS, key=lambda t: abs(t - years))
    return nearest if abs(nearest - years) <= 0.5 else None


def normalise(records: list[dict], source: str) -> pd.DataFrame:
    """Give rows from either feed the same columns, and keep ordinary notes and bonds only."""
    side = {"fiscal": 0, "direct": 1}[source]
    frame = pd.DataFrame(
        [{ours: row.get(names[side]) for ours, names in FIELDS.items()} for row in records],
        columns=list(FIELDS),
    )
    frame = frame.replace({"null": None, "": None})
    frame = frame[(frame["inflation_linked"] == "No") & (frame["floating_rate"] == "No")].copy()
    frame["auction_date"] = pd.to_datetime(frame["auction_date"])
    frame["reopening"] = frame["reopening"] == "Yes"
    for column in NUMERIC:
        frame[column] = pd.to_numeric(frame[column]).astype(float)
    frame["tenor"] = frame["original_term"].map(tenor_years)
    frame = frame.dropna(subset=["cusip", "auction_date", "tenor"])
    frame["tenor"] = frame["tenor"].astype(int)
    frame["source"] = source
    return frame.drop(columns=["inflation_linked", "floating_rate", "original_term"])


def fetch_history() -> pd.DataFrame:
    """All auctions since 2008 from Fiscal Data."""
    records, page, pages = [], 1, 1
    while page <= pages:
        body = _get(
            FISCAL_URL,
            **{
                "filter": f"security_type:in:(Note,Bond),auction_date:gte:{FIRST_AUCTION_DATE}",
                "sort": "auction_date",
                "page[size]": 5000,
                "page[number]": page,
            },
        ).json()
        records += body["data"]
        pages = body["meta"]["total-pages"]
        page += 1
    return normalise(records, "fiscal")


def fetch_recent(days: int = 365) -> pd.DataFrame:
    """Recent auctions from TreasuryDirect."""
    records = []
    for kind in ("Note", "Bond"):
        records += _get(f"{DIRECT_URL}/auctioned", format="json", type=kind, days=days).json()
    return normalise(records, "direct")


def fetch_upcoming() -> pd.DataFrame:
    """Auctions that have been announced but not yet held."""
    records = _get(f"{DIRECT_URL}/upcoming", format="json").json()
    records = [r for r in records if r.get("type") in ("Note", "Bond")]
    for row in records:
        row["competitiveAuctionCloseDate"] = row.get("competitiveAuctionCloseDate") or row.get(
            "auctionDate"
        )
    return normalise(records, "direct")


def merge_auctions(history: pd.DataFrame, recent: pd.DataFrame) -> pd.DataFrame:
    """Combine both feeds, keeping completed auctions and preferring the fresher feed."""
    both = pd.concat([history, recent], ignore_index=True)
    both = both.dropna(subset=["bid_to_cover"])
    both = both.drop_duplicates(["cusip", "auction_date"], keep="last")
    return both.sort_values(["auction_date", "tenor"]).reset_index(drop=True)


def parse_yields(text: str) -> pd.DataFrame:
    """Reshape one year of the Treasury's yield curve file to date, tenor, yield_pct."""
    wide = pd.read_csv(io.StringIO(text))
    wide["date"] = pd.to_datetime(wide["Date"], format="%m/%d/%Y")
    columns = {f"{t} Yr": t for t in TENORS if f"{t} Yr" in wide}
    long = wide.rename(columns=columns).melt(
        id_vars="date", value_vars=list(columns.values()), var_name="tenor", value_name="yield_pct"
    )
    long["tenor"] = long["tenor"].astype(int)
    return long.dropna().sort_values(["date", "tenor"]).reset_index(drop=True)


def fetch_yields(first_year: int = FIRST_YIELD_YEAR, last_year: int | None = None) -> pd.DataFrame:
    """Daily par yields for each maturity."""
    this_year = pd.Timestamp.now().year
    last_year = last_year or this_year

    def one(year: int) -> pd.DataFrame:
        try:
            response = _get(
                YIELD_URL.format(year=year),
                type="daily_treasury_yield_curve",
                field_tdr_date_value=year,
                _format="csv",
            )
        except requests.HTTPError as error:
            # A new year has no file until its first yields are published.
            if year >= this_year and error.response.status_code == 404:
                return pd.DataFrame(columns=["date", "tenor", "yield_pct"])
            raise
        return parse_yields(response.text)

    with ThreadPoolExecutor(4) as pool:
        frames = list(pool.map(one, range(first_year, last_year + 1)))
    frames = [frame for frame in frames if not frame.empty]
    return pd.concat(frames, ignore_index=True)

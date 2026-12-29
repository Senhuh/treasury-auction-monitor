"""Streamlit dashboard. Run with: streamlit run app/dashboard.py"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from treasury_auctions import config, store
from treasury_auctions.model import BASELINES

INK, MUTED, GRID = "#191919", "#666666", "#e7e7e7"
LABEL_COLORS = {"weak": "#dc3c3d", "normal": "#c2c2c2", "strong": "#257de0"}
BUYER_COLORS = {"Dealer": "#257de0", "Direct": "#f47230", "Indirect": "#00b894"}

st.set_page_config(page_title="Treasury auction monitor", layout="wide")


def data_version() -> float:
    """Changes whenever new results are saved, so the page never shows stale numbers."""
    path = config.DATA_DIR / "published" / "status.csv"
    return path.stat().st_mtime if path.exists() else 0.0


@st.cache_data
def load_tables(version: float) -> tuple[dict, bool]:
    tables = store.read_csvs(config.DATA_DIR / "published")
    if tables:
        return tables, False
    return store.read_csvs(config.SAMPLE_DIR), True


def style(figure: go.Figure, y_title: str, height: int = 340) -> go.Figure:
    figure.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=45, b=10),
        plot_bgcolor="white",
        paper_bgcolor="white",
        font=dict(color=MUTED, size=13),
        legend=dict(orientation="h", yref="container", y=1, yanchor="top", x=0),
        hoverlabel=dict(bgcolor="white", font_color=INK),
        bargap=0.25,
    )
    figure.update_xaxes(showgrid=False, linecolor="#c2c2c2")
    figure.update_yaxes(title=y_title, gridcolor=GRID, zerolinecolor="#c2c2c2")
    return figure


def interval_chart(rows: pd.DataFrame, names: str, value: str, low: str, high: str, unit: str):
    """Dots with 95% ranges. Blue means the range excludes zero."""
    clear = (rows[low] > 0) | (rows[high] < 0)
    figure = go.Figure()
    for flag, name, color in ((True, "Clear effect", "#257de0"), (False, "Unclear", "#8a8a8a")):
        part = rows[clear == flag]
        if part.empty:
            continue
        figure.add_scatter(
            x=part[value],
            y=part[names],
            mode="markers",
            name=name,
            marker=dict(size=11, color=color, symbol="circle" if flag else "circle-open"),
            error_x=dict(
                type="data",
                symmetric=False,
                array=part[high] - part[value],
                arrayminus=part[value] - part[low],
                thickness=2,
                width=0,
            ),
            customdata=part[[low, high]],
            hovertemplate=(
                "%{y}<br>%{x:.2f} " + unit + "<br>95% range %{customdata[0]:.2f} to "
                "%{customdata[1]:.2f}<extra></extra>"
            ),
        )
    figure.add_vline(x=0, line_color="#666666", line_width=1)
    style(figure, "", 105 + 42 * len(rows))
    figure.update_yaxes(categoryorder="array", categoryarray=list(rows[names])[::-1])
    figure.update_xaxes(title=unit, showgrid=True, gridcolor=GRID)
    return figure


tables, is_sample = load_tables(data_version())
if not tables:
    st.error("No data found. Run `auctions refresh` first.")
    st.stop()

auctions = tables["auctions"]
scored = auctions[auctions["label"] != "unscored"]
status = tables["status"].iloc[0]
result = tables["study"].set_index("window")

st.title("Treasury auction monitor")
st.write(
    "The US government borrows by auctioning notes and bonds. This tracks how strong demand is, "
    "tests whether weak auctions move interest rates, and forecasts the next one."
)
st.caption(
    f"{status['auctions']:,} auctions from {status['first_auction']} to {status['last_auction']}. "
    f"Updated {status['updated_at']}." + (" Showing the sample data." if is_sample else "")
)

latest_tab, history_tab, study_tab, forecast_tab, method_tab = st.tabs(
    ["Latest", "History", "Do weak auctions matter?", "Forecast", "How it works"]
)

with latest_tab:
    recent = scored.sort_values("auction_date", ascending=False)
    top = recent.iloc[0]
    year = scored[scored["auction_date"] > scored["auction_date"].max() - pd.Timedelta(days=365)]
    a, b, c, d = st.columns(4)
    a.metric(f"Latest: {top['tenor']}-year, {top['auction_date']:%d %b}", top["label"].capitalize())
    b.metric("Demand score", f"{top['score']:+.2f}", help="0 is usual. -1 or lower is weak.")
    c.metric("Bids per $1 sold", f"${top['bid_to_cover']:.2f}")
    d.metric("Weak auctions, past year", f"{(year['label'] == 'weak').sum()} of {len(year)}")

    st.subheader("Latest 20 auctions")
    table = recent.head(20)[
        [
            "auction_date",
            "tenor",
            "label",
            "score",
            "bid_to_cover",
            "dealer_share",
            "indirect_share",
            "direct_share",
            "high_yield",
        ]
    ].copy()
    for column in ("dealer_share", "indirect_share", "direct_share"):
        table[column] *= 100
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            "auction_date": st.column_config.DateColumn("Date", format="D MMM YYYY"),
            "tenor": st.column_config.NumberColumn("Years"),
            "label": "Demand",
            "score": st.column_config.NumberColumn("Score", format="%+.2f"),
            "bid_to_cover": st.column_config.NumberColumn("Bids per $1", format="%.2f"),
            "dealer_share": st.column_config.NumberColumn("Dealers", format="%.0f%%"),
            "indirect_share": st.column_config.NumberColumn("Indirect", format="%.0f%%"),
            "direct_share": st.column_config.NumberColumn("Direct", format="%.0f%%"),
            "high_yield": st.column_config.NumberColumn("Yield", format="%.3f%%"),
        },
    )

with history_tab:
    left, right = st.columns([1, 2])
    tenor = left.selectbox(
        "Maturity", sorted(scored["tenor"].unique()), index=4, format_func=lambda t: f"{t}-year"
    )
    first, last = scored["auction_date"].dt.year.min(), scored["auction_date"].dt.year.max()
    years = right.slider("Years", int(first), int(last), (int(last) - 6, int(last)))
    view = scored[(scored["tenor"] == tenor) & scored["auction_date"].dt.year.between(*years)]
    if view.empty:
        st.info("No auctions of this maturity in these years.")
    else:
        st.subheader("Demand score")
        figure = go.Figure()
        for label, color in LABEL_COLORS.items():
            part = view[view["label"] == label]
            figure.add_bar(
                x=part["auction_date"],
                y=part["score"],
                name=label.capitalize(),
                marker_color=color,
                width=20 * 86_400_000,
                hovertemplate="%{x|%d %b %Y}<br>Score %{y:+.2f}<extra>" + label + "</extra>",
            )
        st.plotly_chart(style(figure, "Score (0 is usual)"), width="stretch")

        st.subheader("Who bought")
        figure = go.Figure()
        for name, color in BUYER_COLORS.items():
            figure.add_scatter(
                x=view["auction_date"],
                y=view[f"{name.lower()}_share"] * 100,
                name=name,
                line=dict(color=color, width=2),
                hovertemplate="%{y:.0f}%",
            )
        style(figure, "Share of competitive sales (%)")
        figure.update_layout(hovermode="x unified")
        st.plotly_chart(figure, width="stretch")
        st.caption(
            "Dealers are banks expected to bid at every auction. Direct bidders bid for "
            "themselves. Indirect bidders go through someone else and include foreign central "
            "banks."
        )

with study_tab:
    day = result.loc["auction day"]
    st.subheader(
        f"Weak auctions: yields moved {day['difference_bp']:+.1f} basis points vs other auctions"
    )
    st.write(
        f"That compares {day['weak_auctions']:.0f} weak auctions with "
        f"{day['other_auctions']:,.0f} others. A basis point is 0.01 percentage points. "
        "Daily data can't show which came first: a weak auction can push yields up, but a bad "
        "morning in the market can also make an auction weak."
    )
    st.plotly_chart(
        interval_chart(
            tables["study"], "window", "difference_bp", "low_bp", "high_bp", "basis points"
        ),
        width="stretch",
    )
    st.subheader("Does it survive tougher checks?")
    checks = tables["stress_tests"]
    window = st.radio("Period", list(result.index), horizontal=True)
    st.plotly_chart(
        interval_chart(
            checks[checks["window"] == window],
            "check",
            "difference_bp",
            "low_bp",
            "high_bp",
            "basis points",
        ),
        width="stretch",
    )
    st.write(
        "The auction-day gap should hold in every row to be believed. Compare that with the "
        "5-day view, where the later fall in yields depends on the years and maturities chosen."
    )
    with st.expander("Show the numbers"):
        st.dataframe(checks, hide_index=True, width="stretch")

with forecast_tab:
    board = tables["scoreboard"]
    final = board[(board["period"] == "final test") & board["chosen"]].iloc[0]
    if final["low"] > 0:
        st.subheader(f"The model beats a simple guess, with {final['improvement']:.0%} less error")
    else:
        st.subheader("The model doesn't clearly beat a simple guess")
    st.write(
        f"The {final['method']} was chosen on 2014 to 2020, then tested on "
        f"{final['auctions']:.0f} auctions from 2021 on. It cut squared error by "
        f"{final['improvement']:.1%} (95% range {final['low']:.1%} to {final['high']:.1%}) "
        "compared with guessing the average of past scores. Most of what makes an auction weak "
        "isn't visible the day before."
    )
    upcoming = tables.get("forecast", pd.DataFrame())
    ahead = upcoming.merge(auctions[["cusip", "auction_date"]], how="left", indicator=True)
    today = pd.Timestamp.now().normalize()
    ahead = ahead[(ahead["_merge"] == "left_only") & (ahead["auction_date"] >= today)]
    if ahead.empty:
        st.info("No notes or bonds are announced right now.")
    for row in ahead.itertuples():
        st.metric(
            f"{row.tenor}-year on {row.auction_date:%d %b %Y}",
            f"{row.forecast:+.2f}",
            help="Forecast demand score. 0 is usual.",
        )
        st.caption(
            f"Likely range {row.low:+.2f} to {row.high:+.2f}, based on four in five past errors."
        )
    st.subheader("Improvement over guessing the past average, on the final test")
    shown = board[(board["period"] == "final test") & ~board["method"].isin(BASELINES)].copy()
    shown[["improvement", "low", "high"]] *= 100
    st.plotly_chart(
        interval_chart(shown, "method", "improvement", "low", "high", "% less squared error"),
        width="stretch",
    )
    with st.expander("Show the numbers"):
        st.dataframe(board, hide_index=True, width="stretch")

with method_tab:
    st.markdown((config.ROOT / "docs" / "how-it-works.md").read_text(encoding="utf-8"))

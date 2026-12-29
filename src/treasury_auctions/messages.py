"""Plain-language text for alerts, the weekly summary and the dashboard."""

import pandas as pd


def describe(row) -> str:
    """One sentence about an auction."""
    text = (
        f"{row['tenor']}-year Treasury auction on {pd.Timestamp(row['auction_date']):%d %b %Y}: "
        f"{row['label']} demand"
    )
    if pd.notna(row["score"]):
        text += f" (score {row['score']:+.2f})"
    text += f". Buyers bid ${row['bid_to_cover']:.2f} for every $1 sold"
    if pd.notna(row["dealer_share"]):
        text += f", and dealers were left with {row['dealer_share']:.0%}"
    return text + "."


def weekly_summary(auctions: pd.DataFrame, forecast: pd.DataFrame, today: pd.Timestamp) -> str:
    """Last week's auctions and what is coming next."""
    dates = pd.to_datetime(auctions["auction_date"])
    recent = auctions[(dates > today - pd.Timedelta(days=7)) & (dates <= today)]
    lines = [f"Treasury auctions, week to {today:%d %b %Y}"]
    lines += [f"- {describe(row)}" for _, row in recent.iterrows()] or ["- None this week."]
    ahead = forecast[pd.to_datetime(forecast["auction_date"]) >= today]
    if not ahead.empty:
        lines.append("Coming up")
        for _, row in ahead.iterrows():
            lines.append(
                f"- {row['tenor']}-year on {pd.Timestamp(row['auction_date']):%d %b}: "
                f"forecast score {row['forecast']:+.2f} "
                f"(likely range {row['low']:+.2f} to {row['high']:+.2f})"
            )
    return "\n".join(lines)

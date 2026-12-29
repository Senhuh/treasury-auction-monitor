"""Command line: auctions refresh | summary | sample | serve."""

import argparse
import json

import pandas as pd

from . import config, pipeline, store
from .messages import weekly_summary


def main() -> None:
    parser = argparse.ArgumentParser(prog="auctions", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("refresh", help="download the latest data and update every result")
    commands.add_parser("summary", help="print the last week and what is coming up")
    commands.add_parser("sample", help="copy the current results into data/sample")
    serve = commands.add_parser("serve", help="start the API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.command == "refresh":
        print(json.dumps(pipeline.refresh(), indent=2))
    elif args.command == "serve":
        import uvicorn

        uvicorn.run("treasury_auctions.api:app", host=args.host, port=args.port)
    else:
        tables = store.read_csvs(config.DATA_DIR / "published")
        if not tables:
            raise SystemExit("No data yet. Run: auctions refresh")
        if args.command == "sample":
            store.write_csvs(tables, config.SAMPLE_DIR)
            print(f"Saved to {config.SAMPLE_DIR}")
        else:
            today = pd.Timestamp.now().normalize()
            print(weekly_summary(tables["auctions"], tables["forecast"], today))


if __name__ == "__main__":
    main()

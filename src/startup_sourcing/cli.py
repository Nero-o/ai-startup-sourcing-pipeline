"""Command line: `python -m startup_sourcing run [options]`."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path

from startup_sourcing.config import Settings
from startup_sourcing.models import THEMES, Record


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="startup_sourcing")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the pipeline once")
    run.add_argument("--theme", choices=THEMES, help="override SEARCH_THEME")
    run.add_argument("--scorer", choices=["kev", "llm", "mock"], help="override SCORER")
    run.add_argument(
        "--replay",
        type=Path,
        metavar="RAW_JSONL",
        help="re-process a saved data/raw/raw_YYYYMMDD.jsonl instead of calling the API",
    )
    run.add_argument(
        "--dry-run", action="store_true", help="do everything except write to Google Sheets"
    )
    run.add_argument("--top", type=int, default=10, help="rows to print at the end")
    return parser


def _print_top(records: list[Record], n: int) -> None:
    ranked = sorted(records, key=lambda r: (r.fit_score is None, -(r.fit_score or 0), r.name))
    print(f"\nTop {min(n, len(ranked))} of {len(ranked)}:")
    for r in ranked[:n]:
        score = f"{r.fit_score:.2f}" if r.fit_score is not None else " -- "
        print(f"  {score}  {r.top_theme or '-':<13}  {r.name}")


def run_command(args: argparse.Namespace, settings: Settings) -> int:
    # Imports here keep `--help` fast and avoid loading gspread/httpx needlessly.
    from startup_sourcing import pipeline
    from startup_sourcing.enrich.factory import build_scorer
    from startup_sourcing.enrich.website import WebsiteFetcher

    if args.theme:
        settings.search_theme = args.theme
    if args.scorer:
        settings.scorer = args.scorer

    if args.replay:
        from startup_sourcing.sources.replay import ReplaySource

        source = ReplaySource(args.replay)
    else:
        from startup_sourcing.sources.opencorporates import OpenCorporatesSource

        source = OpenCorporatesSource(
            theme=settings.search_theme,
            api_token=settings.opencorporates_api_token,
            rapidapi_key=settings.rapidapi_key,
            rapidapi_host=settings.rapidapi_host,
            max_pages=settings.max_pages,
            max_company_age_years=settings.max_company_age_years,
        )

    sheet = None
    if not args.dry_run:
        from startup_sourcing.load.sheets import GoogleSheetClient

        if not settings.google_sheet_id:
            raise ValueError("GOOGLE_SHEET_ID is not set (use --dry-run to skip the sheet)")
        sheet = GoogleSheetClient(
            settings.google_service_account_file,
            settings.google_sheet_id,
            settings.google_worksheet,
        )

    result = pipeline.run(
        source=source,
        scorer=build_scorer(settings),
        sheet=sheet,
        data_dir=settings.data_dir,
        fuzzy_threshold=settings.fuzzy_threshold,
        website_fetcher=WebsiteFetcher() if settings.website_enrichment else None,
        write_raw=args.replay is None,
    )
    _print_top(result.records, args.top)
    print("\n" + json.dumps(asdict(result.summary), indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    settings = Settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # httpx logs full request URLs at INFO, which would include the API token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.command == "run":
        return run_command(args, settings)
    return 2  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())

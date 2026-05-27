from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List
import argparse
import json
import sys

from parb.analysis import analyze_opportunities
from parb.arbitrage import ScanConfig, scan_markets
from parb.clients.polymarket import DataClientError, PolymarketDataClient
from parb.models import MarketSnapshot, market_list_from_json
from parb.runner import RunConfig, run_scanner
from parb.storage import Storage


def main(argv: List[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except DataClientError as exc:
        print(f"Data error: {exc}", file=sys.stderr)
        return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="parb", description="Read-only Polymarket arbitrage scanner.")
    _add_common_options(parser)

    subparsers = parser.add_subparsers(dest="command", required=True)

    discover = subparsers.add_parser("discover", help="Discover active markets.")
    _add_common_options(discover, suppress_defaults=True)
    discover.add_argument("--limit", type=int, default=100)
    discover.set_defaults(func=cmd_discover)

    scan = subparsers.add_parser("scan", help="Scan live or fixture markets for arbitrage.")
    _add_common_options(scan, suppress_defaults=True)
    scan.add_argument("--limit", type=int, default=50)
    scan.add_argument("--fixture", help="JSON fixture containing market snapshots.")
    scan.add_argument("--logic-rules", help="Optional JSON logic implication rules.")
    scan.add_argument("--require-ask-size", action="store_true")
    scan.set_defaults(func=cmd_scan)

    backtest = subparsers.add_parser("backtest", help="Replay JSON/JSONL snapshot files.")
    _add_common_options(backtest, suppress_defaults=True)
    backtest.add_argument("--snapshots", required=True, help="Path to JSON or JSONL snapshots.")
    backtest.add_argument("--save", action="store_true", help="Persist detected opportunities.")
    backtest.set_defaults(func=cmd_backtest)

    paper = subparsers.add_parser("paper", help="Create paper records from stored opportunities.")
    _add_common_options(paper, suppress_defaults=True)
    paper.add_argument("--limit", type=int, default=10)
    paper.add_argument("--notional", type=float, default=100.0)
    paper.set_defaults(func=cmd_paper)

    report = subparsers.add_parser("report", help="Summarize stored opportunities and paper records.")
    _add_common_options(report, suppress_defaults=True)
    report.set_defaults(func=cmd_report)

    analyze = subparsers.add_parser("analyze", help="Deduplicate and analyze stored opportunities.")
    _add_common_options(analyze, suppress_defaults=True)
    analyze.add_argument("--output", help="Optional JSON output path.")
    analyze.set_defaults(func=cmd_analyze)

    run = subparsers.add_parser("run", help="Run repeated read-only scans with resilient error handling.")
    _add_common_options(run, suppress_defaults=True)
    run.add_argument("--limit", type=int, default=50)
    run.add_argument("--interval", type=float, default=60.0, help="Seconds between scan starts.")
    run.add_argument("--minutes", type=float, help="Run duration in minutes.")
    run.add_argument("--hours", type=float, help="Run duration in hours.")
    run.add_argument("--output", help="Analysis JSON output path.")
    run.add_argument("--fixture", help="Optional fixture for local loop testing.")
    run.add_argument("--require-ask-size", action="store_true")
    run.set_defaults(func=cmd_run)

    return parser


def _add_common_options(parser: argparse.ArgumentParser, *, suppress_defaults: bool = False) -> None:
    default = argparse.SUPPRESS if suppress_defaults else None
    parser.add_argument("--db", default=default or "data/parb.sqlite", help="SQLite database path.")
    parser.add_argument(
        "--venue",
        choices=["international", "us"],
        default=default or "international",
        help="Data venue.",
    )
    parser.add_argument("--fee-bps", type=float, default=default or 0.0, help="Fee estimate in basis points.")
    parser.add_argument(
        "--slippage-bps",
        type=float,
        default=default or 10.0,
        help="Slippage estimate in basis points.",
    )
    parser.add_argument(
        "--min-edge-bps",
        type=float,
        default=default or 5.0,
        help="Minimum net edge in basis points.",
    )


def cmd_discover(args: argparse.Namespace) -> int:
    client = PolymarketDataClient(venue=args.venue)
    markets = client.list_markets(limit=args.limit)
    saved = Storage(args.db).save_markets(markets)
    print(f"Discovered {len(markets)} markets; saved {saved}.")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    storage = Storage(args.db)
    if args.fixture:
        markets = load_markets(Path(args.fixture))
    else:
        client = PolymarketDataClient(venue=args.venue)
        discovered = client.list_markets(limit=args.limit)
        markets = client.hydrate_order_books(discovered, max_markets=args.limit)

    storage.save_markets(markets)
    opportunities = scan_markets(markets, _scan_config(args), logic_rules=load_logic_rules(args.logic_rules))
    saved = storage.save_opportunities(opportunities)
    print(f"Scanned {len(markets)} markets; found {len(opportunities)} opportunities; saved {saved}.")
    print_opportunities(opportunities)
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    total_snapshots = 0
    total_markets = 0
    all_opportunities = []
    for markets in load_snapshot_batches(Path(args.snapshots)):
        total_snapshots += 1
        total_markets += len(markets)
        all_opportunities.extend(scan_markets(markets, _scan_config(args)))
    if args.save:
        Storage(args.db).save_opportunities(all_opportunities)
    print(
        "Backtest replay complete: "
        f"snapshots={total_snapshots}, markets={total_markets}, opportunities={len(all_opportunities)}."
    )
    print_opportunities(all_opportunities[:20])
    return 0


def cmd_paper(args: argparse.Namespace) -> int:
    created = Storage(args.db).create_paper_records(
        limit=args.limit,
        notional=args.notional,
        min_edge_bps=args.min_edge_bps,
    )
    print(f"Created {created} paper records. No real orders were created.")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    summary = Storage(args.db).summary()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    analysis = analyze_opportunities(Storage(args.db).all_opportunities(min_edge_bps=args.min_edge_bps))
    text = json.dumps(analysis, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
        print(f"Wrote analysis to {args.output}")
    else:
        print(text)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    duration_seconds = _duration_seconds_from_args(args)
    stats = run_scanner(
        RunConfig(
            db=args.db,
            venue=args.venue,
            limit=args.limit,
            interval_seconds=args.interval,
            duration_seconds=duration_seconds,
            analysis_output=args.output,
            min_edge_bps=args.min_edge_bps,
            fee_bps=args.fee_bps,
            slippage_bps=args.slippage_bps,
            require_ask_size=bool(getattr(args, "require_ask_size", False)),
            fixture=getattr(args, "fixture", None),
        )
    )
    print(json.dumps({"run": stats.__dict__}, indent=2, ensure_ascii=False))
    return 0


def _duration_seconds_from_args(args: argparse.Namespace) -> float:
    minutes = getattr(args, "minutes", None)
    hours = getattr(args, "hours", None)
    if minutes is not None and hours is not None:
        raise SystemExit("Use only one of --minutes or --hours.")
    if hours is not None:
        return float(hours) * 3600.0
    if minutes is not None:
        return float(minutes) * 60.0
    return 10.0 * 60.0


def _scan_config(args: argparse.Namespace) -> ScanConfig:
    return ScanConfig(
        min_edge_bps=args.min_edge_bps,
        fee_bps=args.fee_bps,
        slippage_bps=args.slippage_bps,
        require_ask_size=bool(getattr(args, "require_ask_size", False)),
    )


def load_logic_rules(path: str | None) -> List[Dict[str, str]]:
    if not path:
        return []
    with Path(path).open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, dict):
        payload = payload.get("rules") or []
    return [row for row in payload if isinstance(row, dict)]


def load_markets(path: Path) -> List[MarketSnapshot]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return market_list_from_json(payload)


def load_snapshot_batches(path: Path) -> Iterable[List[MarketSnapshot]]:
    if path.suffix.lower() == ".jsonl":
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                yield market_list_from_json(json.loads(line))
        return
    yield load_markets(path)


def print_opportunities(opportunities: Iterable[Any]) -> None:
    rows = list(opportunities)
    if not rows:
        return
    print("Top opportunities:")
    for item in rows[:10]:
        label = item.group_key or item.market_id or "n/a"
        print(f"- {item.kind}: edge={item.edge_bps:.2f} bps, cost={item.cost:.4f}, payout={item.payout:.4f}, key={label}")

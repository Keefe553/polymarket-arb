from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
from time import monotonic, sleep
from typing import Optional
import json

from parb.analysis import analyze_opportunities
from parb.arbitrage import ScanConfig, scan_markets
from parb.clients.polymarket import DataClientError, PolymarketDataClient
from parb.storage import Storage


@dataclass
class RunConfig:
    db: str
    venue: str = "international"
    limit: int = 50
    interval_seconds: float = 60.0
    duration_seconds: float = 600.0
    analysis_output: Optional[str] = None
    min_edge_bps: float = 5.0
    fee_bps: float = 0.0
    slippage_bps: float = 10.0
    require_ask_size: bool = False
    fixture: Optional[str] = None


@dataclass
class RunStats:
    attempted_scans: int = 0
    successful_scans: int = 0
    failed_scans: int = 0
    markets_scanned: int = 0
    opportunities_found: int = 0
    opportunities_saved: int = 0
    last_error: Optional[str] = None


def run_scanner(config: RunConfig) -> RunStats:
    stats = RunStats()
    started = monotonic()
    deadline = started + max(0.0, config.duration_seconds)
    storage = Storage(config.db)
    scan_config = ScanConfig(
        min_edge_bps=config.min_edge_bps,
        fee_bps=config.fee_bps,
        slippage_bps=config.slippage_bps,
        require_ask_size=config.require_ask_size,
    )

    while monotonic() < deadline:
        cycle_started = monotonic()
        stats.attempted_scans += 1
        try:
            markets, found, saved = run_once(storage=storage, config=config, scan_config=scan_config)
            stats.successful_scans += 1
            stats.markets_scanned += markets
            stats.opportunities_found += found
            stats.opportunities_saved += saved
            print(
                f"Run scan {stats.attempted_scans}: markets={markets}, "
                f"opportunities={found}, saved={saved}"
            )
        except Exception as exc:
            stats.failed_scans += 1
            stats.last_error = _short_error(exc)
            print(f"Run scan {stats.attempted_scans}: error={stats.last_error}")

        remaining = deadline - monotonic()
        sleep_for = min(max(0.0, config.interval_seconds - (monotonic() - cycle_started)), max(0.0, remaining))
        if sleep_for > 0:
            sleep(sleep_for)

    write_analysis(config.analysis_output, storage, stats, config)
    return stats


def run_once(*, storage: Storage, config: RunConfig, scan_config: ScanConfig) -> tuple[int, int, int]:
    if config.fixture:
        from parb.cli import load_markets

        markets = load_markets(Path(config.fixture))
    else:
        client = PolymarketDataClient(venue=config.venue)
        discovered = client.list_markets(limit=config.limit)
        markets = client.hydrate_order_books(discovered, max_markets=config.limit)

    storage.save_markets(markets)
    opportunities = scan_markets(markets, scan_config)
    saved = storage.save_opportunities(opportunities)
    return len(markets), len(opportunities), saved


def write_analysis(output_path: Optional[str], storage: Storage, stats: RunStats, config: RunConfig) -> None:
    if not output_path:
        output_path = str(Path(config.db).with_name(Path(config.db).stem + "_analysis.json"))
    analysis = analyze_opportunities(storage.all_opportunities(min_edge_bps=config.min_edge_bps))
    payload = {
        "run": asdict(stats),
        "config": asdict(config),
        "analysis": analysis,
    }
    Path(output_path).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote run analysis to {output_path}")


def _short_error(exc: Exception) -> str:
    if isinstance(exc, DataClientError):
        return str(exc)
    return f"{exc.__class__.__name__}: {exc}"

# Polymarket Arbitrage Scanner

`polymarket_arb` is a dependency-light, read-only research and scanning toolkit for Polymarket
arbitrage ideas. It does not place orders, does not read trading keys, and does
not include execution adapters.

The first version focuses on:

- binary complement arbitrage: `YES ask + NO ask < 1`
- multi-outcome coverage arbitrage: all outcomes cost less than the guaranteed payout
- negative-risk style groups: mutually exclusive binary markets in the same event
- logic constraint alerts: configured implication rules with inverted prices
- paper records, local SQLite storage, and reports

## Quick Start

From this directory:

```powershell
python -m unittest discover -s tests
python -m parb scan --fixture examples/sample_markets.json --db data/parb.sqlite
python -m parb report --db data/parb.sqlite
```

Live public data discovery uses Polymarket public market data APIs:

```powershell
python -m parb discover --limit 50 --db data/parb.sqlite
python -m parb scan --limit 25 --db data/parb.sqlite
```

## Commands

- `python -m parb discover` discovers active markets and stores market metadata.
- `python -m parb scan` scans live or fixture data for opportunities.
- `python -m parb backtest` replays snapshot files and evaluates opportunity frequency.
- `python -m parb paper` creates local paper records from stored opportunities.
- `python -m parb report` summarizes opportunities and paper records.
- `python -m parb analyze` deduplicates repeated opportunity observations.
- `python -m parb run` repeats read-only scans for local or cloud long-running tests.

Short local run test:

```powershell
python -m parb run --db data/run_test.sqlite --limit 50 --interval 60 --minutes 10
```

Cloud-style 24 hour read-only run:

```powershell
python -m parb run --db data/live_24h.sqlite --limit 50 --interval 60 --hours 24
```

## Safety Boundaries

- No private keys, API keys, order signing, order creation, or cancellation code.
- No automatic trading.
- International and US venues are represented as data venues only.
- Costs include configurable fees and slippage; defaults are conservative.
- Opportunities are scanner outputs, not trading advice.

## Compliance Note

Polymarket venue access and trading eligibility depend on user location, account
status, and the specific Polymarket venue. This project is designed to remain
read-only until venue rules and compliance are explicitly confirmed.

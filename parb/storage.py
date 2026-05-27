from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from contextlib import contextmanager
import json
import sqlite3

from parb.models import ArbitrageOpportunity, MarketSnapshot, PaperRecord, utc_now_iso


class Storage:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if self.path.parent:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def session(self):
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        with self.session() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS markets (
                    market_id TEXT PRIMARY KEY,
                    venue TEXT NOT NULL,
                    question TEXT NOT NULL,
                    slug TEXT,
                    event_id TEXT,
                    condition_id TEXT,
                    active INTEGER NOT NULL,
                    closed INTEGER NOT NULL,
                    archived INTEGER NOT NULL,
                    accepting_orders INTEGER NOT NULL,
                    end_date TEXT,
                    last_seen_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS opportunities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    venue TEXT NOT NULL,
                    market_id TEXT,
                    group_key TEXT,
                    cost REAL NOT NULL,
                    payout REAL NOT NULL,
                    edge REAL NOT NULL,
                    edge_bps REAL NOT NULL,
                    max_size REAL,
                    status TEXT NOT NULL DEFAULT 'open',
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS paper_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    opportunity_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    notional REAL NOT NULL,
                    estimated_profit REAL NOT NULL,
                    notes TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    FOREIGN KEY(opportunity_id) REFERENCES opportunities(id)
                );
                """
            )

    def save_markets(self, markets: Iterable[MarketSnapshot]) -> int:
        rows = list(markets)
        with self.session() as conn:
            conn.executemany(
                """
                INSERT INTO markets (
                    market_id, venue, question, slug, event_id, condition_id,
                    active, closed, archived, accepting_orders, end_date,
                    last_seen_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(market_id) DO UPDATE SET
                    venue=excluded.venue,
                    question=excluded.question,
                    slug=excluded.slug,
                    event_id=excluded.event_id,
                    condition_id=excluded.condition_id,
                    active=excluded.active,
                    closed=excluded.closed,
                    archived=excluded.archived,
                    accepting_orders=excluded.accepting_orders,
                    end_date=excluded.end_date,
                    last_seen_at=excluded.last_seen_at,
                    payload_json=excluded.payload_json
                """,
                [
                    (
                        market.market_id,
                        market.venue,
                        market.question,
                        market.slug,
                        market.event_id,
                        market.condition_id,
                        int(market.active),
                        int(market.closed),
                        int(market.archived),
                        int(market.accepting_orders),
                        market.end_date,
                        utc_now_iso(),
                        json.dumps(market.to_dict(), ensure_ascii=True),
                    )
                    for market in rows
                ],
            )
        return len(rows)

    def save_opportunities(self, opportunities: Iterable[ArbitrageOpportunity]) -> int:
        rows = list(opportunities)
        with self.session() as conn:
            conn.executemany(
                """
                INSERT INTO opportunities (
                    created_at, kind, venue, market_id, group_key, cost, payout,
                    edge, edge_bps, max_size, status, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        item.created_at,
                        item.kind,
                        item.venue,
                        item.market_id,
                        item.group_key,
                        item.cost,
                        item.payout,
                        item.edge,
                        item.edge_bps,
                        item.max_size,
                        "open",
                        json.dumps(item.to_dict(), ensure_ascii=True),
                    )
                    for item in rows
                ],
            )
        return len(rows)

    def list_opportunities(self, *, limit: int = 50, min_edge_bps: float = 0.0) -> List[Dict[str, Any]]:
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM opportunities
                WHERE edge_bps >= ?
                ORDER BY created_at DESC, edge_bps DESC
                LIMIT ?
                """,
                (min_edge_bps, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def all_opportunities(self, *, min_edge_bps: float = 0.0) -> List[Dict[str, Any]]:
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM opportunities
                WHERE edge_bps >= ?
                ORDER BY created_at ASC, id ASC
                """,
                (min_edge_bps,),
            ).fetchall()
        return [dict(row) for row in rows]

    def create_paper_records(self, *, limit: int, notional: float, min_edge_bps: float) -> int:
        opportunities = self.list_opportunities(limit=limit, min_edge_bps=min_edge_bps)
        records: List[PaperRecord] = []
        for row in opportunities:
            cost = float(row["cost"] or 0.0)
            edge = float(row["edge"] or 0.0)
            if cost <= 0:
                continue
            units = notional / cost
            estimated_profit = edge * units
            records.append(
                PaperRecord(
                    opportunity_id=int(row["id"]),
                    status="paper_open",
                    notional=notional,
                    estimated_profit=estimated_profit,
                    notes="Read-only paper record; no order was created.",
                )
            )
        with self.session() as conn:
            conn.executemany(
                """
                INSERT INTO paper_records (
                    created_at, opportunity_id, status, notional,
                    estimated_profit, notes, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        record.created_at,
                        record.opportunity_id,
                        record.status,
                        record.notional,
                        record.estimated_profit,
                        record.notes,
                        json.dumps(record.to_dict(), ensure_ascii=True),
                    )
                    for record in records
                ],
            )
        return len(records)

    def summary(self) -> Dict[str, Any]:
        with self.session() as conn:
            opportunity_total = conn.execute("SELECT COUNT(*) AS count FROM opportunities").fetchone()["count"]
            paper_total = conn.execute("SELECT COUNT(*) AS count FROM paper_records").fetchone()["count"]
            by_kind = conn.execute(
                """
                SELECT kind, COUNT(*) AS count, MAX(edge_bps) AS max_edge_bps, AVG(edge_bps) AS avg_edge_bps
                FROM opportunities
                GROUP BY kind
                ORDER BY max_edge_bps DESC
                """
            ).fetchall()
            recent = conn.execute(
                """
                SELECT id, created_at, kind, edge_bps, cost, payout, group_key
                FROM opportunities
                ORDER BY created_at DESC, edge_bps DESC
                LIMIT 10
                """
            ).fetchall()
        return {
            "opportunity_total": opportunity_total,
            "paper_total": paper_total,
            "by_kind": [dict(row) for row in by_kind],
            "recent": [dict(row) for row in recent],
        }

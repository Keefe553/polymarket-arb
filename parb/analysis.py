from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, Iterable, List, Tuple
import json


def analyze_opportunities(rows: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    records = [_normalize_row(row) for row in rows]
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for record in records:
        groups[record["signature"]].append(record)

    unique = [_summarize_group(signature, group_rows) for signature, group_rows in groups.items()]
    unique.sort(key=lambda item: (item["last_seen_at"], item["max_edge_bps"]), reverse=True)

    return {
        "raw_observations": len(records),
        "unique_opportunities": len(unique),
        "groups": unique,
    }


def _normalize_row(row: Dict[str, Any]) -> Dict[str, Any]:
    payload = row.get("payload")
    if payload is None:
        payload_json = row.get("payload_json") or "{}"
        payload = json.loads(payload_json)

    legs = payload.get("legs") or []
    signature = _signature(str(payload.get("kind") or row.get("kind") or ""), str(payload.get("group_key") or row.get("group_key") or ""), legs)
    return {
        "id": int(row.get("id") or 0),
        "created_at": str(row.get("created_at") or payload.get("created_at") or ""),
        "kind": str(payload.get("kind") or row.get("kind") or ""),
        "group_key": str(payload.get("group_key") or row.get("group_key") or ""),
        "cost": float(row.get("cost") if row.get("cost") is not None else payload.get("cost") or 0.0),
        "payout": float(row.get("payout") if row.get("payout") is not None else payload.get("payout") or 0.0),
        "edge": float(row.get("edge") if row.get("edge") is not None else payload.get("edge") or 0.0),
        "edge_bps": float(row.get("edge_bps") if row.get("edge_bps") is not None else payload.get("edge_bps") or 0.0),
        "max_size": _optional_float(row.get("max_size") if row.get("max_size") is not None else payload.get("max_size")),
        "legs": legs,
        "signature": signature,
    }


def _signature(kind: str, group_key: str, legs: List[Dict[str, Any]]) -> str:
    leg_keys = sorted(
        (
            str(leg.get("market_id") or ""),
            str(leg.get("outcome") or "").lower(),
            str(leg.get("side") or "").lower(),
        )
        for leg in legs
    )
    return json.dumps({"kind": kind, "group_key": group_key, "legs": leg_keys}, separators=(",", ":"), sort_keys=True)


def _summarize_group(signature: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    rows = sorted(rows, key=lambda item: item["created_at"])
    first = rows[0]
    last = rows[-1]
    edges = [row["edge_bps"] for row in rows]
    sizes = [row["max_size"] for row in rows if row["max_size"] is not None]
    best = max(rows, key=lambda item: item["edge_bps"])
    first_seen = first["created_at"]
    last_seen = last["created_at"]
    duration_seconds = _duration_seconds(first_seen, last_seen)

    best_size = best["max_size"] or 0.0
    best_profit = best["edge"] * best_size
    best_notional = best["cost"] * best_size

    return {
        "kind": first["kind"],
        "group_key": first["group_key"],
        "observations": len(rows),
        "first_seen_at": first_seen,
        "last_seen_at": last_seen,
        "duration_seconds": duration_seconds,
        "duration_minutes": round(duration_seconds / 60.0, 2),
        "min_edge_bps": min(edges),
        "max_edge_bps": max(edges),
        "avg_edge_bps": sum(edges) / len(edges),
        "min_max_size": min(sizes) if sizes else None,
        "max_max_size": max(sizes) if sizes else None,
        "best_theoretical_notional": best_notional,
        "best_theoretical_profit": best_profit,
        "best_observation_id": best["id"],
        "legs": _compact_legs(best["legs"]),
        "signature": signature,
    }


def _compact_legs(legs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    compact = []
    for leg in legs:
        compact.append(
            {
                "market_id": leg.get("market_id"),
                "question": leg.get("question"),
                "outcome": leg.get("outcome"),
                "side": leg.get("side"),
                "price": leg.get("price"),
                "size": leg.get("size"),
            }
        )
    return compact


def _duration_seconds(start: str, end: str) -> float:
    try:
        start_dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(end.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return max(0.0, (end_dt - start_dt).total_seconds())


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None

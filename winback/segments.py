"""Customer segmentation: lapsed, high-value, all (opted-out always excluded)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from winback.config import settings
from winback.schemas import Segment
from winback.store import Store


def days_since(ts: Optional[str], now: Optional[datetime] = None) -> Optional[int]:
    if not ts:
        return None
    now = now or datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (now - dt).days


def select_segment(store: Store, segment: str | Segment,
                   lapsed_days: Optional[int] = None,
                   high_value_threshold: Optional[float] = None) -> list[dict]:
    threshold_days = settings.lapsed_days if lapsed_days is None else lapsed_days
    threshold_spend = (
        settings.high_value_threshold if high_value_threshold is None else high_value_threshold
    )
    seg = segment if isinstance(segment, Segment) else Segment(segment)

    selected: list[dict] = []
    for customer in store.get_customers():
        if customer["opted_out"]:
            continue
        idle = days_since(customer["last_order_at"])
        spend = float(customer["total_spend"] or 0)
        if seg == Segment.all:
            selected.append(customer)
        elif seg == Segment.lapsed:
            if idle is not None and idle >= threshold_days:
                selected.append(customer)
        elif seg == Segment.high_value:
            if spend >= threshold_spend:
                selected.append(customer)
    return selected


def segment_summary(store: Store, lapsed_days: Optional[int] = None) -> dict:
    counts = {
        seg.value: len(select_segment(store, seg, lapsed_days=lapsed_days))
        for seg in (Segment.lapsed, Segment.high_value, Segment.all)
    }
    return {"segments": counts, "total_customers": len(store.get_customers())}

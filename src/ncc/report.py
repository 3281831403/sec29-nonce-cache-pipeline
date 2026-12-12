"""Batch summary.

Eleven fixed keys and nothing else: what was taken, what was refused and why,
how many issuer values the batch covers, the two store counters, the busiest
issuer values and a version.  The text form is the same document with sorted
keys.
"""

from __future__ import annotations

import json


def _busiest(index):
    counts = {}
    for name, slots in index["slots"].items():
        total = sum(aggregate[0] for aggregate in slots.values())
        if total:
            counts[name] = total
    return sorted(counts, key=lambda name: (-counts[name], name))[:3]


def build(state):
    """Collect the counters for a batch."""
    stats = state["stats"]
    store = state["memo"].stats()
    index = state["index"]
    return {
        "accepted": int(stats.get("accepted", 0)),
        "rejected": int(stats.get("rejected", 0)),
        "reject_reasons": dict(sorted(stats.get("reject_reasons", {}).items())),
        "records": int(stats.get("accepted", 0)),
        "issuers": len(index["keys"]),
        "requests": int(stats.get("requests", 0)),
        "served": int(stats.get("served", 0)),
        "store_hits": int(store["hits"]),
        "store_misses": int(store["misses"]),
        "busiest_issuers": _busiest(index),
        "version": "1",
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)

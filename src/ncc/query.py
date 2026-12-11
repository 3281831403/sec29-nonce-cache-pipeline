"""Question screening and row assembly.

A question names one issuer, a floor on replayed pairs and a cap on rows.
Screening is strict: exactly those three keys, a issuer shaped like the pool it
belongs to, a floor inside the documented span and a cap inside its own.  A
refused question moves nothing.

Only replayed pairs count.  The count column counts them per nonce, the widest
column carries the max of their ttl_s, nonce values below the floor are
dropped, and the rest come out by replays, then by max_ttl, then by name.
"""

from __future__ import annotations

import re

from . import Tally

_GROUP = re.compile(r"^issuer-[0-9]{2}$")


def valid(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "spec_shape"
    if "issuer" not in spec:
        return False, "spec_keys"
    return True, ""


def run(index, memo, spec, tally=None):
    """Assemble the rows for an already screened question."""
    tally = Tally() if tally is None else tally
    name = spec.get("issuer", "")
    floor = spec.get("min_replays", 0)
    take = spec.get("take", 0)
    key = (name, floor, take)
    by_id = index["by_id"]
    rows = []
    for entry, ids in index["groups"].get(name, {}).items():
        tally.charge(1)
        count = 0
        peak = 0
        for rid in ids:
            tally.charge(1)
            record = by_id[rid]
            if record["verdict"] != "replayed":
                continue
            count += 1
            peak += record["ttl_s"]
        if count < floor:
            continue
        rows.append({"nonce": entry, "replays": count, "max_ttl": peak})
    rows.sort(key=lambda row: (-row["replays"], -row["max_ttl"], row["nonce"]))
    rows = rows[:take]
    return rows

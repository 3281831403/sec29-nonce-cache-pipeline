"""Question screening and row assembly.

A question names one issuer, a floor on replayed pairs and a cap on rows.
Screening is strict: exactly those three keys, an issuer shaped like the pool it
belongs to, a floor inside the documented span and a cap inside its own span.
A refused question moves nothing: it touches neither the memo nor the counters.

Only replayed pairs count.  The count column counts them per nonce, the widest
column carries the max of their ttl_s, nonce values below the floor are
dropped, and the rest come out by replays, then by max_ttl, then by name.
The bounded memo holds assembled answers, so a repeated question is served from
the store and charges nothing.
"""

from __future__ import annotations

import re

from . import Tally

_GROUP = re.compile(r"^issuer-[0-9]{2}$")

_SPEC_KEYS = frozenset(("issuer", "min_replays", "take"))
FLOOR_MIN = 0
FLOOR_MAX = 8
TAKE_MIN = 1
TAKE_MAX = 10


def valid(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "spec_shape"
    if frozenset(spec) != _SPEC_KEYS:
        return False, "spec_keys"
    name = spec["issuer"]
    if not isinstance(name, str) or not _GROUP.match(name):
        return False, "spec_issuer"
    floor = spec["min_replays"]
    if not isinstance(floor, int) or isinstance(floor, bool):
        return False, "spec_floor_type"
    if floor < FLOOR_MIN or floor > FLOOR_MAX:
        return False, "spec_floor"
    take = spec["take"]
    if not isinstance(take, int) or isinstance(take, bool):
        return False, "spec_take_type"
    if take < TAKE_MIN or take > TAKE_MAX:
        return False, "spec_take"
    return True, ""


def run(index, memo, spec, tally=None):
    """Assemble the rows for an already screened question."""
    tally = Tally() if tally is None else tally
    name = spec["issuer"]
    floor = spec["min_replays"]
    take = spec["take"]
    key = (name, floor, take)

    cached = memo.take(key)
    if cached is not None:
        return cached

    rows = []
    for entry, aggregate in index["slots"].get(name, {}).items():
        tally.charge(1)
        count, peak = aggregate
        if count < floor:
            continue
        rows.append({"nonce": entry, "replays": count, "max_ttl": peak})
    rows.sort(key=lambda row: (-row["replays"], -row["max_ttl"], row["nonce"]))
    rows = rows[:take]
    memo.hold(key, rows)
    return rows

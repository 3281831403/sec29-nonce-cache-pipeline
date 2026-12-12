"""Table of admitted records.

A question starts at one issuer, so the table keeps that issuer's nonce values
and, under each one, the ids that arrived for it together with the replay
aggregate the question stage reads (replay count and the longest lifetime).
The packed form is a flat row list plus the per-issuer nonce lists, and its
bytes are a function of the batch alone: no clock, no environment field.
"""

from __future__ import annotations

import json

from . import Tally, VERDICTS

_MAGIC = "NC5"


def _organize(records, tally=None):
    """Group every admitted record by issuer then by nonce, with aggregates."""
    groups = {}
    slots = {}
    for record in records:
        if tally is not None:
            tally.charge(1)
        name = record["issuer"]
        issuer_groups = groups.setdefault(name, {})
        issuer_slots = slots.setdefault(name, {})
        ids = issuer_groups.get(record["nonce"])
        if ids is None:
            ids = []
            issuer_groups[record["nonce"]] = ids
            issuer_slots[record["nonce"]] = [0, 0]
        ids.append(record["id"])
        if record["verdict"] == "replayed":
            if tally is not None:
                tally.charge(1)
            aggregate = issuer_slots[record["nonce"]]
            aggregate[0] += 1
            if record["ttl_s"] > aggregate[1]:
                aggregate[1] = record["ttl_s"]
    keys = sorted(groups)
    return groups, slots, keys


def build(records, tally=None):
    """Group admitted records by issuer, then by nonce."""
    tally = Tally() if tally is None else tally
    groups, slots, keys = _organize(records, tally)
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "slots": slots,
        "keys": keys,
    }


def serialize(index, tally=None):
    """Write the table out as bytes.

    The bytes depend on the batch alone, so repacking the same table yields a
    byte identical payload, including the trailing bytes.
    """
    tally = Tally() if tally is None else tally
    names = index["keys"]
    slot = {name: position for position, name in enumerate(names)}
    rows = []
    for record in index["records"]:
        tally.charge(1)
        rows.append(
            [
                record["id"],
                slot[record["issuer"]],
                record["nonce"],
                record["ttl_s"],
                VERDICTS.index(record["verdict"]),
            ]
        )
    payload = {
        "m": _MAGIC,
        "s": names,
        "r": rows,
        "g": {
            name: {
                entry: list(index["groups"][name][entry])
                for entry in sorted(index["groups"][name])
            }
            for name in names
        },
    }
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild a table from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown table payload")
    names = list(payload["s"])
    records = []
    for rid, name_slot, entry, metric, flag_slot in payload["r"]:
        records.append(
            {
                "id": int(rid),
                "issuer": names[name_slot],
                "nonce": entry,
                "ttl_s": int(metric),
                "verdict": VERDICTS[flag_slot],
            }
        )
    groups = {}
    for name, group in payload["g"].items():
        groups[name] = {entry: [int(rid) for rid in ids] for entry, ids in group.items()}
    _, slots, keys = _organize(records)
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "slots": slots,
        "keys": keys,
    }

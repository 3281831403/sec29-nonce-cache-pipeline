"""Public checks for sec29-nonce-cache-pipeline.

The batch is generated deterministically, so a failure is reproducible.  These
checks pin what a batch reports about itself, what a row looks like, how the
floor trims a row list, and that a broken line never reaches the table.
"""

from __future__ import annotations

import json
import random
import re

from ncc import VERDICTS, pipeline

SEED = 81
CORPUS = 320
BAD = 24
QUERIES = 30
CAPACITY = 6

LARGE_CORPUS = 3200
LARGE_BAD = 240
LARGE_QUERIES = 300

ACCEPTED = CORPUS - BAD
LARGE_ACCEPTED = LARGE_CORPUS - LARGE_BAD

GROUPS = (
    "issuer-01",
    "issuer-02",
    "issuer-03",
    "issuer-04",
    "issuer-05",
    "issuer-06",
    "issuer-07",
    "issuer-08",
    "issuer-09",
    "issuer-10",
    "issuer-11",
    "issuer-12",
)
ITEMS = (
    "n:7f3a2c",
    "n:1b9e04",
    "n:c4d5e6",
    "n:2a7f10",
    "n:9d0c33",
    "n:6e5b21",
    "n:aa1077",
    "n:3c8d9e",
)
FLOORS = (0, 1, 2, 4, 6)
TAKES = (1, 2, 3, 4, 6)
CAPACITIES = (0, 1, 2, 6)

EXPECTED_FIELDS = {
    "accepted",
    "rejected",
    "reject_reasons",
    "records",
    "issuers",
    "requests",
    "served",
    "store_hits",
    "store_misses",
    "busiest_issuers",
    "version",
}

_GROUP_RE = re.compile(r"^issuer-[0-9]{2}$")
_ITEM_RE = re.compile(r"^n:[0-9a-f]{6}$")


def bad_lines():
    """24 broken lines, spread over the five refusal codes."""
    return [
        "issuer-01\tn:7f3a2c\t1",
        "issuer-01\tn:7f3a2c\t1\treplayed\textra",
        "",
        "   ",
        "ISSUER-01\tn:7f3a2c\t1\treplayed",
        "issuer-0\tn:7f3a2c\t1\treplayed",
        "issuer_01\tn:7f3a2c\t1\treplayed",
        "runner\tn:7f3a2c\t1\treplayed",
        "issuer-01\t:7f3a2c\t1\treplayed",
        "issuer-01\tN:7F3A2C\t1\treplayed",
        "issuer-01\tn:7f3a2c!\t1\treplayed",
        "issuer-01\t\t1\treplayed",
        "issuer-01\tn:7f3a2c\t\treplayed",
        "issuer-01\tn:7f3a2c\t0\treplayed",
        "issuer-01\tn:7f3a2c\t241\treplayed",
        "issuer-01\tn:7f3a2c\tx\treplayed",
        "issuer-01\tn:7f3a2c\t-3\treplayed",
        "issuer-01\tn:7f3a2c\t1\tREPLAYED",
        "issuer-01\tn:7f3a2c\t1\tdirty",
        "issuer-01\tn:7f3a2c\t1\t",
        "issuer-01\tn:7f3a2c\t1",
        "issuer-01\tn:7f3a2c\t1\treplayed\textra",
        "",
        "   ",
    ]


def malformed_24():
    """Twenty four broken lines spread over the five refusal codes."""
    return [
        "issuer-02\tn:1b9e04\t1",
        "issuer-02\tn:1b9e04\t1\tfresh\textra",
        "",
        "  ",
        "ISSUER-02\tn:1b9e04\t1\tfresh",
        "issuer-0\tn:1b9e04\t1\tfresh",
        "issuer_02\tn:1b9e04\t1\tfresh",
        "*\tn:1b9e04\t1\tfresh",
        "issuer-02\t:1b9e04\t1\tfresh",
        "issuer-02\tN:1B9E04\t1\tfresh",
        "issuer-02\tn:1b9e04!\t1\tfresh",
        "issuer-02\t\t1\tfresh",
        "issuer-02\tn:1b9e04\t\tfresh",
        "issuer-02\tn:1b9e04\t0\tfresh",
        "issuer-02\tn:1b9e04\t241\tfresh",
        "issuer-02\tn:1b9e04\tx\tfresh",
        "issuer-02\tn:1b9e04\t-3\tfresh",
        "issuer-02\tn:1b9e04\t 12\tfresh",
        "issuer-02\tn:1b9e04\t1\tFRESH",
        "issuer-02\tn:1b9e04\t1\tstale",
        "issuer-02\tn:1b9e04\t1\t",
        "issuer-02\tn:1b9e04\t+12\tfresh",
        "iss\tn:1b9e04\t1\tfresh",
        "issuer-02\tn:1b9e04/x\t1\tfresh",
    ]

def make_lines(seed, n):
    """Deterministic batch: one line per issuer first, then a seeded spread."""
    rng = random.Random(seed)
    out = []
    for position in range(n):
        if position < len(GROUPS):
            name = GROUPS[position]
        else:
            name = rng.choice(GROUPS)
        entry = rng.choice(ITEMS)
        flag = "replayed" if rng.random() < 0.55 else "fresh"
        out.append("\t".join([
            name,
            entry,
            str(rng.randint(1, 240)),
            flag,
        ]))
    return out


def batch_with_rejects(seed, total, bad):
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    broken = bad_lines()
    noisy = [broken[position % len(broken)] for position in range(bad)]
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("\t")
        if len(parts) != 4:
            continue
        name, entry, metric_text, flag = parts
        if not _GROUP_RE.match(name):
            continue
        if not _ITEM_RE.match(entry):
            continue
        if not metric_text.isdigit():
            continue
        metric = int(metric_text)
        if metric < 1 or metric > 240:
            continue
        if flag not in VERDICTS:
            continue
        records.append(
            {
                "id": len(records),
                "issuer": name,
                "nonce": entry,
                "ttl_s": metric,
                "verdict": flag,
            }
        )
    return records


def reference_rows(records, spec):
    """Independent answer to one question, from records only."""
    groups = {}
    for record in records:
        if record["issuer"] != spec["issuer"]:
            continue
        slot = groups.setdefault(record["nonce"], {"count": 0, "peak": 0})
        if record["verdict"] != "replayed":
            continue
        slot["count"] += 1
        if record["ttl_s"] > slot["peak"]:
            slot["peak"] = record["ttl_s"]

    rows = [
        {"nonce": entry, "replays": slot["count"], "max_ttl": slot["peak"]}
        for entry, slot in groups.items()
        if slot["count"] >= spec["min_replays"]
    ]
    rows.sort(key=lambda row: (-row["replays"], -row["max_ttl"], row["nonce"]))
    return rows[: spec["take"]]


def spec_at(name, floor, take):
    return {"issuer": name, "min_replays": floor, "take": take}


def make_specs(seed, n, take=None):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        out.append(spec_at(rng.choice(GROUPS), rng.choice(FLOORS),
                           take if take is not None else rng.choice(TAKES)))
    return out


def f1(got, want):
    got_items = {row["nonce"] for row in got}
    want_items = {row["nonce"] for row in want}
    if not want_items:
        return 1.0 if not got_items else 0.0
    if not got_items:
        return 0.0
    common = len(got_items & want_items)
    if not common:
        return 0.0
    precision = common / len(got_items)
    recall = common / len(want_items)
    return 2 * precision * recall / (precision + recall)


BAD_SPECS = [
    "not a question",
    None,
    9,
    {},
    {"issuer": GROUPS[0], "min_replays": 1},
    {"issuer": GROUPS[0], "min_replays": 1, "take": 3, "nonce": 1},
    {"issuer": "", "min_replays": 1, "take": 3},
    {"nonce": GROUPS[0], "min_replays": 1, "take": 3},
    {"issuer": GROUPS[0].upper(), "min_replays": 1, "take": 3},
    {"issuer": GROUPS[0], "min_replays": -1, "take": 3},
    {"issuer": GROUPS[0], "min_replays": 9, "take": 3},
    {"issuer": GROUPS[0], "min_replays": 1, "take": 0},
    {"issuer": GROUPS[0], "min_replays": 1, "take": 11},
    {"issuer": GROUPS[0], "min_replays": True, "take": 3},
]


def test_batch_counts_taken_and_refused_lines():
    lines = make_lines(SEED + 21, 48) + bad_lines()
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert report["accepted"] == 48
    assert report["rejected"] == BAD
    assert report["records"] == 48
    assert sum(report["reject_reasons"].values()) == BAD


def test_row_shape_and_ranking():
    lines = make_lines(SEED + 22, 240)
    reference = parse_reference(lines)
    state = pipeline.open_batch(lines)
    spec = spec_at(GROUPS[0], 1, 5)
    answer = pipeline.ask(state, spec)
    assert answer["ok"] is True
    rows = answer["rows"]
    assert isinstance(rows, list)
    assert rows
    assert len(rows) <= 5
    for row in rows:
        assert set(row) == {"nonce", "replays", "max_ttl"}
        assert isinstance(row["replays"], int) and not isinstance(row["replays"], bool)
        assert isinstance(row["max_ttl"], int)
        assert row["replays"] >= 1
    assert [(row["nonce"], row["replays"], row["max_ttl"]) for row in rows] == [
        (row["nonce"], row["replays"], row["max_ttl"]) for row in reference_rows(reference, spec)
    ]
    order = [(-row["replays"], -row["max_ttl"], row["nonce"]) for row in rows]
    assert order == sorted(order)


def test_floor_narrows_the_row_list():
    lines = make_lines(SEED + 23, 200)
    reference = parse_reference(lines)
    state = pipeline.open_batch(lines)
    for floor in FLOORS:
        spec = spec_at(GROUPS[1], floor, 10)
        got = pipeline.ask(state, spec)["rows"]
        assert got == reference_rows(reference, spec), floor
        assert all(row["replays"] >= floor for row in got), floor


def test_refused_lines_stay_out_of_the_table():
    good = make_lines(SEED + 24, 32)
    lines = good[:16] + bad_lines() + good[16:]
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert report["accepted"] == 32
    assert report["rejected"] == BAD
    assert report["records"] == 32
    assert len(state["index"]["records"]) == 32


def test_summary_columns():
    lines = make_lines(SEED + 25, 64)
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "1"
    assert report["accepted"] == 64
    assert isinstance(report["busiest_issuers"], list)
    assert len(report["busiest_issuers"]) <= 3
    assert json.loads(pipeline.text(state)) == report

"""Print every counted target beside its limit for this repository.

Usage, from the repository root::

    python tools/bench.py
    python tools/bench.py --json

The batch is generated here, so a reading moves only when the implementation
moves.  One line per target: value, comparison, limit, verdict.  The last line
repeats the readings as JSON; ``--json`` prints only that line.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ncc import VERDICTS, Tally, cache, index, pipeline, query  # noqa: E402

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


def readings():
    out = []
    lines = batch_with_rejects(SEED + 1, CORPUS, BAD)
    reference = parse_reference(lines)

    tally = Tally()
    state = pipeline.open_batch(lines, capacity=CAPACITY, tally=tally)
    out.append(("intake units", tally.units, "<=", 1580))
    report = pipeline.summary(state)
    out.append(("accepted lines", report["accepted"], "==", ACCEPTED))
    out.append(("rejected lines", report["rejected"], "==", BAD))
    out.append(("summary keys", len(report), "==", len(EXPECTED_FIELDS)))
    data = index.serialize(state["index"])
    out.append(("payload bytes", len(data), "<=", 10323))
    out.append(("same payload", 1 if index.serialize(state["index"]) == data else 0, "==", 1))

    asked = pipeline.open_batch(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(SEED + 2, QUERIES):
        scores.append(f1(pipeline.ask(asked, spec)["rows"], reference_rows(reference, spec)))
    out.append(("mean overlap", round(sum(scores) / len(scores), 4), ">=", 0.95))
    out.append(("question units", asked["tally"].units, "<=", 982))

    tight = pipeline.open_batch(lines, capacity=CAPACITY)
    tight_scores = []
    for spec in make_specs(SEED + 3, QUERIES, take=1):
        tight_scores.append(f1(pipeline.ask(tight, spec)["rows"], reference_rows(reference, spec)))
    out.append(("take1 units", tight["tally"].units, "<=", 829))
    out.append(("take1 overlap", round(sum(tight_scores) / len(tight_scores), 4), ">=", 0.95))

    warm = pipeline.open_batch(lines, capacity=CAPACITY)
    warm_specs = [spec_at(GROUPS[position % 3], FLOORS[position % len(FLOORS)], 5)
                  for position in range(max(1, CAPACITY - 1))]
    before = warm["tally"].units
    first = [pipeline.ask(warm, spec)["rows"] for spec in warm_specs]
    first_cost = warm["tally"].units - before
    before = warm["tally"].units
    second = [pipeline.ask(warm, spec)["rows"] for spec in warm_specs]
    second_cost = warm["tally"].units - before
    out.append(("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3),
                "<=", 0.05))
    wrong = sum(
        1 for spec, rows in zip(warm_specs, second)
        if rows != reference_rows(reference, spec)
    )
    out.append(("warm mismatch", wrong + (0 if first == second else 1), "==", 0))

    large_lines = batch_with_rejects(SEED + 4, LARGE_CORPUS, LARGE_BAD)
    large_reference = parse_reference(large_lines)
    large = pipeline.open_batch(large_lines, capacity=CAPACITY)
    large_scores = []
    for spec in make_specs(SEED + 5, LARGE_QUERIES):
        large_scores.append(
            f1(pipeline.ask(large, spec)["rows"], reference_rows(large_reference, spec))
        )
    out.append(("tenfold overlap", round(sum(large_scores) / len(large_scores), 4), ">=", 0.95))
    out.append(("tenfold units", large["tally"].units, "<=", 78653))

    memory_lines = batch_with_rejects(SEED + 6, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    memory_state = pipeline.open_batch(memory_lines, capacity=CAPACITY)
    for spec in make_specs(SEED + 7, 100):
        pipeline.ask(memory_state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    out.append(("tenfold peak", peak, "<=", 1442693))

    faulty = pipeline.open_batch(bad_lines())
    out.append(("faulty refused", pipeline.summary(faulty)["rejected"], "==", BAD))

    probe = pipeline.open_batch(make_lines(SEED + 8, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            answer = pipeline.ask(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    out.append(("invalid accepted", leaked, "==", 0))

    one = pipeline.open_batch(make_lines(SEED + 9, CORPUS), capacity=CAPACITY)
    two = pipeline.open_batch(make_lines(SEED + 9, CORPUS), capacity=CAPACITY)
    out.append(("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0, "==", 1))

    restored = index.deserialize(data)
    mismatch = 0
    for spec in make_specs(SEED + 10, 6):
        if query.run(restored, cache.Memo(4), spec) != reference_rows(reference, spec):
            mismatch += 1
    out.append(("roundtrip mismatch", mismatch, "==", 0))
    return out


def main():
    wanted = "--json" in sys.argv[1:]
    try:
        measured = readings()
    except Exception as exc:  # pragma: no cover - a shipped build may raise
        print("measurement failed: %r" % (exc,))
        return 1
    metrics = {}
    failures = 0
    if not wanted:
        print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        if not wanted:
            print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                             "PASS" if ok else "FAIL"))
    if not wanted:
        print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Narrative acceptance checks beyond the public tests and bench."""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ncc import Tally, cache, index, pipeline, query  # noqa: E402

SEED = 81
GROUPS = tuple("issuer-%02d" % i for i in range(1, 13))
ITEMS = ("n:7f3a2c", "n:1b9e04", "n:c4d5e6", "n:2a7f10",
         "n:9d0c33", "n:6e5b21", "n:aa1077", "n:3c8d9e")
FLOORS = (0, 1, 2, 4, 6)
TAKES = (1, 2, 3, 4, 6)
KNOWN_REASONS = {"bad_shape", "bad_issuer", "bad_nonce", "bad_ttl_s", "bad_verdict"}

BAD_SPECS = [
    "not a question", None, 9, {},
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

import importlib.util
spec_mod = importlib.util.spec_from_file_location(
    "pub", Path(__file__).resolve().parents[1] / "tests" / "test_public.py")
pub = importlib.util.module_from_spec(spec_mod)
spec_mod.loader.exec_module(pub)

failures = []


def check(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    if not cond:
        failures.append(name)


# 1. five refusal codes all present in both broken-line sets, no unknown names
for label, broken in (("bad_lines", pub.bad_lines()), ("malformed_24", pub.malformed_24())):
    state = pipeline.open_batch(broken)
    reasons = pipeline.summary(state)["reject_reasons"]
    check("%s: 24 refused, 0 accepted" % label,
          pipeline.summary(state)["rejected"] == 24
          and pipeline.summary(state)["accepted"] == 0)
    check("%s: all five reason codes present" % label, set(reasons) == KNOWN_REASONS)
    check("%s: reason counts sum to 24" % label, sum(reasons.values()) == 24)
    check("%s: no broken line in table" % label, len(state["index"]["records"]) == 0)

# 2. all 14 bad specs refused, no exceptions, no stats movement
probe_lines = pub.make_lines(SEED + 31, 120)
probe = pipeline.open_batch(probe_lines, capacity=6)
before = json.dumps(pipeline.summary(probe), sort_keys=True)
leaked = 0
for bad in BAD_SPECS:
    try:
        answer = pipeline.ask(probe, bad)
        if answer.get("ok"):
            leaked += 1
    except Exception:
        leaked += 1
check("all 14 invalid specs refused (0 leaked)", leaked == 0)
after = json.dumps(pipeline.summary(probe), sort_keys=True)
check("refused questions do not move summary", before == after)
check("refused questions do not fill memo", probe["memo"].stats()["size"] == 0)

# 3. payload identical even with bad questions asked; tail byte-identical
lines = pub.batch_with_rejects(SEED + 1, 320, 24)
st_a = pipeline.open_batch(lines)
st_b = pipeline.open_batch(lines)
for bad in BAD_SPECS:
    pipeline.ask(st_b, bad)
data_a = index.serialize(st_a["index"])
data_b = index.serialize(st_b["index"])
check("payload byte-identical with/without refused questions", data_a == data_b)
repacked = index.serialize(st_a["index"])
check("repack byte-identical incl. tail", repacked == data_a and repacked[-1:] == data_a[-1:])
check("payload <= 10323 bytes", len(data_a) <= 10323)

# 4. roundtrip answers identical for six follow-up questions
restored = index.deserialize(data_a)
reference = pub.parse_reference(lines)
mismatch = 0
for sp in pub.make_specs(SEED + 10, 6):
    if query.run(restored, cache.Memo(4), sp) != pub.reference_rows(reference, sp):
        mismatch += 1
check("roundtrip six questions identical", mismatch == 0)

# 5. cache capacities 0/1/2/6: order independence, stock never over capacity
rng = random.Random(SEED + 40)
specs = [pub.spec_at(rng.choice(GROUPS), rng.choice(FLOORS), rng.choice(TAKES))
         for _ in range(24)]
for cap in (0, 1, 2, 6):
    s1 = pipeline.open_batch(lines, capacity=cap)
    s2 = pipeline.open_batch(lines, capacity=cap)
    r1 = [pipeline.ask(s1, sp)["rows"] for sp in specs]
    shuffled = specs[:]
    random.Random(7).shuffle(shuffled)
    r2 = [pipeline.ask(s2, sp)["rows"] for sp in shuffled]
    r2_by_key = {json.dumps(sp, sort_keys=True): rows for sp, rows in zip(shuffled, r2)}
    same = all(rows == r2_by_key[json.dumps(sp, sort_keys=True)]
               for sp, rows in zip(specs, r1))
    over = s1["memo"].stats()["size"] > cap
    check("cap=%d order-independent rows, stock<=cap" % cap, same and not over)

# 6. caller mutation of returned list cannot steer later answers
s = pipeline.open_batch(lines, capacity=6)
sp = pub.spec_at(GROUPS[0], 1, 6)
first = pipeline.ask(s, sp)["rows"]
snapshot = [dict(r) for r in first]
first.append({"nonce": "n:zzzzzz", "replays": 99, "max_ttl": 999})
if first:
    first[0]["replays"] = -7
again = pipeline.ask(s, sp)["rows"]
check("caller edits do not steer later answer", again == snapshot)

# 7. take=2 answer is the prefix of take=6 answer
for name in GROUPS:
    full = pipeline.ask(pipeline.open_batch(lines),
                        pub.spec_at(name, 0, 6))["rows"]
    two = pipeline.ask(pipeline.open_batch(lines),
                       pub.spec_at(name, 0, 2))["rows"]
    if two != full[:2]:
        check("take2 is prefix of take6 (%s)" % name, False)
        break
else:
    check("take2 is prefix of take6 for every issuer", True)

# 8. floor=2 keeps only nonces with >=2 replays, excludes ==1
s = pipeline.open_batch(lines)
for name in GROUPS:
    rows = pipeline.ask(s, pub.spec_at(name, 2, 10))["rows"]
    if any(r["replays"] < 2 for r in rows):
        check("floor=2 excludes single-replay nonces (%s)" % name, False)
        break
    ref = pub.reference_rows(reference, pub.spec_at(name, 2, 10))
    if rows != ref:
        check("floor=2 matches reference (%s)" % name, False)
        break
else:
    check("floor=2 keeps exactly >=2 replays, matches reference", True)

# 9. determinism: same batch twice -> identical bytes and text
one = pipeline.open_batch(pub.make_lines(SEED + 9, 320))
two = pipeline.open_batch(pub.make_lines(SEED + 9, 320))
check("deterministic text", pipeline.text(one) == pipeline.text(two))
check("deterministic payload",
      index.serialize(one["index"]) == index.serialize(two["index"]))
check("summary has exactly 11 columns", len(pipeline.summary(one)) == 11)

# 10. large scale row-for-row equality and the five-reason spread at scale
large_lines = pub.batch_with_rejects(SEED + 4, 3200, 240)
large_ref = pub.parse_reference(large_lines)
large = pipeline.open_batch(large_lines)
check("large accepted=2960 rejected=240",
      pipeline.summary(large)["accepted"] == 2960
      and pipeline.summary(large)["rejected"] == 240)
check("large reject reasons all five known",
      set(pipeline.summary(large)["reject_reasons"]) <= KNOWN_REASONS
      and sum(pipeline.summary(large)["reject_reasons"].values()) == 240)
wrong = 0
for sp in pub.make_specs(SEED + 5, 300):
    if pipeline.ask(large, sp)["rows"] != pub.reference_rows(large_ref, sp):
        wrong += 1
check("large: 300 queries row-for-row identical", wrong == 0)

# 11. warm cache: second pass <=5% units, identical rows
warm = pipeline.open_batch(lines, capacity=6)
warm_specs = [pub.spec_at(GROUPS[p % 3], FLOORS[p % len(FLOORS)], 5) for p in range(5)]
first_rows = [pipeline.ask(warm, sp)["rows"] for sp in warm_specs]
c1 = warm["tally"].units
second_rows = [pipeline.ask(warm, sp)["rows"] for sp in warm_specs]
c2 = warm["tally"].units - c1
check("warm second pass <=5% units", c1 == 0 or c2 / c1 <= 0.05)
check("warm rows identical across passes", first_rows == second_rows)

# 12. memo capacity-0 never stores
s0 = pipeline.open_batch(lines, capacity=0)
pipeline.ask(s0, pub.spec_at(GROUPS[0], 1, 3))
pipeline.ask(s0, pub.spec_at(GROUPS[0], 1, 3))
check("capacity 0: zero stock, zero hits",
      s0["memo"].stats()["size"] == 0 and s0["memo"].stats()["hits"] == 0)

print()
if failures:
    print("%d FAILURES: %s" % (len(failures), failures))
    sys.exit(1)
print("ALL NARRATIVE CHECKS PASSED")

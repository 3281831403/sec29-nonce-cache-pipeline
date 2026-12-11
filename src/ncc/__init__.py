"""Nonce replay cache for a token endpoint.  Every issuer presents nonces with a lifetime and the cache decides whether the value is fresh or a replay of something it already saw.

Stages exchange plain dicts; these shapes are the frozen contract:

    Record = {"id": int, "issuer": str, "nonce": str, "ttl_s": int,
              "verdict": str}
    Row    = {"nonce": str, "replays": int, "max_ttl": int}
    Spec   = {"issuer": str, "min_replays": int, "take": int}

One line is one nonce presentation: which issuer sent it, which value arrived, the lifetime it claimed in seconds and whether the value was fresh or replayed.  A row is one value on one issuer: how many replays it produced and the longest lifetime behind them.

Every stage charges abstract work units for what it touches.  A caller may hand
in a :class:`Tally`; without one the stage keeps a throw-away counter.
"""

from __future__ import annotations

__all__ = ["Tally", "VERDICTS", "__version__"]

__version__ = "1"

VERDICTS = ("fresh", "replayed")


class Tally:
    """Counts abstract work units charged by the stages that touch a line."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def charge(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Tally(units=%d)" % self.units

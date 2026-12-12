"""Bounded store for answered row lists.

Keys are the triple a caller asks with.  A stored list never leaves the store by
reference: take and hold both copy, so a caller that edits what it received
cannot steer a later answer.  The oldest key leaves once the store is full, so
the stock never exceeds the capacity the batch was opened with.
"""

from __future__ import annotations

from collections import OrderedDict


def _copy_rows(rows):
    return [dict(row) for row in rows]


class Memo:
    """A bounded store for assembled answers."""

    def __init__(self, capacity=4):
        self.capacity = int(capacity)
        self._items = OrderedDict()
        self.hits = 0
        self.misses = 0

    def take(self, key):
        if key in self._items:
            self.hits += 1
            self._items.move_to_end(key)
            return _copy_rows(self._items[key])
        self.misses += 1
        return None

    def hold(self, key, rows):
        if self.capacity <= 0:
            return
        held = _copy_rows(rows)
        if key in self._items:
            self._items.move_to_end(key)
        self._items[key] = held
        while len(self._items) > self.capacity:
            self._items.popitem(last=False)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._items)}

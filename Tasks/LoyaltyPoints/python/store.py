"""In-memory stand-in for a document store such as Firestore.

Documents live at paths like "orders/o1" and are plain dicts. Every call is
atomic on its own. `transaction()` makes a group of reads and writes atomic:
writes are buffered and applied together on exit, or dropped if the block
raises.

`Increment(n)` inside an `update` adds n to the field atomically, like
Firestore's `FieldValue.increment`. The read-modify-write happens inside the
store, so two concurrent increments never lose an update.

Reads return copies, so callers cannot change stored state by mutating
what they got back.
"""

from __future__ import annotations

import copy
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

Doc = dict[str, Any]


@dataclass(frozen=True)
class Increment:
    """Field transform: add `by` to the current value (missing counts as 0)."""

    by: int


def _apply_update(doc: Doc, fields: Doc) -> Doc:
    new = dict(doc)
    for k, v in fields.items():
        new[k] = new.get(k, 0) + v.by if isinstance(v, Increment) else v
    return new


class NotFound(KeyError):
    pass


class Store:
    def __init__(self) -> None:
        self._docs: dict[str, Doc] = {}
        self._lock = threading.RLock()

    # -- single calls, each atomic ------------------------------------------

    def get(self, path: str) -> Doc | None:
        with self._lock:
            doc = self._docs.get(path)
            return copy.deepcopy(doc) if doc is not None else None

    def set(self, path: str, doc: Doc) -> None:
        with self._lock:
            self._docs[path] = copy.deepcopy(doc)

    def update(self, path: str, fields: Doc) -> None:
        """Merge `fields` into an existing document. Raises NotFound if absent."""
        with self._lock:
            if path not in self._docs:
                raise NotFound(path)
            self._docs[path] = _apply_update(self._docs[path], copy.deepcopy(fields))

    # -- transactions --------------------------------------------------------

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        """Serializable: holds the store lock for the whole block."""
        with self._lock:
            txn = Transaction(self)
            yield txn
            txn._commit()


class Transaction:
    """Reads see the store as of the transaction plus this transaction's own writes."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._writes: dict[str, Doc] = {}

    def get(self, path: str) -> Doc | None:
        if path in self._writes:
            return copy.deepcopy(self._writes[path])
        return self._store.get(path)

    def set(self, path: str, doc: Doc) -> None:
        self._writes[path] = copy.deepcopy(doc)

    def update(self, path: str, fields: Doc) -> None:
        current = self.get(path)
        if current is None:
            raise NotFound(path)
        self._writes[path] = _apply_update(current, copy.deepcopy(fields))

    def _commit(self) -> None:
        for path, doc in self._writes.items():
            self._store._docs[path] = doc

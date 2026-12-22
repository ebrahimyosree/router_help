"""Shared headers container preserving order and duplicates.

A case-insensitive multi-value container that preserves wire order, which
matters for embedded servers that emit duplicate headers.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator


class Headers:
    def __init__(self, items: Iterable[tuple[str, str]] | None = None) -> None:
        self._items: list[tuple[str, str]] = []
        if items:
            for name, value in items:
                self.add(name, value)

    def add(self, name: str, value: str) -> None:
        self._items.append((str(name), str(value)))

    def set(self, name: str, value: str) -> None:
        lower = name.lower()
        first = None
        kept: list[tuple[str, str]] = []
        for key, val in self._items:
            if key.lower() == lower:
                if first is None:
                    first = len(kept)
                continue
            kept.append((key, val))
        if first is None:
            kept.append((name, value))
        else:
            kept.insert(first, (name, value))
        self._items = kept

    def get(self, name: str, default: str | None = None) -> str | None:
        lower = name.lower()
        for key, value in self._items:
            if key.lower() == lower:
                return value
        return default

    def get_all(self, name: str) -> list[str]:
        lower = name.lower()
        return [value for key, value in self._items if key.lower() == lower]

    def values(self, name: str) -> list[str]:
        return self.get_all(name)

    def has(self, name: str) -> bool:
        return self.get(name) is not None

    def items(self) -> list[tuple[str, str]]:
        return list(self._items)

    def raw_items(self) -> Iterator[tuple[str, str]]:
        return iter(self._items)

    def __iter__(self) -> Iterator[tuple[str, str]]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and self.has(name)

    def copy(self) -> Headers:
        return Headers(self._items)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Headers({self._items!r})"

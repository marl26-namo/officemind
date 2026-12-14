"""The piece registry: which pieces exist, found without a list to maintain.

Each module in ``app/pieces/library/`` declares a ``PIECES`` tuple. The registry
imports them all, so a new app is one file. Pieces can also be added at run
time with :meth:`PieceRegistry.register`.

Plain Python, no Qt.
"""
from __future__ import annotations

import importlib
import pkgutil

from .core import Piece


class PieceRegistry:
    def __init__(self):
        self._items: dict[str, Piece] = {}

    def register(self, piece) -> Piece:
        key = str(getattr(piece, "key", "") or "").strip()
        if not key:
            raise ValueError("A piece needs a key.")
        if not getattr(piece, "name", ""):
            raise ValueError(f"The piece '{key}' needs a name.")
        self._items[key] = piece
        return piece

    def unregister(self, key: str) -> None:
        self._items.pop(str(key), None)

    def get(self, key: str) -> Piece | None:
        return self._items.get(str(key))

    def all(self) -> list[Piece]:
        return [self._items[k] for k in sorted(self._items)]

    def keys(self) -> list[str]:
        return sorted(self._items)

    def known(self, key: str) -> bool:
        return str(key) in self._items

    def discover(self, package: str = "") -> "PieceRegistry":
        """Import every module of a package and register its ``PIECES``."""
        package = package or f"{__package__}.library"
        module = importlib.import_module(package)
        for info in pkgutil.iter_modules(module.__path__):
            loaded = importlib.import_module(f"{package}.{info.name}")
            for piece in getattr(loaded, "PIECES", ()):
                self.register(piece)
        return self

    def __len__(self) -> int:
        return len(self._items)


_DEFAULT: PieceRegistry | None = None


def default_piece_registry() -> PieceRegistry:
    """Every piece that ships with OfficeMind."""
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = PieceRegistry().discover()
    return _DEFAULT


__all__ = ["PieceRegistry", "default_piece_registry"]

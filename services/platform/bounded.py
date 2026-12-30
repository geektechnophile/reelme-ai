"""Compatibility shim — implementation lives in :mod:`reliability_kit.bounded`."""

from reliability_kit.bounded import (
    BoundedDict,
    BoundedList,
    BoundedSet,
    K,
    TtlMap,
    V,
)

__all__ = [
    "BoundedDict",
    "BoundedList",
    "BoundedSet",
    "K",
    "TtlMap",
    "V",
]

"""Domain errors for the Dictionary & Tag Center."""
from __future__ import annotations


class TaxonomyError(Exception):
    """Base class for taxonomy domain errors."""


class DepthLimitExceeded(TaxonomyError):
    """A tag insert or reparent would exceed the dictionary's max_depth."""


class InvalidReparent(TaxonomyError):
    """A tag cannot be moved under one of its own descendants."""


class DictMaxDepthShrinkError(TaxonomyError):
    """max_depth cannot be lowered below the deepest existing level of the tree."""

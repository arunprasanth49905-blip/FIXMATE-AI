from __future__ import annotations
from typing import TYPE_CHECKING
from . import core, helpers
from .helpers import format_item as fmt, flex_fn
from pkg.core import Box, factorial
from .dyn import dynamic_attr
if TYPE_CHECKING:
    from .nonexistent_types import FakeType
try:
    from .optional_mod import opt_val
except ImportError:
    opt_val = None

def run_app(_hint: FakeType | None = None) -> str:
    b = Box('ok', count=2)
    n = factorial(4)
    _ = (core, helpers, flex_fn(1, 2, a=3), dynamic_attr, opt_val, b.label, n)
    return fmt('x', upper=True)

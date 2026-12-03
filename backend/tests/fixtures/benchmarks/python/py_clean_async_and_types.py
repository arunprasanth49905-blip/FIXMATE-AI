from __future__ import annotations
import json
from typing import List

__all__ = ['MyModel', 'load_items']

class MyModel:
    def render(self, items: 'List[str]') -> str:
        return json.dumps([item.strip() for item in items if item])

async def load_items(path: str) -> list[str]:
    _unused_debug = 'ignored'
    return [path]

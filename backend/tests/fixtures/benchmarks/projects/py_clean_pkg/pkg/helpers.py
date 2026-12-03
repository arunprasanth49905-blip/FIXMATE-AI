def format_item(name: str, prefix: str = 'item', *, upper: bool = False) -> str:
    val = f'{prefix}:{name}'
    return val.upper() if upper else val

def flex_fn(*args: object, **kwargs: object) -> int:
    return len(args) + len(kwargs)

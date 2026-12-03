from .b import helper_b

def compute(flag: bool) -> int:
    out = value + 1
    value = 10 if flag else 20
    return out + helper_b()

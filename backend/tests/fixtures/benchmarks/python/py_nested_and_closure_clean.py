from contextlib import ExitStack

GLOBAL_COUNT = 0

def outer(start: int) -> int:
    total = start
    def inner(step: int) -> int:
        nonlocal total
        global GLOBAL_COUNT
        total += step
        GLOBAL_COUNT += 1
        return total
    return inner(2)

def read_two(p1: str, p2: str) -> list[str]:
    with ExitStack() as stack:
        f1 = stack.enter_context(open(p1, encoding='utf-8'))
        f2 = stack.enter_context(open(p2, encoding='utf-8'))
        return [f1.read(), f2.read()]

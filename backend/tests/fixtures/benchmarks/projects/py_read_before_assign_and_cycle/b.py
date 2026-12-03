from .a import compute

def helper_b() -> int:
    return call_a()

def call_a() -> int:
    return compute(True)

class Box:
    def __init__(self, label: str, count: int = 1) -> None:
        self.label = label
        self.count = count

def factorial(n: int) -> int:
    if n <= 1:
        return 1
    return n * factorial(n - 1)

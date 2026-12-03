def risky(flag: bool) -> int:
    try:
        if flag:
            return 1
        return 2
    finally:
        return 0

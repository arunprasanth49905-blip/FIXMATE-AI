def append_item(item: int, bucket: list[int] = []) -> list[int]:
    try:
        bucket.append(item)
    except:
        return bucket
    try:
        int('abc')
    except ValueError:
        pass
    return bucket

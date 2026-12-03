def check_value(val: object, path: str) -> str:
    if val == None:
        return 'none'
    if val is 'ok':
        return 'ok'
    f = open(path, encoding='utf-8')
    return f.read()

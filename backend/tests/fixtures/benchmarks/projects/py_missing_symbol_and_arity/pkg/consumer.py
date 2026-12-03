from .helpers import greet, missing_helper

def use_them() -> str:
    a = greet()
    b = greet('alice', 'hello', 'extra')
    c = greet('bob', unknown_kw=1)
    d = greet('carol', name='dup')
    return f'{a}{b}{c}{d}{missing_helper}'

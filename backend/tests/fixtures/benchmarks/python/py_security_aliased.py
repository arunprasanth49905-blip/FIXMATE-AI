import pickle as p
from subprocess import run

def run_aliased(data: bytes, cmd: str) -> object:
    obj = p.loads(data)
    run(cmd, shell=True)
    return obj

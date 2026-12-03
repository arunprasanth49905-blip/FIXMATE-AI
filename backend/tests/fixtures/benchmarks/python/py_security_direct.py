import pickle
import subprocess

def run_unsafe(data: bytes, cmd: str) -> object:
    val = eval('1 + 2')
    obj = pickle.loads(data)
    subprocess.run(cmd, shell=True)
    return (val, obj)

"""Module doc: avoid eval('1') and pickle.loads(x) or bare except: pass."""

def safe_note() -> str:
    # Do not use eval('x') or subprocess.run(..., shell=True)
    msg = 'except: pass and open("x") in a string literal'
    return msg

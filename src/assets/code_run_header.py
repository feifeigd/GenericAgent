
import os
import subprocess
import sys
from os import path

sys.path.append(path.join(path.dirname(path.abspath(__file__)), '..', 'memory'))
_r = subprocess.run

def _d(b: bytes | str | None):
    if not b:
        return ''
    if isinstance(b, str):
        return b
    
    try:
        return b.decode()
    except:
        return b.decode('gbk', 'replace')

def _run(*a, **k):
    '''
    @return 子进程实例
    '''
    t = k.pop('text', 0) | k.pop('universal_newlines', 0)
    enc = k.pop('encoding', None)
    k.pop('errors', None)
    if enc:
        t = 1
    if t and isinstance(k.get('input'), str):
        k['input'] = k['input'].encode()
    # 启动子进程
    r = _r(*a, **k)
    if t:
        if r.stdout is not None:
            r.stdout = _d(r.stdout)
        if r.stdout is not None:
            r.stderr = _d(r.stderr)
    return r

# hook 
subprocess.run = _run

_Pi = subprocess.Popen.__init__
def _pinit(self, *a, **k):
    if os.name == 'nt':
        k['creationflags'] = k.get('creationflags', 0) | 0x08000000
    _Pi(self, *a, **k)

subprocess.Popen.__init__ = _pinit

sys.excepthook = lambda t, v, tb: (sys.__excepthook__(t, v, tb), print("\n[Agent Hint] NO GUESSING! You MUST probe first. If missing common package, pip.")) if issubclass(t, (ImportError, AttributeError)) else sys.__excepthook__(t, v, tb)

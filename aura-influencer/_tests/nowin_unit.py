"""nowin: Windows'ta Popen'a varsayilan CREATE_NO_WINDOW ekler; DETACHED_PROCESS'e ve Linux'a dokunmaz."""
import importlib, os, subprocess, sys
sys.path.insert(0, os.path.join(os.getcwd(), "_studio"))
res = []
def ck(n, ok, d=""): res.append((n, bool(ok), str(d)[:200]))
seen = {}
class FakeP:
    def __init__(self, *a, **kw): seen["kw"] = kw
real_os_name = os.name
orig_popen = subprocess.Popen
subprocess.Popen = FakeP
os.name = "nt"
try:
    import nowin
    nowin._DONE = False
    nowin.install()
    subprocess.Popen(["x"]); k1 = dict(seen["kw"])
    subprocess.Popen(["x"], creationflags=0x200); k2 = dict(seen["kw"])
    subprocess.Popen(["x"], creationflags=0x200 | 0x8); k3 = dict(seen["kw"])
finally:
    os.name = real_os_name
    subprocess.Popen = orig_popen
ck("varsayilan: CREATE_NO_WINDOW eklenir", k1.get("creationflags") == 0x08000000, k1)
ck("mevcut bayraklar korunur + eklenir", k2.get("creationflags") == 0x200 | 0x08000000, k2)
ck("DETACHED_PROCESS verilirse dokunulmaz", k3.get("creationflags") == 0x200 | 0x8, k3)
bad = [n for n, ok, d in res if not ok]
for n, ok, d in res: print(("OK  " if ok else "FAIL"), n, "" if ok else d)
import json; print(json.dumps({"total": len(res), "bad": bad})); sys.exit(1 if bad else 0)

# Elle calistirilir (playwright gerekir): sohbet/taslak alani 6 sn icinde 0 yeniden cizim yapmali (titreme regresyonu).
import importlib.util as u, os, sys, threading, subprocess, json
os.chdir("/home/user/ibrhm-app/aura-influencer"); sys.path.insert(0, "_studio")
s = u.spec_from_file_location("aura_studio", "aura_studio.py"); m = u.module_from_spec(s); s.loader.exec_module(m)
import growth
d = [{"id": "a", "title": "Taslak A", "status": "taslak", "en_script": "Is this real? I'm Aura, an AI, in my 3D rebuild, not real footage.", "tr_script": "x", "description": "d", "created": "2026-11-29", "format": "other"}]
m._growth_state = lambda: {"ok": True, "drafts": d}
growth.drafts_list = lambda: d
m._load_day_status = lambda: []
# gecmiste TASLAK KAYDEDILDI iceren sohbet (donguyu tetikleyen durum)
import agent as ag
ag.STATE["events"] = [{"id": 1, "t": "result", "txt": "TASLAK KAYDEDILDI: x", "ok": True}, {"id": 2, "t": "assistant", "txt": "tamam"}]
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 0), m.Handler); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
r = subprocess.run(["node", "_tests/flicker_check.js", str(port)], capture_output=True, text=True, timeout=90, cwd=os.getcwd())
print(r.stdout, r.stderr[-300:])

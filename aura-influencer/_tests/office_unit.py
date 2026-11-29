"""Ajan Ofisi: 6 ajan sirayla, hata izolasyonu, sert kurallar istemde, kaynaksiz uydurma yok, tek is kilidi, PIN'siz 403, rapor dosyasi."""
import importlib.util as u, json, os, sys, threading, time, urllib.request
sys.path.insert(0, os.path.join(os.getcwd(), "_studio"))
s = u.spec_from_file_location("aura_studio", "aura_studio.py"); m = u.module_from_spec(s); s.loader.exec_module(m)
res = []
def ck(n, ok, d=""): res.append((n, bool(ok), str(d)[:240]))
calls = []
def fake_grounded(prompt, system, timeout=60):
    calls.append(("grounded", system[:60], prompt))
    return "1) Lake Test (verifiable fact A)\n2) Site B", [{"title": "Src", "uri": "https://x.example"}]
def fake_llm(prefer, system, user, image=None):
    calls.append((prefer, system[:50], bool(image)))
    if "visual director" in system and not image:
        pass
    if "hook writer" in system and "Lake Test" not in user:
        raise RuntimeError("zincir bozuldu")
    return "ok:" + prefer
m._call_gemini_grounded = fake_grounded
m._office_llm = fake_llm
m._ai_usage_add = lambda *a, **k: None
m._measure_state = lambda: {"subs": 2, "median_views": 27, "rows": [{"title": "Inside CERN: 2 Stops", "views": 118, "avg_pct": 30, "likes": 1, "comments": 0, "tt_views": 117}]}
m._system_brief = lambda: "SYSTEM BRIEF test"
m._scan_run = lambda force=False: {"sheet_b64": "QUJD"}
m._available_sets = lambda: ["hagia", "petra"]
m._office_prior_titles = lambda: ["Inside CERN: 2 Stops"]
m.STUDIO_DIR = os.path.join(os.getcwd(), "_vt_office"); os.makedirs(m.STUDIO_DIR, exist_ok=True)
r = m._office_start("TikTok'ta 'lake vostok' aranıyor")
ck("baslatir", r["ok"])
r2 = m._office_start("x")
ck("calisirken ikinci baslatma reddedilir (tek is kilidi)", not r2["ok"], r2)
for _ in range(100):
    if not m._OFFICE["running"]: break
    time.sleep(0.1)
st = m._office_status()
ck("6 ajan sirayla calisti", [x["key"] for x in st["stages"]] == ["analyst", "scout", "niche", "hook", "visual", "director"] and not st["running"], [(x["key"], x["status"]) for x in st["stages"]])
ck("hepsi tamam (hook ajani dahil, aday listesini gordu)", all(x["status"] == "done" for x in st["stages"]), [(x["key"], x["status"], x["text"][:50]) for x in st["stages"]])
ck("konu avcisi KAYNAK linklerini doner (kaynaksiz uydurma yok)", "https://x.example" in next(x for x in st["stages"] if x["key"] == "scout")["text"])
ck("gorsel direktor kontak sayfasi gorselini alir", any(c[0] == "Gemini" and c[2] is True for c in calls if len(c) == 3), calls)
gs = [c for c in calls if c[0] == "grounded"]
ck("aday avcisi ve nis dogrulayici web aramasi (grounded) kullanir", len(gs) == 2)
ck("onceki konular tekrar edilmesin + mevcut setler + operator notu avciya gider", "Inside CERN" in gs[0][2] and "hagia, petra" in gs[0][2] and "lake vostok" in gs[0][2] and "do NOT repeat" in gs[0][2], gs[0][2][-300:])
ck("sert kurallar tum ajan istemlerinde (never invent / UNKNOWN / not real footage / operator approves)", all(w in m._OFFICE_RULES for w in ("never invent", "UNKNOWN", "not real footage", "operator approves")))
ck("rapor dosyasi yazildi + danismandir notu", st["path"] and os.path.exists(st["path"]) and "danışmandır" in st["report"], st["path"])
# hata izolasyonu: bir ajan patlarsa digerleri calisir
m._office_llm = lambda prefer, system, user, image=None: (_ for _ in ()).throw(RuntimeError("kota")) if "analyst" in system or "data analyst" in system else "ok"
m._office_start("")
for _ in range(100):
    if not m._OFFICE["running"]: break
    time.sleep(0.1)
st2 = m._office_status()
bad_ = [x for x in st2["stages"] if x["status"] == "error"]
ck("bir ajan hata verirse digerleri calisir, hata gorunur (analist)", len(bad_) == 1 and bad_[0]["key"] == "analyst" and "çalışamadı" in bad_[0]["text"] and st2["stages"][-1]["status"] == "done", [(x["key"], x["status"]) for x in st2["stages"]])
# yeniden baslatma sonrasi: son rapor diskten okunur + otomatik gunluk tur
m._OFFICE.update({"running": False, "stages": [], "report": None, "path": None})
stx = m._office_status()
ck("panel yeniden basladiktan sonra son rapor diskten gelir (6 ajan, yas bilgisi)", len(stx["stages"]) == 6 and stx["report"] and stx["age_hours"] is not None and stx["age_hours"] < 1, [x["key"] for x in stx["stages"]])
started = []
m._office_start = lambda extra="": (started.append(extra), {"ok": True})[1]
m._office_auto_check()
ck("rapor tazeyse otomatik tur BASLAMAZ", not started)
import os as _os
_fp = stx["path"]; _os.utime(_fp, (time.time() - 30 * 3600,) * 2)
m._office_auto_check()
ck("rapor 20+ saat eskiyse otomatik tur baslar", len(started) == 1, started)
# gorev tanimlari: duzenlenebilir, sert kurallari asmaz, istemlere girer
m._ROLES_PATH = os.path.join(m.STUDIO_DIR, "agent_roles.json")
r_ = m._roles_set("hook", "Her kanca 6 kelimeyi gecmesin.")
ck("gorev tanimi kaydedilir + listede 'edited'", r_["ok"] and next(x for x in r_["roles"] if x["key"] == "hook")["edited"], r_)
ck("kayitli tanim ajan istemine girer, sert kurallar once gelir", "Her kanca 6 kelimeyi" in m._rx("hook") and m._rx("analyst") == "")
ck("varsayilana donus (bos metin) tanimi siler", not m._roles_set("hook", "")["roles"][3]["edited"])
ck("bilinmeyen ajan reddedilir", not m._roles_set("hacker", "x")["ok"])
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 0), m.Handler); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
req = urllib.request.Request(f"http://127.0.0.1:{port}/api/office/start", method="POST", data=b"{}", headers={"Content-Type": "application/json"})
try: code = urllib.request.urlopen(req, timeout=20).status
except urllib.error.HTTPError as e: code = e.code
ck("HTTP POST /api/office/start: PIN'siz 403", code == 403, code)
r = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/office/status", timeout=20); j = json.loads(r.read().decode())
ck("HTTP GET /api/office/status: 200 + ok", r.status == 200 and j.get("ok") and len(j["stages"]) == 6)
src = open("aura_studio.py", encoding="utf-8").read()
a, z = src.index("// ---- Ajan Ofisi"), src.index("function dpcSynth(){")
ck("kaynakta Ajan Ofisi JS blogunda ters egik cizgi yok", "\\" not in src[a:z])
import shutil; shutil.rmtree(m.STUDIO_DIR, ignore_errors=True)
bad = [n for n, ok, d in res if not ok]
for n, ok, d in res: print(("OK  " if ok else "FAIL"), n, "" if ok else d)
print(json.dumps({"total": len(res), "bad": bad}))
sys.exit(1 if bad else 0)

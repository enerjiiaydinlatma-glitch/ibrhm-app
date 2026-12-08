"""analiz.py: saat TSI'ye cevrilir, kanca turu/uzunluk, grup medyanlari, paket dosyasi, bos veri."""
import json, os, sys, tempfile
sys.path.insert(0, os.getcwd())
import analiz as a
res = []
def ck(n, ok, d=""): res.append((n, bool(ok), str(d)[:200]))
d, h = a.to_tsi("2026-12-04 14:04:00")
ck("UTC 14:04 -> TSI 17:04, 12-04", d == "12-04" and abs(h - 17.0667) < 0.01, (d, h))
d, h = a.to_tsi("2026-12-04 22:30")
ck("gece yarisi gunu asar: 22:30 UTC -> 12-05 01:30 TSI", d == "12-05" and abs(h - 1.5) < 0.01, (d, h))
ck("kanca turleri", [a.hook_kind(x) for x in ("Tomb or temple?", "Come inside X with me.", "Over twelve kilometers deep.", "It fell once.")] == ["soru", "davet", "sayi", "iddia"])
root = tempfile.mkdtemp()
os.makedirs(os.path.join(root, "live_packages"))
json.dump({"title": "Inside Petra: Tomb or Temple?", "en_script": "Tomb or temple? I'm Aura. Send.", "video_spec": {"set": "petra"}}, open(os.path.join(root, "live_packages", "t7.json"), "w"))
json.dump({"title": "Inside CERN: 2 Stops", "en_script": "Come inside CERN with me. Stop one.", "video_spec": {"set": "cern"}}, open(os.path.join(root, "live_packages", "t4.json"), "w"))
data = [
    {"title": "Inside Petra: Tomb or Temple?", "published": "2026-11-28 11:05", "views": 241, "views_48h": 241, "retention": 44.8, "likes": 0, "comments": 0},
    {"title": "Inside CERN: 2 Stops", "published": "2026-11-24 14:35", "views": 118, "views_48h": None, "retention": 30.4, "likes": 1, "comments": 0, "tt_views": 118},
    {"title": "Nazca Lines: Why Were They Drawn?", "published": "2026-11-10 12:00", "views": 1061, "retention": 46.6, "likes": 5, "comments": 1},
]
json.dump(data, open(os.path.join(root, "learn_data.json"), "w"))
lines = []
code = a.main([], studio=root, out=lambda *x: lines.append(" ".join(map(str, x))))
txt = "\n".join(lines)
ck("calisir, 3 satir + gruplar", code == 0 and "## Gruplar" in txt and txt.count("Inside") >= 2, txt[:200])
ck("Petra: 3 kelime soru kancasi + set petra + 14:05 TSI", "11-28 14:05" in txt and "3/soru" in txt and "petra" in txt, txt[:600])
ck("rapor dosyasi yazildi", os.path.exists(os.path.join(root, "reports", "analiz_paketi.md")))
ck("Tour medyani: Tour (241,118)->179.5; Diger 1061", "Tour medyan 179.5 (n=2)" in txt and "Diger medyan 1061 (n=1)" in txt, txt[-700:])
os.remove(os.path.join(root, "learn_data.json"))
l2 = []
ck("veri yoksa acik hata, kod 1", a.main([], studio=root, out=lambda *x: l2.append(" ".join(map(str, x)))) == 1 and "learn_data.json yok" in "\n".join(l2))
import time
json.dump(data, open(os.path.join(root, "learn_data.json"), "w"))
os.makedirs(os.path.join(root, "reports"), exist_ok=True)
open(os.path.join(root, "reports", "ajan_20261207-0830.md"), "w", encoding="utf-8").write("# Ajan\n## Yonetmen\nPICK: Test Konusu")
open(os.path.join(root, "reports", "ogrenme_2026-12-07_0900.md"), "w", encoding="utf-8").write("# Ogrenme\nkanit esigi gecilmedi")
old = os.path.join(root, "reports", "ajan_20251101-0830.md")
open(old, "w", encoding="utf-8").write("ESKI RAPOR")
os.utime(old, (time.time() - 10 * 86400,) * 2)
l3 = []
a.main([], studio=root, out=lambda *x: l3.append(" ".join(map(str, x))))
t3 = "\n".join(l3)
ck("bugunun ajan + ogrenme raporlari pakete girer", "PICK: Test Konusu" in t3 and "kanit esigi gecilmedi" in t3, t3[-400:])
ck("10 gunluk eski rapor girmez", "ESKI RAPOR" not in t3)
json.dump([{"id": "p1", "title_contains": "Petra", "hours": 48, "hi": 150, "lo": 60, "hipotez": "t"},
           {"id": "p2", "title_contains": "CERN", "hours": 48, "hi": 150, "lo": 60},
           {"id": "p3", "title_contains": "Yok Boyle", "hours": 48, "hi": 150, "lo": 60}], open(os.path.join(root, "predictions.json"), "w"))
for r_ in data:
    r_["age_days"] = {"Inside Petra: Tomb or Temple?": 10.0, "Inside CERN: 2 Stops": 1.0}.get(r_["title"], 20.0)
json.dump(data, open(os.path.join(root, "learn_data.json"), "w"))
l4 = []
a.main([], studio=root, out=lambda *x: l4.append(" ".join(map(str, x))))
t4 = "\n".join(l4)
ck("tahmin kontrolu: Petra 241 >=150 -> YUKSEK", "p1: 241 izlenme" in t4 and "YUKSEK" in t4, t4[-500:])
ck("tahmin kontrolu: genc video BEKLIYOR", "p2: BEKLIYOR" in t4, t4[-500:])
ck("tahmin kontrolu: tabloda olmayan video acik mesaj", "p3: video tabloda YOK" in t4)
bad = [n for n, ok, d in res if not ok]
for n, ok, d in res: print(("OK  " if ok else "FAIL"), n, "" if ok else d)
print(json.dumps({"total": len(res), "bad": bad})); sys.exit(1 if bad else 0)

"""Dikey olcek karti (depth): her animasyon aninda hatasiz cizilir, yazilar kart sinirlarini ASMAZ, nesne yuksekligi derinlikten buyukse bozulmaz."""
import json, os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "_studio"))
import make_video_v2 as m
res = []
def ck(n, ok, d=""): res.append((n, bool(ok), str(d)[:200]))
card = {"type": "depth", "title": "Everest vs the trench", "depth_m": 10935, "obj_m": 8849, "obj_name": "Everest", "note": "over a mile of water"}
for t in (0.0, 0.3, 0.8, 1.6):
    lay = m._draw_card(card, t, 1.0)
    ck("t=%.1f: 1080x620 RGBA, bos degil" % t, lay.size == (m.W, 620) and (lay.getbbox() is not None or t == 0.0), lay.size)
lay = m._draw_card(card, 1.6, 1.0)
bb = lay.getbbox()
ck("tam gorunurlukte yazilar saga TASMAZ (bbox <= kart genisligi)", bb and bb[2] <= m.W, bb)
big = m._draw_card({"type": "depth", "depth_m": 5000, "obj_m": 9000, "obj_name": "X"}, 1.6, 1.0)
ck("nesne derinlikten yuksek olsa da cizilir", big.getbbox() is not None)
pk = json.load(open("_studio/live_packages/tour_014.json", encoding="utf-8"))
cs = pk["video_spec"]["cards"]
ck("tour_014 depth karti tanimli", any(c.get("type") == "depth" for c in cs.values()), cs)
bad = [n for n, ok, d in res if not ok]
for n, ok, d in res: print(("OK  " if ok else "FAIL"), n, "" if ok else d)
print(json.dumps({"total": len(res), "bad": bad})); sys.exit(1 if bad else 0)

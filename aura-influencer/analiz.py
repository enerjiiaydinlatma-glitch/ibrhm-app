"""Tum videolarin GERCEK verisini tek tablo + gruplanmis ozetle uretir (Claude Code ya da baska bir analize yapistirmak icin).

    python analiz.py            # _studio/reports/analiz_paketi.md yazar, ekrana basar
    python analiz.py --pano     # ayrica Windows panosuna kopyalar (clip)
    python analiz.py --yenile   # once YouTube verisini yeniden toplar (learner.collect; API kotasi harcar)

Veri kaynagi: _studio/learn_data.json (gunde bir otomatik guncellenir). Yayin saati TSI (UTC+3) gosterilir.
Hicbir sey yayinlamaz, hicbir sey silmez, yalniz okur ve rapor dosyasi yazar.
"""
import glob
import json
import os
import re
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STUDIO = os.path.join(HERE, "_studio")


def _jl(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if s]


def scripts_by_title(studio=STUDIO):
    """Baslik -> (en_script, set). Paketler, arsiv, taslaklar ve script gunlugu."""
    out = {}
    for f in glob.glob(os.path.join(studio, "live_packages", "**", "*.json"), recursive=True):
        d = _jl(f, {})
        if isinstance(d, dict) and d.get("title") and d.get("en_script"):
            out[d["title"].strip().lower()] = (d["en_script"], (d.get("video_spec") or {}).get("set", ""))
    for d in _jl(os.path.join(studio, "drafts.json"), []) or []:
        if isinstance(d, dict) and d.get("title") and d.get("en_script"):
            out.setdefault(d["title"].strip().lower(), (d["en_script"], (d.get("video_spec") or {}).get("set", "")))
    for d in (_jl(os.path.join(studio, "script_log.json"), {}) or {}).values():
        if isinstance(d, dict) and d.get("title") and d.get("en_script"):
            out.setdefault(d["title"].strip().lower(), (d["en_script"], ""))
    return out


def hook_kind(first):
    f = (first or "").strip()
    if not f:
        return "?"
    if f.endswith("?"):
        return "soru"
    if re.match(r"(Come|Step)\b", f):
        return "davet"
    if re.search(r"\d|thousand|million|billion|hundred|twelve|eleven|six\b", f, re.I):
        return "sayi"
    return "iddia"


def to_tsi(published):
    """'2026-12-04 14:04...' (UTC) -> (ay-gun, saat_tsi ondalik)"""
    import calendar
    try:
        t = time.strptime(published[:16].replace("T", " "), "%Y-%m-%d %H:%M")
        g = time.gmtime(calendar.timegm(t) + 3 * 3600)
        return time.strftime("%m-%d", g), g.tm_hour + g.tm_min / 60.0
    except Exception:
        return "?", None


def outcome(r):
    for k in ("views_48h", "views"):
        if r.get(k) is not None:
            return r[k]
    return None


def med(xs):
    xs = [x for x in xs if x is not None]
    return (statistics.median(xs), len(xs)) if xs else (None, 0)


def build_rows(data, scripts):
    rows = []
    for r in data:
        title = (r.get("title") or "").strip()
        sc = scripts.get(title.lower())
        first = _sentences(sc[0])[0] if sc and sc[0] else ""
        date, hr = to_tsi(r.get("published") or "")
        rows.append({
            "date": date, "hour": hr, "title": title, "views": r.get("views"), "o": outcome(r),
            "ret": r.get("retention"), "early": r.get("early_ret"), "likes": r.get("likes"), "comments": r.get("comments"), "tt": r.get("tt_views"),
            "hook_words": len(first.split()) if first else None, "hook_kind": hook_kind(first) if first else "?",
            "hook": first, "set": sc[1] if sc else "", "tour": title.lower().startswith("inside"),
            "q_title": title.strip().endswith("?"), "age": r.get("age_days"),
        })
    rows.sort(key=lambda x: (x["date"], x["hour"] or 0), reverse=True)
    return rows


def group_lines(rows):
    def grp(name, pred_a, pred_b, la, lb):
        a = [r["o"] for r in rows if r["o"] is not None and pred_a(r)]
        b = [r["o"] for r in rows if r["o"] is not None and pred_b(r)]
        ma, na = med(a)
        mb, nb = med(b)
        fmt = lambda m: "-" if m is None else ("%g" % m)
        return f"- {name}: {la} medyan {fmt(ma)} (n={na}) | {lb} medyan {fmt(mb)} (n={nb})"
    out = []
    out.append(grp("Tur", lambda r: r["tour"], lambda r: not r["tour"], "Tour", "Diger"))
    out.append(grp("Ilk cumle uzunlugu", lambda r: r["hook_words"] is not None and r["hook_words"] <= 4,
                   lambda r: r["hook_words"] is not None and r["hook_words"] >= 5, "<=4 kelime", ">=5 kelime"))
    out.append(grp("Baslik", lambda r: r["q_title"], lambda r: not r["q_title"], "soru", "soru degil"))
    out.append(grp("Yayin saati (TSI)", lambda r: r["hour"] is not None and r["hour"] < 17,
                   lambda r: r["hour"] is not None and r["hour"] >= 17, "17:00 oncesi", "17:00 sonrasi"))
    for k in ("soru", "sayi", "davet", "iddia"):
        m, n = med([r["o"] for r in rows if r["hook_kind"] == k])
        out.append(f"- Kanca turu '{k}': medyan {'-' if m is None else '%g' % m} (n={n})")
    sets = sorted({r["set"] for r in rows if r["set"]})
    for s in sets:
        m, n = med([r["o"] for r in rows if r["set"] == s])
        out.append(f"- Set '{s}': medyan {'-' if m is None else '%g' % m} (n={n})")
    return out


def recent_reports(studio=STUDIO, hours=36, maxchars=3200):
    """_studio/reports/ icinde son `hours` saatte yazilan raporlar (ajan, ogrenme, haftalik...): her biri kisaltilarak. analiz_paketi.md haric."""
    d = os.path.join(studio, "reports")
    out = []
    try:
        names = [n for n in os.listdir(d) if n.endswith(".md") and n != "analiz_paketi.md"]
    except OSError:
        return out
    now = time.time()
    seen_prefix = {}
    for n in sorted(names, key=lambda x: os.path.getmtime(os.path.join(d, x)), reverse=True):
        age_h = (now - os.path.getmtime(os.path.join(d, n))) / 3600.0
        pref = n.split("_")[0]
        if age_h > hours or seen_prefix.get(pref, 0) >= 1:
            continue
        seen_prefix[pref] = seen_prefix.get(pref, 0) + 1
        try:
            txt = open(os.path.join(d, n), encoding="utf-8").read()
        except OSError:
            continue
        if pref == "ajan" and "## Y" in txt:
            i = txt.find("## Y")                      # '## Yonetmen' / '## Yönetmen': KARAR bolumu en sonda; once o
            head = txt[:min(i, 1400)]
            txt = head + "\n...\n" + txt[i:i + maxchars]
        if len(txt) > maxchars + 1400:
            txt = txt[:maxchars + 1400] + "\n...(kisaltildi; tam metin: " + os.path.join(d, n) + ")"
        out.append((n, round(age_h, 1), txt))
    return out


def prediction_lines(rows, studio=STUDIO):
    """Kayitli tahminleri (predictions.json) gercek veriyle karsilastirir: tuttu / tutmadi / belirsiz / bekliyor."""
    preds = _jl(os.path.join(studio, "predictions.json"), [])
    out = []
    for p in preds if isinstance(preds, list) else []:
        key = str(p.get("title_contains", "")).lower()
        hrs = float(p.get("hours", 48))
        r = next((x for x in rows if key and key in x["title"].lower()), None)
        if not r:
            out.append(f"- {p.get('id')}: video tabloda YOK (yeni yayinlandiysa --yenile ile veriyi guncelle)")
            continue
        age_h = (r["age"] or 0) * 24
        v = r["o"]
        if age_h < hrs - 2:
            out.append(f"- {p.get('id')}: BEKLIYOR (yas {age_h:.0f} sa < {hrs:.0f} sa; simdilik {v} izlenme). {p.get('hipotez','')}")
            continue
        hi, lo = p.get("hi"), p.get("lo")
        verdict = "belirsiz (arasi)"
        if v is not None and hi is not None and v >= hi:
            verdict = f"YUKSEK (>= {hi}): tahmin 'iyi' yonunde tuttu"
        elif v is not None and lo is not None and v <= lo:
            verdict = f"DUSUK (<= {lo}): tahmin 'iyi' yonunde TUTMADI"
        out.append(f"- {p.get('id')}: {v} izlenme ({age_h:.0f} sa) -> {verdict}. {p.get('hipotez','')}")
    return out


def render_md(rows, reports=None, studio=STUDIO):
    L = ["# Aura analiz paketi (gercek veri)", "", f"Uretildi: {time.strftime('%Y-%m-%d %H:%M')} | video: {len(rows)} | sonuc olcusu: 48. saat izlenmesi, yoksa toplam",
         "Uyari: n kucuk; hepsi HIPOTEZ. 'o' sutunu 48 saat (yoksa toplam) izlenme.", "",
         "tarih saat(TSI) | baslik | o | toplam | ret% | ilk%10 | begeni | yorum | tiktok | kanca kelime/tur | set | ilk cumle", "---|---|---|---|---|---|---|---|---|---|---|---"]
    for r in rows:
        hh = "?" if r["hour"] is None else "%02d:%02d" % (int(r["hour"]), int(round((r["hour"] % 1) * 60)))
        hk = "-" if r["hook_words"] is None else f"{r['hook_words']}/{r['hook_kind']}"
        L.append(f"{r['date']} {hh} | {r['title'][:38]} | {'-' if r['o'] is None else r['o']} | {r['views']} | {r['ret'] if r['ret'] is not None else '-'} | {r['early'] if r['early'] is not None else '-'} | "
                 f"{r['likes']} | {r['comments']} | {r['tt'] if r['tt'] is not None else '-'} | {hk} | {r['set'] or '-'} | {r['hook'][:60]}")
    L += ["", "## Gruplar (medyan)", ""] + group_lines(rows)
    pl = prediction_lines(rows, studio)
    if pl:
        L += ["", "## Tahmin kontrolu (kayitli tahminler, sonuctan ONCE yazildi)", ""] + pl
    for n, age, txt in (reports or []):
        L += ["", f"## Son rapor: {n} ({age} saat once)", "", txt]
    return "\n".join(L) + "\n"


def main(argv, studio=STUDIO, out=print):
    if "--yenile" in argv:
        sys.path.insert(0, studio)
        import learner
        learner.collect()
    data = _jl(os.path.join(studio, "learn_data.json"), [])
    if not data:
        out("learn_data.json yok ya da bos: once panel acikken bir 'Ogrenme Turu' calistir ya da: python analiz.py --yenile")
        return 1
    rows = build_rows(data, scripts_by_title(studio))
    md = render_md(rows, recent_reports(studio), studio)
    d = os.path.join(studio, "reports")
    os.makedirs(d, exist_ok=True)
    fp = os.path.join(d, "analiz_paketi.md")
    with open(fp, "w", encoding="utf-8") as f:
        f.write(md)
    out(md)
    out("Kaydedildi: " + fp)
    if "--pano" in argv and os.name == "nt":
        try:
            subprocess.run(["clip"], input=md.encode("utf-16"), check=True)
            out("Panoya kopyalandi: sohbete yapistir.")
        except Exception as e:
            out("Panoya kopyalanamadi (%s); dosyayi acip kopyala." % e.__class__.__name__)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))

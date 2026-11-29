"""Sistem denetimi: veri kalitesi, FX, karar defteri butunlugu, hesap tutarliligi. Salt okunur."""
import numpy as np, pandas as pd
from datetime import date
from .config import MARKETS

OK, WARN, FAIL = "ok", "warn", "fail"

def _bd_stale(last):
    return int(np.busday_count(pd.Timestamp(last).date(), date.today()))

def _thr(market): return 0.15 if market == "BIST" else 0.30

def market_wide_dates(data):
    """Ayni piyasada >=3 hissede ayni gun asiri hareket = hisse hatasi degil, piyasa olayi (seans kapanisi sonrasi acilis vb.)."""
    from collections import Counter
    c = Counter()
    for (m, _), f in data.items():
        r = f["close"].pct_change().abs()
        for d in r[r > _thr(m)].index: c[(m, d)] += 1
    return {k for k, n in c.items() if n >= 3}

def check_frame(key, f, skip=frozenset()):
    out = []; name = f"{key[0]}:{key[1]}"
    def add(st, detail): out.append(dict(area="veri", name=name, status=st, detail=detail))
    if len(f) < 260: add(FAIL, f"yetersiz gecmis: {len(f)} gun (en az ~260 gerekir)"); return out
    if not f.index.is_monotonic_increasing or f.index.has_duplicates: add(FAIL, "tarih sirasi bozuk veya tekrarli")
    o = f[["open", "high", "low", "close"]]
    if o.isna().any().any(): add(FAIL, f"bos fiyat: {int(o.isna().sum().sum())} hucre")
    if (o <= 0).any().any(): add(FAIL, "sifir/negatif fiyat var")
    bad = int(((f["high"] < f[["open", "close"]].max(axis=1) * 0.999) | (f["low"] > f[["open", "close"]].min(axis=1) * 1.001)).sum())
    if bad: add(WARN, f"{bad} gunde OHLC tutarsiz (high/low ac-kapanisla celisiyor)")
    zv = float((f["volume"] <= 0).mean())
    if zv > 0.2: add(WARN, f"hacim %{zv*100:.0f} gunde 0 - likidite hesabi guvenilmez")
    ret = f["close"].pct_change().abs()
    big = ret[ret > _thr(key[0])]
    big = big[[(key[0], d) not in skip for d in big.index]]
    if len(big): add(WARN, f"{len(big)} asiri gunluk hareket (ornegin {big.index[-1].date()}: {big.iloc[-1]*100:.0f}%) - bolunme/veri hatasi olabilir")
    st = _bd_stale(f.index[-1])
    if st > 3: add(WARN, f"veri {st} is gunu eski (son: {f.index[-1].date()})")
    if not out: add(OK, f"{len(f)} gun, {f.index[0].date()}..{f.index[-1].date()}, son {f.index[-1].date()}")
    return out

def check_fx(fxdf, ccys):
    out = []
    for c in sorted(ccys):
        n = f"USD/{c}"
        if c not in fxdf.columns: out.append(dict(area="fx", name=n, status=FAIL, detail="kur serisi yok")); continue
        s = fxdf[c]
        if s.isna().any() or (s <= 0).any(): out.append(dict(area="fx", name=n, status=FAIL, detail="bos/gecersiz kur")); continue
        jump = s.pct_change().abs().max()
        st = _bd_stale(s.index[-1])
        if jump > 0.15: out.append(dict(area="fx", name=n, status=WARN, detail=f"tek gunde %{jump*100:.0f} kur sicramasi"))
        elif st > 3: out.append(dict(area="fx", name=n, status=WARN, detail=f"kur {st} is gunu eski"))
        else: out.append(dict(area="fx", name=n, status=OK, detail=f"son {s.iloc[-1]:.4f} ({s.index[-1].date()})"))
    return out

def check_ledger(ledger, broker):
    out = []; add = lambda st, n, d: out.append(dict(area="defter", name=n, status=st, detail=d))
    ok, bad = ledger.verify()
    add(OK if ok else FAIL, "hash zinciri", "butun" if ok else f"id {bad} kurcalanmis/bozuk")
    buys = ledger.rows("SELECT market,symbol,SUM(qty) q FROM trades WHERE side='buy' GROUP BY market,symbol")
    sells = ledger.rows("SELECT market,symbol,SUM(qty) q FROM trades WHERE side='sell' GROUP BY market,symbol")
    net = {}
    for r in buys: net[(r["market"], r["symbol"])] = net.get((r["market"], r["symbol"]), 0) + r["q"]
    for r in sells: net[(r["market"], r["symbol"])] = net.get((r["market"], r["symbol"]), 0) - r["q"]
    net = {k: v for k, v in net.items() if abs(v) > 1e-9}
    held = {k: p.qty for k, p in broker.pos.items()}
    diff = [f"{k}: islemlerden {net.get(k,0):g} vs hesap {held.get(k,0):g}" for k in set(net) | set(held) if abs(net.get(k, 0) - held.get(k, 0)) > 1e-6]
    add(OK if not diff else FAIL, "pozisyon mutabakati", f"{len(held)} acik pozisyon islem gecmisiyle uyumlu" if not diff else "; ".join(diff[:4]))
    orph = ledger.rows("SELECT COUNT(*) n FROM trades t LEFT JOIN decisions d ON d.id=t.decision_id WHERE d.id IS NULL")[0]["n"]
    add(OK if orph == 0 else FAIL, "islem-karar bagi", "her islemin bir karari var" if orph == 0 else f"{orph} islemin karari yok")
    unclosed = ledger.rows("SELECT COUNT(*) n FROM decisions WHERE closed=1 AND id NOT IN (SELECT decision_id FROM trades WHERE side='sell')")[0]["n"]
    add(OK if unclosed == 0 else WARN, "kapanis kayitlari", "tutarli" if unclosed == 0 else f"{unclosed} kapali karar icin satis islemi yok")
    neg = {c: v for c, v in broker.cash.items() if v < -1e-6}
    add(OK if not neg else FAIL, "nakit", "negatif cuzdan yok" if not neg else f"negatif nakit: {neg}")
    eqs = ledger.rows("SELECT date,equity FROM equity ORDER BY date")
    if eqs:
        e, last = broker.equity(), eqs[-1]["equity"]
        rel = abs(e - last) / max(abs(last), 1)
        add(OK if rel < 0.01 else WARN, "ozkaynak mutabakati", f"kayitli {last:,.0f} vs anlik {e:,.0f}" + ("" if rel < 0.01 else f" (%{rel*100:.1f} fark)"))
    else: add(WARN, "ozkaynak kaydi", "henuz tarama yapilmamis")
    return out

def run_checks(lab):
    items = []
    data, fx = lab._data()
    prov = lab.provider
    items.append(dict(area="sistem", name="veri kaynagi", status=WARN if prov.name == "SENTETIK" else OK,
                      detail="SENTETIK: gercek piyasa degil, sonuclar kanit sayilmaz" if prov.name == "SENTETIK" else prov.name))
    want = [(m, s) for m in lab.cfg["markets"] for s in MARKETS[m].symbols[:lab.cfg["per_market"]]]
    miss = [f"{m}:{s}" for m, s in want if (m, s) not in data]
    items.append(dict(area="sistem", name="evren", status=OK if not miss else WARN,
                      detail=f"{len(data)}/{len(want)} sembol yuklendi" + (f"; eksik: {', '.join(miss)}" if miss else "")))
    items.append(dict(area="sistem", name="karar modu", status=OK if lab.cfg["mode"] == "rule" or lab.llm.available else WARN,
                      detail=f"istenen {lab.cfg['mode']}" + ("" if lab.cfg["mode"] == "rule" or lab.llm.available else " - ANTHROPIC_API_KEY yok, kural moduna dusuyor")))
    for m in lab.cfg["markets"]:
        has = any("mkt_up" in f and f["mkt_up"].nunique() > 1 for k, f in data.items() if k[0] == m)
        items.append(dict(area="sistem", name=f"piyasa filtresi {m}", status=OK if has else WARN,
                          detail=f"{MARKETS[m].benchmark} endeksi kullaniliyor" if has else f"{MARKETS[m].benchmark} verisi yok veya sabit - filtre pasif"))
    mw = market_wide_dates(data)
    for m, d in sorted(mw):
        items.append(dict(area="veri", name=f"{m} piyasa olayi", status=OK,
                          detail=f"{d.date()}: birden fazla hissede ayni gun asiri hareket - hisse hatasi degil, piyasa geneli olay (gercek olma ihtimali yuksek)"))
    for k, f in data.items(): items += check_frame(k, f, mw)
    lasts = {k: f.index[-1] for k, f in data.items()}
    if lasts:
        newest = max(lasts.values()); lag = [f"{k[0]}:{k[1]}" for k, d in lasts.items() if int(np.busday_count(d.date(), newest.date())) > 2]
        items.append(dict(area="veri", name="tarih hizasi", status=OK if not lag else WARN,
                          detail="tum semboller ayni gune kadar" if not lag else f"geride kalanlar: {', '.join(lag)}"))
    items += check_fx(fx.df, {MARKETS[m].ccy for m in lab.cfg["markets"]} | {lab.cfg["base"]})
    items += check_ledger(lab.ledger, lab._engine().broker)
    s = {k: sum(1 for i in items if i["status"] == k) for k in (OK, WARN, FAIL)}
    return dict(summary=s, verdict=FAIL if s[FAIL] else WARN if s[WARN] else OK, items=items)

if __name__ == "__main__":
    from .lab import Lab
    r = run_checks(Lab())
    for i in r["items"]: print(f"[{i['status'].upper():4}] {i['area']:6} {i['name']:22} {i['detail']}")
    print("\nOZET:", r["summary"], "->", r["verdict"].upper())

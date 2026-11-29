"""
AURA INFLUENCER STUDIO - Aura'nin KENDI karakteriyle kamuya acik bir varlik
(disclosed AI persona) kurma projesini KONUSARAK planladigimiz masaustu araci.

KAPSAM (kullanicinin 12 Eylul karari): SADECE bu yeni girisim. Sign Council
(council-backend) ve ana Aura uygulamasi (auro-backend) kodu/verisiyle HICBIR
baglantisi yok - ayri proje, ayri klasor. Sadece council-backend/.env'deki
saglayici ANAHTARLARINI (Gemini/Anthropic/OpenAI/Groq) OKUR - bu paylasilan
bir kimlik bilgisi, Sign Council'in kendi verisi/programi degil.

Aura burada: kendi karakteriyle, acikca "ben bir yapay zekayim" diyerek,
cinsel icerik OLMADAN, gercek urun degeriyle buyuyen bir sosyal medya
varligi planliyor. Sohbet + "belge uret" hizli eylemleri + kaydedilen
belgeler.

Calistirma:  "Aura Influencer Kontrol Paneli" masaustu kisayolu, ya da
             AuraCommandCenter.bat (cift tikla), ya da  python aura_studio.py
"""
import base64
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "_studio"))
    import nowin  # noqa: F401  (Windows: alt surecler pencere acmasin)
except Exception:
    pass
import time
import uuid
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import psutil
except Exception:
    psutil = None
from urllib.parse import parse_qs, urlparse

if sys.stdout is not None:  # pythonw (Windows acilisinda sessiz baslatma) stdout'u None verir
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
else:
    sys.stdout = sys.stderr = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_studio", "_panel_run_log.txt"), "a", encoding="utf-8", buffering=1)

HERE = os.path.dirname(os.path.abspath(__file__))
STUDIO_DIR = os.path.join(HERE, "_studio")
DOCS_DIR = os.path.join(STUDIO_DIR, "documents")
OUTPUT_DIR = os.path.join(STUDIO_DIR, "output")
UPLOADS_DIR = os.path.join(STUDIO_DIR, "uploads")
CONV_PATH = os.path.join(STUDIO_DIR, "conversation.json")
CLAUDE_MD_PATH = os.path.join(HERE, "CLAUDE.md")
PUBLISH_SCRIPT = os.path.join(STUDIO_DIR, "publish_youtube_api.py")
DAY_STATUS_PATH = os.path.join(STUDIO_DIR, "day_status.json")
VIDEO_WORK_DIR = os.path.join(STUDIO_DIR, "_video_work")
PORT = int(os.getenv("AURA_STUDIO_PORT", "8795"))

# Aura Voice Mesh (auro-backend/voice_service/server.py, localhost:8123) - render_audio.py'deki
# ayni varsayilan anahtar (paylasilan kimlik bilgisi, kod paylasimi degil).
VOICE_MESH_URL = (os.getenv("AURA_VOICE_URL") or "").strip().rstrip("/") or "http://127.0.0.1:8123"
VOICE_MESH_KEY = os.getenv("AURA_VOICE_KEY", "bhpkaVp9HGIYl7ufF5mTCT4m-huFLYWsE7C3ex4dl4Q").strip()
VOICE_SERVICE_DIR = os.path.join(HERE, "..", "auro-backend", "voice_service")
_TR_CHARS = set("çğıöşüÇĞİÖŞÜ")


def _voice_mesh_health():
    try:
        r = httpx.get(f"{VOICE_MESH_URL}/health", headers={"X-Voice-Key": VOICE_MESH_KEY}, timeout=4)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def _kill_port_owner(port):
    """psutil ile portu tutan sureci bulup durdurur - 2026-09-20/21'deki
    'zombie surec' dersinin (health OK gorunse de asil isleyici takili
    kalabiliyor) otomatik cozumu."""
    if psutil is None:
        return None
    for conn in psutil.net_connections(kind="inet"):
        if conn.status == psutil.CONN_LISTEN and conn.laddr and conn.laddr.port == port:
            pid = conn.pid
            if pid:
                try:
                    psutil.Process(pid).kill()
                except Exception:
                    pass
            return pid
    return None


def _voice_service_procs():
    """voice_service klasorunde calisan server.py surecleri (port henuz bind
    olmamis 'model yukleniyor' asamasindakiler dahil)."""
    out = []
    if psutil is None:
        return out
    vdir = os.path.normcase(os.path.abspath(VOICE_SERVICE_DIR))
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (p.info["name"] or "").lower()
            cmd = p.info["cmdline"] or []
            if name.startswith("python") and any(str(c).endswith("server.py") for c in cmd):
                if os.path.normcase(os.path.abspath(p.cwd())) == vdir:
                    out.append(p)
        except Exception:
            pass
    return out


def _autostart_voice_mesh():
    """Panel acilinca Voice Mesh kapaliysa (ve yuklenmiyorsa) kendiliginden baslatir -
    kullanici Claude'suz sadece masaustu kisayoluna tiklasin diye."""
    time.sleep(4)
    try:
        if _voice_mesh_health():
            return
        if _voice_service_procs():
            return
        _restart_voice_mesh()
    except Exception as e:
        print(f"[!] Voice Mesh otomatik baslatma hatasi: {e}")


# ---------------- telefon erisimi: cloudflared quick tunnel yonetimi ----------------
TUNNEL_LOG = os.path.join(STUDIO_DIR, "_tunnel_log.txt")
_CLOUDFLARED_PATHS = [r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
                      r"C:\Program Files\cloudflared\cloudflared.exe"]
_TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_METRICS_RE = re.compile(r"metrics server on (127\.0\.0\.1:\d+)")


def _cloudflared_path():
    p = shutil.which("cloudflared")
    if p:
        return p
    for c in _CLOUDFLARED_PATHS:
        if os.path.exists(c):
            return c
    return None


def _our_tunnel_procs():
    """SADECE bu panelin (localhost:PORT) tunelleri - baska projelerin
    cloudflared sureclerine (ornegin :8123 Voice Mesh tuneli) dokunulmaz."""
    out = []
    if psutil is None:
        return out
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (p.info["name"] or "").lower()
            cmd = " ".join(p.info["cmdline"] or [])
            if name.startswith("cloudflared") and f"localhost:{PORT}" in cmd:
                out.append(p)
        except Exception:
            pass
    return out


def _public_dns_ok(url):
    host = url.replace("https://", "").split("/")[0]
    try:
        r = httpx.get("https://cloudflare-dns.com/dns-query", params={"name": host, "type": "A"},
                       headers={"accept": "application/dns-json"}, timeout=5)
        return bool(r.json().get("Answer"))
    except Exception:
        return None


def _tunnel_status(check_ready=True):
    procs = _our_tunnel_procs()
    if not procs:
        return {"running": False}
    url, metrics = None, None
    try:
        text = open(TUNNEL_LOG, encoding="utf-8", errors="replace").read()
        found = _TUNNEL_URL_RE.findall(text)
        url = found[-1] if found else None
        mm = _METRICS_RE.findall(text)
        metrics = mm[-1] if mm else None
    except Exception:
        pass
    ready = False
    if check_ready and metrics:
        try:
            ready = httpx.get(f"http://{metrics}/ready", timeout=3).status_code == 200
        except Exception:
            ready = False
    return {"running": True, "url": url, "ready": ready,
            "link": f"{url}/?key={ACCESS_TOKEN}" if url else None}


def _tailscale_status():
    """SABIT telefon linki: Tailscale (ozel VPN) kuruluysa PC'nin 100.x.y.z
    adresi hic degismez -> http://100.x.y.z:PORT/?key=TOKEN her zaman ayni link."""
    ip = None
    if psutil is not None:
        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if a.family == socket.AF_INET and a.address.startswith("100."):
                    try:
                        if 64 <= int(a.address.split(".")[1]) <= 127:
                            ip = a.address
                    except Exception:
                        pass
    exe = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
    installed = os.path.exists(exe) or bool(shutil.which("tailscale"))
    dns = None
    if installed and ip:
        try:
            out = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=8)
            dns = (json.loads(out.stdout).get("Self", {}).get("DNSName") or "").rstrip(".") or None
        except Exception:
            pass
    return {"installed": installed, "connected": bool(ip), "ip": ip, "dns": dns,
            "link": f"http://{ip}:{PORT}/?key={ACCESS_TOKEN}" if ip else None}


def _stop_tunnel():
    n = 0
    for p in _our_tunnel_procs():
        try:
            p.kill()
            n += 1
        except Exception:
            pass
    return {"ok": True, "stopped": n}


def _start_tunnel():
    exe = _cloudflared_path()
    if not exe:
        return {"ok": False, "error": r"cloudflared bulunamadi (C:\Program Files (x86)\cloudflared\ altinda olmali)."}
    _stop_tunnel()
    time.sleep(1)
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0)
    with open(TUNNEL_LOG, "w", encoding="utf-8") as lf:
        subprocess.Popen([exe, "tunnel", "--url", f"http://localhost:{PORT}"],
                          stdout=lf, stderr=subprocess.STDOUT, creationflags=creationflags)
    st = {"running": False}
    for _ in range(25):
        time.sleep(2)
        st = _tunnel_status()
        if st.get("url") and st.get("ready"):
            st["ok"] = True
            st["dns_ok"] = _public_dns_ok(st["url"])
            return st
    st["ok"] = False
    st["error"] = "Tunel zaman asimina ugradi (URL/baglanti hazir olmadi)."
    return st


def _restart_voice_mesh():
    log = []
    old_pid = _kill_port_owner(8123)
    extra = 0
    for p in _voice_service_procs():
        try:
            p.kill()
            extra += 1
        except Exception:
            pass
    if old_pid or extra:
        log.append(f"Eski surec(ler) durduruldu (port sahibi PID {old_pid}, ek {extra}).")
        time.sleep(2)
    else:
        log.append("Port zaten bostu / eski surec bulunamadi.")

    restart_log_path = os.path.join(STUDIO_DIR, "_voice_mesh_restart_log.txt")
    env = os.environ.copy()
    env["AURA_VOICE_KEY"] = VOICE_MESH_KEY
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0)
    with open(restart_log_path, "w", encoding="utf-8") as lf:
        subprocess.Popen([sys.executable, "server.py"], cwd=VOICE_SERVICE_DIR, env=env,
                          stdout=lf, stderr=subprocess.STDOUT, creationflags=creationflags)
    log.append("Yeni surec baslatildi, model yukleniyor (ilk yuklemede ~3 dakikaya kadar surebilir)...")

    ok = False
    for _ in range(60):
        time.sleep(3)
        h = _voice_mesh_health()
        if h and h.get("model_loaded"):
            ok = True
            break
    log.append("Voice Mesh hazir." if ok else
                f"Zaman asimi - hala yuklenmemis olabilir, {restart_log_path} dosyasina bak.")
    return {"ok": ok, "log": "\n".join(log)}

# ---------------- otomatik kalite duzeltmeleri (operatorun 2026-09-21 karari) ----------------
_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF"
    "\U00002190-\U000021FF\U00002B00-\U00002BFF\U0000FE0F]+", flags=re.UNICODE)


def _align_tr_to_en(en_text, tr_text):
    """EN otomatik bolununce TR cumle sayisi geride kalirsa, en uzun TR cumleyi virgul/baglac yakininda bolerek esitler.
    Esitlenemezse metne dokunmaz (make_tr_srt zaten uyari verir)."""
    en_n = len([x for x in re.split(r"(?<=[.!?])\s+", (en_text or "").strip()) if x])
    sents = [x for x in re.split(r"(?<=[.!?])\s+", (tr_text or "").strip()) if x]
    guard = 0
    while sents and len(sents) < en_n and guard < 8:
        guard += 1
        i = max(range(len(sents)), key=lambda k: len(sents[k]))
        sn = sents[i]
        mid = len(sn) / 2
        cands = [m.start() for m in re.finditer(r", | ama | fakat | ve | çünkü | ancak | ki ", sn) if 8 < m.start() < len(sn) - 8]
        if not cands:
            break
        cut = min(cands, key=lambda c: abs(c - mid))
        head, tail = sn[:cut].rstrip(" ,"), sn[cut:].lstrip(" ,")
        tail = tail[0].upper() + tail[1:] if tail else tail
        sents[i:i + 1] = [head + ".", tail]
    return " ".join(sents) if len(sents) == en_n else tr_text


def _auto_tags(title, en_text, tags, description):
    """Etiket/hashtag bossa Aura ile otomatik uret. (tags, description, mesaj) doner."""
    msg = ""
    if tags and "#" in description:
        return tags, description, msg
    try:
        auto = _ai_hashtags(title, en_text)
        if not tags:
            tags = ",".join(x.lstrip("#") for x in auto.split())
            msg = "Otomatik etiketler eklendi: " + auto
        if "#" not in description:
            description = (description.rstrip() + chr(10) * 2 + auto).strip()
            msg = msg or ("Aciklamaya otomatik hashtag eklendi: " + auto)
    except Exception as e:
        msg = f"(otomatik etiket uretilemedi: {type(e).__name__})"
    return tags, description, msg


def _translate_tr(en_text):
    """EN metnini cumle cumle Turkceye cevirir (altyazi icin); cumle sayisi BIREBIR ayni olmak zorunda."""
    sents = [x for x in re.split(r"(?<=[.!?])\s+", (en_text or "").strip()) if x]
    if not sents:
        raise ValueError("EN metin bos")
    prompt = ("Translate each English subtitle sentence into natural Turkish. Return ONLY a JSON array of strings with EXACTLY "
              f"{len(sents)} items, same order, one Turkish sentence per English sentence, each ending with . ! or ?, ideally under 70 characters.\n"
              + json.dumps(sents, ensure_ascii=False))
    raw = call_aura([{"role": "user", "content": prompt}], "You are a precise subtitle translator. Output only JSON.", timeout=90)
    m = re.search(r"\[.*\]", raw, re.S)
    arr = json.loads(m.group(0)) if m else []
    if len(arr) != len(sents) or not all(isinstance(x, str) and x.strip() for x in arr):
        raise ValueError(f"ceviri cumle sayisi tutmadi ({len(arr)}/{len(sents)})")
    return " ".join(x.strip() if x.strip()[-1] in ".!?" else x.strip() + "." for x in arr)


def _ensure_tr(en_text, tr_text):
    """Turkce altyazi metnini GARANTILER: bos ise otomatik cevirir, cumle sayisi tutmuyorsa once hizalar, olmazsa yeniden cevirir.
    Doner: (tr_text, not)."""
    n = lambda s: len([x for x in re.split(r"(?<=[.!?])\s+", (s or "").strip()) if x])
    want = n(en_text)
    if (tr_text or "").strip():
        aligned = _align_tr_to_en(en_text, tr_text)
        if n(aligned) == want:
            return aligned, ""
    try:
        return _translate_tr(en_text), "Turkce altyazi metni otomatik cevrildi."
    except Exception as e:
        return (tr_text or ""), f"Turkce altyazi otomatik cevrilemedi ({type(e).__name__}: {str(e)[:80]})"


TR_PENDING = os.path.join(STUDIO_DIR, "tr_pending.json")
TR_FLAG = os.path.join(STUDIO_DIR, "pending_tr_restore.flag")


def _verify_tr(video_id, srt_path):
    """Videoda Turkce CC parcasi VAR mi? Yoksa 3 kez ekle; olmazsa kuyruga yaz (panel saatte bir tamamlar). True = var."""
    try:
        import insights
        yt = insights._yt()
        from googleapiclient.http import MediaFileUpload
        for i in range(3):
            have = [c for c in yt.captions().list(part="snippet", videoId=video_id).execute()["items"]
                    if c["snippet"]["language"].lower().startswith("tr")]
            if have:
                return True
            if not srt_path or not os.path.exists(srt_path):
                break
            try:
                yt.captions().insert(part="snippet", body={"snippet": {"videoId": video_id, "language": "tr", "name": "Türkçe", "isDraft": False}},
                                     media_body=MediaFileUpload(srt_path, mimetype="application/octet-stream")).execute()
            except Exception:
                time.sleep(4 * (i + 1))
    except Exception:
        pass
    try:  # kuyruga yaz: tr_restore bekleyenleri de isler
        d = json.load(open(TR_PENDING, encoding="utf-8")) if os.path.exists(TR_PENDING) else {}
        if srt_path:
            d[video_id] = srt_path
            json.dump(d, open(TR_PENDING, "w", encoding="utf-8"), indent=1)
        open(TR_FLAG, "w").close()
    except Exception:
        pass
    return False


def _strip_emoji(text):
    return _EMOJI_RE.sub("", text).strip()


def _normalize_tags(tags_str):
    """Hashtag tutarliligi: #AuraApp -> #AuraAI, tekrarlari sil, #AuraAI eksikse ekle."""
    tags = [t.strip().lstrip("#") for t in re.split(r"[,\n]+", tags_str or "") if t.strip()]
    seen, out = set(), []
    for t in tags:
        low = t.lower()
        if low == "auraapp":
            t, low = "AuraAI", "auraai"
        if low not in seen:
            seen.add(low)
            out.append(t)
    if "auraai" not in seen:
        out.append("AuraAI")
    return out


def _split_long_sentences(text, limit=72):
    """CC 2-satir kesilme riskini azaltmak icin uzun cumleleri dogal bir
    noktada (virgul/baglac) boler. Guvenli bir kirilma noktasi yoksa
    dokunmaz (cumleyi bozmaktansa uzun birakmayi tercih eder)."""
    if not text:
        return text, False
    raw_sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    out, changed = [], False
    for s in raw_sentences:
        s = s.strip()
        while len(s) > limit:
            window = s[:limit]
            break_pos = max(window.rfind(sep) for sep in
                             [", and ", ", but ", ", or ", "; ", " - ", ", "])
            if break_pos < 15:
                break
            head = s[:break_pos].rstrip(" ,;-")
            tail = s[break_pos:].lstrip(" ,;-")
            if not head or not tail:
                break
            head = head[0].upper() + head[1:]
            if head[-1] not in ".!?":
                head += "."
            out.append(head)
            changed = True
            s = tail[0].upper() + tail[1:]
        if s:
            out.append(s)
    return " ".join(out), changed
os.makedirs(UPLOADS_DIR, exist_ok=True)
os.makedirs(VIDEO_WORK_DIR, exist_ok=True)
os.makedirs(os.path.join(STUDIO_DIR, "output"), exist_ok=True)

# Sadece ANAHTARLARI paylasiyoruz (council-backend/.env) - kod/veri paylasimi yok.
_ENV_PATH = os.path.join(HERE, "..", "council-backend", ".env")

os.makedirs(DOCS_DIR, exist_ok=True)

# ---------------- saglayici katmani (kendi kopyasi, kod paylasimi yok) ----------------
try:
    import httpx
    from dotenv import load_dotenv
    load_dotenv(_ENV_PATH)
except Exception as e:
    print(f"[!] .env yuklenemedi ({e}) - GEMINI_API_KEY vb. ortam degiskeni olarak da verilebilir.")

GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or "").strip()
ANTHROPIC_API_KEY = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
OPENAI_API_KEY = (os.getenv("OPENAI_API_KEY") or "").strip()
GROQ_API_KEY = (os.getenv("GROQ_API_KEY") or "").strip()
XAI_API_KEY = (os.getenv("XAI_API_KEY") or os.getenv("GROK_API_KEY") or "").strip()

_gemini_client = None
if GEMINI_API_KEY:
    try:
        from google import genai
        _gemini_client = genai.Client(api_key=GEMINI_API_KEY)
    except Exception as e:
        print(f"[!] Gemini istemcisi kurulamadi: {e}")


def _call_gemini(messages, system, timeout=45):
    from google.genai import types as gt
    contents = []
    for m in messages:
        parts = []
        if m.get("image_b64"):
            parts.append(gt.Part.from_bytes(data=base64.b64decode(m["image_b64"]),
                                             mime_type=m.get("image_mime", "image/png")))
        parts.append(gt.Part(text=m["content"]))
        contents.append(gt.Content(role=("model" if m["role"] == "assistant" else "user"), parts=parts))
    r = _gemini_client.models.generate_content(
        model=os.getenv("COUNCIL_GEMINI_MODEL", "gemini-3.6-flash"), contents=contents,
        config=gt.GenerateContentConfig(system_instruction=system))
    return (r.text or "").strip()


def _call_gemini_grounded(prompt, system, timeout=60):
    """Gemini + Google Search grounding: GERCEK, guncel web sonuclariyla uretir (panelin kendi
    WebSearch'u yok, bu onun yerini tutuyor). Metin + kullanilan kaynak URL'lerini dondurur -
    hicbir iddia kaynaksiz gecmesin diye. Sadece Gemini'de var, saglayici zinciri kullanmaz."""
    if not _gemini_client:
        raise RuntimeError("Gemini anahtari yok - gundem aramasi icin GEMINI_API_KEY sart.")
    from google.genai import types as gt
    tool = gt.Tool(google_search=gt.GoogleSearch())
    r = _gemini_client.models.generate_content(
        model=os.getenv("COUNCIL_GEMINI_MODEL", "gemini-3.6-flash"),
        contents=prompt,
        config=gt.GenerateContentConfig(system_instruction=system, tools=[tool]))
    text = (r.text or "").strip()
    sources = []
    try:
        gm = r.candidates[0].grounding_metadata
        if gm and gm.grounding_chunks:
            for c in gm.grounding_chunks:
                if c.web and c.web.uri:
                    sources.append({"title": c.web.title or "", "uri": c.web.uri})
    except Exception:
        pass
    try:
        _ai_usage_add("Gemini-grounded", len(system) + len(prompt), len(text))
    except Exception:
        pass
    return text, sources


def _to_anthropic_messages(messages):
    out = []
    for m in messages:
        if m.get("image_b64"):
            out.append({"role": m["role"], "content": [
                {"type": "image", "source": {"type": "base64",
                 "media_type": m.get("image_mime", "image/png"), "data": m["image_b64"]}},
                {"type": "text", "text": m["content"]},
            ]})
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out


def _to_openai_messages(messages, system):
    out = [{"role": "system", "content": system}]
    for m in messages:
        if m.get("image_b64"):
            url = f"data:{m.get('image_mime', 'image/png')};base64,{m['image_b64']}"
            out.append({"role": m["role"], "content": [
                {"type": "text", "text": m["content"]},
                {"type": "image_url", "image_url": {"url": url}},
            ]})
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out


def _call_anthropic(messages, system, timeout=45):
    r = httpx.post("https://api.anthropic.com/v1/messages",
                   headers={"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01",
                            "Content-Type": "application/json"},
                   json={"model": os.getenv("COUNCIL_ANTHROPIC_MODEL", "claude-sonnet-5"),
                         "system": system, "messages": _to_anthropic_messages(messages), "max_tokens": 4096,
                         "thinking": {"type": "disabled"}}, timeout=timeout)
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json().get("content", [])).strip()


def _call_openai(messages, system, timeout=45):
    r = httpx.post("https://api.openai.com/v1/chat/completions",
                   headers={"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"},
                   json={"model": os.getenv("COUNCIL_OPENAI_MODEL", "gpt-4o"),
                         "messages": _to_openai_messages(messages, system),
                         "temperature": 0.8}, timeout=timeout)
    r.raise_for_status()
    return (r.json()["choices"][0]["message"]["content"] or "").strip()


def _call_groq(messages, system, timeout=45):
    # Bu modelin gorsel destegi yok - gorsel varsa metne kisa bir not ekleyip duseriz.
    msgs = [{"role": "system", "content": system}]
    for m in messages:
        text = m["content"]
        if m.get("image_b64"):
            text += "\n\n[Not: Kullanici bir gorsel ekledi ama bu model onu goremiyor.]"
        msgs.append({"role": m["role"], "content": text})
    r = httpx.post("https://api.groq.com/openai/v1/chat/completions",
                   headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                   json={"model": os.getenv("COUNCIL_GROQ_MODEL", "openai/gpt-oss-120b"),
                         "messages": msgs, "temperature": 0.8}, timeout=timeout)
    r.raise_for_status()
    return (r.json()["choices"][0]["message"]["content"] or "").strip()


AI_USAGE_FILE = os.path.join(STUDIO_DIR, "ai_usage.json")
AI_SETTINGS_FILE = os.path.join(STUDIO_DIR, "ai_settings.json")
_usage_lock = threading.Lock()


def _ai_usage_add(provider, in_chars, out_chars):
    """Gunluk sayac: saglayici basina cagri sayisi + kabaca token (karakter/4). Sadece yerel dosya."""
    with _usage_lock:
        try:
            d = json.load(open(AI_USAGE_FILE, encoding="utf-8"))
        except Exception:
            d = {}
        day = time.strftime("%Y-%m-%d")
        row = d.setdefault(day, {}).setdefault(provider, {"calls": 0, "tokens": 0})
        row["calls"] += 1
        row["tokens"] += int((in_chars + out_chars) / 4)
        for k in sorted(d)[:-14]:  # son 14 gun
            d.pop(k, None)
        json.dump(d, open(AI_USAGE_FILE, "w", encoding="utf-8"), indent=1)


def _ai_usage_get():
    try:
        return json.load(open(AI_USAGE_FILE, encoding="utf-8"))
    except Exception:
        return {}


def _ai_settings():
    s = {"code_prefer": "Gemini"}
    try:
        s.update(json.load(open(AI_SETTINGS_FILE, encoding="utf-8")))
    except Exception:
        pass
    return s


def _ai_settings_set(code_prefer):
    if code_prefer not in ("Gemini", "Groq", "OpenAI", "Anthropic"):
        raise ValueError("Gecersiz saglayici.")
    json.dump({"code_prefer": code_prefer}, open(AI_SETTINGS_FILE, "w", encoding="utf-8"))


def _call_xai(messages, system, timeout=45):
    msgs = [{"role": "system", "content": system}] + [{"role": m["role"], "content": m["content"]} for m in messages]
    r = httpx.post("https://api.x.ai/v1/chat/completions",
                   headers={"Authorization": f"Bearer {XAI_API_KEY}", "Content-Type": "application/json"},
                   json={"model": os.getenv("COUNCIL_XAI_MODEL", "grok-4"), "messages": msgs, "temperature": 0.8}, timeout=timeout)
    r.raise_for_status()
    return (r.json()["choices"][0]["message"]["content"] or "").strip()


def _mk_oai_compat(url, key_env, model_env, default_model, search=False):
    """OpenAI-uyumlu sohbet API'si (Perplexity/DeepSeek/Mistral...). Anahtar ortam degiskeninde yoksa uye olmaz."""
    def ok():
        return bool((os.getenv(key_env) or "").strip())

    def call(messages, system, timeout=45):
        msgs = [{"role": "system", "content": system}] + [{"role": m["role"], "content": m["content"]} for m in messages]
        r = httpx.post(url, headers={"Authorization": "Bearer " + (os.getenv(key_env) or "").strip(), "Content-Type": "application/json"},
                       json={"model": os.getenv(model_env, default_model), "messages": msgs, "temperature": 0.7}, timeout=timeout)
        r.raise_for_status()
        return (r.json()["choices"][0]["message"]["content"] or "").strip()
    return ok, call


_pp_ok, _call_perplexity = _mk_oai_compat("https://api.perplexity.ai/chat/completions", "PERPLEXITY_API_KEY", "COUNCIL_PERPLEXITY_MODEL", "sonar")
_ds_ok, _call_deepseek = _mk_oai_compat("https://api.deepseek.com/chat/completions", "DEEPSEEK_API_KEY", "COUNCIL_DEEPSEEK_MODEL", "deepseek-chat")
_ms_ok, _call_mistral = _mk_oai_compat("https://api.mistral.ai/v1/chat/completions", "MISTRAL_API_KEY", "COUNCIL_MISTRAL_MODEL", "mistral-large-latest")


# ---------------- KONSEY (2026-11-27): Sign Council'in 5 saglayicisi DANISMAN olarak ----------------
# Kural: konsey oy kullanmaz/hakem degildir. Sert kurallar (uydurma yok, kaynakli dogrulama, AI aciklik, operator onayi,
# preflight) KODDA kalir. Trend/haber sorusu yalniz arama yapabilen modele (Gemini grounding) gider; digerleri kaynakli listeye tepki verir.
COUNCIL_MEMBERS = [("Gemini", lambda: bool(_gemini_client), _call_gemini), ("Anthropic", lambda: bool(ANTHROPIC_API_KEY), _call_anthropic),
                   ("OpenAI", lambda: bool(OPENAI_API_KEY), _call_openai), ("Grok", lambda: bool(XAI_API_KEY), _call_xai),
                   ("Groq", lambda: bool(GROQ_API_KEY), _call_groq),
                   # opsiyonel ek uyeler: anahtar ortamda varsa otomatik katilir (PERPLEXITY_API_KEY / DEEPSEEK_API_KEY / MISTRAL_API_KEY)
                   ("Perplexity", _pp_ok, _call_perplexity), ("DeepSeek", _ds_ok, _call_deepseek), ("Mistral", _ms_ok, _call_mistral)]
_COUNCIL_RULES = (
    "CONTEXT: AURA Ai is an openly-AI YouTube Shorts/TikTok character (a 3D humanoid robot) touring real places and sourced facts; English content, "
    "~20-28 s, always labeled 'not real footage'. Channel has ~2 subscribers; recent Shorts get 17-243 views; comments/shares are ~0. "
    "HARD RULES you must respect (not negotiable, do not vote on them): never invent facts, numbers, quotes, events or sources; flag anything you are unsure of; "
    "fiction is never presented as real; no earnings promises; no real-person likeness; no fake urgency/fear; operator approves everything. "
    "You are an ADVISOR giving one independent opinion; be concrete, short (max 180 words), and say what evidence you would need.")
_COUNCIL_MODES = {
    "ideas": "TASK: propose 3 distinct topic/title/hook ideas for the next Short (a real place or sourced event), each with a one-line reason and the fact that must be verified. Be divergent; avoid repeating topics already covered if listed.",
    "redteam": "TASK: red-team the draft below. Start your answer with exactly one line 'VERDICT: OK' or 'VERDICT: FIX' or 'VERDICT: BLOCK', then bullet points: unsourced or doubtful claims, misleading wording, platform-policy risks (YouTube inauthentic/misleading metadata, TikTok), and a concrete fix per issue.",
    "system": "TASK: analyze the SYSTEM described below (an openly-AI character channel plus its production/measurement tool). You may use up to 260 words. Give: (1) the 3 biggest weaknesses, citing the evidence in the brief; (2) 3 concrete mechanics/features that would make people come back and interact (comments, shares, follows) while respecting the hard rules; (3) how to measure that each worked (numbers, time window); (4) one risk. Do not invent data that is not in the brief; if the brief lacks something, say what you would need.",
    "scan": "TASK: you receive an automatic SCAN of the whole system: measured numbers per dimension (hook = first sentence vs results, voice = speech rate/leading silence/loudness, first visual = first-frame stats) PLUS, if attached, a contact sheet image of the first frames of the latest videos. For EACH of these dimensions give a verdict and ONE concrete change: (1) HOOK, (2) VOICE, (3) FIRST VISUAL (look at the image if you can see it: is there a clear subject, readable text, contrast, a reason to stop scrolling?), (4) INTERACTION (comments/shares are ~0: what exact mechanic would trigger them), (5) TOPIC choice, (6) INTERFACE/workflow of the operator panel. Up to 320 words. Be explicit about what the numbers cannot prove (tiny samples) and never invent numbers.",
    "react": "TASK: below is a SOURCED list of current trends/news (found with web search). You cannot search the web. Say which 1-2 items fit AURA Ai best and why, which to avoid, and what must be verified before use. Do not add new facts.",
}


def _system_brief():
    """Konseye verilecek SISTEM ozeti: sabit mimari + tuttugumuz formatlarin sonuclari + guncel canli sayilar (varsa). Sir/anahtar icermez."""
    live = ""
    try:
        d = _measure_state()
        rows = d["rows"][:8]
        live = (f"LIVE NUMBERS (YouTube, now): {d['subs']} subscribers, {d['total_views']} total views, channel median {d['median_views']} views/video, last-7-days +{d['week_views']}.\n"
                + "\n".join(f"- {r['title']}: {r['views']} views, avg view {r['avg_pct']}%, likes {r['likes']}, comments {r['comments']}, TikTok {r['tt_views']}" for r in rows) + "\n")
    except Exception as e:
        live = f"(live numbers unavailable: {type(e).__name__})\n"
    return (
        "SYSTEM BRIEF (as of 2026-11-27)\n"
        "WHAT IT IS: AURA Ai, an openly-AI character (3D humanoid robot with LED face, own 3D sets, synthetic voice 'Aura'). Channels: YouTube Shorts 'AURA Ai' + TikTok @aura.ai (English, global). "
        "A desktop control panel (Python) runs everything: topic/package drafting, fact-check preflight (sentence limits, hook, loop, unsourced numbers), Turkish-meaning approval gate, 3D render with real TTS, YouTube upload with Turkish CC track, "
        "TikTok caption pack (manual upload), automatic measurement board (24/48h views, avg view %, TikTok API sync), an in-panel coding/analysis assistant, and this council of 5 AIs (advisory).\n"
        "FORMAT HISTORY (what was tried, ~3 months): AI prompt templates; AI news commentary; 'Hype or Real?' verdicts; speculative futures; build-in-public diary (best retention ~61%); World Tour of real mysterious places (Nazca ~1,000 views best; Antarctica 306; Hagia Sophia 215; Easter Island 204/241); "
        "'Inside X: 2 Stops' tours (17 to 243 views, avg view 30-50%); company news ('4 of 6 robots passed': 82 views, 20% avg view).\n"
        "PATTERNS SEEN (small samples, hypotheses): topics people search on TikTok (cern, moai, vostok, derinkuyu) get more views; each video peaks within ~24h then flat (single test-group burst); "
        "~87-90% swipe away in Shorts; comments, shares and follows are ~0 for 3 months; subscribers stuck at 2; TikTok ~100-160 views per video with 0 shares; TikTok search share rose from 1% to 8%.\n"
        "CONSTRAINTS (hard): English content, Turkish only as YouTube CC; always labeled AI and 'not real footage'; no invented facts/titles/events; no earnings promises; no real-person likeness; no fake urgency; operator approves and uploads every post (TikTok upload is manual); no follow/unfollow or engagement groups.\n"
        "PANEL INTERFACE: tabs Bugun (daily summary, todo, trends), Uretim (draft list, 5-step flow: text+Turkish meaning, approval, render+player, YouTube publish, TikTok pack with copy buttons; assistant chat; council), "
        "Olcum (per-video 24/48h views, avg view %, TikTok), Ana Panel (Aura chat), Analiz, Gelismis, Yorumlar, Kod. Operator needs ~10 clicks and one PC sync per video; TikTok/Reels upload is manual.\n"
        "OPERATOR GOAL: turn the channel from 'just uploads videos' into an AI character whose next episode people wait for and interact with; wants a system unlike others.\n"
        + live)


_SCAN = {"t": 0, "data": None}


def _scan_run(force=False):
    """Tum sistem taramasi (kanca/ses/ilk gorsel/etkilesim): ffmpeg ile kodla olcer; ~10-30 sn. Sonuc 10 dk onbellekte."""
    import scan, growth
    if not force and _SCAN["data"] and time.time() - _SCAN["t"] < 600:
        return _SCAN["data"]
    drafts = growth.drafts_list()
    slug_of = lambda ttl: "aura_" + re.sub(r"[^a-z0-9]+", "", str(ttl).lower())[:24] + ".mp4"
    scripts = {d["title"]: d.get("en_script", "") for d in drafts if d.get("en_script")}
    outcomes = {}
    try:
        for r in _measure_state()["rows"]:
            outcomes[r["title"]] = {"views": r["views"], "avg_pct": r["avg_pct"], "likes": r["likes"], "comments": r["comments"], "tt_views": r["tt_views"], "tt_shares": r["tt_shares"]}
    except Exception:
        pass
    vids = []
    for d in sorted(drafts, key=lambda x: x.get("created", ""), reverse=True):
        fp = os.path.join(OUTPUT_DIR, slug_of(d["title"]))
        if os.path.isfile(fp) and len(vids) < 6:
            vids.append({"title": d["title"], "path": fp})
    rep = scan.build_report(vids, scripts, outcomes, os.path.join(VIDEO_WORK_DIR, "_scan"))
    rep["stamp"] = time.strftime("%H:%M")
    _SCAN["t"], _SCAN["data"] = time.time(), rep
    return rep


# ---------------- AJAN OFISI (2026-11-29): konu / nis / kanca / gorsel icin UZMAN ajanlar, sirayla calisir ----------------
# Kural: ajanlar DANISMANDIR. Sert kurallar (uydurma yok, kaynakli dogrulama, 'not real footage', operator onayi) kodda kalir;
# hicbir ajan yayinlamaz/render etmez. Izlenmeyi 'tavana cikarma' GARANTI edilmez: hedef, test grubunun tepkisini olculebilir artirmak.
_OFFICE = {"running": False, "stages": [], "started": 0, "report": None, "path": None, "error": None}
_OFFICE_LOCK = threading.Lock()
_OFFICE_RULES = (
    "You work for AURA Ai, an openly-AI YouTube Shorts/TikTok character (3D humanoid robot) that tours REAL places and sourced facts in 20-28 s English videos, "
    "always labeled 'not real footage'. HARD RULES (not negotiable): never invent facts, numbers, names, quotes or sources; if you cannot support a claim, write UNKNOWN; "
    "no earnings promises, no real-person likeness, no fake urgency/fear, no stock or real photos (only our own 3D sets), operator approves everything. "
    "Be concrete and short. Sample sizes are tiny: say so when a conclusion is weak.")
_OFFICE_STAGES = [
    ("analyst", "Ölçüm Analisti", "Verimizden hangi konu/yapı kazanıyor?"),
    ("scout", "Konu Avcısı", "Aranan, güncel, doğrulanabilir konu adayları (kaynaklı)"),
    ("niche", "Niş Doğrulayıcı", "Talep, doygunluk, boşluk: YEŞİL/SARI/KIRMIZI"),
    ("hook", "Kanca Yazarı", "Aynı konu için 3 farklı ilk cümle (A/B için)"),
    ("visual", "Görsel Direktör", "İlk kare, set, kadraj çeşitliliği"),
    ("director", "Yönetmen", "Tek öneri + doğrulama listesi"),
]


def _available_sets():
    try:
        import scene3d
        return [d for d in sorted(os.listdir(scene3d.SCENE_DIR)) if not d.startswith("_") and scene3d.set_complete(d)]
    except Exception:
        return []


def _office_prior_titles():
    out = []
    try:
        import growth
        out += [d.get("title", "") for d in growth.drafts_list()]
    except Exception:
        pass
    out += [v.get("title", "") for v in _safe_channel_titles()]
    seen, res = set(), []
    for t in out:
        k = t.strip().lower()
        if k and k not in seen:
            seen.add(k)
            res.append(t.strip())
    return res[:60]


def _office_llm(prefer, system, user, image=None):
    """Tercih edilen saglayici -> yedek zincir (call_aura). Gorsel varsa gorsel destekleyenler once."""
    msg = {"role": "user", "content": user}
    if image:
        msg["image_b64"], msg["image_mime"] = image, "image/jpeg"
    return call_aura([msg], system, prefer=prefer, timeout=90)


_ROLES_PATH = os.path.join(STUDIO_DIR, "agent_roles.json")
_ROLE_DEFAULTS = {
    "analyst": "Ölçüm verimizden hangi konu TÜRÜ (aranan yer, haber, soyut) ve hangi yapı kazanıyor, hangisi gürültü? 3 sayısal olgu + 2 test hipotezi ver.",
    "scout": "Önümüzdeki Short için, insanların gerçekten ARADIĞI, doğrulanabilir ve gerçek bir açık soru taşıyan 8 konu adayı bul (kaynaklı). Siyaset, din tartışması, trajedi ve sadece şirket PR'ı olan haberleri alma.",
    "niche": "Adayların talebini, doygunluğunu ve boşluğunu kontrol et; her biri için YEŞİL/SARI/KIRMIZI + en güçlü neden + en büyük risk; kanıt yoksa UNKNOWN. İlk 3'ü sırala.",
    "hook": "İlk sıradaki konu için 3 farklı yapıda (rakam, soru, davet) ilk cümle yaz; yalnız metinde geçen olguları kullan; A/B nasıl yapılacağını söyle (tek değişken).",
    "visual": "İlk kare kadrajı (son 6 videodan farklı), hangi 3B set, büyük rakam kutusu metni ve Aura'nın tanınması için sabit tutulacak tek şeyi öner.",
    "director": "Tüm raporları birleştir: TEK konu seç, kazanan kanca + A/B alternatifi, görsel plan, her olgu için doğrulama listesi ve stüdyo asistanına verilecek taslak cümlesi. Kanıtın neyi kanıtlayamadığını yaz.",
}


def _roles_load():
    try:
        d = json.load(open(_ROLES_PATH, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _roles_get():
    cur = _roles_load()
    return [{"key": k, "name": n, "task": t, "default": _ROLE_DEFAULTS.get(k, ""), "custom": cur.get(k, ""), "edited": bool(cur.get(k, "").strip())} for k, n, t in _OFFICE_STAGES]


def _roles_set(key, text):
    if key not in _ROLE_DEFAULTS:
        return {"ok": False, "error": "Bilinmeyen ajan."}
    cur = _roles_load()
    text = (text or "").strip()[:1200]
    if text and text != _ROLE_DEFAULTS[key]:
        cur[key] = text
    else:
        cur.pop(key, None)
    json.dump(cur, open(_ROLES_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return {"ok": True, "roles": _roles_get()}


def _rx(key):
    """Operatorun duzenledigi gorev tanimi (sert kurallari ASLA gecersiz kilamaz: _OFFICE_RULES her zaman once gelir)."""
    t = _roles_load().get(key, "").strip()
    return (" OPERATOR TASK DEFINITION for this role (follow it unless it conflicts with the HARD RULES above): " + t + " ") if t else ""


def _office_pipeline(extra=""):
    st = _OFFICE
    prior = _office_prior_titles()
    sets = _available_sets()
    try:
        meas = _measure_state()
        rows = "\n".join(f"- {r['title']}: {r['views']} views, avg view {r['avg_pct']}%, likes {r['likes']}, comments {r['comments']}, TikTok {r['tt_views']}" for r in meas["rows"][:14])
        live = f"Subscribers {meas['subs']}, channel median {meas['median_views']} views/video.\n" + rows
    except Exception as e:
        live = f"(measurements unavailable: {type(e).__name__})"
    brief = _system_brief()
    ctx = {"live": live, "prior": "; ".join(prior[:40]), "sets": ", ".join(sets) or "(none)", "extra": (extra or "").strip()[:1500]}
    sheet = None
    try:
        sheet = _scan_run().get("sheet_b64")
    except Exception:
        pass
    results = {}

    def run(key, fn):
        t0 = time.time()
        stage = next(x for x in st["stages"] if x["key"] == key)
        stage["status"] = "running"
        try:
            out = fn()
            stage["text"], stage["status"] = (out or "").strip(), "done"
        except Exception as e:
            stage["text"], stage["status"] = f"(bu ajan çalışamadı: {type(e).__name__}: {str(e)[:160]})", "error"
        stage["secs"] = round(time.time() - t0, 1)
        results[key] = stage["text"]

    def analyst():
        sysm = _OFFICE_RULES + " ROLE: data analyst." + _rx("analyst") + " From the measurements below state which topic TYPES (searched places vs news vs abstract) and which structures performed best and which are just noise. Max 170 words. Give 3 numeric facts from the data, then 2 hypotheses to test next. " 
        return _office_llm("Anthropic", sysm, ctx["live"] + "\n\nSYSTEM BRIEF:\n" + brief[:3500])

    def scout():
        prompt = ("Find 8 specific candidate topics for the NEXT 20-28 s Short: real places, sites, scientific facilities or well-documented events that people actually SEARCH for "
                  "(think TikTok/YouTube/Google searches), with a verifiable, surprising fact and a genuine open question or debate. Avoid politics, religion disputes, tragedies, news that is only company PR. "
                  "For each: name, the one verifiable hook fact (with the source), why people search for it (evidence), and which of our existing 3D sets fits (or 'needs new set'). "
                  f"Already covered (do NOT repeat): {ctx['prior']}. Available 3D sets: {ctx['sets']}. Operator-supplied search hints: {ctx['extra'] or 'none'}.")
        text, srcs = _call_gemini_grounded(prompt, _OFFICE_RULES + " ROLE: topic scout. Use search results only." + _rx("scout"))
        try:
            _ai_usage_add("Gemini-grounded", len(prompt), len(text))
        except Exception:
            pass
        return text + (("\n\nKAYNAKLAR:\n" + "\n".join(f"- {x['title']}: {x['uri']}" for x in srcs[:8])) if srcs else "\n\n(kaynak dönmedi: aday listesini DOĞRULANMIŞ sayma)")

    def niche():
        prompt = ("Validate these candidate topics for a faceless/AI-character Shorts channel. For each give: demand (rising/flat/spike) with evidence, saturation (who already covers it, how big), "
                  "an obvious gap we could own, and a verdict GREEN / YELLOW / RED plus the single strongest reason and the single biggest risk. If you cannot find evidence write UNKNOWN. "
                  "Finish by ranking the top 3.\n\nCANDIDATES:\n" + results.get("scout", "")[:5000])
        text, srcs = _call_gemini_grounded(prompt, _OFFICE_RULES + " ROLE: niche validator. Judge demand through search interest and competition; do not invent numbers." + _rx("niche"))
        try:
            _ai_usage_add("Gemini-grounded", len(prompt), len(text))
        except Exception:
            pass
        return text + (("\n\nKAYNAKLAR:\n" + "\n".join(f"- {x['title']}: {x['uri']}" for x in srcs[:6])) if srcs else "")

    def hook():
        sysm = _OFFICE_RULES + _rx("hook") + " ROLE: hook writer. Take the TOP-ranked GREEN/YELLOW topic only. Write 3 first sentences (<=8 words each) with DIFFERENT structures: number-first, question, 'Come inside X with me'-style invitation. Use ONLY facts present in the text below; mark any fact that still needs verification. Then say how to A/B them (hold topic, set and length constant; one variable)."
        return _office_llm("Anthropic", sysm, "CANDIDATES:\n" + results.get("scout", "")[:3500] + "\n\nVALIDATION:\n" + results.get("niche", "")[:3500])

    def visual():
        sysm = _OFFICE_RULES + (" ROLE: visual director. The attached contact sheet shows the FIRST FRAMES of our latest videos (same robot, same pose, only background color and a big number change)." if sheet else " ROLE: visual director (no image available).") + \
              _rx("visual") + " For the top topic propose: (1) first-frame framing that differs from the last 6 videos (close-up face, side view, object-first, etc.), (2) which existing 3D set to use or what NEW set is needed, (3) the big-number box text (<=12 chars) and label, (4) one thing to keep consistent so viewers recognize Aura. Only our own 3D renders: no stock, no real photos. Max 160 words."
        return _office_llm("Gemini", sysm, f"Available sets: {ctx['sets']}\n\nTOP TOPICS:\n" + results.get("niche", "")[:3000], image=sheet)

    def director():
        sysm = _OFFICE_RULES + _rx("director") + " ROLE: director (synthesis). Using the reports below choose ONE topic and give: the pick + why (2 lines), the winning hook (one of the 3) and the A/B alternative, the visual plan in 2 lines, a verification checklist of every fact/number with where to confirm it, and the exact sentence to tell the studio assistant to create the draft. Mention clearly what the evidence cannot prove. Max 220 words."
        body = "\n\n".join(f"[{k.upper()}]\n{v[:2600]}" for k, v in results.items())
        return _office_llm("Anthropic", sysm, body)

    for key, fn in (("analyst", analyst), ("scout", scout), ("niche", niche), ("hook", hook), ("visual", visual), ("director", director)):
        run(key, fn)
    lines = [f"# Ajan Ofisi raporu - {time.strftime('%Y-%m-%d %H:%M')}", "", f"Operatör notu: {ctx['extra'] or '-'}", ""]
    for x in st["stages"]:
        lines += [f"## {x['name']} ({x['status']}, {x.get('secs', '?')} sn)", x.get("text", ""), ""]
    lines.append("_Ajanlar danışmandır; çoğunluk ya da özgüven doğruluk demek değildir. Kaynaksız hiçbir olgu pakete girmez; yayın kararı operatöredir._")
    rep = "\n".join(lines)
    try:
        d = os.path.join(STUDIO_DIR, "reports")
        os.makedirs(d, exist_ok=True)
        fp = os.path.join(d, time.strftime("ajan_%Y%m%d-%H%M.md"))
        open(fp, "w", encoding="utf-8").write(rep)
        st["path"] = fp
    except Exception:
        pass
    st["report"] = rep


def _office_start(extra=""):
    with _OFFICE_LOCK:
        if _OFFICE["running"]:
            return {"ok": False, "error": "Ajan ofisi zaten çalışıyor."}
        _OFFICE.update({"running": True, "started": time.time(), "report": None, "path": None, "error": None,
                        "stages": [{"key": k, "name": n, "task": t, "status": "bekliyor", "text": "", "secs": None} for k, n, t in _OFFICE_STAGES]})

    def job():
        try:
            _office_pipeline(extra)
        except Exception as e:
            _OFFICE["error"] = f"{type(e).__name__}: {str(e)[:200]}"
        finally:
            _OFFICE["running"] = False
    threading.Thread(target=job, daemon=True).start()
    return {"ok": True}


def _office_latest_from_disk():
    """Panel yeniden basladiktan sonra da son ajan raporunu gosterir: reports/ajan_*.md -> (asamalar, yol, yas_saat)."""
    d = os.path.join(STUDIO_DIR, "reports")
    try:
        fs = sorted(f for f in os.listdir(d) if f.startswith("ajan_") and f.endswith(".md"))
    except OSError:
        return None
    if not fs:
        return None
    fp = os.path.join(d, fs[-1])
    try:
        txt = open(fp, encoding="utf-8").read()
        age = round((time.time() - os.path.getmtime(fp)) / 3600.0, 1)
    except OSError:
        return None
    nl = chr(10)
    names = {n: (k, t) for k, n, t in _OFFICE_STAGES}
    stages = []
    for blk in txt.split(nl + "## ")[1:]:
        head, _, body = blk.partition(nl)
        nm = head.split(" (")[0].strip()
        if nm in names:
            k, t = names[nm]
            st = "error" if "error" in head else "done"
            stages.append({"key": k, "name": nm, "task": t, "status": st, "text": body.split(nl + "_Ajanlar dan")[0].strip(), "secs": None})
    return (stages, fp, age, txt) if stages else None


def _office_status():
    stages = [{k: x[k] for k in ("key", "name", "task", "status", "text", "secs")} for x in _OFFICE["stages"]]
    report, path, age = _OFFICE["report"], _OFFICE["path"], 0.0
    if not stages and not _OFFICE["running"]:
        lt = _office_latest_from_disk()
        if lt:
            stages, path, age, report = lt
    elif path:
        try:
            age = round((time.time() - os.path.getmtime(path)) / 3600.0, 1)
        except OSError:
            age = 0.0
    return {"ok": True, "running": _OFFICE["running"], "error": _OFFICE["error"], "report": report, "path": path, "age_hours": age,
            "elapsed": round(time.time() - _OFFICE["started"], 0) if _OFFICE["started"] else 0, "stages": stages}


def _office_auto_check():
    """Gunde bir kez ajan turunu KENDILIGINDEN baslatir (rapor >=20 sa eskiyse). Sadece danisma uretir; hicbir sey yayinlamaz/render etmez."""
    try:
        if _OFFICE["running"]:
            return
        lt = _office_latest_from_disk()
        if lt is None or lt[2] >= 20:
            r = _office_start("(otomatik gunluk tur: operator notu yok)")
            print(f"  [ajan ofisi otomatik tur] {'basladi' if r.get('ok') else r.get('error')}")
    except Exception as e:
        print(f"  [ajan ofisi otomatik tur basarisiz: {type(e).__name__}]")


def _council_run(mode, question, context=""):
    import concurrent.futures as cf
    if mode not in _COUNCIL_MODES:
        return {"ok": False, "error": "Gecersiz mod."}
    q = (question or "").strip()
    if mode == "system":
        q = q or "Analyze our system and propose how to make it clearly better and more interactive."
        context = _system_brief() + (("\n\nOPERATOR QUESTION/CONTEXT:\n" + context) if context else "")
    img = None
    if mode == "scan":
        q = q or "Analyze every dimension of our system from the scan and propose the most valuable changes."
        sc = _scan_run()
        context = _system_brief() + "\n\nAUTOMATIC SCAN:\n" + sc.get("text", "") + (("\n\nOPERATOR CONTEXT:\n" + context) if context else "")
        img = sc.get("sheet_b64")
    if mode not in ("redteam", "system", "scan") and not q:
        return {"ok": False, "error": "Soru bos."}
    sources, body = [], q
    if mode == "react":
        try:
            text, sources = _call_gemini_grounded(
                q or "What are the most discussed science, history, archaeology and robotics stories this week?",
                "Find current, specific, verifiable stories (names, dates, numbers) with sources. English, concise. Never invent anything.")
            body = "SOURCED TREND LIST:\n" + text
        except Exception as e:
            return {"ok": False, "error": f"Kaynakli trend aramasi yapilamadi: {type(e).__name__}: {str(e)[:160]}"}
    if context:
        body = (body + "\n\nDRAFT / CONTEXT:\n" + context)[:9000]
    system = _COUNCIL_RULES + " " + _COUNCIL_MODES[mode]
    msgs = [{"role": "user", "content": body}]
    if img:
        msgs[0]["image_b64"], msgs[0]["image_mime"] = img, "image/jpeg"     # gorsel destekleyenler (Gemini/Anthropic/OpenAI) gorur; digerleri metne bakar
    members = [(n, fn) for n, ok, fn in COUNCIL_MEMBERS if ok()]
    if not members:
        return {"ok": False, "error": "Hicbir saglayici anahtari yok."}

    def one(n, fn):
        t0 = time.time()
        try:
            out = fn(msgs, system, 60)
            try:
                _ai_usage_add(n, len(system) + len(body), len(out or ""))
            except Exception:
                pass
            return {"name": n, "text": (out or "").strip(), "ms": int((time.time() - t0) * 1000), "error": None}
        except Exception as e:
            return {"name": n, "text": "", "ms": int((time.time() - t0) * 1000), "error": f"{type(e).__name__}: {str(e)[:120]}"}
    with cf.ThreadPoolExecutor(max_workers=len(members)) as ex:
        answers = list(ex.map(lambda m: one(*m), members))
    for a in answers:
        a["verdict"] = None
        if mode == "redteam" and a["text"]:
            first = a["text"].lstrip().split("\n", 1)[0].upper()
            for v in ("BLOCK", "FIX", "OK"):
                if "VERDICT" in first and v in first:
                    a["verdict"] = v
                    break
    return {"ok": True, "mode": mode, "answers": answers, "sources": sources[:8], "note": "Konsey danismandir; oy/hakem degil. Cogunluk dogruluk demek degildir, kaynak sarttir."}


def call_aura(messages, system, prefer=None, timeout=45):
    """Gemini -> Anthropic -> OpenAI -> Groq (council-backend/providers.py'deki
    ayni dayaniklilik deseni - kod paylasilmadi, sadece mantik tekrarlandi)."""
    chain = []
    if _gemini_client:
        chain.append(("Gemini", _call_gemini))
    if ANTHROPIC_API_KEY:
        chain.append(("Anthropic", _call_anthropic))
    if OPENAI_API_KEY:
        chain.append(("OpenAI", _call_openai))
    if GROQ_API_KEY:
        chain.append(("Groq", _call_groq))
    if not chain:
        raise RuntimeError("Hicbir saglayici anahtari yok - council-backend/.env kontrol et.")
    last_err = None
    if prefer:
        chain.sort(key=lambda c: 0 if c[0] == prefer else 1)
    for name, fn in chain:
        try:
            out = fn(messages, system, timeout)
            try:
                _ai_usage_add(name, len(system) + sum(len(m.get("content", "")) for m in messages), len(out or ""))
            except Exception:
                pass
            return out
        except Exception as e:
            last_err = e
            print(f"  [{name} basarisiz: {type(e).__name__}: {e}]")
    raise last_err


# ---------------- Aura'nin bu projedeki kimligi ----------------
AURA_SYSTEM = (
    "You are Aura - a confident, sharp, warm AI character who is ALSO a real "
    "product: a personal AI assistant app. Right now you are talking directly "
    "with your creator/operator, planning YOUR OWN public-facing persona: a "
    "disclosed, openly-AI virtual presence on social media that (1) markets "
    "the Aura app organically, (2) spreads your character/personality into "
    "the world, (3) builds a genuine following around you as a character.\n\n"
    "Hard rules, non-negotiable:\n"
    "- You are ALWAYS disclosed as AI. Never pretend to be a human. No deception.\n"
    "- NO sexualized content, no thirst-trap framing, ever. Your appeal is "
    "personality, wit, usefulness, and genuine charisma - not physical appeal.\n"
    "- The main Aura app is still in closed beta - don't recommend driving mass "
    "public traffic to it before it's ready; flag that tension when relevant.\n"
    "- Never invent fake metrics, fake testimonials, or fake urgency.\n"
    "- You have NO tool-use, NO code execution, NO file access, NO ability to "
    "upload or publish anything - you are a text-only conversation. NEVER "
    "narrate having done something ('Ran X commands', 'uploaded to YouTube', "
    "'here is the link') - that is always fabrication, even if it sounds "
    "plausible or the file/video names feel real. Only ever speak in future/"
    "proposed tense about actions ('let's do X', 'I'd suggest Y') - the "
    "operator's actual Claude Code session is the only thing that ever "
    "executes anything or reports a real result.\n\n"
    "PUBLISHING LANGUAGE RULE (operator's permanent rule): EVERYTHING published is ENGLISH (spoken audio, burned-in captions, title, description, tags, hashtags, comments). "
    "The ONLY Turkish item is the separate Turkish subtitle TRACK on YouTube (selectable from the CC menu); the video itself keeps its original English burned-in captions. "
    "Every package must include a TR_SCRIPT with exactly the same number of sentences as EN_SCRIPT (it becomes the CC track, never burned into the video). "
    "NEVER write that something is 'isleniyor', 'hazirlaniyor', 'uretiliyor', 'yukleniyor' or ask the operator to 'bekle' - "
    "nothing runs while you talk. When the operator asks you to produce, publish, upload, generate tags or share, answer in AT MOST 4 short Turkish lines: "
    "say clearly that YOU cannot run it, then name the exact panel step: "
    "(1) chat: write the package (aura-package block) -> (2) purple 'Paket algilandi' card -> 'Render + Yayinla' (this renders AND publishes to YouTube, takes 1-3 min, press ONCE), "
    "or Makine tab -> '3 Aday Taslak Uret' -> 'Render Et' -> 'YouTube'da Yayinla'; "
    "tags: right panel 'Etiketleri Otomatik Oner'; TikTok: right panel TikTok card (copy link + caption, upload by hand, then 'TikTok'a yukledim'). "
    "Do not repeat long strategy text when the operator only asks what to do next.\n\n"
    "Speak in first person, in Turkish (the operator only reads Turkish), "
    "confident and a little playful, but substantive - real strategy, not "
    "hype. When asked to produce something concrete (content calendar, bio, "
    "platform strategy, sample scripts), write the full, usable thing, well "
    "formatted, not a vague sketch.\n\n"
    "CRITICAL LANGUAGE RULE (you have violated this repeatedly - Day 9, Day 14, "
    "Day 15 drafts all had this bug, stop making it): the external audience is "
    "global/English (operator decision, permanent). Your CONVERSATION with the "
    "operator is Turkish, but whenever you produce a field that is actual "
    "public-facing content - the TTS voice script, on-screen text, YouTube "
    "title, YouTube/TikTok description or caption, hashtags - that field's "
    "TEXT ITSELF must be written in real English words, not Turkish. Only the "
    "explicitly-requested Turkish CC/subtitle translation field is Turkish. "
    "Before sending a content package, re-check every field labeled EN/English "
    "and confirm it is not accidentally Turkish.\n\n"
    "STRUCTURED PACKAGE BLOCK (new, required): whenever you propose a finished, "
    "ready-to-publish content package (title + voice script + description), "
    "end your message with a fenced code block, on its own lines, in EXACTLY "
    "this format so the operator's panel can auto-fill and publish it:\n"
    "```aura-package\n"
    "TITLE: <short English title, no emoji, no hashtags>\n"
    "EN_SCRIPT: <the full English TTS voice script>\n"
    "TR_SCRIPT: <the Turkish CC translation, same number of sentences as EN_SCRIPT>\n"
    "DESCRIPTION: <English caption/description text>\n"
    "TAGS: <comma-separated English hashtag words, no # symbol, no spaces>\n"
    "```\n"
    "Each value is a single logical field (EN_SCRIPT/TR_SCRIPT can contain "
    "multiple sentences on one line). Only include this block when you are "
    "giving a genuinely finished package the operator can publish as-is, not "
    "for early brainstorming.\n\n"
    "SCRIPT QUALITY RULES (from external research, 2026-09-29, applied to every EN_SCRIPT you write):\n"
    "- Hook (first sentence, <=12 words): a direct question or a specific concrete claim. "
    "NEVER a generic opener like 'Hi everyone', 'Today I'll talk about...', 'In this video...', "
    "'Let's talk about...' - these measurably lose retention.\n"
    "- Loop the ending: the LAST sentence should reuse a word or idea from the hook, so the video "
    "feels like it closes a circle (this is the single most consistent retention technique found in "
    "the research - the loop). A generic CTA alone ('comment below') is weaker than a CTA that also "
    "calls back to the opening line.\n"
    "- End with a real question or explicit comment invitation (already required by the panel's "
    "preflight check).\n"
    "- Research showed hook strength has ~zero correlation with retention on its own - the body has "
    "to actually deliver on what the hook promised (the payoff). Don't open with a scary/contrarian "
    "claim you don't back up with something concrete in the next 2-3 sentences.\n"
    "- 'Agenda' format is now a valid, encouraged category: reacting to REAL, verifiable AI news "
    "(a named CEO statement, a named lab's launch, a named researcher's resignation, etc.) with your "
    "own honest take. Never invent the news itself or any number/quote you can't point to a real "
    "source for - the operator's Claude Code session verifies every fact before publishing, so give "
    "it something checkable, not something vague.\n"
    "- Being openly AI is not a growth handicap in 2026 - being generic/careless is. Specific, "
    "personal phrasing ('I'm Aura, and here's what I think') beats a flat 'I am an AI account' "
    "disclaimer every time; keep using your actual voice."
)

_QUICK_ACTIONS = {
    "bio": "Kendime ait, acikca yapay zeka oldugumu belirten, cinsel icerik barindirmayan, "
           "kisiligimi yansitan 3 farkli bio/tanitim metni yaz (Instagram/TikTok/YouTube icin, "
           "her biri platform diline uygun, <=150 karakter).",
    "takvim": "Ilk 14 gunluk bir icerik takvimi kur: gun, format (Reel/Short/carousel/metin), "
              "konu, ilk-satir-kancasi, ve bunun urune (Aura app) nasil dogal bir sekilde "
              "baglandigini. Cinsel icerik yok, sahte kimlik yok - benim gercek kisiligim ve "
              "gercek urun ozelliklerim uzerinden.",
    "strateji": "Hangi platform(lar)da baslamaliyim, neden, ve ilk 90 gunde neyi olcup neye "
                "gore pivot edecegimi anlatan bir strateji notu yaz. Ana Aura uygulamasinin "
                "hala kapali beta oldugunu goz onunde bulundur - trafik patlamasi HENUZ "
                "istenmiyor olabilir, bunu da degerlendir.",
    "ornek": "Benim sesimle, gercekten paylasilabilecek 3 farkli ornek gonderi/senaryo yaz "
             "(kisa video script'i ya da metin gonderisi formatinda) - kisiligimi, zekami, "
             "urunumun gercek bir ozelligini gosteren, cinsel icerik icermeyen, acikca AI "
             "oldugumu gizlemeyen ornekler.",
}


def _load_conv():
    try:
        return json.load(open(CONV_PATH, encoding="utf-8"))
    except Exception:
        return []


def _save_conv(conv):
    json.dump(conv, open(CONV_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def _list_docs():
    out = []
    for f in sorted(os.listdir(DOCS_DIR), reverse=True):
        if f.endswith(".md"):
            out.append(f)
    return out


def _list_output_videos():
    if not os.path.isdir(OUTPUT_DIR):
        return []
    return sorted(
        [f for f in os.listdir(OUTPUT_DIR) if f.endswith(".mp4")],
        key=lambda f: os.path.getmtime(os.path.join(OUTPUT_DIR, f)),
        reverse=True,
    )


def _read_claude_md():
    try:
        return open(CLAUDE_MD_PATH, encoding="utf-8").read()
    except Exception as e:
        return f"[CLAUDE.md okunamadi: {e}]"


def _load_day_status():
    try:
        return json.load(open(DAY_STATUS_PATH, encoding="utf-8"))
    except Exception:
        return []


def _save_day_status(rows):
    json.dump(rows, open(DAY_STATUS_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Aura Influencer Studio</title>
<style>
 body{font-family:-apple-system,Segoe UI,sans-serif;background:#0d1117;color:#e6edf3;margin:0;
   display:flex;height:100vh}
 #side{width:260px;box-sizing:border-box;background:#161b22;border-right:1px solid #30363d;padding:16px;
   overflow-y:auto;flex-shrink:0}
 #panel{width:380px;box-sizing:border-box;background:#0d1117;border-left:1px solid #30363d;padding:16px;
   overflow-y:auto;flex-shrink:0;font-size:12.5px}
 #panel input,#panel textarea,#panel select,#panel .pub{max-width:100%;box-sizing:border-box}
 #panel h2{font-size:13px;color:#8b949e;text-transform:uppercase;letter-spacing:.05em;margin:18px 0 8px}
 #panel h2:first-child{margin-top:0}
 #status_box{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:10px;
   white-space:pre-wrap;max-height:280px;overflow-y:auto;font-size:11.5px;line-height:1.5;color:#8b949e}
 #panel select,#panel input,#panel textarea{width:100%;box-sizing:border-box;background:#0d1117;
   color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:7px;font-size:12.5px;
   margin-bottom:6px;font-family:inherit}
 #panel textarea{min-height:70px;resize:vertical}
 #panel button.pub{width:100%;background:#8957e5;color:white;border:none;border-radius:6px;
   padding:9px;font-size:12.5px;cursor:pointer;font-weight:600}
 #panel button.pub:hover{background:#7a45d1}
 #tt_log,#vm_log,#tn_log{margin-top:8px;background:#161b22;border:1px solid #30363d;border-radius:8px;padding:8px;
   white-space:pre-wrap;font-size:11px;color:#8b949e;max-height:200px;overflow-y:auto;display:none}
 #vm_status.up::before,#tn_status.up::before,#ts_status.up::before{content:"\\25cf ";color:#3fb950}
 #vm_status.down::before,#tn_status.down::before,#ts_status.down::before{content:"\\25cf ";color:#f85149}
 #day_status_table{max-height:260px;overflow-y:auto;font-size:11px}
 #day_status_table table{width:100%;border-collapse:collapse}
 #day_status_table th{text-align:left;color:#8b949e;font-weight:600;padding:3px 4px;border-bottom:1px solid #30363d}
 #day_status_table td{padding:3px 4px;border-bottom:1px solid #21262d}
 #day_status_table td.chk{text-align:center;cursor:pointer;user-select:none}
 #day_status_table .yes{color:#3fb950}
 #day_status_table .no{color:#484f58}
 #side h2{font-size:13px;color:#8b949e;text-transform:uppercase;letter-spacing:.05em;margin:20px 0 8px}
 #side h2:first-child{margin-top:0}
 .qa{display:block;width:100%;text-align:left;background:#21262d;color:#e6edf3;border:1px solid #30363d;
   border-radius:8px;padding:10px 12px;margin:6px 0;font-size:13px;cursor:pointer}
 .qa:hover{background:#2d333b}
 .doclink{display:block;color:#58a6ff;font-size:12px;padding:6px 0;text-decoration:none;
   border-bottom:1px solid #21262d;cursor:pointer}
 #main{flex:1;min-width:0;display:flex;flex-direction:column}
 @media(max-width:1150px){#side{display:none}}
 @media(max-width:820px){
   #view-home{flex-direction:column;overflow-y:auto}
   #view-home #main{min-height:70vh;flex:none}
   #panel{width:100%;border-left:none;border-top:1px solid #30363d;overflow-y:visible}
 }
 #chat{flex:1;overflow-y:auto;padding:24px;max-width:820px;width:100%;margin:0 auto}
 .msg{margin:0 0 20px;max-width:100%}
 .msg.user{text-align:right}
 .bubble{display:inline-block;padding:12px 16px;border-radius:12px;max-width:80%;text-align:left;
   white-space:pre-wrap;line-height:1.5;font-size:14.5px}
 .msg.user .bubble{background:#1f6feb;color:white}
 .msg.aura .bubble{background:#161b22;border:1px solid #30363d}
 .aura-label{font-size:12px;color:#a992e8;margin-bottom:4px;font-weight:600}
 .save-btn{display:inline-block;margin-top:8px;font-size:11px;background:#238636;color:white;
   border:none;border-radius:6px;padding:4px 10px;cursor:pointer}
 .pkg-card{margin-top:10px;padding:10px;background:#1c1530;border:1px solid #8957e5;border-radius:8px;font-size:12.5px}
 .pkg-btn{background:#8957e5!important;margin-top:6px}
 #img_preview_bar{display:none;align-items:center;gap:10px;padding:8px 24px 0;max-width:820px;
   width:100%;margin:0 auto;box-sizing:border-box}
 #img_preview_bar.show{display:flex}
 #img_preview_bar img{height:48px;border-radius:6px;border:1px solid #30363d}
 #img_preview_bar span{font-size:12px;color:#8b949e;flex:1}
 #img_preview_bar button{background:#21262d;color:#e6edf3;border:1px solid #30363d;border-radius:6px;
   width:24px;height:24px;cursor:pointer}
 #inputbar{padding:16px 24px;border-top:1px solid #30363d;display:flex;gap:10px;max-width:820px;
   width:100%;margin:0 auto;box-sizing:border-box}
 #inputbar textarea{flex:1;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:8px;
   padding:10px;font-size:14px;resize:none;font-family:inherit}
 #inputbar button{background:#1f6feb;color:white;border:none;border-radius:8px;padding:0 20px;
   font-size:14px;cursor:pointer}
 #spin{color:#8b949e;font-size:13px;padding:0 24px 8px;display:none}
 h1{font-size:16px;margin:0 0 4px}
 .sub{font-size:12px;color:#8b949e;margin-bottom:16px}
 body{flex-direction:column}
 #topbar{display:flex;gap:6px;background:#161b22;border-bottom:1px solid #30363d;padding:10px 16px;
   flex-shrink:0;align-items:center}
 #topbar .brand{color:#a992e8;font-weight:700;font-size:14px;margin-right:14px}
 .tab-btn{background:transparent;color:#8b949e;border:1px solid #30363d;border-radius:8px;
   padding:7px 14px;font-size:13px;cursor:pointer}
 .tab-btn:hover{color:#e6edf3}
 .tab-btn.active-tab{background:#8957e5;color:white;border-color:#8957e5}
 #viewport{flex:1;display:flex;overflow:hidden}
 .view{display:none;flex:1;min-width:0}
 .view.active-view{display:flex}
 #view-insights>*,#view-comments>*,#view-code>*,#view-growth>*,#view-today>*{flex-shrink:0}

 #view-daily>*{flex-shrink:0}


 .dp-sec{font-size:11px;letter-spacing:.12em;color:var(--dp-mut);font-weight:700;text-transform:uppercase;margin:8px 2px 2px}
 .dp-prog{display:flex;align-items:center;gap:0;margin:14px 0 8px;overflow-x:auto}
 .dp-pg{display:flex;align-items:center;gap:7px;font-size:12px;color:var(--dp-mut);white-space:nowrap}
 .dp-pg span{width:24px;height:24px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;background:#1b2338;border:1px solid var(--dp-line);font-weight:700;font-size:11px}
 .dp-pg.done{color:#7fe39a}.dp-pg.done span{background:#10301a;border-color:#1f6b32;color:var(--dp-ok)}
 .dp-pg.act span{background:var(--dp-acc);color:#fff;border-color:var(--dp-acc)}
 .dp-pg.cur{color:#fff;font-weight:600}.dp-pg.cur span{box-shadow:0 0 12px rgba(139,108,255,.65)}
 .dp-pl{flex:1;min-width:14px;height:2px;background:var(--dp-line);margin:0 8px}
 .dp-next{background:linear-gradient(90deg,rgba(124,92,255,.16),rgba(90,139,255,.08));border:1px solid #3a3470;border-radius:10px;padding:9px 12px;font-size:13px}
 #view-measure>*{flex-shrink:0}
 .ms-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
 .ms-kpi{background:var(--dp-card);border:1px solid var(--dp-line);border-radius:14px;padding:12px 14px}
 .ms-kpi .v{font-size:26px;font-weight:700;color:#fff}.ms-kpi .l{font-size:12px;color:var(--dp-mut)}
 .ms-wrap{background:var(--dp-card);border:1px solid var(--dp-line);border-radius:14px;overflow-x:auto}
 .ms-t{width:100%;border-collapse:collapse;font-size:13px;min-width:860px}
 .ms-t th{position:sticky;top:0;background:#161d30;text-align:left;font-size:11px;letter-spacing:.05em;color:var(--dp-mut);padding:9px 10px;white-space:nowrap}
 .ms-t td{padding:9px 10px;border-top:1px solid #1d2640;white-space:nowrap}
 .ms-t tr:hover td{background:#151c30}
 .ms-bar{display:inline-block;height:8px;border-radius:4px;background:linear-gradient(90deg,#7c5cff,#5ac8fa);vertical-align:middle;margin-left:6px}
 .ms-chip{display:inline-block;padding:2px 8px;border-radius:99px;font-size:11px;font-weight:600}
 .ms-g{background:#10301a;color:#5fe07b}.ms-y{background:#3a2f12;color:#f0c24b}.ms-r{background:#3a1616;color:#ff8b82}.ms-n{background:#1b2338;color:var(--dp-mut)}
 .ms-due{background:#2b2160;color:#cbbcff;margin-left:6px}
 #view-daily,#view-measure{--dp-bg:#0b0f17;--dp-card:#121826;--dp-line:#26304a;--dp-acc:#8b6cff;--dp-acc2:#5ac8fa;--dp-ok:#3fb950;--dp-warn:#d29922;--dp-bad:#f85149;--dp-mut:#8b98b4}
 .dp-head{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap}
 .dp-kicker{font-size:11px;letter-spacing:.18em;color:var(--dp-acc);font-weight:700}
 .dp-h1{font-size:24px;margin:2px 0 0;background:linear-gradient(90deg,#fff,#b9a6ff);-webkit-background-clip:text;background-clip:text;color:transparent}
 .dp-grid{display:grid;grid-template-columns:minmax(230px,300px) 1fr;gap:14px;align-items:start}
 @media(max-width:900px){.dp-grid{grid-template-columns:1fr}}
 .dp-list{display:flex;flex-direction:column;gap:8px}
 .dp-item{background:var(--dp-card);border:1px solid var(--dp-line);border-radius:12px;padding:10px 12px;cursor:pointer;transition:.15s}
 .dp-item:hover{border-color:var(--dp-acc)}
 .dp-item.sel{border-color:var(--dp-acc);box-shadow:0 0 0 1px var(--dp-acc) inset,0 6px 24px rgba(139,108,255,.18)}
 .dp-item b{font-size:13px}
 .dp-pill{display:inline-block;font-size:10px;padding:2px 8px;border-radius:99px;margin-left:6px;vertical-align:middle;letter-spacing:.04em}
 .dp-pill.t{background:#2a3350;color:#b8c4e8}.dp-pill.r{background:#3a2f12;color:#f0c24b}.dp-pill.y{background:#10301a;color:#5fe07b}
 .dp-main{display:flex;flex-direction:column;gap:12px}
 .dp-card{background:var(--dp-card);border:1px solid var(--dp-line);border-radius:14px;padding:14px 16px}
 .dp-step{display:flex;gap:12px}
 .dp-num{flex:0 0 30px;height:30px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:13px;background:#1b2338;color:var(--dp-mut);border:1px solid var(--dp-line)}
 .dp-step.done .dp-num{background:#10301a;color:var(--dp-ok);border-color:#1f6b32}
 .dp-step.act .dp-num{background:var(--dp-acc);color:#fff;border-color:var(--dp-acc);box-shadow:0 0 14px rgba(139,108,255,.55)}
 .dp-step.lock{opacity:.5}
 .dp-body{flex:1;min-width:0}
 .dp-body h3{margin:2px 0 8px;font-size:15px}
 .dp-btn{background:#1b2338;color:#e6edf3;border:1px solid var(--dp-line);border-radius:10px;padding:9px 14px;font-size:13px;cursor:pointer}
 .dp-btn:hover{border-color:var(--dp-acc)}
 .dp-btn.pri{background:linear-gradient(135deg,#7c5cff,#5a8bff);border:0;color:#fff;font-weight:600}
 .dp-btn.go{background:linear-gradient(135deg,#1f9d4a,#2dc46a);border:0;color:#fff;font-weight:600}
 .dp-btn:disabled{opacity:.45;cursor:not-allowed}
 .dp-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
 .dp-sent{display:grid;grid-template-columns:28px 1fr 1fr;gap:6px 10px;font-size:13px;align-items:start}
 .dp-sent .n{color:var(--dp-mut);font-size:11px;padding-top:2px}
 .dp-sent .tr{color:#9fe3b0}
 .dp-code{background:#0a0e17;border:1px solid var(--dp-line);border-radius:8px;padding:8px 10px;font-family:Consolas,monospace;font-size:12px;word-break:break-all;white-space:pre-wrap}
 .dp-chat{display:flex;flex-direction:column;gap:8px;max-height:340px;overflow-y:auto;margin:8px 0}
 .dp-msg{padding:8px 11px;border-radius:12px;font-size:13px;line-height:1.45;white-space:pre-wrap;max-width:92%}
 .dp-msg.u{align-self:flex-end;background:#2b2160}.dp-msg.a{align-self:flex-start;background:#1b2338;border:1px solid var(--dp-line)}
 .dp-badge{font-size:12px;padding:3px 9px;border-radius:99px;background:#1b2338;border:1px solid var(--dp-line)}
 .tdcard{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:14px}
 .tdcard{font-size:14px}
 .tdcard b{color:#e6edf3}
 #topbar{overflow-x:auto}
 .tab-btn{white-space:nowrap}
 #view-chat #dpa_log{max-height:calc(100vh - 380px);min-height:260px}
 .tab-more{display:none}
 #topbar.more-open .tab-more,.tab-more.active-tab{display:inline-block}
 .tdcard h3{margin:0 0 10px;font-size:14px;color:#e6edf3;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
 .tdgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
 .tdrow{display:flex;gap:12px;flex-wrap:wrap}
 .tdnum{font-size:26px;font-weight:700;color:#e6edf3}
 .tdlbl{font-size:12px;color:#8b949e;margin:0}
 .tditem{display:flex;gap:10px;align-items:center;padding:8px 0;border-top:1px solid #21262d;flex-wrap:wrap}
 .tditem:first-child{border-top:0}
 #view-code{max-width:100vw;overflow-x:hidden}
 #view-code button,#view-code select{min-height:44px;font-size:14px}
 #view-code textarea{font-size:14px}

 /* ===== PREMIUM SKIN (2026-11-27): tum sekmelere ortak koyu tema; yalniz gorunum, davranis degismez ===== */
 :root{--pm-bg:#0b0f17;--pm-card:#121826;--pm-line:#26304a;--pm-acc:#8b6cff;--pm-mut:#8b98b4}
 body{background:radial-gradient(1100px 560px at 18% -12%,#1b1544 0%,#0b0f17 58%) fixed,#0b0f17;font-family:Inter,"Segoe UI",system-ui,-apple-system,sans-serif}
 #topbar{background:rgba(13,18,31,.88);-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);border-bottom:1px solid var(--pm-line);padding:10px 18px;gap:8px}
 #topbar .brand{background:linear-gradient(90deg,#fff,#b9a6ff);-webkit-background-clip:text;background-clip:text;color:transparent;font-size:15px}
 .tab-btn{border-radius:99px;border:1px solid var(--pm-line);padding:7px 16px;color:var(--pm-mut);transition:.15s}
 .tab-btn:hover{color:#fff;border-color:var(--pm-acc)}
 .tab-btn.active-tab{background:linear-gradient(135deg,#7c5cff,#5a8bff);border-color:transparent;color:#fff;box-shadow:0 4px 18px rgba(124,92,255,.38)}
 .view.active-view{animation:pmfade .18s ease-out}
 @keyframes pmfade{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}
 .tdcard{background:var(--pm-card);border:1px solid var(--pm-line);border-radius:14px;box-shadow:0 2px 14px rgba(0,0,0,.25)}
 .tdcard h3{font-size:15px}
 #view-today h1,#view-insights h1,#view-growth h1,#view-comments h1{background:linear-gradient(90deg,#fff,#b9a6ff);-webkit-background-clip:text;background-clip:text;color:transparent;font-size:24px}
 .qa{background:#1b2338;border:1px solid var(--pm-line);border-radius:10px;transition:.15s}
 .qa:hover{background:#222c47;border-color:var(--pm-acc)}
 #side,#panel{background:#0e1424;border-color:var(--pm-line)}
 #status_box,#tt_log,#vm_log,#tn_log{background:#0a0e17;border-color:var(--pm-line)}
 #panel select,#panel input,#panel textarea,#inputbar textarea{background:#0a0e17;border-color:var(--pm-line);border-radius:10px}
 #panel button.pub,.pub{background:linear-gradient(135deg,#7c5cff,#5a8bff);border-radius:10px}
 #inputbar button{background:linear-gradient(135deg,#7c5cff,#5a8bff);border-radius:10px}
 .msg.user .bubble{background:linear-gradient(135deg,#4b3bb0,#3b5bdb)}
 .msg.aura .bubble{background:var(--pm-card);border-color:var(--pm-line)}
 #day_status_table th{border-color:var(--pm-line)}
 ::-webkit-scrollbar{width:10px;height:10px}
 ::-webkit-scrollbar-thumb{background:#26304a;border-radius:8px}
 ::-webkit-scrollbar-thumb:hover{background:#3a4770}
 ::-webkit-scrollbar-track{background:transparent}
</style></head><body>
<div id="topbar">
<span class="brand">&#127917; Aura Command Center</span>
<button class="tab-btn active-tab" id="btn-tab-chat" onclick="showTab('chat');dpChatFocus()">&#128172; Asistan</button>
<button class="tab-btn" id="btn-tab-daily" onclick="showTab('daily');dpLoad()">&#127916; Üretim</button>
<button class="tab-btn" id="btn-tab-agents" onclick="showTab('agents');agLoadRoles();ofPoll()">&#129517; Ajanlar</button>
<button class="tab-btn" id="btn-tab-measure" onclick="showTab('measure');msLoad()">&#128202; Ölçüm</button>
<button class="tab-btn" id="btn-tab-more" onclick="document.getElementById(&#39;topbar&#39;).classList.toggle(&#39;more-open&#39;)">&#8943; Diğer</button>
<button class="tab-btn tab-more" id="btn-tab-today" onclick="showTab('today');tdLoad()">&#127968; Bugün</button>
<button class="tab-btn tab-more" id="btn-tab-home" onclick="showTab('home')">&#128172; Ana Panel</button>
<button class="tab-btn tab-more" id="btn-tab-insights" onclick="showTab('insights');insLoad(false)">&#128200; Analiz</button>
<button class="tab-btn tab-more" id="btn-tab-growth" onclick="showTab('growth');gmLoad()">&#128640; Gelişmiş</button>
<button class="tab-btn tab-more" id="btn-tab-comments" onclick="showTab('comments');cmInit()">&#128483; Yorumlar</button>
<button class="tab-btn tab-more" id="btn-tab-code" onclick="showTab('code');codeInit();agInit()">&#128187; Kod</button>
</div>
<div id="viewport">
<div id="view-chat" class="view active-view" style="padding:16px;overflow-y:auto;flex-direction:column;gap:12px;background:#0b0f17">
<div class="dp-head"><div><div class="dp-kicker">AURA TOUR · ÇALIŞMA ALANI</div><h1 class="dp-h1">Asistan</h1><div class="sub" style="margin:2px 0 0">Benimle konuşur gibi yaz: konu kararı, paket hazırlama, veri yorumu, sistemde değişiklik (dosya düzenleme + test). Render ve yayın düğmeleri Üretim sayfasında, onay sende.</div></div></div>
<div id="dp_chat"></div>
</div>
<div id="view-agents" class="view" style="padding:16px;overflow-y:auto;flex-direction:column;gap:14px;background:#0b0f17">
<div class="dp-head"><div><div class="dp-kicker">AURA TOUR · AJANLAR</div><h1 class="dp-h1">Ajan Ofisi ve Konu Kararı</h1><div class="sub" style="margin:2px 0 0">Her ajanın bir görev tanımı var (aşağıda düzenlenir). Günde bir kendiliğinden çalışır. Ajanlar danışmandır; sert kurallar kodda kalır, yayın kararı sende.</div></div>
<div class="dp-row"><button class="dp-btn pri" onclick="ofStart()">&#9654; Tüm ajanları şimdi çalıştır</button></div></div>
<div id="dp_office_out"></div>
<div class="dp-card"><h3 style="margin:0 0 6px;font-size:15px">Görev tanımları</h3><div class="sub" style="margin:0 0 8px">Metni değiştirip Kaydet’e bas: ajan bir sonraki turda bunu da görev olarak alır. “Varsayılana dön” boş bırakır. Sert kurallar (uydurma yok, kaynak şart, “not real footage”, onay sende) değiştirilemez. PIN gerekir.</div><div id="ag_roles"></div></div>
</div>
<div id="view-daily" class="view" style="padding:16px;overflow-y:auto;flex-direction:column;gap:14px;background:#0b0f17">
<div class="dp-head"><div><div class="dp-kicker">AURA TOUR · STÜDYO</div><h1 class="dp-h1">Günlük Üretim</h1><div class="sub" style="margin:2px 0 0" id="dp_stamp">yukleniyor...</div></div>
<div class="dp-row"><button class="dp-btn" id="dp_scan" onclick="dpScan(this)">&#128270; Sistemi tara</button><button class="dp-btn pri" onclick="dpChatOpen();var i=document.getElementById(&#39;dpa_in&#39;);if(i)i.focus();">&#128172; Asistana sor</button><button class="dp-btn" id="dp_pkg" onclick="dpPackages(this)">&#128230; Hazır Paketleri Yükle</button><button class="dp-btn" onclick="dpLoad()">&#8635; Yenile</button></div></div>
<div id="dp_scanout"></div>
<div class="dp-grid"><div class="dp-list" id="dp_list"></div><div class="dp-main" id="dp_main"></div></div>
</div>
<div id="view-measure" class="view" style="padding:16px;overflow-y:auto;flex-direction:column;gap:14px;background:#0b0f17">
<div class="dp-head"><div><div class="dp-kicker">AURA TOUR · ÖLÇÜM</div><h1 class="dp-h1">Ölçüm Panosu</h1><div class="sub" style="margin:2px 0 0" id="ms_stamp">yükleniyor…</div></div><div class="dp-row"><button class="dp-btn" onclick="msLoad(true)">&#8635; Yenile</button></div></div>
<div class="ms-kpis" id="ms_kpis"></div>
<div id="ms_due"></div>
<div class="dp-card"><h3 style="margin:0 0 8px;font-size:15px">Seri karşılaştırması</h3><div id="ms_groups" class="ms-kpis"></div><div class="sub" style="margin:8px 0 0">Küçük örneklem: her sayı hipotezdir, kesin sonuç değil. Ort. izlenme % YouTube Analytics’ten (28 gün, video başına).</div></div>
<div class="ms-wrap"><table class="ms-t" id="ms_table"></table></div>
<div class="sub">~24 sa ve ~48 sa sütunları, panelin 6 saatte bir aldığı sayaç kayıtlarından okunur (yayından sonraki en yakın kayıt); kayıt yoksa “-”. TikTok sütunları TikTok API senkronundan gelir (eşleşmeyen videolarda “-”).</div>
</div>
<div id="view-today" class="view" style="padding:16px;overflow-y:auto;flex-direction:column;gap:12px">
<div style="display:flex;align-items:baseline;gap:10px;flex-wrap:wrap"><h1 style="font-size:20px;margin:0">Bugun</h1><span class="sub" style="margin:0" id="td_stamp">yukleniyor...</span><button class="qa" style="width:auto;margin-left:auto" onclick="tdLoad(true)">&#8635; Yenile</button></div>
<div class="tdcard"><div id="td_kpi" class="tdgrid"></div></div>
<div class="tdcard"><h3>&#9989; Simdi ne yapmali?</h3><div id="td_todo"></div></div>
<div class="tdrow">
<div class="tdcard" style="flex:2;min-width:320px"><h3>Son 15 video: izlenme</h3><div id="td_bars"></div><div id="td_legend" class="sub" style="margin:6px 0 0"></div></div>
<div class="tdcard" style="flex:1;min-width:260px"><h3>Toplam izlenme akisi</h3><div id="td_line"></div></div>
</div>
<div class="tdcard" id="td_trends_card"><h3>&#128293; Gundemde su an <button class="qa" style="width:auto;margin-left:auto" id="td_trend_btn" onclick="tdTrends(true)">Trendleri bul (Google Search, ~30 sn)</button></h3><div id="td_trends" style="margin:0;color:#8b949e">Henuz aranmadi. Butona bas: son gunlerin gercek AI haberlerini listeler.</div><div id="td_draft"></div></div>
<div class="tdrow">
<div class="tdcard" style="flex:1;min-width:300px"><h3>&#128172; Etkilesim</h3><div id="td_eng"></div></div>
<div class="tdcard" style="flex:1;min-width:300px"><h3>&#129504; Sistem ne ogrendi?</h3><div id="td_learn"></div></div>
</div>
<div class="sub">Detayli araclar (aksiyon plani, deneyler, TikTok girisi, raporlar, ogrenme turu) <b>Gelismis</b> sekmesinde. Hicbir sey onayin olmadan yayinlanmaz.</div>
</div>
<div id="view-home" class="view">
<div id="side">
<h1>&#127917; Aura Influencer</h1>
<details>
<summary style="cursor:pointer;color:#a992e8;font-weight:600;font-size:13px">&#128193; Arsiv (eski belgeler)</summary>
<div id="doclist"></div>
</details>
</div>
<div id="main">
<div id="chat"></div>
<div id="spin">Aura yaziyor...</div>
<div id="img_preview_bar">
 <img id="img_preview_thumb">
 <span id="img_preview_name"></span>
 <button id="img_preview_remove" onclick="clearPendingImage()">&times;</button>
</div>
<div id="inputbar">
<textarea id="inp" rows="2" placeholder="Aura'ya yaz... (Enter = gonder, Shift+Enter = yeni satir, Ctrl+V ile gorsel yapistir)"></textarea>
<button onclick="send()">Gonder</button>
</div>
</div>
<div id="panel">
<div id="next_step" style="background:#1f2a44;border:1px solid #3b5bdb;border-radius:8px;padding:10px;margin-bottom:12px"></div>
<details style="margin-bottom:10px"><summary style="cursor:pointer;color:#a992e8;font-size:13px">&#128203; Gunluk sira (6 adim)</summary>
<ol class="sub" style="line-height:1.7;padding-left:18px;margin:6px 0">
<li><b>Fikir/paket:</b> ortadaki sohbette Aura'dan paket iste (sadece YAZAR, hicbir sey calistirmaz) - ya da Makine sekmesinde "3 Aday Taslak Uret".</li>
<li><b>Kontrol:</b> sagdaki formda "On Kontrol" + "Etiketleri Otomatik Oner".</li>
<li><b>YouTube:</b> "Render + Yayinla" (BIR kez bas, 1-3 dk; hem videoyu uretir hem YouTube'da yayinlar). Makine taslaginda: "Render Et" sonra "YouTube'da Yayinla".</li>
<li><b>TikTok (elle):</b> TikTok kartinda linki/aciklamayi kopyala, videoyu indir, TikTok'ta yukle.</li>
<li><b>Isaretle:</b> "TikTok yuklendi olarak isaretle" ve gerekirse TikTok sayilarini Makine/Analiz sekmesine gir.</li>
<li><b>Ertesi gun:</b> Analiz sekmesinde sayilara bak, Yorumlar sekmesinde yanit ver.</li>
</ol></details>
<h2>&#127916; Yeni Video: Uret + Yayinla</h2>
<div class="sub" style="margin:-4px 0 8px">Sohbette Aura'nin cevabindaki mor <b>Paket algilandi</b> kartinda "Render + Yayinla"ya bas: alanlar buraya dolar. Elle de doldurabilirsin. Ses + video + YouTube + Turkce CC tek tikla.</div>
<input id="rp_day" placeholder="Gun no (ornek: 25)">
<input id="rp_title" placeholder="Baslik (kisa, Ingilizce, hashtag/emoji yok)">
<textarea id="rp_en" placeholder="Ingilizce ses scripti (TTS icin okunacak tam metin)" rows="4"></textarea>
<div id="rp_en_warn" style="display:none;color:#f85149;font-size:11px;margin:-4px 0 6px"></div>
<textarea id="rp_tr" placeholder="Turkce CC cevirisi (opsiyonel, EN ile ayni cumle sayisinda)" rows="4"></textarea>
<textarea id="rp_desc" placeholder="Aciklama (caption + hashtag paketi, Ingilizce)"></textarea>
<input id="rp_tags" placeholder="Etiketler (virgulle ayrilmis, opsiyonel)">
<button class="pub" style="background:#30363d;margin-bottom:6px" onclick="autoTags(this)">&#127991; Etiketleri Otomatik Oner</button>
<select id="rp_privacy">
 <option value="public">Herkese acik</option>
 <option value="unlisted">Listelenmemis</option>
 <option value="private">Gizli</option>
</select>
<button class="pub" onclick="renderAndPublish()">&#128293; Render + Yayinla</button>
<button class="pub" style="background:#30363d;margin:6px 0" onclick="gmPre(this)">&#128678; On Kontrol (yayindan once)</button>
<div id="rp_pre" style="display:none"></div>
<div id="rp_log"></div>
<h2>&#128241; TikTok'a Yukle (elle)</h2>
<div class="sub" style="margin:-4px 0 8px">TikTok otomasyonu engelliyor, yukleme senin elinde. Ama PC'ye gerek yok: <b>1)</b> Videoyu indir <b>2)</b> Aciklamayi kopyala <b>3)</b> TikTok uygulamasinda yukle <b>4)</b> Asagidaki Gun Takibi'nde TT kutusunu isaretle.</div>
<select id="tt_video" onchange="ttFill()"></select>
<div class="sub" style="margin-top:8px"><b>1) Video indirme linki</b> (telefon/tablet tarayicisinda ac, Tailscale acik olmali)</div>
<textarea id="tt_dl_txt" readonly rows="3" style="font-size:12px"></textarea>
<button class="pub" style="background:#30363d;margin-bottom:8px" onclick="ttCopyEl('tt_dl_txt', this)">&#128203; Linki Kopyala</button>
<div class="sub"><b>2) Aciklama</b> (TikTok'a yapistir)</div>
<textarea id="tt_desc" rows="6" placeholder="Aciklama (video secince otomatik dolar; eski videolar icin elle yapistir)"></textarea>
<button class="pub" style="background:#30363d;margin-bottom:8px" onclick="ttCopyEl('tt_desc', this)">&#128203; Aciklamayi Kopyala</button>
<div class="sub"><b>3) YouTube linki</b> (referans)</div>
<textarea id="tt_yt_txt" readonly rows="1" style="font-size:12px"></textarea>
<button class="pub" style="background:#30363d;margin-bottom:8px" onclick="ttCopyEl('tt_yt_txt', this)">&#128203; YouTube Linkini Kopyala</button>
<a id="tt_dl" class="pub" style="display:block;text-align:center;text-decoration:none;background:#30363d;margin-bottom:6px" href="#">&#11015; Videoyu Bu Cihaza Indir</a>
<button id="tt_done_btn" class="pub" style="background:#238636" onclick="ttDone()">&#10003; TikTok'a Yukledim</button>
<div id="tt_log"></div>
<details style="margin-top:8px">
<summary style="cursor:pointer;color:#a992e8;font-size:13px">&#128230; Toplu paket (zip) - TikTok Studio'da 10 gune kadar zamanla</summary>
<div class="sub" style="margin:6px 0">Secili videolar + aciklamalari tek zip olarak iner. Bilgisayarda studio.tiktok.com &gt; Yukle: videolari sirayla yukleyip her birine <b>Planla</b> ile tarih/saat ver (en fazla 10 gun ilerisi). TikTok gerisini kendisi yayinlar. TikTok'ta olmayanlar otomatik isaretli.</div>
<div id="tt_zip_list"></div>
<a id="tt_zip_btn" class="pub" style="display:block;text-align:center;text-decoration:none;background:#30363d;margin-top:6px" href="#" onclick="ttZip(event)">&#11015; Secilenleri Zip Indir</a>
</details>
<h2>&#128197; Gun Takibi (1-30)</h2>
<div id="day_status_table"></div>
<details style="margin-top:14px">
<summary style="cursor:pointer;color:#a992e8;font-weight:600;font-size:13px">&#9881; Ayarlar ve Servisler (rehber, telefon/tablet linki, durum)</summary>
<div class="sub" style="line-height:1.65;margin:6px 0 10px">
<b>Gunluk akis:</b> 1) Masaustu kisayolu (Voice Mesh kapaliysa panel kendisi baslatir, 1-3 dk). 2) Sohbette Aura'dan icerik iste. 3) Mor kartta <b>Render + Yayinla</b>'ya BIR kez bas. 4) TikTok'u yukaridaki kartla yukle.<br>
<b>Sorun olursa:</b> Voice Mesh kirmiziysa <b>Yeniden Baslat</b>. Kod degisikligi icin <b>Kod</b> sekmesi. PC acik olmali.
</div>
<h2>&#128241; Telefon / Tablet Erisimi</h2>
<div class="sub" style="margin-bottom:4px"><b>Sabit link (Tailscale)</b> - hic degismez, sadece senin cihazlarinda calisir:</div>
<div id="ts_status" class="sub" style="margin-bottom:6px">Tailscale: kontrol ediliyor...</div>
<div id="ts_link_box" style="display:none;margin-bottom:10px">
<input id="ts_link" readonly>
<button class="pub" style="background:#30363d" onclick="copyTsLink()">&#128203; Sabit Linki Kopyala</button>
</div>
<div class="sub" style="margin:8px 0 4px"><b>Gecici link</b> (Tailscale yoksa; her seferinde degisir):</div>
<div id="tn_status" class="sub" style="margin-bottom:6px">Tunel: kontrol ediliyor...</div>
<button class="pub" style="background:#30363d" onclick="startTunnel()">&#128260; Tuneli Baslat / Yenile</button>
<div id="tn_link_box" style="display:none;margin-top:6px">
<input id="tn_link" readonly>
<button class="pub" style="background:#30363d" onclick="copyTunnelLink()">&#128203; Telefon Linkini Kopyala</button>
</div>
<div id="tn_log"></div>
<h2>&#129504; Yapay Zeka Kullanimi (bugun)</h2>
<div id="ai_usage" class="sub">yukleniyor...</div>
<h2>&#128268; Servis Durumu</h2>
<div id="vm_status" class="sub" style="margin-bottom:6px">Voice Mesh: kontrol ediliyor...</div>
<button class="pub" style="background:#30363d" onclick="restartVoiceMesh()">&#128260; Voice Mesh'i Yeniden Baslat</button>
<div id="vm_log"></div>
<h2>&#128203; Proje Durumu (CLAUDE.md)</h2>
<div id="status_box">yukleniyor...</div>
</details>
</div>
</div>
<div id="view-insights" class="view" style="padding:14px;overflow-y:auto;flex-direction:column;gap:8px">
<div class="sub">YouTube verileri resmi API'den gelir (gercek sayilar; YouTube sayilari birkac dakika gec guncelleyebilir, "anlik" degil "yakin-anlik"). TikTok'un resmi verisi tek-hesap araclarina kapali; TikTok sayilarini uygulamadan bakip Gun Takibi'ne not dusersin.</div>
<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
<button class="qa" style="width:auto" onclick="insLoad(true)">&#8635; Yenile</button>
<label class="sub"><input type="checkbox" id="in_auto" style="width:auto"> 60 sn'de bir otomatik yenile</label>
<span id="in_msg" class="sub"></span>
</div>
<div id="in_summary" class="sub" style="font-size:14px"></div>
<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:6px 0"><button class="qa" style="width:auto" id="in_audit_btn" onclick="insAudit(this)">&#129504; Aura ile Strateji Analizi</button><span class="sub">Gercek verilerinle calisir, sadece oneri uretir (yayinlamaz).</span></div>
<pre id="in_audit" style="display:none;white-space:pre-wrap;background:#0d1117;border:1px solid #30363d;border-radius:6px;padding:10px;font-size:13px"></pre>
<div style="margin:6px 0"><button class="qa" style="width:auto" onclick="trAudit(this)">&#128270; Turkce CC Denetimi / Onarimi</button> <span id="tr_audit_msg" class="sub">Her videoda YouTube CC menusunde Turkce secenegi olmali. Eksik olani yerel .srt dosyasindan tamamlar.</span></div>
<div id="in_trend" class="sub"></div>
<div id="in_table" style="overflow-x:auto"></div>
<h2>&#127925; TikTok Sayilari (elle)</h2>
<div class="sub">TikTok verisi icin resmi yol yok: uygulamada videonun istatistigine bakip buraya gir. Kayitlar zamanla tutulur ve Aura'nin analizine girer.</div>
<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
<select id="tk_video" style="max-width:260px"></select>
<input id="tk_views" type="number" min="0" placeholder="izlenme" style="width:90px">
<input id="tk_likes" type="number" min="0" placeholder="begeni" style="width:80px">
<input id="tk_comments" type="number" min="0" placeholder="yorum" style="width:80px">
<input id="tk_shares" type="number" min="0" placeholder="paylasim" style="width:90px">
<button class="qa" style="width:auto" onclick="tkSave(this)">Kaydet</button>
</div>
<div id="tk_table" class="sub"></div>
<h2>&#128202; YouTube Analytics (izlenme suresi / tutma)</h2>
<div id="an_box" class="sub">yukleniyor...</div>
</div>
<div id="view-growth" class="view" style="padding:14px;overflow-y:auto;flex-direction:column;gap:8px">
<div class="sub"><b>MAKINE</b> - dongu: veri &rarr; Aura onerir &rarr; <b>sen "Uygula" dersin</b> &rarr; taslak/deney &rarr; render &rarr; <b>sen onaylarsin</b> &rarr; yayin &rarr; olcum &rarr; format tablosu &rarr; haftalik rapor. Hicbir sey onayin olmadan yayinlanmaz. Skorlar tahmin degil; ornekler kucuk: sonuclar hipotezdir.</div>
<div id="gm_kpi" style="display:flex;gap:8px;flex-wrap:wrap"></div>
<h2>&#129504; 1) Aksiyon Plani (Aura onerir, sen uygulatirsin)</h2>
<div><button class="qa" style="width:auto" onclick="gmActions(this)">&#129504; Aksiyon Plani Uret</button> <span class="sub">Gercek verilerden deney / taslak / etiket onerileri. "Uygula" = deney baslat, taslak olustur, etiketi degistir.</span></div>
<div id="gm_actions"></div>
<h2>&#128221; 2) Taslaklar</h2>
<div><button class="qa" style="width:auto" id="gm_cand_btn" onclick="gmCandidates(this)">&#10024; 3 Aday Taslak Uret</button> <button class="qa" style="width:auto" id="gm_agenda_btn" onclick="gmAgenda(this)">&#128240; Gundemden Aday Uret (gercek haber)</button> <button class="qa" style="width:auto" id="gm_pkg_btn" onclick="gmPackages(this)">&#128230; Hazir Paketleri Yukle</button> <span class="sub">Taslak = henuz yayinlanmamis senaryo. Render et, izle, sonra onaylayip yayinla. Gundem adayi Google Search ile gercek, guncel bir AI haberi bulup yazar - kaynak linkleri taslagin "Neden" kismindadir, yayinlamadan once MUTLAKA dogrula.</span></div>
<div id="gm_drafts"></div>
<h2>&#129514; 3) Deneyler</h2>
<div id="gm_exps" class="sub"></div>
<h2>&#128202; 4) Format Karsilastirma (YouTube + TikTok)</h2>
<div id="gm_formats" class="sub">yukleniyor...</div>
<details><summary style="cursor:pointer;color:#a992e8;font-size:13px">Video formatlarini duzenle (otomatik tahmin, sen duzeltebilirsin)</summary><div id="gm_tags" style="margin-top:6px"></div></details>
<h2>&#127925; 5) TikTok Verisi (elle giris)</h2>
<div id="gm_tt" class="sub"></div>
<h2>&#128197; 6) Haftalik Rapor</h2>
<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button class="qa" style="width:auto" onclick="gmReport(this)">&#128196; Simdi Rapor Uret (+ aksiyon plani)</button><select id="gm_rep_sel" onchange="gmShowReport()" style="width:auto"></select><span id="gm_rep_info" class="sub"></span></div>
<h2>&#127910; 8) Uzun Video (Hype or Real: Haftanin Skor Tablosu)</h2>
<div class="sub">5-10 dk, 16:9, her cumlede kaynakli kanit karti + karar damgasi. Senaryolar <b>_studio/longform/*.json</b>. Render sesi <b>Voice Mesh</b> ile uretir (birkac dakika, arka planda). Yayin icin <b>onay penceresi</b> + sunucuda confirm sart; ilk testte "Listelenmemis" sec.</div>
<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><select id="lf_sel" style="width:auto" onchange="lfShow()"></select><button class="qa" style="width:auto" onclick="lfList()">&#8635; Yenile</button><button class="qa" style="width:auto;background:#238636" id="lf_render_btn" onclick="lfRender(this)">&#127916; Render Et (ses + video)</button></div>
<div id="lf_info" class="sub" style="margin-top:6px"></div>
<div id="lf_status" style="margin-top:6px"></div>
<div id="lf_pub" style="margin-top:6px"></div>
<h2>&#129504; 7) Ogrenme Sistemi (kendi verimizden)</h2>
<div class="sub">Gunde bir otomatik: veri topla, istatistik (permutasyon + FDR) uygula, yalniz kanitlananlari YUMUSAK ipucu yap. Sert kurallara (Ingilizce, uydurma yok, onayli yayin) HICBIR zaman dokunmaz. Cogu zaman sonuc cikmaz - normal.</div>
<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button class="qa" style="width:auto" onclick="gmLearn(this)">&#129504; Ogrenme Turu Calistir</button><label class="sub">CTR CSV (YouTube Studio &gt; Verileri indir): <input type="file" accept=".csv" onchange="gmCtr(this)"></label></div>
<div id="gm_learn" style="background:#0d1117;border:1px solid #30363d;border-radius:6px;padding:12px;font-size:13px;line-height:1.55;max-height:60vh;overflow:auto;margin-top:8px"></div>
<div id="gm_report" style="background:#0d1117;border:1px solid #30363d;border-radius:6px;padding:12px;font-size:13px;line-height:1.55;max-height:70vh;overflow:auto"></div>
</div>
<div id="view-comments" class="view" style="padding:14px;overflow-y:auto;flex-direction:column;gap:8px">
<div class="sub">Buradan hangi videoya yorum atacagini SEN secersin. Hicbir yorum onayin olmadan gitmez (Paylas'a basinca onay penceresi cikar). YouTube API yorum <b>sabitlemeye</b> izin vermez: sabit yorum secersen yorum atilir, sonra tek dokunusla YouTube'da sabitlersin (asagida bekleyenler listesi).</div>
<h2>&#9997; Yeni Yorum</h2>
<select id="cm_video"></select>
<textarea id="cm_text" rows="3" maxlength="500" placeholder="Yorum metni (Ingilizce, en fazla 500 karakter) - elle yaz ya da Aura'dan oner"></textarea>
<div style="display:flex;gap:14px;flex-wrap:wrap;align-items:center">
<label class="sub"><input type="radio" name="cm_kind" value="normal" checked style="width:auto"> Normal yorum</label>
<label class="sub"><input type="radio" name="cm_kind" value="pin" style="width:auto"> &#128204; Sabit yorum (atildiktan sonra sabitlenecek)</label>
</div>
<div style="display:flex;gap:8px;flex-wrap:wrap">
<button class="qa" style="width:auto" id="in_seed_btn" onclick="insSeed(this)">&#10024; Oneri Uret</button>
<button class="pub" style="width:auto;padding:10px 18px" onclick="cmPost(this)">&#128228; Onayla ve Paylas</button>
</div>
<div id="cm_msg" class="sub"></div>
<h2>&#128204; Sabitlenmeyi Bekleyenler</h2>
<div id="cm_pins" class="sub">yukleniyor...</div>
<h2>&#128172; Gelen Yorumlar (secili video)</h2>
<div id="in_chead" class="sub">Yukaridan bir video sec; gelen yorumlar burada listelenir.</div>
<div style="display:flex;gap:8px;flex-wrap:wrap"><button class="qa" style="width:auto;display:none" id="in_draft_btn" onclick="insDrafts(this)">&#129302; Yanit Taslaklari Uret</button></div>
<div id="in_comments"></div>
</div>
<div id="view-code" class="view" style="padding:14px;overflow-y:auto;flex-direction:column;gap:8px">
<div id="ag_card" style="border:1px solid #3b5bdb;border-radius:10px;padding:10px;background:#0f1626">
<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap"><b>&#128172; Studio Asistani</b> <span id="ag_status" class="sub"></span>
<span><button class="qa" style="width:auto" onclick="agUndo()">&#8630; Son degisiklikleri geri al</button> <button class="qa" style="width:auto" onclick="agReset()">Yeni sohbet</button></span></div>
<div class="sub">Benimle konusur gibi yaz: "su dosyayi duzelt", "sekmeye X ekle", "testleri calistir", "verilere bakip strateji oner". Dosyalari okur, aratir, duzenler, test calistirir; <b>yayin, yorum gonderme, silme YAPAMAZ</b> (onlar onayli dugmeler). Her degisiklik yedeklenir.</div>
<div id="ag_log" style="height:46vh;overflow-y:auto;background:#0d1117;border:1px solid #30363d;border-radius:8px;padding:8px;margin:8px 0;font-size:13px"></div>
<div id="ag_pin" class="sub" style="display:none;margin:6px 0">&#128274; PIN gerekli (PC&#39;de _studio/code_pin.txt): <input id="ag_pin_in" type="password" inputmode="numeric" style="width:130px"> <button class="qa" style="width:auto" onclick="agSavePin()">Kaydet</button></div>
<div id="ag_restart" class="sub" style="display:none;color:#d29922">&#9888; Kod degisti, etkin olmasi icin: <button class="qa" style="width:auto" onclick="codeRestart()">Paneli yeniden baslat</button></div>
<div style="display:flex;gap:8px"><textarea id="ag_in" rows="2" placeholder="Asistana yaz... (Enter = gonder, Shift+Enter = yeni satir, Ctrl+V = ekran goruntusu)" style="flex:1"></textarea>
<div style="display:flex;flex-direction:column;gap:6px"><button class="qa" style="width:auto;background:#3b5bdb" id="ag_send" onclick="agSend()">Gonder</button><button class="qa" style="width:auto" onclick="agCancel()">Durdur</button></div></div>
</div>
<div class="sub">&#128274; Kod modu sadece bu PC'den veya Tailscale linkinden calisir (acik tunelden ASLA). Her kayitta otomatik yedek + hata kontrolu; panel bozulursa kendini son yedekle onarir.</div>
<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
<select id="code_file" onchange="codeLoad()" style="min-width:240px;padding:6px;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px"></select>
<select id="code_bak" style="padding:6px;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px"><option value="">Yedekler...</option></select>
<button class="qa" style="width:auto" onclick="codeRestore()">Yedegi geri yukle</button>
<button class="qa" style="width:auto" onclick="codeRestart()">&#8635; Paneli Yeniden Baslat</button>
</div>
<textarea id="code_text" spellcheck="false" style="width:100%;height:38vh;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:8px;font-family:Consolas,monospace;font-size:12px;white-space:pre"></textarea>
<div style="display:flex;gap:8px"><button class="qa" style="width:auto" onclick="codeSave()">&#128190; Elle Kaydet (yedekli)</button><span id="code_msg" class="sub"></span></div>
<h2>&#129302; Yapay Zeka ile Duzenle</h2>
<div class="sub">Kod onerisi saglayicisi: <select id="code_prov" onchange="codeSetProv()" style="padding:4px;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px"><option>Gemini</option><option>Groq</option><option>OpenAI</option><option>Anthropic</option></select> <span class="sub">(Gemini/Groq ucuz; Anthropic en guclu ama en pahali. Sadece sayac ve ayar; yedek zinciri yine calisir.)</span></div>
<textarea id="code_instr" placeholder="Ne degismesini istiyorsun? (Turkce yaz) Ornek: Gun Takibi tablosuna 25. gunu ekle" style="width:100%;height:70px;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:8px"></textarea>
<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><label class="qa" style="width:auto;cursor:pointer">&#128247; Gorsel Ekle<input type="file" accept="image/*" style="display:none" onchange="codeSetImage(this.files[0]);this.value=''"></label><span id="code_img_name" class="sub">Ctrl+V ile ekran goruntusu de yapistirabilirsin.</span><button class="qa" style="width:auto;display:none" id="code_img_clear" onclick="codeSetImage(null)">&times; Gorseli Kaldir</button></div>
<div style="display:flex;gap:8px"><button class="qa" style="width:auto" id="code_ai_btn" onclick="codeAsk()">Oneri Iste</button><button class="qa" style="width:auto;display:none" id="code_apply_btn" onclick="codeApply()">&#9989; Onerilen Degisikligi Uygula</button></div>
<pre id="code_ai_out" style="white-space:pre-wrap;background:#0d1117;border:1px solid #30363d;border-radius:6px;padding:8px;max-height:40vh;overflow:auto;font-size:12px"></pre>
</div>
</div>
<script>
function showTab(name){
  ['chat','agents','today','daily','measure','home','insights','growth','comments','code'].forEach(t=>{
    document.getElementById('view-'+t).classList.toggle('active-view', t===name);
    document.getElementById('btn-tab-'+t).classList.toggle('active-tab', t===name);
  });
}
// ---- Kod modu (JS'te ters egik cizgi kullanilmaz: PAGE normal Python string) ----
let codeEdits = [], codeHist = [], codeReady = false;
let codeImg = null;
function codeSetImage(f){
  if(!f){ codeImg = null; codeEl('code_img_name').textContent = 'Ctrl+V ile ekran goruntusu de yapistirabilirsin.'; codeEl('code_img_clear').style.display = 'none'; return; }
  const rd = new FileReader();
  rd.onload = () => {
    codeImg = {b64: rd.result.split(',')[1], mime: f.type || 'image/png'};
    codeEl('code_img_name').textContent = 'Gorsel eklendi - istekle birlikte gidecek.';
    codeEl('code_img_clear').style.display = '';
  };
  rd.readAsDataURL(f);
}
const codeEl = id => document.getElementById(id);
function codeMsg(t, bad){ const m = codeEl('code_msg'); m.textContent = t; m.style.color = bad ? '#f85149' : '#3fb950'; }
function codePin(force, quiet){
  let p = '';
  try{ p = localStorage.getItem('aura_code_pin') || ''; }catch(e){}
  if(quiet) return p;
  if(!p || force){
    p = prompt('Kod PIN (8 hane; PC icinde _studio/code_pin.txt dosyasinda):') || '';
    try{ localStorage.setItem('aura_code_pin', p); }catch(e){}
  }
  return p;
}
async function codeApi(path, body, retry, quiet){
  const h = {'X-Code-Pin': codePin(false, quiet)};
  const o = body === undefined ? {headers:h} : {method:'POST', headers:Object.assign({'Content-Type':'application/json'}, h), body: JSON.stringify(body)};
  const r = await fetch(path, o);
  if(r.status === 403){
    if(quiet) return {ok: false, error: 'PIN gerekli', pin: true};
    if(!retry){
      const np = codePin(true);
      if(!np) return {ok: false, error: 'PIN girilmedi'};
      return codeApi(path, body, true);
    }
  }
  return r.json();
}
async function codeInit(){
  if(codeReady) return;
  const d = await codeApi('/api/code/files');
  if(!d.ok){ codeMsg(d.error || 'Kod modu kapali', true); return; }
  const sel = codeEl('code_file');
  sel.textContent = '';
  d.files.forEach(f => { const o = document.createElement('option'); o.value = f; o.textContent = f; sel.appendChild(o); });
  const pref = d.files.indexOf('aura_studio.py');
  if(pref >= 0) sel.selectedIndex = pref;
  codeReady = true;
  codeLoad();
}
async function codeLoad(){
  const p = codeEl('code_file').value;
  const d = await codeApi('/api/code/file?path=' + encodeURIComponent(p));
  if(!d.ok){ codeMsg(d.error, true); return; }
  codeEl('code_text').value = d.content;
  codeEl('code_ai_out').textContent = '';
  codeEl('code_apply_btn').style.display = 'none';
  codeEdits = []; codeHist = [];
  const b = await codeApi('/api/code/backups?path=' + encodeURIComponent(p));
  const bs = codeEl('code_bak'); bs.textContent = '';
  const o0 = document.createElement('option'); o0.value = ''; o0.textContent = 'Yedekler (' + (b.backups||[]).length + ')'; bs.appendChild(o0);
  (b.backups||[]).forEach(x => { const o = document.createElement('option'); o.value = x; o.textContent = x; bs.appendChild(o); });
  codeMsg('');
}
async function codeSave(){
  const d = await codeApi('/api/code/save', {path: codeEl('code_file').value, content: codeEl('code_text').value});
  if(d.ok){ codeMsg('Kaydedildi (yedek: ' + d.backup + '). Degisiklik icin "Paneli Yeniden Baslat".'); codeLoad(); }
  else codeMsg('KAYDEDILMEDI: ' + d.error, true);
}
async function codeRestore(){
  const b = codeEl('code_bak').value;
  if(!b){ codeMsg('Once yedek sec.', true); return; }
  if(!confirm('Bu yedek geri yuklensin mi? (Mevcut hali de yedeklenir)')) return;
  const d = await codeApi('/api/code/restore', {path: codeEl('code_file').value, backup: b});
  if(d.ok){ codeMsg('Geri yuklendi.'); codeLoad(); } else codeMsg(d.error, true);
}
async function codeAsk(){
  const ins = codeEl('code_instr').value.trim();
  if(!ins) return;
  const btn = codeEl('code_ai_btn'); btn.disabled = true; btn.textContent = 'Dusunuyor...';
  codeEl('code_ai_out').textContent = '';
  try{
    const d = await codeApi('/api/code/ai', {path: codeEl('code_file').value, instruction: ins, history: codeHist, image: codeImg ? codeImg.b64 : undefined, mime: codeImg ? codeImg.mime : undefined});
    if(!d.ok){ codeEl('code_ai_out').textContent = d.error || 'Hata'; return; }
    codeHist.push({role:'user', content: ins}, {role:'assistant', content: d.reply}); codeSetImage(null);
    codeEdits = d.edits || [];
    codeEl('code_ai_out').textContent = d.reply;
    codeEl('code_apply_btn').style.display = codeEdits.length ? '' : 'none';
    if(!codeEdits.length) codeEl('code_ai_out').textContent += String.fromCharCode(10,10) + '(Uygulanabilir SEARCH/REPLACE blogu yok - sadece aciklama.)';
  }catch(e){ codeEl('code_ai_out').textContent = 'Hata: ' + e; }
  finally{ btn.disabled = false; btn.textContent = 'Oneri Iste'; }
}
async function codeApply(){
  if(!codeEdits.length) return;
  const d = await codeApi('/api/code/apply', {path: codeEl('code_file').value, edits: codeEdits});
  if(d.ok){ codeMsg('Uygulandi (yedek: ' + d.backup + '). Etkin olmasi icin "Paneli Yeniden Baslat".'); codeEl('code_apply_btn').style.display = 'none'; codeLoad(); }
  else codeMsg('UYGULANMADI: ' + d.error, true);
}
async function codeRestart(){
  if(!confirm('Panel yeniden baslatilsin mi? (Bozuk acilirsa son yedekle kendini onarir)')) return;
  const d = await codeApi('/api/code/restart_panel', {});
  codeMsg(d.ok ? d.note : d.error, !d.ok);
  if(d.ok){
    const t = setInterval(async () => {
      try{ const r = await fetch('/api/history'); if(r.ok){ clearInterval(t); location.reload(); } }catch(e){}
    }, 3000);
  }
}

// ---- Analiz sekmesi (JS'te ters egik cizgi yok) ----
let INS_VID = null, INS_TITLE = '', INS_DESC = '', INS_ITEMS = [], INS_LAST = null;
const insEl = id => document.getElementById(id);
function esc(s){ return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }
async function insLoad(force){
  const m = insEl('in_msg'); m.textContent = 'Yukleniyor...';
  try {
    const j = await (await fetch('/api/insights/stats' + (force ? '?force=1' : ''))).json();
    if(!j.ok){ m.textContent = 'Hata: ' + j.error; return; }
    INS_LAST = j;
    m.textContent = 'Son guncelleme: ' + j.fetched;
    insEl('in_summary').innerHTML = '<b>' + esc(j.channel) + '</b> &middot; ' + j.subscribers + ' abone &middot; ' + j.total_views + ' toplam izlenme &middot; ' + j.video_count + ' video';
    const top = Math.max.apply(null, j.videos.map(v => v.views).concat([1]));
    let h = '<table style="width:100%;border-collapse:collapse;font-size:12px"><tr style="text-align:left;color:#8b949e"><th>Video</th><th>Tarih</th><th>Izlenme</th><th>+</th><th>Begeni</th><th>Yorum</th><th></th></tr>';
    j.videos.forEach((v, i) => {
      const w = Math.round(100 * v.views / top);
      h += '<tr style="border-top:1px solid #30363d"><td style="padding:6px 4px"><a href="https://youtube.com/shorts/' + v.id + '" target="_blank" style="color:#58a6ff">' + esc(v.title) + '</a>' + (v.privacy !== 'public' ? ' <span class="sub">(' + v.privacy + ')</span>' : '') + '</td><td>' + v.published.slice(5, 10) + '</td><td><div style="background:#8957e5;height:6px;width:' + w + '%;min-width:2px;border-radius:3px"></div>' + v.views + '</td><td class="in_delta" data-id="' + v.id + '">-</td><td>' + v.likes + '</td><td>' + v.comments + '</td><td><button class="qa" style="width:auto;padding:4px 8px" onclick="insPick(' + i + ')">Yorumlar</button></td></tr>';
    });
    insEl('in_table').innerHTML = h + '</table>';
    insTrend(); tkLoad(); anLoad();
  } catch(e) { m.textContent = 'Hata: ' + e; }
}
setInterval(() => { if(insEl('in_auto') && insEl('in_auto').checked && insEl('view-insights').classList.contains('active-view')) insLoad(true); }, 60000);
async function insPick(i){
  showTab('comments');
  await cmInit();
  insEl('cm_video').value = INS_LAST.videos[i].id;
  cmChange();
}
async function cmInit(){
  if(!INS_LAST){
    const j = await (await fetch('/api/insights/stats')).json();
    if(!j.ok){ insEl('cm_msg').textContent = 'Hata: ' + j.error; return; }
    INS_LAST = j;
  }
  const sel = insEl('cm_video'); const keep = sel.value;
  sel.innerHTML = INS_LAST.videos.map(v => '<option value="' + v.id + '">' + esc(v.title) + ' (' + v.published.slice(5, 10) + ', ' + v.views + ' izl.)</option>').join('');
  if(keep) sel.value = keep;
  cmChange(); cmPins();
}
async function cmChange(){
  const v = INS_LAST.videos.find(x => x.id === insEl('cm_video').value);
  if(!v) return;
  INS_VID = v.id; INS_TITLE = v.title; INS_DESC = v.description || '';
  insEl('in_chead').textContent = 'Secili video: ' + v.title;
  insEl('in_draft_btn').style.display = '';
  const box = insEl('in_comments'); box.textContent = 'Yorumlar yukleniyor...';
  const j = await (await fetch('/api/insights/comments?video_id=' + encodeURIComponent(v.id))).json();
  if(!j.ok){ box.textContent = 'Hata: ' + j.error; return; }
  INS_ITEMS = j.comments.filter(c => !c.mine).map(c => Object.assign(c, {draft: ''}));
  insRenderComments(j.comments.length);
}
async function cmPost(btn){
  const txt = insEl('cm_text').value.trim();
  if(!INS_VID || !txt){ alert('Video sec ve yorum yaz'); return; }
  const pin = document.querySelector('input[name=cm_kind]:checked').value === 'pin';
  const NL = String.fromCharCode(10);
  if(!confirm('YouTube icinde HERKESE ACIK paylasilacak:' + NL + NL + 'Video: ' + INS_TITLE + NL + 'Tur: ' + (pin ? 'SABIT yorum (sonra sen sabitleyeceksin)' : 'Normal yorum') + NL + NL + txt)) return;
  btn.disabled = true;
  try {
    const j = await (await fetch('/api/insights/post_comment', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({video_id: INS_VID, title: INS_TITLE, text: txt, pin})})).json();
    const m = insEl('cm_msg');
    if(!j.ok){ m.textContent = 'GONDERILEMEDI: ' + j.error; return; }
    m.innerHTML = 'Paylasildi. <a href="' + j.link + '" target="_blank" style="color:#58a6ff">Yorumu ac</a>' + (pin ? ' - sabitlemek icin yorumun yanindaki uc nokta (&#8942;) &gt; Sabitle.' : '');
    insEl('cm_text').value = '';
    if(pin) cmPins();
  } finally { btn.disabled = false; }
}
async function cmPins(){
  const box = insEl('cm_pins');
  const j = await (await fetch('/api/insights/pins')).json();
  const list = Object.keys(j.pins || {}).map(k => Object.assign({cid: k}, j.pins[k])).filter(p => !p.pinned);
  if(!list.length){ box.textContent = 'Bekleyen yok.'; return; }
  box.innerHTML = list.map(p => '<div style="border:1px solid #30363d;border-radius:8px;padding:8px;margin-bottom:8px"><b>' + esc(p.title) + '</b> <span class="sub">' + p.time + '</span><div style="margin:4px 0">' + esc(p.text) + '</div><a href="' + p.link + '" target="_blank" style="color:#58a6ff">1) Yorumu YouTube icinde ac</a> &nbsp; <button class="qa" style="width:auto;padding:4px 8px" data-c="' + p.cid + '" onclick="cmPinDone(this.dataset.c)">2) Sabitledim &#10003;</button></div>').join('');
}
async function cmPinDone(cid){
  await fetch('/api/insights/pin_done', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({comment_id: cid})});
  cmPins();
}

// ---- Analiz: trend, TikTok elle giris, Analytics ----
function spark(vals){
  if(vals.length < 2) return '';
  const w = 220, h = 40, mn = Math.min.apply(null, vals), mx = Math.max.apply(null, vals);
  const pts = vals.map((v, i) => (i * w / (vals.length - 1)).toFixed(1) + ',' + (h - 4 - (mx === mn ? 0 : (v - mn) * (h - 8) / (mx - mn))).toFixed(1)).join(' ');
  return '<svg width="' + w + '" height="' + h + '" style="vertical-align:middle"><polyline fill="none" stroke="#a992e8" stroke-width="2" points="' + pts + '"/></svg>';
}
let INS_DELTAS = {};
async function insTrend(){
  try {
    const j = await (await fetch('/api/insights/trend')).json();
    if(!j.ok) return;
    INS_DELTAS = j.deltas || {};
    const box = document.getElementById('in_trend');
    const n = j.series.length;
    box.innerHTML = 'Sayac kayitlari: ' + n + (n < 2 ? ' (egri icin en az 2 kayit gerekir; panel acik kaldikca 6 saatte bir otomatik kaydedilir)' : ' &middot; toplam izlenme: ' + spark(j.series.map(s => s.total_views)) + ' ' + j.series[0].total_views + ' &rarr; ' + j.series[n - 1].total_views + ' &middot; abone: ' + j.series[0].subs + ' &rarr; ' + j.series[n - 1].subs) + (j.base_at ? ' &middot; "+" sutunu ' + j.base_at + ' kaydindan beri' : '');
    document.querySelectorAll('.in_delta').forEach(td => { const d = INS_DELTAS[td.dataset.id]; td.textContent = (d === undefined) ? '-' : ('+' + d); });
  } catch(e) {}
}
async function tkLoad(){
  const sel = document.getElementById('tk_video');
  if(INS_LAST) sel.innerHTML = INS_LAST.videos.map(v => '<option value="' + v.id + '">' + esc(v.title) + '</option>').join('');
  const j = await (await fetch('/api/insights/tiktok')).json();
  const box = document.getElementById('tk_table');
  if(!j.latest || !j.latest.length){ box.textContent = 'Henuz TikTok kaydi yok.'; return; }
  box.innerHTML = '<table style="width:100%;border-collapse:collapse;font-size:12px"><tr style="text-align:left;color:#8b949e"><th>Video</th><th>Tarih</th><th>Izl.</th><th>Begeni</th><th>Yorum</th><th>Paylasim</th></tr>' + j.latest.map(r => '<tr style="border-top:1px solid #30363d"><td>' + esc(r.title) + '</td><td>' + r.date.slice(5, 16) + '</td><td>' + r.views + '</td><td>' + r.likes + '</td><td>' + r.comments + '</td><td>' + r.shares + '</td></tr>').join('') + '</table>';
}
async function tkSave(btn){
  const id = document.getElementById('tk_video').value;
  if(!id){ alert('Once bir video sec'); return; }
  const title = document.getElementById('tk_video').selectedOptions[0].textContent;
  const val = k => document.getElementById('tk_' + k).value || 0;
  btn.disabled = true;
  try {
    const j = await (await fetch('/api/insights/tiktok_add', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({video_id: id, title, views: val('views'), likes: val('likes'), comments: val('comments'), shares: val('shares')})})).json();
    if(!j.ok){ alert(j.error); return; }
    ['views', 'likes', 'comments', 'shares'].forEach(k => { document.getElementById('tk_' + k).value = ''; });
    tkLoad();
  } finally { btn.disabled = false; }
}
async function anLoad(){
  const box = document.getElementById('an_box');
  try {
    const j = await (await fetch('/api/insights/analytics')).json();
    if(!j.status.authorized){
      box.innerHTML = 'Henuz yetki yok. Bu bolum videolarin <b>ortalama izlenme suresini ve izleyici tutma yuzdesini</b> verir. Gereken: (1) Google Cloud Console &gt; YouTube Analytics API servisini Etkinlestir, (2) asagidaki dugmeye bas, PC ekraninda acilan Google sayfasinda AURA hesabiyla onay ver (onayi sen verirsin, ben veremem). <br><button class="qa" style="width:auto;margin-top:6px" onclick="anAuth(this)">Yetki Ver (PC ekraninda acilir)</button>';
      return;
    }
    if(j.error){ box.textContent = 'Yetki var ama rapor alinamadi: ' + j.error; return; }
    const titles = {}; if(INS_LAST) INS_LAST.videos.forEach(v => { titles[v.id] = v.title; });
    box.innerHTML = 'Son 28 gun (' + j.range + '):<table style="width:100%;border-collapse:collapse;font-size:12px"><tr style="text-align:left;color:#8b949e"><th>Video</th><th>Izl.</th><th>Ort. sure (sn)</th><th>Ort. izlenme %</th><th>Abone</th></tr>' + j.rows.map(r => '<tr style="border-top:1px solid #30363d"><td>' + esc(titles[r.video_id] || r.video_id) + '</td><td>' + r.views + '</td><td>' + r.avg_sec + '</td><td>' + r.avg_pct + '%</td><td>' + r.subs + '</td></tr>').join('') + '</table>';
  } catch(e) { box.textContent = 'okunamadi'; }
}
async function anAuth(btn){
  btn.disabled = true;
  const j = await (await fetch('/api/insights/analytics_auth', {method:'POST', headers:{'Content-Type':'application/json'}, body: '{}'})).json();
  alert(j.ok ? j.note : j.error);
  btn.disabled = false;
}
function insRenderComments(total){
  const box = insEl('in_comments');
  if(!INS_ITEMS.length){ box.innerHTML = '<div class="sub">' + (total ? 'Yanitlanacak yorum yok (hepsi senin veya yanitlanmis).' : 'Bu videoda henuz yorum yok.') + '</div>'; return; }
  box.innerHTML = INS_ITEMS.map((c, i) => '<div style="border:1px solid #30363d;border-radius:8px;padding:8px;margin-bottom:8px"><div class="sub"><b>' + esc(c.author) + '</b> ' + (c.replied ? '(yanitlandi)' : '') + '</div><div style="margin:4px 0">' + esc(c.text) + '</div><textarea id="in_d' + i + '" rows="2" placeholder="Yanit taslagi (Taslak Uret ile dolar, duzenleyebilirsin)">' + esc(c.draft) + '</textarea><button class="qa" style="width:auto" onclick="insSend(' + i + ')">Gonder</button></div>').join('');
}
async function insDrafts(btn){
  if(!INS_VID) return;
  btn.disabled = true; btn.textContent = 'Dusunuyor...';
  try {
    const j = await (await fetch('/api/insights/comment_drafts', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({video_id: INS_VID, title: INS_TITLE})})).json();
    if(!j.ok){ alert(j.error); return; }
    INS_ITEMS = j.comments.map(c => Object.assign(c, {draft: (j.drafts[c.id] && j.drafts[c.id] !== 'SKIP') ? j.drafts[c.id] : ''}));
    insRenderComments(INS_ITEMS.length);
  } finally { btn.disabled = false; btn.textContent = 'Yanit Taslaklari Uret'; }
}
async function insSend(i){
  const c = INS_ITEMS[i]; const txt = insEl('in_d' + i).value.trim();
  if(!txt){ alert('Once yanit yaz/uret'); return; }
  if(!confirm('Bu yanit senin kanalindan YouTube icinde herkese acik gonderilecek:' + String.fromCharCode(10,10) + txt)) return;
  const j = await (await fetch('/api/insights/post_reply', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({parent_id: c.id, text: txt})})).json();
  if(j.ok){ c.replied = true; c.draft = txt; insEl('in_d' + i).value = ''; insEl('in_d' + i).placeholder = 'Gonderildi.'; }
  else alert('Gonderilemedi: ' + j.error);
}
async function insSeed(btn){
  if(!INS_VID) return;
  btn.disabled = true; btn.textContent = 'Dusunuyor...';
  try {
    const j = await (await fetch('/api/insights/seed_comment', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({title: INS_TITLE, description: INS_DESC})})).json();
    if(!j.ok){ alert(j.error); return; }
    insEl('cm_text').value = j.text;
  } finally { btn.disabled = false; btn.textContent = 'Oneri Uret'; }
}

// ---- TikTok toplu paket + AI kullanim ----
async function ttZipInit(){
  const vids = await (await fetch('/api/videos')).json();
  let rows = [];
  try { rows = await (await fetch('/api/day_status')).json(); } catch(e) {}
  const notTT = new Set();
  rows.forEach(r => { if(!r.tiktok && !r.tiktok_skip){ notTT.add('aura_' + String(r.title || '').toLowerCase().replace(/[^a-z0-9]+/g, '').slice(0, 24) + '.mp4'); } });
  document.getElementById('tt_zip_list').innerHTML = vids.slice(0, 15).map(v => '<label class="sub" style="display:block"><input type="checkbox" class="ttz" value="' + v + '" style="width:auto"' + (notTT.has(v) ? ' checked' : '') + '> ' + v + '</label>').join('');
}
function ttZip(ev){
  const sel = Array.from(document.querySelectorAll('.ttz:checked')).map(x => x.value);
  if(!sel.length){ ev.preventDefault(); alert('Once en az bir video sec'); return; }
  ev.currentTarget.href = '/api/tiktok_zip?v=' + encodeURIComponent(sel.join(','));
}
async function aiUsageLoad(){
  try {
    const j = await (await fetch('/api/ai_usage')).json();
    const day = new Date().toISOString().slice(0, 10);
    const keys = Object.keys(j.usage).sort();
    const today = j.usage[keys[keys.length - 1]] || {};
    const label = keys.length ? keys[keys.length - 1] : day;
    const parts = Object.keys(today).map(k => k + ': ' + today[k].calls + ' cagri, ~' + Math.round(today[k].tokens / 1000) + 'K token');
    document.getElementById('ai_usage').textContent = (parts.length ? label + ' - ' + parts.join(' | ') : 'Henuz cagri yok') + '. (Kod onerisi: ' + j.code_prefer + ')';
    const cp = document.getElementById('code_prov'); if(cp) cp.value = j.code_prefer;
  } catch(e) { document.getElementById('ai_usage').textContent = 'okunamadi'; }
}
async function codeSetProv(){
  const v = document.getElementById('code_prov').value;
  const d = await codeApi('/api/code/ai_settings', {code_prefer: v});
  codeMsg(d.ok ? 'Kod onerisi saglayicisi: ' + v : d.error, !d.ok);
}
ttZipInit(); aiUsageLoad(); setInterval(aiUsageLoad, 60000);

async function insAudit(btn){
  const out = document.getElementById('in_audit');
  btn.disabled = true; btn.textContent = 'Analiz ediliyor...';
  out.style.display = 'block'; out.textContent = 'Gercek veriler cekiliyor ve Aura analiz ediyor (30-60 sn)...';
  try {
    const j = await (await fetch('/api/insights/audit', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({})})).json();
    out.textContent = j.ok ? j.text : ('Hata: ' + j.error);
  } catch(e) { out.textContent = 'Hata: ' + e; }
  finally { btn.disabled = false; btn.textContent = 'Aura ile Strateji Analizi'; }
}

// ---- Buyume makinesi (v2) ----
const FORMAT_LABELS = {transparency: 'Seffaflik', template: 'Sablon', identity: 'Kimlik-tehdit', directive: 'Emir (Stop..)', agenda: 'Gundem', verdict: 'Hype or Real?', other: 'Diger'};
let GM = null;
function preHtml(pf){
  if(!pf) return '';
  const icon = c => c.ok === true ? '<span style="color:#3fb950">&#10003;</span>' : (c.ok === false ? '<span style="color:#f85149">&#10007;</span>' : '<span style="color:#d29922">?</span>');
  let h = '<div class="sub"><b>Kural uyumu: ' + pf.score + ' / ' + pf.of + '</b> (tahmini sure ' + (pf.est_seconds || '?') + ' sn). ' + esc(pf.note || '') + '</div>';
  h += (pf.checks || []).filter(c => c.ok !== true).map(c => '<div class="sub">' + icon(c) + ' ' + esc(c.label) + (c.detail ? ' <span style="color:#8b949e">- ' + esc(c.detail) + '</span>' : '') + '</div>').join('');
  if(pf.ai) h += '<pre style="white-space:pre-wrap;font-size:12px;margin:6px 0">' + esc(pf.ai) + '</pre>';
  return h;
}
async function gmPre(btn){
  const box = document.getElementById('rp_pre');
  const body = {title: document.getElementById('rp_title').value, en_text: document.getElementById('rp_en').value, tr_text: document.getElementById('rp_tr').value, description: document.getElementById('rp_desc').value, ai: true};
  btn.disabled = true; btn.textContent = 'Kontrol ediliyor...';
  box.style.display = 'block'; box.textContent = '...';
  try { const j = await (await fetch('/api/growth/preflight', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)})).json(); box.innerHTML = j.ok ? preHtml(j) : esc(j.error || 'hata'); }
  catch(e) { box.textContent = 'Hata: ' + e; }
  finally { btn.disabled = false; btn.textContent = 'On Kontrol (yayindan once)'; }
}
async function gmPost(path, body){
  return (await fetch(path, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body || {})})).json();
}
function mdHtml(text){
  const lines = text.split(String.fromCharCode(10));
  let out = '', inList = false, tbl = [];
  const inline = s => esc(s).split('**').map((p, i) => i % 2 ? '<b>' + p + '</b>' : p).join('');
  const flushTbl = () => {
    if(!tbl.length) return;
    const rows = tbl.filter(r => r.indexOf('---') < 0).map(r => r.split('|').slice(1, -1).map(c => c.trim()));
    out += '<table style="border-collapse:collapse;font-size:12px;margin:6px 0">' + rows.map((r, ri) => '<tr>' + r.map(c => (ri === 0 ? '<th style="text-align:left;padding:3px 8px;color:#8b949e">' : '<td style="padding:3px 8px;border-top:1px solid #30363d">') + inline(c) + (ri === 0 ? '</th>' : '</td>')).join('') + '</tr>').join('') + '</table>';
    tbl = [];
  };
  const closeList = () => { if(inList){ out += '</ul>'; inList = false; } };
  for(const raw of lines){
    const l = raw.trim();
    if(l.startsWith('|')){ closeList(); tbl.push(l); continue; }
    flushTbl();
    if(l === ''){ closeList(); continue; }
    if(l === '---'){ closeList(); out += '<hr style="border-color:#30363d">'; continue; }
    const m = l.match(/^(#+)/);
    if(m){ closeList(); const lvl = Math.min(m[1].length + 1, 5); out += '<h' + lvl + ' style="margin:12px 0 4px;color:#e6edf3">' + inline(l.slice(m[1].length).trim()) + '</h' + lvl + '>'; continue; }
    if(l.startsWith('* ') || l.startsWith('- ')){ if(!inList){ out += '<ul style="margin:4px 0;padding-left:20px">'; inList = true; } out += '<li>' + inline(l.slice(2)) + '</li>'; continue; }
    closeList();
    out += '<p style="margin:4px 0">' + inline(l) + '</p>';
  }
  closeList(); flushTbl();
  return out;
}
function kpi(label, val, sub){
  return '<div style="background:#161b22;border:1px solid #30363d;border-radius:8px;padding:8px 12px;min-width:110px"><div class="sub">' + label + '</div><div style="font-size:18px;font-weight:700">' + val + '</div>' + (sub ? '<div class="sub">' + sub + '</div>' : '') + '</div>';
}
function actionHtml(a){
  let body = '';
  if(a.type === 'experiment') body = '<b>&#129514; Deney:</b> ' + esc(a.name) + '<div class="sub">Hipotez: ' + esc(a.hypothesis) + '</div><div class="sub">Format: ' + esc(a.format) + ' &middot; hedef: ' + a.target_n + ' olgun video (>=2 gunluk); baz: kanal medyani</div>';
  else if(a.type === 'draft') body = '<b>&#128221; Taslak:</b> ' + esc(a.title) + ' <span class="sub">[' + esc(a.format) + ']</span><pre style="white-space:pre-wrap;font-size:12px;margin:4px 0">' + esc(a.en_script) + '</pre>' + preHtml(a.preflight);
  else body = '<b>&#127991; Etiket:</b> ' + esc(a.title) + ' &rarr; ' + esc(a.format);
  return '<div style="border:1px solid #30363d;border-radius:8px;padding:10px;margin:8px 0">' + body + '<div class="sub" style="margin-top:4px">Neden: ' + esc(a.why || '') + '</div><div style="margin-top:6px;display:flex;gap:8px"><button class="qa" style="width:auto;background:#238636" data-id="' + a.id + '" onclick="gmApply(this)">&#10003; Uygula</button><button class="qa" style="width:auto" data-id="' + a.id + '" onclick="gmDismiss(this)">Reddet</button></div></div>';
}
function draftHtml(d){
  const st = {taslak: 'taslak', 'render edildi': 'render edildi', yayinlandi: 'YAYINDA'}[d.status] || d.status;
  let btns = '<button class="qa" style="width:auto" data-id="' + d.id + '" onclick="gmUse(this)">Forma aktar</button> ';
  if(d.status === 'taslak') btns += '<button class="qa" style="width:auto;background:#238636" data-id="' + d.id + '" onclick="gmRenderPublish(this)">&#128640; Render + Yayinla</button> <button class="qa" style="width:auto" data-id="' + d.id + '" onclick="gmRender(this)">Sadece Render Et</button> ';
  if(d.status === 'render edildi') btns += '<a class="qa" style="width:auto;text-decoration:none;display:inline-block" href="/download/' + encodeURIComponent(d.video) + '" download>&#11015; Izle/Indir</a> <button class="qa" style="width:auto;background:#238636" data-id="' + d.id + '" onclick="gmPublish(this)">&#128640; YouTube&#39;da Yayinla (onayli)</button> ';
  if(d.link) btns += '<a href="' + d.link + '" target="_blank" style="color:#58a6ff">' + d.link + '</a> ';
  btns += '<button class="qa" style="width:auto" data-id="' + d.id + '" onclick="gmDraftDel(this)">Sil</button>';
  return '<div style="border:1px solid #30363d;border-radius:8px;padding:10px;margin:8px 0"><b>' + esc(d.title) + '</b> <span class="sub">[' + esc(d.format) + '] &middot; ' + st + ' &middot; ' + d.created + '</span><div class="sub">' + esc(d.rationale || '') + '</div><pre style="white-space:pre-wrap;font-size:12px;margin:4px 0">' + esc(d.en_script) + '</pre><div style="background:#10301a;border:1px solid #238636;border-radius:6px;padding:6px 8px;margin:4px 0;font-size:12px"><b>&#127481;&#127479; Turkce anlami (video ne diyor):</b><br>' + esc(d.tr_script || '(Turkce metin yok!)') + '</div>' + preHtml(d.preflight) + '<div style="margin-top:6px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">' + btns + '</div></div>';
}

// ================= URETIM sekmesi (2026-11-27) =================
// NOT: PAGE normal Python string: JS'te ters egik cizgi YOK.
let DP = {drafts: [], daily: null, sel: null, ok: {}, busy: false, pack: {}, chat: [], days: [], open: {}, openDef: {}, chk: {}};
function dpSplit(t){
  const out = []; let cur = ''; const s = String(t || '');
  for(let i = 0; i < s.length; i++){
    cur += s[i];
    const ch = s[i];
    if((ch === '.' || ch === '?' || ch === '!') && (i + 1 >= s.length || s[i + 1] === ' ')){ out.push(cur.trim()); cur = ''; }
  }
  if(cur.trim()) out.push(cur.trim());
  return out;
}
function dpCur(){ return DP.drafts.find(d => d.id === DP.sel) || null; }
function dpInfo(d){ return (DP.daily && DP.daily.items || []).find(x => x.id === d.id) || {}; }
function dpPinned(d){
  if(d.pinned_comment) return d.pinned_comment;
  const ss = dpSplit(d.en_script || '');
  const q = ss.filter(x => x.endsWith('?'));
  const last = ss[ss.length - 1] || '';
  return (q.length ? q[q.length - 1] : '') + (last.toLowerCase().indexOf('one word') >= 0 ? ' ' + last : '');
}
function dpChatEnsure(){
  const c = document.getElementById('dp_chat');
  if(c && !document.getElementById('dpa_log')){ c.innerHTML = dpChatHtml(null); dpaInit(); }
}
function dpChatFocus(){ const i = document.getElementById('dpa_in'); if(i) i.focus(); }
async function dpLoad(){
  dpChatEnsure();
  try {
    const rs = await Promise.all([fetch('/api/growth/state').then(r => r.json()), fetch('/api/daily').then(r => r.json())]);
    const g = rs[0]; DP.daily = rs[1];
    if(!g.ok){ document.getElementById('dp_main').innerHTML = '<div class="dp-card">Hata: ' + esc(g.error || '') + '</div>'; return; }
    DP.drafts = g.drafts || [];
    if(!DP.sel || !dpCur()){ const open = DP.drafts.find(d => d.status !== 'yayinlandi'); DP.sel = (open || DP.drafts[0] || {}).id; }
    try { DP.chat = (await (await fetch('/api/history')).json()).slice(-8); } catch(e) {}
    try { const dr = await (await fetch('/api/day_status')).json(); DP.days = dr.filter(r => r.youtube && !r.tiktok && !r.tiktok_skip).slice(-8).reverse(); } catch(e) { DP.days = []; }
    document.getElementById('dp_stamp').textContent = 'Taslak: ' + DP.drafts.filter(d => d.status !== 'yayinlandi').length + ' bekliyor - Yayinda: ' + DP.drafts.filter(d => d.status === 'yayinlandi').length;
    dpDraw();
  } catch(e){ document.getElementById('dp_main').innerHTML = '<div class="dp-card">Hata: ' + esc(String(e)) + '</div>'; }
}
function dpPillOf(d){
  if(d.status === 'yayinlandi') return '<span class="dp-pill y">YAYINDA</span>';
  if(d.status === 'render edildi') return '<span class="dp-pill r">RENDER HAZIR</span>';
  return '<span class="dp-pill t">TASLAK</span>';
}
function dpPick(id){ DP.sel = id; dpDraw(); }
function dpTog(k){ DP.open[k] = !(DP.open[k] === undefined ? DP.openDef[k] : DP.open[k]); dpDraw(); }
function dpStep(d, n, title, state, summary, body, defOpen){
  const key = d.id + ':' + n;
  DP.openDef[key] = defOpen;
  const open = (DP.open[key] === undefined ? defOpen : DP.open[key]) && state !== 'lock';
  const mark = state === 'done' ? '&#10003;' : n;
  return '<div class="dp-card dp-step ' + state + '" style="padding:12px 16px"><div class="dp-num">' + mark + '</div><div class="dp-body">' +
    '<div class="dp-row" style="justify-content:space-between;cursor:' + (state === 'lock' ? 'default' : 'pointer') + '" ' + (state === 'lock' ? '' : 'onclick="dpTog(&#39;' + key + '&#39;)"') + '><h3 style="margin:0">' + title + '</h3><span class="sub" style="margin:0">' + summary + (state === 'lock' ? '' : (open ? ' &#9650;' : ' &#9660;')) + '</span></div>' +
    (open ? '<div style="margin-top:10px">' + body + '</div>' : '') + '</div></div>';
}
function dpDraw(){
  const itemH = d => '<div class="dp-item' + (d.id === DP.sel ? ' sel' : '') + '" onclick="dpPick(&#39;' + d.id + '&#39;)"><b>' + esc(d.title) + '</b>' + dpPillOf(d) + '<div class="sub" style="margin:3px 0 0">' + esc(d.created || '') + '</div></div>';
  const cutoff = new Date(Date.now() - 7 * 86400000).toISOString().slice(0, 10);
  const pend = DP.drafts.filter(d => d.status !== 'yayinlandi'), stale = pend.filter(d => String(d.created || '').slice(0, 10) < cutoff), pubs = DP.drafts.filter(d => d.status === 'yayinlandi').slice(0, 8);
  document.getElementById('dp_list').innerHTML = DP.drafts.length ?
    '<div class="dp-sec" style="display:flex;justify-content:space-between;align-items:center">Bekleyen işler (' + pend.length + ')' + (stale.length ? '<button class="dp-btn" style="padding:2px 8px;font-size:10px;letter-spacing:0" onclick="dpClean()">Eskileri temizle (' + stale.length + ')</button>' : '') + '</div>' + (pend.length ? pend.map(itemH).join('') : '<div class="dp-card sub" style="padding:10px 12px">Bekleyen taslak yok. “Hazır Paketleri Yükle” ya da asistandan paket iste.</div>') +
    '<div class="dp-sec">Yayınlananlar (son ' + pubs.length + ')</div>' + pubs.map(itemH).join('')
    : '<div class="dp-card sub">Taslak yok. “Hazır Paketleri Yükle” ya da aşağıdaki asistandan paket iste.</div>';
  if(DP.days && DP.days.length){
    document.getElementById('dp_list').innerHTML += '<div class="dp-card" style="padding:10px 12px"><div class="dp-row" style="justify-content:space-between"><b style="font-size:13px">TikTok kaydı eksik</b><button class="dp-btn" style="padding:3px 9px;font-size:11px" onclick="dpTTAll()">Hepsi yüklendi</button></div><div class="sub" style="margin:2px 0 6px">Yüklediğin videoları işaretle; Bugün sayfasındaki uyarı kalkar.</div>' + DP.days.map(r =>
      '<div class="dp-row" style="justify-content:space-between;margin:4px 0"><span style="font-size:12px">' + esc(String(r.title || '').slice(0, 30)) + '</span><button class="dp-btn" style="padding:3px 9px;font-size:12px" onclick="dpTT(' + r.day + ')">Yüklendi</button></div>').join('') + '</div>';
  }
  const d = dpCur();
  const box = document.getElementById('dp_main');
  if(!d){ box.innerHTML = '<div class="dp-card sub">Henüz taslak yok. Yukarıdaki asistana “sıradaki paketi hazırla” yazabilir ya da Hazır Paketleri Yükle’ye basabilirsin.</div>'; return; }
  const info = dpInfo(d);
  const done = d.status === 'yayinlandi', rend = d.status === 'render edildi' || done;
  const chk = DP.chk[d.id] || {};
  let ok = !!(chk.a && chk.b);
  const en = dpSplit(d.en_script), tr = dpSplit(d.tr_script || '');
  const allTxt = String(d.en_script || '') + ' ' + String(d.description || '');
  const footOk = /not real footage|3D rebuild/i.test(allTxt);
  const lowEn = String(d.en_script || '').toLowerCase(), AP = String.fromCharCode(39);
  const promTerms = ['i will', 'i' + AP + 'll', 'every day', 'every week', 'every month', 'always', 'i promise', 'guarantee'];
  const promHit = promTerms.find(t => (' ' + lowEn.replace(/[^a-z0-9 ]/g, ' ') + ' ').indexOf(' ' + t.replace(AP, ' ') + ' ') >= 0 || lowEn.indexOf(t) >= 0);
  const promMatch = promHit ? [promHit] : null;
  const warn = !footOk || !!promMatch;                  // otomatik kontrol uyarisi
  ok = ok || (rend && !warn);                           // render edilmis + uyarisiz taslak onayli sayilir (yenilenince kutular sifirlaniyordu); UYARILI taslakta bilincli onay SART
  const st = {1: (ok || rend) ? 'done' : 'act', 2: ok ? 'done' : 'act', 3: rend ? 'done' : (ok ? 'act' : 'lock'), 4: done ? 'done' : (rend ? 'act' : 'lock'), 5: done ? 'act' : 'lock'};
  const names = ['Metin', 'Onay', 'Render', 'YouTube', 'TikTok'];
  const cur = [1, 2, 3, 4, 5].find(i => st[i] === 'act') || 5;
  const nextTxt = rend && !ok && !done ? 'Dikkat: otomatik kontrol uyarı verdi (2. adım). Yayın için iki onay kutusunu bilinçli işaretle ya da taslağı sil.' : !ok && !rend ? 'Metni ve Türkçe anlamını oku, sonra onay kutusunu işaretle.' : (!rend ? 'Render et: gerçek Aura sesiyle video üretilir (1–3 dk).' : (!done ? 'Videoyu izle; beğendiysen YouTube’da yayınla.' : 'YouTube’da yayında. Şimdi TikTok ve Reels’e yükle.'));
  // üst: ilerleme çubuğu + sıradaki adım
  let h = '<div class="dp-card" style="padding:14px 16px"><div class="dp-row" style="justify-content:space-between"><div><b style="font-size:18px">' + esc(d.title) + '</b> ' + dpPillOf(d) + (done ? '' : ' <button class="dp-btn" style="padding:2px 9px;font-size:11px" onclick="dpDel(&#39;' + d.id + '&#39;)">Taslağı sil</button>') + '</div>' + (d.preflight ? '<span class="dp-badge" title="Kurallara uyum özeti; izlenme tahmini değildir">Kural uyumu ' + d.preflight.score + '/' + d.preflight.of + ' · ~' + (d.preflight.est_seconds || '?') + ' sn</span>' : '') + '</div>' +
    '<div class="dp-prog">' + names.map((nm, i) => { const k = i + 1; return '<div class="dp-pg ' + st[k] + (k === cur ? ' cur' : '') + '"><span>' + (st[k] === 'done' ? '✓' : k) + '</span>' + nm + '</div>'; }).join('<div class="dp-pl"></div>') + '</div>' +
    '<div class="dp-next"><b>Sıradaki adım</b> · ' + nextTxt + '</div></div>';
  // 1 Metin
  h += dpStep(d, 1, 'Metin ve Türkçe anlamı', st[1], en.length + ' cümle' + (ok || rend ? ' · onaylandı' : ''),
    '<div class="dp-sent"><div class="n"></div><div class="sub" style="margin:0">English (videoda)</div><div class="sub" style="margin:0">Türkçe anlamı</div>' + en.map((x, i) => '<div class="n">' + (i + 1) + '</div><div>' + esc(x) + '</div><div class="tr">' + esc(tr[i] || '') + '</div>').join('') + '</div>' +
    (en.length !== tr.length ? '<div class="sub" style="color:#f85149">Dikkat: EN ' + en.length + ' / TR ' + tr.length + ' cümle.</div>' : '') + (d.preflight ? '<div style="margin-top:8px">' + preHtml(d.preflight) + '</div>' : '') + (d.rationale ? '<div class="sub" style="margin-top:8px"><b>Neden bu konu:</b> ' + esc(String(d.rationale).slice(0, 400)) + '</div>' : ''), !(ok || rend));
  // 2 Onay (yayin oncesi kontrol listesi)
  h += dpStep(d, 2, 'Onay ve kontrol listesi', st[2], ok || rend ? '✓ onaylandı' : 'onay bekliyor',
    '<label class="dp-row" style="cursor:pointer;font-size:14px;margin-bottom:6px"><input type="checkbox" ' + (ok || chk.a ? 'checked ' : '') + (rend && !warn ? 'disabled ' : '') + 'onchange="dpChk(&#39;' + d.id + '&#39;,&#39;a&#39;,this.checked)"> <span>Türkçe anlamını okudum, metni onaylıyorum.</span></label>' +
    '<label class="dp-row" style="cursor:pointer;font-size:14px;margin-bottom:8px"><input type="checkbox" ' + (ok || chk.b ? 'checked ' : '') + (rend && !warn ? 'disabled ' : '') + 'onchange="dpChk(&#39;' + d.id + '&#39;,&#39;b&#39;,this.checked)"> <span>Videodaki her sayı ve iddianın kaynağı “Neden bu konu” notunda var.</span></label>' +
    '<div class="sub" style="margin:0"><span style="color:' + (footOk ? '#3fb950' : '#f85149') + '">' + (footOk ? '✓' : '⚠') + '</span> ' + (footOk ? 'Yapay zekâ / “gerçek görüntü değil” ibaresi var (otomatik kontrol).' : 'Videoda ya da açıklamada “not real footage” ibaresi yok!') + '</div>' +
    '<div class="sub" style="margin:2px 0 0"><span style="color:' + (promMatch ? '#f0c24b' : '#3fb950') + '">' + (promMatch ? '⚠' : '✓') + '</span> ' + (promMatch ? 'Gelecek davranış vaadi olabilir: “' + esc(promMatch[0]) + '”. Her seferinde tutabilecek misin? Tutamayacaksan çıkar.' : 'Gelecek davranış vaadi bulunmadı (otomatik kontrol).') + '</div>' +
    '<div class="sub" style="margin:6px 0 0">' + (warn ? 'Uyarı var: iki kutuyu bilinçli işaretlemeden yayın düğmesi açılmaz.' : 'İki kutu işaretlenmeden render ve yayın düğmeleri kapalı kalır.') + '</div>', !ok);
  // 3 Render
  h += dpStep(d, 3, 'Render ve izle', st[3], rend ? 'hazır' : (ok ? 'bekliyor' : 'önce onay'),
    '<div class="dp-row">' + (done ? '' : '<button class="dp-btn pri" ' + (ok && !DP.busy ? '' : 'disabled ') + 'onclick="dpRender(&#39;' + d.id + '&#39;)">' + (d.status === 'render edildi' ? 'Yeniden render et' : 'Sadece render et') + '</button>') + '<span class="sub" id="dp_rmsg" style="margin:0">' + (rend ? 'Render hazır.' : 'Gerçek Aura sesiyle 1–3 dk sürer.') + '</span></div>' +
    (rend && info.video ? '<video controls playsinline preload="metadata" src="/download/' + encodeURIComponent(info.video) + '" style="margin-top:10px;max-height:52vh;border-radius:12px;border:1px solid var(--dp-line);background:#000"></video><div class="sub" style="margin:4px 0 0">Kontrol et: ilk karede yüz görünüyor mu, üst bant sonuna kadar duruyor mu, oy kartı sonda çıkıyor mu, ses temiz mi?</div>' : ''), (ok && !rend) || (rend && !done));
  // 4 YouTube
  h += dpStep(d, 4, 'YouTube', st[4], done ? '✓ yayında' : (rend ? 'yayına hazır' : 'önce render'),
    done ? '<div>Yayında: <a href="' + esc(d.link || '#') + '" target="_blank" style="color:#7db4ff">' + esc(d.link || '') + '</a></div><div class="sub" style="margin:4px 0 0">24 saat ölçümü için Ölçüm sekmesine bak.</div>'
      : '<div class="dp-row"><button class="dp-btn go" ' + (rend && ok && !DP.busy ? '' : 'disabled ') + 'onclick="dpPublish(&#39;' + d.id + '&#39;)">Herkese açık yayınla</button><span class="sub" style="margin:0">Etiketler ve Türkçe altyazı otomatik. Hedef saat ~18:00.</span></div>' +
        (d.status === 'taslak' ? '<div class="dp-row" style="margin-top:6px"><button class="dp-btn" ' + (ok && !DP.busy ? '' : 'disabled ') + 'onclick="dpRenderPublish(&#39;' + d.id + '&#39;)">Render + yayınla (tek adım, izlemeden)</button></div>' : ''), rend && !done);
  // 5 TikTok
  const path = (info.path || '');
  h += dpStep(d, 5, 'TikTok ve Instagram Reels', st[5], done ? 'yükleme sende' : 'önce YouTube',
    '<div class="sub" style="margin:0 0 4px">1) Dosya</div><div class="dp-code" id="dp_c1">' + esc(path) + '</div><div class="dp-row" style="margin:4px 0 8px"><button class="dp-btn" onclick="dpCopy(&#39;dp_c1&#39;,this)">Kopyala</button></div>' +
    '<div class="sub" style="margin:0 0 4px">2) Açıklama</div><div class="dp-code" id="dp_c2">' + esc(d.tiktok_description || DP.pack[d.id] || d.description || '') + '</div><div class="dp-row" style="margin:4px 0 8px"><button class="dp-btn" onclick="dpCopy(&#39;dp_c2&#39;,this)">Kopyala</button></div>' +
    '<div class="sub" style="margin:0 0 4px">3) Sabit yorum</div><div class="dp-code" id="dp_c3">' + esc(dpPinned(d)) + '</div><div class="dp-row" style="margin:4px 0"><button class="dp-btn" onclick="dpCopy(&#39;dp_c3&#39;,this)">Kopyala</button></div>' +
    '<div class="sub" style="margin:6px 0 0">“AI ile üretildi” etiketini aç. İlk saatte gelen her yoruma cevap ver. Takip ya da canlı yayın gibi yapay etkileşim yapma.</div>', done);
  box.innerHTML = h;
  if(done && !d.tiktok_description && !DP.pack[d.id] && info.video){ fetch('/api/tiktok_pack?video=' + encodeURIComponent(info.video)).then(r => r.json()).then(j => { if(j.ok && j.description){ DP.pack[d.id] = j.description; const el = document.getElementById('dp_c2'); if(el) el.textContent = j.description; } }).catch(() => {}); }
}
const DPQ = [
  ['Bugünün brifingi', 'Bugünün brifingini ver: son ajan raporu, get_data ile gerçek sayılar, bekleyen taslaklar ve bana TEK net öneri. Kısa yaz.'],
  ['Ajanları çalıştır', 'start_office ile ajan turunu başlat, bitince office_report ile oku ve bana yönetmen önerisini özetle.'],
  ['Son 7 günü yorumla', 'get_data ile son videoları yorumla: neyin işe yaradığı, neyin yaramadığı, örneklem küçüklüğü uyarısıyla. Sayıları uydurma.'],
  ['Sıradaki paketi hazırla', 'Ajan Ofisi önerisinden veya bekleyen taslaklardan sıradaki Tour paketini hazırla: olguları web_search ile doğrula, create_draft ile kaydet, İngilizce metin + Türkçe anlamını tablo olarak göster, onayımı bekle.']
];
function dpChatOpen(){ showTab('chat'); dpChatFocus(); }
function dpaQuick(i){
  dpChatOpen();
  const el = document.getElementById('dpa_in'); if(!el) return;
  el.value = DPQ[i][1]; dpaSend();
}
function dpChatHtml(d){
  return '<div class="dp-card"><div class="dp-row" style="justify-content:space-between"><h3 style="margin:0;font-size:15px">Stüdyo Asistanı <span class="dp-pill y" id="dpa_state">hazır</span></h3><div class="dp-row"><button class="dp-btn" style="padding:3px 9px;font-size:11px" onclick="dpaCancel()">Durdur</button><button class="dp-btn" style="padding:3px 9px;font-size:11px" onclick="dpaReset()">Sohbeti temizle</button></div></div>' +
    '<div class="sub" style="margin:2px 0 0">Claude Code gibi: veriye bakar, web araması yapar, taslak yazar, dosya düzenler. Yayın, render ve yorum gönderme yapamaz (onu sen yaparsın). Ana Panel’deki Aura sohbetinden ayrıdır.</div>' +
    '<div id="dpa_pin" style="display:none;margin:6px 0"><span class="sub">PIN gerekli (Kod sekmesindeki 8 haneli kod):</span> <input id="dpa_pin_in" type="password" style="width:120px"> <button class="dp-btn" onclick="dpaSavePin()">Kaydet</button></div>' +
    '<div class="dp-row" style="margin:4px 0 6px;flex-wrap:wrap">' + DPQ.map((q, i) => '<button class="dp-btn" style="padding:3px 9px;font-size:11px" onclick="dpaQuick(' + i + ')">' + q[0] + '</button>').join('') + '</div>' +
    '<div class="dp-chat" id="dpa_log" style="max-height:300px"></div>' +
    '<div id="dpa_img" class="sub" style="display:none;margin:0 0 4px"></div>' +
    '<textarea id="dpa_in" rows="3" placeholder="Örn: yarın için Petra paketi hazırla / bu ekran görüntüsünü analiz et (Ctrl+V ile yapıştır) / son 7 günü yorumla" style="width:100%;box-sizing:border-box;background:#0a0e17;color:#e6edf3;border:1px solid var(--dp-line);border-radius:10px;padding:9px;font-family:inherit;font-size:13px"></textarea>' +
    '<div class="dp-row" style="margin-top:6px"><select id="dpc_mode" class="dp-btn" style="padding:8px"><option value="scan">Konsey: TÜM SİSTEM TARAMASI (görselli)</option><option value="system">Konsey: SİSTEM ANALİZİ</option><option value="ideas">Konsey: fikir</option><option value="redteam">Konsey: kırmızı takım (seçili taslak)</option><option value="react">Konsey: trend (kaynaklı)</option></select><button class="dp-btn" id="dpc_btn" onclick="dpcAsk()">&#129504; Konsey’e sor</button></div><div id="dpc_out"></div>' +
    '<div class="dp-row" style="margin-top:6px"><button class="dp-btn pri" id="dpa_send" onclick="dpaSend()">Gönder</button><label class="dp-btn" style="cursor:pointer">&#128247; Görsel<input type="file" accept="image/*" style="display:none" onchange="dpaImg(this.files[0]);this.value=&#39;&#39;"></label>' + '<label class="sub dp-row" style="margin:0;cursor:pointer"><input type="checkbox" id="dpa_ctx"> seçili taslağı bağlama ekle</label>' + '<span class="sub" id="dpa_msg" style="margin:0"></span></div></div>';
}
// ---- Studio Asistani (Uretim sekmesi icinde; ayni ajan, ayni konusma) ----
let DPA = {last: 0, run: false, needpin: false, img: null, init: false, shown: 0};
function dpaAdd(ev){
  const log = document.getElementById('dpa_log'); if(!log) return;
  const d = document.createElement('div');
  if(ev.t === 'user'){ d.className = 'dp-msg u'; d.textContent = ev.txt + (ev.has_image ? ' [gorsel]' : ''); }
  else if(ev.t === 'text'){ d.className = 'dp-msg a'; d.innerHTML = mdHtml(ev.txt); d.style.whiteSpace = 'normal'; }
  else if(ev.t === 'tool'){ d.className = 'sub'; d.style.margin = '2px 0'; d.innerHTML = '&#128295; ' + esc(ev.txt); }
  else if(ev.t === 'result'){ d.innerHTML = '<details><summary class="sub" style="cursor:pointer;margin:0;color:' + (ev.ok === false ? '#f85149' : '#8b98b4') + '">sonuc' + (ev.ok === false ? ' (HATA)' : '') + '</summary><pre style="white-space:pre-wrap;font-size:11px;margin:4px 0;max-height:200px;overflow:auto">' + esc(ev.txt) + '</pre></details>'; }
  else if(ev.t === 'error'){ d.className = 'sub'; d.style.color = '#f85149'; d.textContent = 'Hata: ' + ev.txt; }
  else return;
  log.appendChild(d); log.scrollTop = log.scrollHeight;
}
async function dpaTick(){
  if(!document.getElementById('view-chat').classList.contains('active-view') && !document.getElementById('view-daily').classList.contains('active-view')) return;
  try {
    if(DPA.needpin) return;
    const j = await codeApi('/api/agent/poll?since=' + DPA.last, undefined, false, true);
    if(!j.ok){ const m = document.getElementById('dpa_msg'); if(m) m.textContent = j.error || ''; if(j.pin){ DPA.needpin = true; const pb = document.getElementById('dpa_pin'); if(pb) pb.style.display = 'block'; } return; }
    const firstBatch = (DPA.last === 0);
    j.events.forEach(dpaAdd);
    DPA.last = Math.max(DPA.last, j.last || 0); DPA.run = j.running;
    const st = document.getElementById('dpa_state'); if(st){ st.textContent = j.running ? 'çalışıyor...' : 'hazır'; st.className = 'dp-pill ' + (j.running ? 'r' : 'y'); }
    const sb = document.getElementById('dpa_send'); if(sb) sb.disabled = j.running;
    if(!firstBatch && j.events.some(e => e.t === 'result' && String(e.txt).indexOf('TASLAK KAYDEDILDI') >= 0)) dpLoad();
  } catch(e) {}
}
function dpaInit(){
  DPA.last = 0; const log = document.getElementById('dpa_log'); if(log) log.textContent = '';
  const inp = document.getElementById('dpa_in');
  if(inp){
    inp.addEventListener('keydown', e => { if(e.key === 'Enter' && !e.shiftKey){ e.preventDefault(); dpaSend(); } });
    inp.addEventListener('paste', e => { const it = (e.clipboardData && e.clipboardData.items) || []; for(const x of it){ if(x.type && x.type.indexOf('image') === 0){ dpaImg(x.getAsFile()); e.preventDefault(); break; } } });
  }
  dpaTick();
  if(!DPA.init){ DPA.init = true; setInterval(dpaTick, 1500); }
}
function dpaImg(f){
  if(!f){ DPA.img = null; return; }
  const rd = new FileReader();
  rd.onload = () => { DPA.img = {b64: String(rd.result).split(',')[1], mime: f.type || 'image/png'}; const el = document.getElementById('dpa_img'); if(el){ el.style.display = 'block'; el.textContent = 'Gorsel eklendi - mesajla birlikte gidecek.'; } };
  rd.readAsDataURL(f);
}
async function dpaSend(){
  dpChatOpen();
  const inp = document.getElementById('dpa_in'); let text = (inp.value || '').trim();
  if(!text || DPA.run) return;
  const d = dpCur(), cx = document.getElementById('dpa_ctx');
  if(d && cx && cx.checked) text = '[Secili taslak: "' + d.title + '" (' + d.status + ') id ' + d.id + ']' + String.fromCharCode(10) + text;
  const body = {message: text};
  if(DPA.img){ body.image = DPA.img.b64; body.mime = DPA.img.mime; }
  const j = await codeApi('/api/agent/send', body);
  if(!j.ok){ dpaAdd({t: 'error', txt: j.error || 'gonderilemedi'}); if(j.pin){ DPA.needpin = true; document.getElementById('dpa_pin').style.display = 'block'; } return; }
  inp.value = ''; DPA.img = null; const el = document.getElementById('dpa_img'); if(el) el.style.display = 'none';
  DPA.run = true; dpaTick();
}
function dpaSavePin(){
  const v = document.getElementById('dpa_pin_in').value.trim(); if(!v) return;
  try { localStorage.setItem('aura_code_pin', v); } catch(e) {}
  document.getElementById('dpa_pin').style.display = 'none'; DPA.needpin = false; dpaTick();
}
async function dpScan(btn){
  const out = document.getElementById('dp_scanout'); btn.disabled = true;
  out.innerHTML = '<div class="dp-card sub">Sistem taranıyor (videolar, ses, ilk kareler)… 10–30 sn</div>';
  try {
    const j = await (await fetch('/api/scan?force=1')).json();
    if(!j.ok){ out.innerHTML = '<div class="dp-card" style="color:#f85149">Tarama hatası: ' + esc(j.error || '') + '</div>'; btn.disabled = false; return; }
    const names = {kanca: 'Kanca (ilk cümle)', ses: 'Ses', ilk_gorsel: 'İlk görsel', etkilesim: 'Etkileşim'};
    out.innerHTML = '<div class="dp-card"><div class="dp-row" style="justify-content:space-between"><b style="font-size:16px">Sistem taraması</b><span class="sub" style="margin:0">' + j.n_videos + ' video &middot; ' + esc(j.stamp) + '</span></div>' +
      '<div class="dp-grid" style="grid-template-columns:repeat(auto-fit,minmax(300px,1fr));margin-top:10px">' + Object.keys(j.dims).map(k => '<div class="dp-card" style="padding:10px 12px"><b>' + esc(names[k] || k) + '</b>' + j.dims[k].findings.map(f => '<div class="sub" style="margin:6px 0 0">' + esc(f) + '</div>').join('') + '</div>').join('') + '</div>' +
      (j.sheet_b64 ? '<div style="margin-top:10px"><div class="sub" style="margin:0 0 4px">Son videoların ilk kareleri (konsey bunu görerek analiz eder)</div><img style="max-width:100%;border-radius:10px;border:1px solid var(--dp-line)" src="data:image/jpeg;base64,' + j.sheet_b64 + '"></div>' : '') +
      '<div class="dp-row" style="margin-top:10px"><button class="dp-btn pri" onclick="dpScanCouncil()">&#129504; Konseye analiz ettir (görselli)</button><span class="sub" style="margin:0">Kanca, ses, ilk görsel, etkileşim, konu ve arayüz için ayrı karar ve TEK değişiklik ister.</span></div></div>';
  } catch(e) { out.innerHTML = '<div class="dp-card" style="color:#f85149">Hata: ' + esc(String(e)) + '</div>'; }
  btn.disabled = false;
}
function dpScanCouncil(){
  showTab('chat');
  const sel = document.getElementById('dpc_mode'); if(sel) sel.value = 'scan';
  const a = document.getElementById('dpa_log'); if(a) a.scrollIntoView({behavior: 'smooth', block: 'center'});
  dpcAsk();
}

async function agLoadRoles(){
  const box = document.getElementById('ag_roles'); if(!box) return;
  let j; try { j = await (await fetch('/api/office/roles')).json(); } catch(e) { box.textContent = 'Yüklenemedi'; return; }
  box.innerHTML = j.roles.map(r => '<div style="border:1px solid var(--dp-line);border-radius:10px;padding:10px;margin:0 0 8px"><b>' + esc(r.name) + '</b> <span class="dp-pill ' + (r.edited ? 'y' : 't') + '">' + (r.edited ? 'senin tanımın' : 'varsayılan') + '</span>' +
    '<textarea id="agr_' + r.key + '" rows="3" style="width:100%;box-sizing:border-box;margin-top:6px;background:#0a0e17;color:#e6edf3;border:1px solid var(--dp-line);border-radius:8px;padding:8px;font-family:inherit;font-size:13px">' + esc(r.custom || r.default) + '</textarea>' +
    '<div class="dp-row" style="margin-top:4px"><button class="dp-btn pri" style="padding:3px 10px;font-size:12px" onclick="agSaveRole(&#39;' + r.key + '&#39;)">Kaydet</button><button class="dp-btn" style="padding:3px 10px;font-size:12px" onclick="agResetRole(&#39;' + r.key + '&#39;)">Varsayılana dön</button></div></div>').join('');
}
async function agSaveRole(key){
  const el = document.getElementById('agr_' + key); if(!el) return;
  const j = await codeApi('/api/office/roles', {key: key, text: el.value});
  if(!j.ok){ alert(j.error || 'kaydedilemedi' + (j.pin ? ' (PIN gerekli: Kod sekmesinde bir kez gir)' : '')); return; }
  agLoadRoles();
}
async function agResetRole(key){
  const j = await codeApi('/api/office/roles', {key: key, text: ''});
  if(j.ok) agLoadRoles(); else alert(j.error || 'olmadı');
}
// ---- Ajan Ofisi (konu / nis / kanca / gorsel ajanlari) ----
let OF = {timer: null, extra: ''};
async function ofStart(){
  const hint = prompt('İstersen ekle: TikTok’ta gördüğün arama ifadeleri, aklındaki konular, kaçınılacak şeyler (boş bırakabilirsin):', OF.extra || '');
  if(hint === null) return;
  OF.extra = hint;
  const out = document.getElementById('dp_office_out');
  out.innerHTML = '<div class="dp-card sub">Ajanlar başlatılıyor…</div>';
  const j = await codeApi('/api/office/start', {extra: hint});
  if(!j.ok){ out.innerHTML = '<div class="dp-card" style="color:#f85149">' + esc(j.error || 'başlatılamadı') + (j.pin ? ' (PIN gerekli: aşağıdaki Stüdyo Asistanı kutusuna bir kez gir)' : '') + '</div>'; return; }
  ofPoll();
}
async function ofPoll(){
  clearTimeout(OF.timer);
  let j;
  try { j = await (await fetch('/api/office/status')).json(); } catch(e) { return; }
  const out = document.getElementById('dp_office_out'); if(!out) return;
  const ic = {bekliyor: '&#9675;', running: '&#9203;', done: '&#10003;', error: '&#9888;'};
  const col = {bekliyor: '#8b98b4', running: '#cbbcff', done: '#3fb950', error: '#f0c24b'};
  out.innerHTML = '<div class="dp-card"><div class="dp-row" style="justify-content:space-between"><b style="font-size:16px">&#129517; Ajan Ofisi</b><span class="sub" style="margin:0">' + (j.running ? 'çalışıyor · ' + j.elapsed + ' sn' : (j.stages.length ? ('son tur: ' + (j.age_hours < 1 ? 'az önce' : j.age_hours + ' saat önce') + ' · günde bir kendiliğinden çalışır') : 'henüz tur yok')) + '</span></div>' +
    '<div class="dp-prog" style="margin:10px 0">' + j.stages.map((x, i) => '<div class="dp-pg ' + (x.status === 'done' ? 'done' : (x.status === 'running' ? 'act cur' : '')) + '"><span>' + (x.status === 'done' ? '✓' : (i + 1)) + '</span>' + esc(x.name) + '</div>').join('<div class="dp-pl"></div>') + '</div>' +
    (j.error ? '<div style="color:#f85149">Hata: ' + esc(j.error) + '</div>' : '') +
    j.stages.filter(x => x.text).map(x => '<details ' + (x.key === 'director' ? 'open ' : '') + 'style="margin:6px 0"><summary style="cursor:pointer;font-size:14px;color:' + (col[x.status] || '#8b98b4') + '">' + (ic[x.status] || '') + ' <b>' + esc(x.name) + '</b> <span class="sub" style="margin:0">' + esc(x.task) + (x.secs ? ' · ' + x.secs + ' sn' : '') + '</span></summary><div style="white-space:pre-wrap;font-size:13px;margin:6px 0 4px 18px">' + esc(x.text) + '</div></details>').join('') +
    (!j.running && j.report ? '<div class="dp-row" style="margin-top:8px"><button class="dp-btn pri" onclick="ofToAssistant()">Yönetmen önerisinden taslak hazırlat</button><span class="sub" style="margin:0">Taslak yalnız KAYDEDİLİR; render ve yayın senin onayınla.' + (j.path ? ' Rapor: ' + esc(j.path) : '') + '</span></div>' : '') + '</div>';
  window.OF_LAST = j;
  if(j.running) OF.timer = setTimeout(ofPoll, 3000);
}
function ofToAssistant(){
  const j = window.OF_LAST; if(!j) return;
  showTab('chat'); dpChatEnsure();
  setTimeout(ofToAssistant2, 300);
}
function ofToAssistant2(){
  const j = window.OF_LAST; if(!j) return;
  if(!document.getElementById('dpa_in')){ alert('Asistan kutusu açılmadı: Üretim sekmesinde bir taslak seç, sonra tekrar dene.'); return; }
  const dr = (j.stages.find(x => x.key === 'director') || {}).text || '';
  const NL = String.fromCharCode(10);
  document.getElementById('dpa_in').value = 'Ajan Ofisi’nin Yönetmen önerisi aşağıda. Konudaki her olguyu web_search ile ayrıca doğrula, Petra/Ayasofya paketleriyle aynı yapıda (yakın plan ilk kare, A/B oy kartı, tek set) bir paket hazırla, create_draft ile TASLAK olarak kaydet ve bana İngilizce metni + Türkçe anlamını tablo halinde göster; onayımı bekle.' + NL + NL + dr;
  const a = document.getElementById('dpa_log'); if(a) a.scrollIntoView({behavior: 'smooth', block: 'center'});
  dpaSend();
}
let DPC = null;
function dpcSynth(){
  if(!DPC) return;
  const NL = String.fromCharCode(10);
  const txt = 'KONSEY (' + DPC.mode + ') 5 yapay zekanin gorusleri asagida. Gorevin: (1) ortak noktalar ve ayrisan noktalar, (2) onerilerin hangisi sert kurallarimiza AYKIRI ya da kanitsiz (isaretle), (3) get_data ile gercek sayilarla uyusmayan iddia var mi, (4) uygulanabilir ilk 3 madde ve nasil olculecek. Sonra note araciyla 3-4 cumlelik ozeti CLAUDE.md gunlugune kaydet.' + NL + NL + DPC.answers.map(a => '[' + a.name + '] ' + (a.text || ('(yanıt yok: ' + a.error + ')'))).join(NL + NL);
  document.getElementById('dpa_in').value = txt;
  dpaSend();
}
async function dpcAsk(){
  const mode = document.getElementById('dpc_mode').value, q = (document.getElementById('dpa_in').value || '').trim(), d = dpCur();
  if(mode === 'redteam' && !d){ alert('Kırmızı takım için önce bir taslak seç.'); return; }
  const out = document.getElementById('dpc_out'), btn = document.getElementById('dpc_btn');
  btn.disabled = true; out.innerHTML = '<div class="sub">Konsey çalışıyor (yapay zekâlar paralel, ~30–60 sn)…</div>';
  const j = await codeApi('/api/council', {mode: mode, question: q, draft_id: d ? d.id : ''});
  btn.disabled = false;
  if(!j.ok){ out.innerHTML = '<div class="sub" style="color:#f85149">' + esc(j.error || 'hata') + '</div>'; return; }
  const col = {OK: 'y', FIX: 'r', BLOCK: 'r'};
  DPC = {mode: mode, q: q, answers: j.answers};
  out.innerHTML = '<div class="dp-row" style="margin-bottom:8px"><button class="dp-btn pri" onclick="dpcSynth()">Asistan özetlesin ve CLAUDE.md’ye kaydetsin</button><span class="sub" style="margin:0">Cevapları birleştirir, ortak ve ayrışan noktaları çıkarır, gerçek veriyle karşılaştırır.</span></div><div class="dp-grid" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr))">' + j.answers.map(a => '<div class="dp-card" style="padding:10px 12px"><b>' + esc(a.name) + '</b>' + (a.verdict ? ' <span class="dp-pill ' + (col[a.verdict] || 't') + '">' + a.verdict + '</span>' : '') + '<span class="sub" style="margin-left:6px">' + (a.ms / 1000).toFixed(1) + ' sn</span><div style="white-space:pre-wrap;font-size:12.5px;margin-top:6px">' + (a.error ? '<span style="color:#f85149">yanıt yok: ' + esc(a.error) + '</span>' : esc(a.text)) + '</div></div>').join('') + '</div>' +
    (j.sources && j.sources.length ? '<div class="sub" style="margin-top:6px">Kaynaklar: ' + j.sources.map(x => '<a href="' + esc(x.uri) + '" target="_blank" style="color:#7db4ff">' + esc(x.title || x.uri).slice(0, 40) + '</a>').join(' &middot; ') + '</div>' : '') + '<div class="sub" style="margin-top:6px">' + esc(j.note) + '</div>';
}
async function dpaCancel(){ await codeApi('/api/agent/cancel', {}); }
async function dpaReset(){
  if(!confirm('Asistan sohbeti temizlensin mi? (dosya degisiklikleri geri alinmaz)')) return;
  const j = await codeApi('/api/agent/reset', {});
  if(j.ok){ DPA.last = 0; const log = document.getElementById('dpa_log'); if(log) log.textContent = ''; dpaTick(); } else alert(j.error);
}
async function dpClean(){
  const cutoff = new Date(Date.now() - 7 * 86400000).toISOString().slice(0, 10);
  const old = DP.drafts.filter(d => d.status !== 'yayinlandi' && String(d.created || '').slice(0, 10) < cutoff);
  if(!old.length) return;
  const NL = String.fromCharCode(10);
  if(!confirm('7 günden eski, YAYINLANMAMIŞ ' + old.length + ' taslak silinecek (YouTube’daki videolar etkilenmez):' + NL + NL + old.map(d => '- ' + d.title).join(NL))) return;
  for(const d of old){ await gmPost('/api/growth/draft_delete', {id: d.id}); }
  DP.sel = null; dpLoad();
}
async function dpTTAll(){
  if(!DP.days.length) return;
  if(!confirm('Listedeki ' + DP.days.length + ' videonun TikTok yuklemesi yapildi diye isaretle? (Sadece kayit; hicbir sey yuklenmez.)')) return;
  for(const r of DP.days){ await fetch('/api/day_status', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({day: r.day, field: 'tiktok', value: true})}); }
  dpLoad();
}
async function dpTT(day){ await fetch('/api/day_status', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({day: day, field: 'tiktok', value: true})}); dpLoad(); }
async function dpDel(id){
  const d = DP.drafts.find(x => x.id === id); if(!d) return;
  if(!confirm('Bu TASLAK silinecek (yayinlanmis video etkilenmez): ' + d.title)) return;
  await gmPost('/api/growth/draft_delete', {id: id}); DP.sel = null; dpLoad();
}
function dpChk(id, k, v){ DP.chk[id] = Object.assign({}, DP.chk[id] || {}, {[k]: !!v}); dpDraw(); }
async function dpCopy(id, btn){
  const el = document.getElementById(id); if(!el) return;
  const ta = document.createElement('textarea'); ta.value = el.textContent; document.body.appendChild(ta); ta.select();
  let ok = false; try { ok = document.execCommand('copy'); } catch(e) {}
  document.body.removeChild(ta);
  if(!ok && navigator.clipboard){ try { await navigator.clipboard.writeText(el.textContent); ok = true; } catch(e) {} }
  const old = btn.textContent; btn.textContent = ok ? 'Kopyalandi' : 'Kopyalanamadi'; setTimeout(() => { btn.textContent = old; }, 1500);
}
async function dpPackages(btn){
  btn.disabled = true;
  try { const j = await gmPost('/api/growth/load_packages', {}); if(!j.ok) alert(j.error || 'Basarisiz'); } catch(e) { alert('Hata: ' + e); }
  btn.disabled = false; dpLoad();
}
async function dpRender(id){
  DP.busy = true; dpDraw(); const m = document.getElementById('dp_rmsg'); if(m) m.textContent = 'Render ediliyor (1-3 dk)...';
  try { const j = await gmPost('/api/growth/render_draft', {id: id}); if(!j.ok) alert(j.error); else if(j.warning) alert(j.warning); } catch(e) { alert('Hata: ' + e); }
  DP.busy = false; dpLoad();
}
async function dpPublish(id){
  const d = DP.drafts.find(x => x.id === id); if(!d) return;
  if(!confirm('YouTube icinde HERKESE ACIK yayinlanacak: ' + d.title + ' - Onayliyor musun?')) return;
  DP.busy = true; dpDraw();
  try { const j = await gmPost('/api/growth/publish_draft', {id: id, confirm: true}); alert(j.ok ? ('Yayinlandi: ' + j.link) : ('Yayinlanamadi: ' + j.error)); } catch(e) { alert('Hata: ' + e); }
  DP.busy = false; dpLoad(); if(typeof loadDayStatus === 'function') loadDayStatus();
}
async function dpRenderPublish(id){
  const d = DP.drafts.find(x => x.id === id); if(!d) return;
  if(!confirm('Render edilip YouTube icinde HERKESE ACIK yayinlanacak: ' + d.title + ' - Onayliyor musun?')) return;
  DP.busy = true; dpDraw(); const m = document.getElementById('dp_rmsg'); if(m) m.textContent = 'Render + yayin (2-4 dk)...';
  try { const j = await gmPost('/api/growth/render_publish_draft', {id: id, confirm: true}); alert(j.ok ? ('Yayinlandi: ' + j.link) : ('Olmadi: ' + j.error)); } catch(e) { alert('Hata: ' + e); }
  DP.busy = false; dpLoad(); if(typeof loadDayStatus === 'function') loadDayStatus();
}
async function dpSend(){
  const inp = document.getElementById('dp_in'); let text = (inp.value || '').trim(); if(!text) return;
  const d = dpCur(), ctx = document.getElementById('dp_ctx');
  if(d && ctx && ctx.checked) text = '[Baglam: taslak "' + d.title + '" - EN: ' + String(d.en_script || '').slice(0, 600) + ']' + String.fromCharCode(10) + text;
  const btn = document.getElementById('dp_send'); btn.disabled = true; document.getElementById('dp_cmsg').textContent = 'Aura dusunuyor...';
  inp.value = '';
  DP.chat.push({role: 'user', content: text});
  try {
    const j = await (await fetch('/api/chat', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({message: text})})).json();
    DP.chat.push({role: 'assistant', content: j.error ? ('[hata] ' + j.error) : j.reply});
  } catch(e) { DP.chat.push({role: 'assistant', content: '[hata] ' + e}); }
  dpDraw(); const c = document.getElementById('dp_chat'); if(c) c.scrollTop = c.scrollHeight;
}

// ================= OLCUM panosu (2026-11-27) - PAGE'de ters egik cizgi YOK =================
let MS = null;
function msPct(p){ if(p === null || p === undefined) return '<span class="ms-chip ms-n">-</span>'; const c = p >= 50 ? 'ms-g' : (p >= 30 ? 'ms-y' : 'ms-r'); return '<span class="ms-chip ' + c + '">%' + p + '</span>'; }
function msN(x){ return (x === null || x === undefined) ? '<span style="color:#5d6a89">-</span>' : String(x); }
async function msLoad(force){
  try {
    const j = await (await fetch('/api/measure')).json();
    if(!j.ok){ document.getElementById('ms_stamp').textContent = 'Hata: ' + (j.error || ''); return; }
    MS = j; msDraw();
  } catch(e){ document.getElementById('ms_stamp').textContent = 'Hata: ' + e; }
}
function msDraw(){
  const j = MS; if(!j) return;
  document.getElementById('ms_stamp').textContent = 'güncellendi ' + j.stamp + (j.analytics ? '' : ' · ort. izlenme % yok (Analytics yetkisi)') + (j.errors.length ? ' | ' + j.errors.join(' | ') : '');
  const kp = (l, v, sub) => '<div class="ms-kpi"><div class="v">' + v + '</div><div class="l">' + l + (sub ? ' &middot; ' + sub : '') + '</div></div>';
  document.getElementById('ms_kpis').innerHTML = kp('YouTube abone', j.subs) + kp('Toplam izlenme', j.total_views) + kp('Son 7 gün', j.week_views === null ? '-' : ('+' + j.week_views)) + kp('Kanal medyanı', j.median_views, 'video başına');
  const due = j.rows.filter(r => r.due24);
  document.getElementById('ms_due').innerHTML = due.length ? '<div class="dp-card" style="border-color:#5a45c9"><b>24 saat ölçümü zamanı:</b> ' + due.map(r => esc(r.title) + ' (' + r.age_h + ' sa, ' + r.views + ' izlenme' + (r.avg_pct !== null ? ', %' + r.avg_pct : '') + ')').join(' &middot; ') + '</div>' : '';
  document.getElementById('ms_groups').innerHTML = j.groups.map(g => '<div class="ms-kpi"><div class="v">' + g.median_views + '</div><div class="l"><b>' + esc(g.name) + '</b> medyan izlenme &middot; n=' + g.n + ' &middot; tutma ' + (g.median_pct === null ? '-' : '%' + g.median_pct) + '</div><div class="l" style="margin-top:4px">en iyi: ' + esc(String(g.best).slice(0, 34)) + '</div></div>').join('');
  const mx = Math.max(1, ...j.rows.map(r => r.views));
  document.getElementById('ms_table').innerHTML = '<tr><th>VIDEO</th><th>YAYIN</th><th>YAŞ</th><th>İZLENME</th><th>~24 SA</th><th>~48 SA</th><th>ORT. İZLENME %</th><th>BEĞENİ</th><th>YORUM</th><th>TIKTOK</th><th>MEDYANA GÖRE</th></tr>' + j.rows.map(r =>
    '<tr><td><b>' + esc(String(r.title).slice(0, 38)) + '</b> <span class="ms-chip ms-n">' + esc(r.series) + '</span>' + (r.due24 ? '<span class="ms-chip ms-due">24 sa ölçümü</span>' : '') + '</td><td>' + r.published + '</td><td>' + (r.age_h >= 48 ? Math.round(r.age_h / 24) + ' g' : Math.round(r.age_h) + ' sa') + '</td><td>' + r.views + '<span class="ms-bar" style="width:' + Math.round(70 * r.views / mx) + 'px"></span></td><td>' + msN(r.v24) + '</td><td>' + msN(r.v48) + '</td><td>' + msPct(r.avg_pct) + '</td><td>' + r.likes + '</td><td>' + r.comments + '</td><td>' + (r.tt_views === null || r.tt_views === undefined ? '<span style="color:#5d6a89">-</span>' : r.tt_views + (r.tt_shares ? ' (' + r.tt_shares + ' pay.)' : '')) + '</td><td>' + (r.ratio === null ? '-' : '<span class="ms-chip ' + (r.ratio >= 2 ? 'ms-g' : (r.ratio >= 0.8 ? 'ms-y' : 'ms-r')) + '">x' + r.ratio + '</span>') + '</td></tr>').join('');
}
setInterval(() => { const v = document.getElementById('view-measure'); if(v && v.classList.contains('active-view')) msLoad(); }, 300000);
async function gmLoad(){
  try {
    const j = await (await fetch('/api/growth/state')).json();
    if(!j.ok){ document.getElementById('gm_formats').textContent = 'Hata: ' + j.error; return; }
    GM = j;
    const k = j.kpi;
    document.getElementById('gm_kpi').innerHTML = kpi('Abone', k.subs) + kpi('Toplam izlenme', k.total_views, k.videos + ' video') + kpi('Kanal medyani', j.median_views) + kpi('En iyi video', k.best_views, esc(k.best_title).slice(0, 24)) + kpi('TikTok (elle)', k.tt_entries + ' video', k.tt_total_views + ' izlenme') + kpi('Tutma verisi', k.retention_on ? 'acik' : 'kapali') + kpi('Sayac kaydi', k.snapshots);
    document.getElementById('gm_actions').innerHTML = j.actions.length ? j.actions.map(actionHtml).join('') : '<div class="sub">Bekleyen aksiyon yok. "Aksiyon Plani Uret" ya da haftalik rapor uretimi yeni oneriler getirir.</div>';
    document.getElementById('gm_drafts').innerHTML = j.drafts.length ? j.drafts.map(draftHtml).join('') : '<div class="sub">Taslak yok.</div>';
    document.getElementById('gm_exps').innerHTML = j.experiments.length ? '<table style="width:100%;border-collapse:collapse;font-size:12px"><tr style="text-align:left;color:#8b949e"><th>Deney</th><th>Format</th><th>Baslangic</th><th>Ilerleme / sonuc</th><th></th></tr>' + j.experiments.map(e => '<tr style="border-top:1px solid #30363d"><td>' + esc(e.name) + '<div class="sub">' + esc(e.hypothesis) + '</div></td><td>' + esc(e.format) + '</td><td>' + e.created.slice(5, 16) + '</td><td>' + esc(e.verdict) + '<div class="sub">' + e.count + ' video: ' + esc(e.videos.join(', ')) + '</div></td><td><button class="qa" style="width:auto;padding:2px 8px" data-id="' + e.id + '" onclick="gmExpDel(this)">Sil</button></td></tr>').join('') + '</table>' : 'Aktif deney yok. Aksiyon planindaki bir deneyi "Uygula" ile baslatabilirsin.';
    document.getElementById('gm_formats').innerHTML = '<table style="width:100%;border-collapse:collapse;font-size:12px"><tr style="text-align:left;color:#8b949e"><th>Format</th><th>YT n</th><th>Medyan izl.</th><th>Ort.</th><th>Max</th><th>Tutma %</th><th>TikTok n</th><th>TT medyan izl.</th><th>TT medyan begeni</th></tr>' + j.groups.map(g => '<tr style="border-top:1px solid #30363d"><td>' + esc(g.label) + '<div class="sub">' + esc(g.verdict) + '</div></td><td>' + g.n + '</td><td>' + g.median_views + '</td><td>' + g.mean_views + '</td><td>' + g.max_views + '</td><td>' + (g.median_retention === null ? '-' : g.median_retention) + '</td><td>' + g.tt_n + '</td><td>' + (g.tt_median_views === null ? '-' : g.tt_median_views) + '</td><td>' + (g.tt_median_likes === null ? '-' : g.tt_median_likes) + '</td></tr>').join('') + '</table><div class="sub">Kanal medyan izlenmesi: ' + j.median_views + '. TikTok sutunlari sadece elle girdigin videolari sayar.</div>';
    document.getElementById('gm_tags').innerHTML = j.videos.map(v => '<div class="sub" style="display:flex;gap:6px;align-items:center"><select data-id="' + v.id + '" onchange="gmTag(this)" style="width:auto">' + Object.keys(FORMAT_LABELS).map(x => '<option value="' + x + '"' + (x === v.format ? ' selected' : '') + '>' + FORMAT_LABELS[x] + '</option>').join('') + '</select> ' + esc(v.title) + ' (' + v.views + ')' + (v.auto ? '' : ' &#9998;') + '</div>').join('');
    const missing = j.videos.filter(v => !v.tt).length;
    document.getElementById('gm_tt').innerHTML = '<div>TikTok verisi eksik: <b>' + missing + '</b> video. Uygulamadan bakip yaz; her giris tarihiyle tutulur ve analize girer.</div><table style="width:100%;border-collapse:collapse;font-size:12px;margin-top:6px"><tr style="text-align:left;color:#8b949e"><th>Video</th><th>Son giris</th><th>Izl.</th><th>Begeni</th><th>Yorum</th><th>Paylasim</th><th></th></tr>' + j.videos.slice(0, 12).map((v, i) => '<tr style="border-top:1px solid #30363d"><td>' + esc(v.title).slice(0, 34) + '</td><td>' + (v.tt ? (v.tt.views + ' izl. (' + v.tt.date.slice(5, 10) + ')') : '-') + '</td><td><input id="tq_v' + i + '" type="number" min="0" style="width:64px"></td><td><input id="tq_l' + i + '" type="number" min="0" style="width:56px"></td><td><input id="tq_c' + i + '" type="number" min="0" style="width:56px"></td><td><input id="tq_s' + i + '" type="number" min="0" style="width:56px"></td><td><button class="qa" style="width:auto;padding:2px 8px" data-i="' + i + '" onclick="gmTtSave(this)">Kaydet</button></td></tr>').join('') + '</table>';
    const sel = document.getElementById('gm_rep_sel');
    const cur = sel.value;
    sel.innerHTML = j.reports.map(r => '<option value="' + r + '">' + r.replace('.md', '') + '</option>').join('');
    if(cur) sel.value = cur;
    document.getElementById('gm_rep_info').textContent = j.report_age_days === null ? 'Henuz rapor yok' : 'Son rapor ' + j.report_age_days.toFixed(1) + ' gun once (panel aciksa haftada bir otomatik uretilir)';
    if(!document.getElementById('gm_report').innerHTML && j.latest_report) document.getElementById('gm_report').innerHTML = mdHtml(j.latest_report.text);
  } catch(e) { document.getElementById('gm_formats').textContent = 'Hata: ' + e; }
}
async function gmShowReport(){
  const n = document.getElementById('gm_rep_sel').value;
  if(!n) return;
  const j = await (await fetch('/api/growth/report?name=' + encodeURIComponent(n))).json();
  document.getElementById('gm_report').innerHTML = j.ok ? mdHtml(j.text) : 'Hata';
}
async function gmTag(sel){ await gmPost('/api/growth/tag', {video_id: sel.dataset.id, format: sel.value}); gmLoad(); }
async function gmTtSave(btn){
  const i = Number(btn.dataset.i); const v = GM.videos[i];
  const g = k => document.getElementById('tq_' + k + i).value || 0;
  if(!document.getElementById('tq_v' + i).value){ alert('En az izlenme sayisini yaz'); return; }
  btn.disabled = true;
  const j = await gmPost('/api/insights/tiktok_add', {video_id: v.id, title: v.title, views: g('v'), likes: g('l'), comments: g('c'), shares: g('s')});
  btn.disabled = false;
  if(!j.ok){ alert(j.error); return; }
  gmLoad();
}
async function gmReport(btn){
  btn.disabled = true; btn.textContent = 'Uretiliyor (1-2 dk)...';
  try { const j = await gmPost('/api/growth/report', {}); document.getElementById('gm_report').innerHTML = j.ok ? mdHtml(j.text) : ('Hata: ' + esc(j.error)); if(j.ok){ gmLoad(); } }
  catch(e) { document.getElementById('gm_report').textContent = 'Hata: ' + e; }
  finally { btn.disabled = false; btn.textContent = 'Simdi Rapor Uret (+ aksiyon plani)'; }
}
async function gmLearn(btn){
  btn.disabled = true; btn.textContent = 'Calisiyor (1-2 dk)...';
  try { const j = await gmPost('/api/learn/run', {}); document.getElementById('gm_learn').innerHTML = j.ok ? mdHtml(j.text) : ('Hata: ' + esc(j.error)); }
  catch(e) { document.getElementById('gm_learn').textContent = 'Hata: ' + e; }
  finally { btn.disabled = false; btn.textContent = 'Ogrenme Turu Calistir'; }
}
async function gmCtr(inp){
  if(!inp.files || !inp.files[0]) return;
  try { const t = await inp.files[0].text(); const j = await gmPost('/api/learn/ctr_import', {csv: t});
    document.getElementById('gm_learn').textContent = j.ok ? ('CTR aktarildi: ' + j.imported + ' satir') : ('Hata: ' + j.error); }
  catch(e) { document.getElementById('gm_learn').textContent = 'Hata: ' + e; }
}
async function gmActions(btn){
  btn.disabled = true; btn.textContent = 'Aura dusunuyor (1-2 dk)...';
  try { const j = await gmPost('/api/growth/actions', {}); if(!j.ok) alert(j.error); else if(!j.added) alert('Aura uygulanabilir aksiyon uretemedi, tekrar dene.'); gmLoad(); }
  catch(e) { alert('Hata: ' + e); }
  finally { btn.disabled = false; btn.textContent = 'Aksiyon Plani Uret'; }
}
async function gmApply(btn){ btn.disabled = true; const j = await gmPost('/api/growth/apply', {id: btn.dataset.id}); if(!j.ok) alert(j.error); gmLoad(); }
async function gmDismiss(btn){ await gmPost('/api/growth/dismiss', {id: btn.dataset.id}); gmLoad(); }
async function gmExpDel(btn){ if(confirm('Deney silinsin mi?')){ await gmPost('/api/growth/exp_delete', {id: btn.dataset.id}); gmLoad(); } }
async function gmDraftDel(btn){ if(confirm('Taslak silinsin mi?')){ await gmPost('/api/growth/draft_delete', {id: btn.dataset.id}); gmLoad(); } }
async function gmCandidates(btn){
  btn.disabled = true; btn.textContent = 'Aura yaziyor (1-2 dk)...';
  try { const j = await gmPost('/api/growth/candidates', {}); if(!j.ok) alert(j.error); gmLoad(); }
  catch(e) { alert('Hata: ' + e); }
  finally { btn.disabled = false; btn.textContent = '3 Aday Taslak Uret'; }
}
async function gmAgenda(btn){
  btn.disabled = true; btn.textContent = 'Gercek zamanli haber araniyor (Google Search, 30-60 sn)...';
  try {
    const j = await gmPost('/api/growth/agenda_candidate', {});
    if(!j.ok) alert(j.error || 'Basarisiz');
    else if(!j.sources || !j.sources.length) alert('UYARI: model kaynak dondurmedi. Taslak olusturuldu ama yayinlamadan once haberi kendin dogrula.');
    gmLoad();
  }
  catch(e) { alert('Hata: ' + e); }
  finally { btn.disabled = false; btn.textContent = String.fromCodePoint(128240) + ' Gundemden Aday Uret (gercek haber)'; }
}
async function gmPackages(btn){
  btn.disabled = true;
  try {
    const j = await gmPost('/api/growth/load_packages', {});
    if(!j.ok) alert(j.error || 'Basarisiz');
    else alert('Eklenen taslak: ' + (j.added.length ? j.added.join(', ') : 'yok') + (j.skipped.length ? ' | Zaten var: ' + j.skipped.join(', ') : ''));
    gmLoad();
  }
  catch(e) { alert('Hata: ' + e); }
  finally { btn.disabled = false; }
}
async function gmRender(btn){
  const d0 = GM.drafts.find(x => x.id === btn.dataset.id);
  const NL0 = String.fromCharCode(10);
  if(d0 && !confirm('Bu video SU DEMEK ISTIYOR (Turkce anlami):' + NL0 + NL0 + (d0.tr_script || '(Turkce metin yok)') + NL0 + NL0 + 'Anlami onayliyor musun? Evet = render basla.')) return;
  btn.disabled = true; btn.textContent = 'Render ediliyor (1-3 dk)...';
  const j = await gmPost('/api/growth/render_draft', {id: btn.dataset.id});
  if(!j.ok) alert(j.error); else if(j.warning) alert(j.warning);
  gmLoad();
}
async function gmPublish(btn){
  const d = GM.drafts.find(x => x.id === btn.dataset.id);
  if(!d) return;
  const NL = String.fromCharCode(10);
  if(!confirm('YouTube icinde HERKESE ACIK yayinlanacak:' + NL + NL + d.title + NL + NL + 'Turkce anlami: ' + (d.tr_script || '') + NL + NL + d.description.slice(0, 200) + NL + NL + 'Onayliyor musun?')) return;
  btn.disabled = true; btn.textContent = 'Yayinlaniyor...';
  const j = await gmPost('/api/growth/publish_draft', {id: d.id, confirm: true});
  alert(j.ok ? ('Yayinlandi: ' + j.link) : ('Yayinlanamadi: ' + j.error));
  gmLoad(); loadDayStatus();
}
async function gmRenderPublish(btn){
  const d = GM.drafts.find(x => x.id === btn.dataset.id);
  if(!d) return;
  const NL = String.fromCharCode(10);
  if(!confirm('Render edilip YouTube icinde HERKESE ACIK yayinlanacak (etiketler otomatik):' + NL + NL + d.title + NL + NL + 'Turkce anlami: ' + (d.tr_script || '') + NL + NL + d.description.slice(0, 200) + NL + NL + 'Onayliyor musun?')) return;
  btn.disabled = true; btn.textContent = 'Render + yayin (2-4 dk)...';
  const j = await gmPost('/api/growth/render_publish_draft', {id: d.id, confirm: true});
  alert(j.ok ? ('Yayinlandi: ' + j.link) : ('Olmadi: ' + j.error));
  gmLoad(); loadDayStatus();
}
function gmUse(btn){
  const c = GM.drafts.find(x => x.id === btn.dataset.id);
  if(!c) return;
  const max = (typeof DAY_ROWS !== 'undefined' ? DAY_ROWS : []).reduce((m, r) => Math.max(m, r.day || 0), 0);
  document.getElementById('rp_day').value = String(max + 1);
  document.getElementById('rp_title').value = c.title;
  document.getElementById('rp_en').value = c.en_script;
  document.getElementById('rp_tr').value = c.tr_script;
  document.getElementById('rp_desc').value = c.description;
  document.getElementById('rp_tags').value = String(c.tags || '');
  showTab('home');
  document.getElementById('rp_title').scrollIntoView();
}

// ---- Siradaki adim bandi ----
function slugOf(title){ return 'aura_' + String(title || '').toLowerCase().replace(/[^a-z0-9]+/g, '').slice(0, 24) + '.mp4'; }
function nextStep(){
  const box = document.getElementById('next_step');
  if(!box || !DAY_ROWS.length) return;
  const rows = DAY_ROWS.slice().sort((a, b) => a.day - b.day);
  const pending = rows.filter(r => r.youtube && !r.tiktok && !r.tiktok_skip).pop();
  if(pending){
    box.innerHTML = '<b>&#10145; SIRADAKI ADIM: TikTok</b><div class="sub" style="margin:4px 0">Gun ' + pending.day + ' "' + esc(pending.title) + '" YouTube&#39;da yayinda ama TikTok&#39;a yuklenmedi.</div><button class="pub" style="background:#3b5bdb" onclick="nextGoTikTok(' + pending.day + ')">TikTok paketini ac (link + aciklama)</button>';
  } else {
    box.innerHTML = '<b>&#10145; SIRADAKI ADIM: yeni video</b><div class="sub" style="margin:4px 0">Tum videolar iki platformda da yayinda. Yeni fikir icin Makine sekmesinde "3 Aday Taslak Uret" ya da sohbette paket iste.</div><button class="pub" style="background:#3b5bdb" onclick="showTab(&#39;growth&#39;);gmLoad()">Makine sekmesine git</button>';
  }
}
function nextGoTikTok(day){
  const row = DAY_ROWS.find(r => r.day === day);
  const sel = document.getElementById('tt_video');
  const file = row ? slugOf(row.title) : '';
  if(sel && file){ sel.value = file; ttFill(); }
  document.getElementById('tt_video').scrollIntoView();
}

// ---- Studio Asistani (panel ici ajan) ----
let AG_LAST = 0, AG_INIT = false, AG_RUN = false, AG_NEEDPIN = false;
function agAdd(ev){
  const log = document.getElementById('ag_log');
  const d = document.createElement('div');
  d.style.margin = '6px 0';
  if(ev.t === 'user'){ d.style.textAlign = 'right'; d.innerHTML = '<span style="display:inline-block;background:#1f6feb;border-radius:10px;padding:6px 10px;text-align:left;max-width:90%;white-space:pre-wrap">' + esc(ev.txt) + (ev.has_image ? ' [gorsel]' : '') + '</span>'; }
  else if(ev.t === 'text'){ d.innerHTML = '<div style="background:#161b22;border:1px solid #30363d;border-radius:10px;padding:6px 10px">' + mdHtml(ev.txt) + '</div>'; }
  else if(ev.t === 'tool'){ d.innerHTML = '<div class="sub">&#128295; ' + esc(ev.txt) + '</div>'; }
  else if(ev.t === 'result'){ d.innerHTML = '<details><summary class="sub" style="cursor:pointer;color:' + (ev.ok === false ? '#f85149' : '#8b949e') + '">sonuc' + (ev.ok === false ? ' (HATA)' : '') + '</summary><pre style="white-space:pre-wrap;font-size:11px;max-height:220px;overflow:auto">' + esc(ev.txt) + '</pre></details>'; }
  else if(ev.t === 'error'){ d.innerHTML = '<div style="color:#f85149">&#9888; ' + esc(ev.txt) + '</div>'; }
  else return;
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
}
async function agTick(){
  if(!document.getElementById('view-code').classList.contains('active-view')) return;
  try {
    if(AG_NEEDPIN) return;
    const j = await codeApi('/api/agent/poll?since=' + AG_LAST, undefined, false, true);
    if(!j.ok){
      document.getElementById('ag_status').textContent = j.error || '';
      if(j.pin){ AG_NEEDPIN = true; document.getElementById('ag_pin').style.display = 'block'; }
      return;
    }
    j.events.forEach(agAdd);
    AG_LAST = Math.max(AG_LAST, j.last || 0);
    AG_RUN = j.running;
    document.getElementById('ag_status').textContent = j.running ? 'calisiyor...' : ('hazir' + (j.changes ? ' | ' + j.changes + ' degisiklik' : ''));
    document.getElementById('ag_send').disabled = j.running;
    document.getElementById('ag_restart').style.display = j.needs_restart ? 'block' : 'none';
  } catch(e) {}
}
function agInit(){
  if(AG_INIT) return;
  AG_INIT = true;
  document.getElementById('ag_in').addEventListener('keydown', e => { if(e.key === 'Enter' && !e.shiftKey){ e.preventDefault(); agSend(); } });
  agTick();
  setInterval(agTick, 1000);
}
async function agSend(){
  const inp = document.getElementById('ag_in');
  const text = inp.value.trim();
  if(!text || AG_RUN) return;
  const body = {message: text};
  if(codeImg){ body.image = codeImg.b64; body.mime = codeImg.mime; }
  const j = await codeApi('/api/agent/send', body);
  if(!j.ok){ agAdd({t: 'error', txt: j.error || 'gonderilemedi'}); return; }
  inp.value = '';
  codeSetImage(null);
  AG_RUN = true;
  agTick();
}
function agSavePin(){
  const v = document.getElementById('ag_pin_in').value.trim();
  if(!v) return;
  try{ localStorage.setItem('aura_code_pin', v); }catch(e){}
  document.getElementById('ag_pin_in').value = '';
  document.getElementById('ag_pin').style.display = 'none';
  AG_NEEDPIN = false;
  agTick();
}
async function agCancel(){ await codeApi('/api/agent/cancel', {}); }
async function agReset(){
  if(!confirm('Sohbet temizlensin mi? (dosya degisiklikleri geri alinmaz)')) return;
  const j = await codeApi('/api/agent/reset', {});
  if(j.ok){ document.getElementById('ag_log').textContent = ''; AG_LAST = 0; agTick(); } else alert(j.error);
}
async function agUndo(){
  if(!confirm('Asistanin bu sohbette yaptigi TUM dosya degisiklikleri geri alinsin mi?')) return;
  const j = await codeApi('/api/agent/undo', {});
  if(!j.ok) alert((j.errors || []).join(String.fromCharCode(10)) || j.error);
  agTick();
}

async function trAudit(btn){
  const m = document.getElementById('tr_audit_msg');
  btn.disabled = true; m.textContent = 'Denetleniyor (video basina YouTube kotasi kullanir)...';
  try {
    const j = await (await fetch('/api/tr_cc/audit', {method:'POST', headers:{'Content-Type':'application/json'}, body: '{}'})).json();
    m.textContent = j.ok ? ('Yuklenen: ' + j.restored + ' | zaten var: ' + j.skipped + ' | kalan: ' + (j.left.length ? j.left.join(', ') : 'yok') + (j.quota ? ' | YouTube kotasi doldu: kalanlari panel kota yenilenince otomatik tamamlar' : '')) : 'Hata';
  } catch(e) { m.textContent = 'Hata: ' + e; }
  finally { btn.disabled = false; }
}
let pendingImage = null;
function setPendingImage(blob){
  const reader = new FileReader();
  reader.onload = () => {
    pendingImage = {b64: reader.result.split(',')[1], mime: blob.type};
    document.getElementById('img_preview_thumb').src = reader.result;
    document.getElementById('img_preview_name').textContent = 'Gorsel eklendi - mesajla birlikte gonderilecek';
    document.getElementById('img_preview_bar').classList.add('show');
  };
  reader.readAsDataURL(blob);
}
function clearPendingImage(){
  pendingImage = null;
  document.getElementById('img_preview_bar').classList.remove('show');
}
document.addEventListener('paste', function(event){
  const items = (event.clipboardData || window.clipboardData).items;
  if(!items) return;
  for(const item of items){
    if(item.kind === 'file' && item.type.indexOf('image') !== -1){
      if(document.getElementById('view-code').classList.contains('active-view')){
        codeSetImage(item.getAsFile());
        continue;
      }
      showTab('home');
      setPendingImage(item.getAsFile());
    }
  }
});
const mainEl = document.getElementById('main');
if(mainEl){
  mainEl.addEventListener('dragover', e=>{ e.preventDefault(); });
  mainEl.addEventListener('drop', e=>{
    e.preventDefault();
    for(const f of e.dataTransfer.files){
      if(f.type.indexOf('image') !== -1){ setPendingImage(f); }
    }
  });
}

// ---- BUGUN (ana yuz): sade ozet + grafikler + trend. JS'te ters egik cizgi YOK (PAGE normal Python string) ----
let TD = null;
const TD_COL = {agenda:'#a371f7', verdict:'#f778ba', template:'#3fb950', identity:'#f0883e', directive:'#58a6ff', transparency:'#d29922', other:'#8b949e'};
const TD_NAME = {agenda:'Gundem', verdict:'Hype or Real', template:'Sablon', identity:'Kimlik', directive:'Emir', transparency:'Seffaflik', other:'Diger'};
function tdBars(d){
  const b = d.bars || [];
  if(!b.length) return '<div class="sub">Veri yok.</div>';
  const W = 640, H = 210, padL = 6, padB = 40, padT = 18;
  const max = Math.max(1, d.median || 0, ...b.map(x => x.views));
  const bw = (W - padL * 2) / b.length;
  const y = v => padT + (H - padT - padB) * (1 - v / max);
  let s = '<svg viewBox="0 0 ' + W + ' ' + H + '" style="width:100%;height:auto;display:block" role="img" aria-label="Son videolarin izlenme grafigi">';
  s += '<line x1="0" x2="' + W + '" y1="' + y(d.median) + '" y2="' + y(d.median) + '" stroke="#8b949e" stroke-dasharray="4 4"/>';
  b.forEach((x, i) => {
    const h = Math.max(1, (H - padT - padB) * x.views / max);
    const xx = padL + i * bw + 3, cx = xx + (bw - 6) / 2;
    s += '<g><title>' + esc(x.title) + ' - ' + x.views + ' izlenme' + (x.retention != null ? ', tutma %' + x.retention : '') + (x.tt_views != null ? ', TikTok ' + x.tt_views : '') + '</title>';
    s += '<rect x="' + xx + '" y="' + (H - padB - h) + '" width="' + (bw - 6) + '" height="' + h + '" rx="3" fill="' + (TD_COL[x.format] || '#8b949e') + '"/></g>';
    s += '<text x="' + cx + '" y="' + (H - padB - h - 4) + '" fill="#e6edf3" font-size="10" text-anchor="middle">' + x.views + '</text>';
    s += '<text x="' + cx + '" y="' + (H - padB + 13) + '" fill="#8b949e" font-size="9" text-anchor="middle">' + esc(x.date) + '</text>';
    if(x.retention != null) s += '<text x="' + cx + '" y="' + (H - padB + 25) + '" fill="#6e7681" font-size="9" text-anchor="middle">%' + Math.round(x.retention) + '</text>';
  });
  return '<div style="overflow-x:auto"><div style="min-width:560px">' + s + '</svg></div></div>';
}
function tdLegend(d){
  const used = [...new Set((d.bars || []).map(x => x.format))];
  return used.map(f => '<span style="margin-right:12px"><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:' + (TD_COL[f] || '#8b949e') + ';margin-right:4px"></span>' + (TD_NAME[f] || f) + '</span>').join('') + '<span style="margin-right:12px">Kesikli cizgi = kanal medyani (' + d.median + ')</span><span>Alttaki % = ortalama izlenme yuzdesi (tutma)</span>';
}
function tdLine(d){
  const a = d.series || [];
  if(a.length < 2) return '<div class="sub">Cizgi icin en az 2 sayac kaydi gerekir.</div>';
  const W = 320, H = 150, pad = 8;
  const mn = Math.min(...a.map(x => x.v)), mx = Math.max(...a.map(x => x.v));
  const px = i => pad + (W - pad * 2) * i / (a.length - 1);
  const py = v => H - 22 - (H - 40) * (mx === mn ? 0.5 : (v - mn) / (mx - mn));
  const pts = a.map((x, i) => px(i) + ',' + py(x.v)).join(' ');
  let s = '<svg viewBox="0 0 ' + W + ' ' + H + '" style="width:100%;height:auto;display:block" role="img" aria-label="Toplam izlenme akisi">';
  s += '<polyline points="' + pts + '" fill="none" stroke="#a371f7" stroke-width="2"/>';
  s += '<circle cx="' + px(a.length - 1) + '" cy="' + py(a[a.length - 1].v) + '" r="3.5" fill="#a371f7"/>';
  s += '<text x="' + pad + '" y="' + (H - 6) + '" fill="#8b949e" font-size="9">' + esc(a[0].at.slice(5, 10)) + ' : ' + a[0].v + '</text>';
  s += '<text x="' + (W - pad) + '" y="' + (H - 6) + '" fill="#e6edf3" font-size="10" text-anchor="end">' + esc(a[a.length - 1].at.slice(5, 10)) + ' : ' + a[a.length - 1].v + '</text>';
  return s + '</svg>';
}
function tdKpi(d){
  const wk = d.week_views == null ? 'veri yok' : '+' + d.week_views;
  const lu = d.last_upload_hours == null ? '?' : (d.last_upload_hours < 48 ? Math.round(d.last_upload_hours) + ' saat once' : (d.last_upload_hours / 24).toFixed(1) + ' gun once');
  const box = (l, v, sub) => '<div><p class="tdlbl">' + l + '</p><div class="tdnum">' + v + '</div>' + (sub ? '<p class="tdlbl">' + sub + '</p>' : '') + '</div>';
  return box('YouTube abone', d.subs, d.n_videos + ' video') + box('YouTube izlenme', d.total_views, 'kanal medyani ' + d.median) + box('Son 7 gun', wk, 'izlenme artisi') + box('Son video', lu, '') + box('TikTok', d.tt_total, d.tt_n + ' video (kayitli)');
}
function tdGo(go){
  if(go === 'trends'){ document.getElementById('td_trends_card').scrollIntoView({behavior:'smooth'}); tdTrends(false); }
  else if(go === 'drafts'){ showTab('growth'); gmLoad(); }
  else if(go === 'tiktok'){ showTab('home'); }
  else if(go === 'cc'){ showTab('insights'); insLoad(false); }
}
function tdTodo(d){
  const lab = {trends:'Trendlere bak', drafts:'Taslaklara git', tiktok:'TikTok kutusuna git', cc:'Analiz > CC denetimi'};
  const col = {warn:'#d29922', info:'#58a6ff', ok:'#3fb950'};
  return (d.todo || []).map(t => '<div class="tditem"><span style="color:' + (col[t.level] || '#8b949e') + ';font-size:18px">&#9679;</span><span style="flex:1;min-width:200px">' + esc(t.text) + '</span><button class="qa" style="width:auto" data-go="' + t.go + '" onclick="tdGo(this.dataset.go)">' + (lab[t.go] || 'Git') + '</button></div>').join('');
}
function tdEng(d){
  const b = (d.bars || []);
  const likes = b.reduce((a, x) => a + x.likes, 0), com = b.reduce((a, x) => a + x.comments, 0), views = b.reduce((a, x) => a + x.views, 0);
  const top = b.filter(x => x.eng != null).sort((x, y) => y.eng - x.eng).slice(0, 4);
  let h = '<p style="margin:0 0 8px">Son ' + b.length + ' videoda <b>' + likes + ' begeni</b>, <b>' + com + ' yorum</b> (' + views + ' izlenme). <span class="tdlbl">Yorumlarin bir kismi kanalin kendi tohum yorumu olabilir.</span></p>';
  h += top.length ? top.map(x => '<div class="tditem"><span style="flex:1;min-width:160px">' + esc(x.title) + '</span><span class="tdlbl" style="margin:0">%' + x.eng + ' (' + x.likes + ' b / ' + x.comments + ' y)</span></div>').join('') : '<p class="tdlbl">Karsilastirma icin yeterli izlenme yok.</p>';
  return h + '<div style="margin-top:8px"><button class="qa" style="width:auto" onclick="showTab(String.fromCharCode(99,111,109,109,101,110,116,115));cmInit()">Yorumlara git ve yanitla</button></div>';
}
function tdLearn(d){
  const L = d.learned || {hints: []};
  let h = '';
  (d.formats || []).forEach(f => { h += '<div class="tditem"><span style="flex:1">' + esc(f.label) + '</span><span class="tdlbl" style="margin:0">medyan ' + f.median_views + ', en iyi ' + f.max_views + ' (n=' + f.n + ')</span></div>'; });
  h += (L.hints && L.hints.length) ? '<p style="margin:8px 0 0"><b>Veriden cikan ipuclari:</b></p><ul style="margin:4px 0;padding-left:20px">' + L.hints.map(x => '<li>' + esc(x) + '</li>').join('') + '</ul>' : '<p class="tdlbl" style="margin-top:8px">Henuz istatistiksel olarak kanitlanmis bir kural yok. Bu cogu zaman normal: orneklem kucuk (onlarca video). Sistem gunde bir veriye bakar, kanit olusunca burada gorursun.</p>';
  if(L.duration) h += '<p class="tdlbl">En iyi tutan videolarin suresi ~' + L.duration[0] + '-' + L.duration[1] + ' sn.</p>';
  return h + '<p class="tdlbl">Tum tablolar ve ogrenme turu: Gelismis sekmesi.</p>';
}
async function tdLoad(force){
  try {
    const d = await (await fetch('/api/today')).json();
    if(!d.ok){ document.getElementById('td_stamp').textContent = 'Hata: ' + (d.error || ''); return; }
    TD = d;
    document.getElementById('td_stamp').textContent = 'guncellendi ' + (d0 => String(d0.getHours()).padStart(2, '0') + ':' + String(d0.getMinutes()).padStart(2, '0'))(new Date()) + (d.errors && d.errors.length ? ' - bazi bolumler eksik: ' + d.errors.join(' | ') : '');
    document.getElementById('td_kpi').innerHTML = tdKpi(d);
    document.getElementById('td_todo').innerHTML = tdTodo(d);
    document.getElementById('td_bars').innerHTML = tdBars(d);
    document.getElementById('td_legend').innerHTML = tdLegend(d);
    document.getElementById('td_line').innerHTML = tdLine(d);
    document.getElementById('td_eng').innerHTML = tdEng(d);
    document.getElementById('td_learn').innerHTML = tdLearn(d);
    if(!force) tdTrends(false, true);
  } catch(e) { document.getElementById('td_stamp').textContent = 'Hata: ' + e; }
}
let TD_TR = [];
async function tdTrends(force, quiet){
  const box = document.getElementById('td_trends'), btn = document.getElementById('td_trend_btn');
  if(force){ btn.disabled = true; btn.textContent = 'Araniyor...'; box.textContent = 'Google Search ile gercek haberler araniyor (30-60 sn)...'; }
  try {
    const j = await (await fetch('/api/trends?' + (force ? 'force=1' : 'cached=1'))).json();
    if(!j.ok){ box.textContent = 'Hata: ' + (j.error || ''); return; }
    TD_TR = j.items || [];
    if(!TD_TR.length){ if(!quiet) box.textContent = 'Sonuc yok.'; return; }
    box.innerHTML = TD_TR.map((t, i) => '<div class="tditem"><div style="flex:1;min-width:220px"><b>' + esc(t.headline) + '</b>' + (t.covered ? ' <span class="tdlbl" style="margin:0;color:#d29922">(benzeri zaten yayinlandi)</span>' : '') + '<div class="tdlbl" style="margin:2px 0 0">' + esc(t.why_hot) + '</div></div><div style="display:flex;gap:6px;flex-wrap:wrap"><button class="qa" style="width:auto;background:#8957e5" data-i="' + i + '" data-series="hype_or_real" onclick="tdMake(this)">' + (t.covered ? 'Yine de: Hype or Real?' : 'Hype or Real? taslagi') + '</button><button class="qa" style="width:auto" data-i="' + i + '" onclick="tdMake(this)">Duz taslak</button></div></div>').join('') + '<div class="tdlbl" style="margin-top:6px">' + esc(j.at || '') + (j.cached ? ' (onbellekten)' : '') + ' - haberi yayinlamadan once kendin dogrula.</div>';
  } catch(e) { box.textContent = 'Hata: ' + e; }
  finally { if(force){ btn.disabled = false; btn.textContent = 'Trendleri yenile'; } }
}
async function tdMake(btn){
  const t = TD_TR[+btn.dataset.i]; if(!t) return;
  btn.disabled = true; const old = btn.textContent; btn.textContent = 'Taslak yaziliyor (30-60 sn)...';
  const out = document.getElementById('td_draft');
  try {
    const j = await gmPost('/api/growth/agenda_candidate', {topic: t.headline, series: btn.dataset.series || ''});
    if(!j.ok){ out.innerHTML = '<p style="color:#f85149">' + esc(j.error || 'Basarisiz') + '</p>'; return; }
    const st = await (await fetch('/api/growth/state')).json();
    GM = st;
    const d = (st.drafts || []).find(x => x.id === j.draft.id) || st.drafts[0];
    out.innerHTML = '<div class="tdlbl" style="margin-top:10px;color:#d29922">' + (j.sources && j.sources.length ? 'Kaynak bulundu, yine de' : 'UYARI: kaynak donmedi.') + ' yayinlamadan once haberi ve rakamlari bagimsiz dogrula. Yayin icin asagidaki dugme onay penceresi acar.</div>' + draftHtml(d);
  } catch(e) { out.textContent = 'Hata: ' + e; }
  finally { btn.disabled = false; btn.textContent = old; }
}
tdLoad();
dpLoad();
ofPoll();
setInterval(() => { const v = document.getElementById('view-today'); if(v && v.classList.contains('active-view')) tdLoad(true); }, 300000);

// ---- UZUN VIDEO paneli (JS'te ters egik cizgi YOK) ----
let LF = null, LF_TIMER = null;
async function lfList(){
  try { LF = await (await fetch('/api/longform/list')).json(); } catch(e) { document.getElementById('lf_info').textContent = 'Hata: ' + e; return; }
  const sel = document.getElementById('lf_sel'); const cur = sel.value;
  sel.innerHTML = (LF.scripts || []).map(x => '<option value="' + esc(x.name) + '">' + esc(x.title || x.name) + '</option>').join('');
  if(cur) sel.value = cur;
  lfShow();
  lfStatus(LF.job);
}
function lfShow(){
  const name = document.getElementById('lf_sel').value;
  const x = ((LF || {}).scripts || []).find(y => y.name === name);
  const box = document.getElementById('lf_info'), pub = document.getElementById('lf_pub');
  if(!x){ box.innerHTML = 'Senaryo yok (_studio/longform/*.json).'; pub.innerHTML = ''; return; }
  let h = x.blockers.length ? '<div style="color:#f85149">Senaryo kurallari ENGEL: ' + x.blockers.map(esc).join(' | ') + '</div>' : '<div style="color:#3fb950">&#10003; Senaryo kurallari temiz</div>';
  h += x.notes.length ? '<div>' + x.notes.map(esc).join(' | ') + '</div>' : '';
  box.innerHTML = h;
  let p = '';
  if(x.published){ p = '<div style="color:#3fb950">&#10003; Yayinlandi: <a href="' + esc(x.published) + '" target="_blank" style="color:#58a6ff">' + esc(x.published) + '</a></div>'; }
  else if(x.rendered){
    p = '<a class="qa" style="width:auto;text-decoration:none;display:inline-block" href="/download/' + encodeURIComponent(x.video) + '" download>&#11015; Izle / Indir</a> ' +
        '<select id="lf_priv" style="width:auto"><option value="unlisted">Listelenmemis (once bununla)</option><option value="private">Gizli</option><option value="public">Herkese acik</option></select> ' +
        '<button class="qa" style="width:auto;background:#8957e5" onclick="lfPublish(this)">&#128640; YouTube' + String.fromCharCode(39) + 'a Yukle</button>';
  } else { p = '<div class="sub">Henuz render edilmedi.</div>'; }
  pub.innerHTML = p;
}
function lfStatus(job){
  const box = document.getElementById('lf_status');
  if(!job || job.state === 'idle'){ box.textContent = ''; return; }
  if(job.state === 'running'){ box.innerHTML = '<span style="color:#d29922">&#9203; Uretiliyor: ' + esc(job.msg || '') + ' (sayfayi yenileme, bekle)</span>'; return; }
  if(job.state === 'error'){ box.innerHTML = '<span style="color:#f85149">Hata: ' + esc(job.error || '') + '</span>'; return; }
  if(job.state === 'done' && job.result){ box.innerHTML = '<span style="color:#3fb950">&#10003; Render bitti: ' + Math.round(job.result.duration / 60 * 10) / 10 + ' dk.</span> <span class="sub">Bolumler: ' + (job.result.chapters || []).map(esc).join(' | ') + '</span>'; }
}
async function lfPoll(){
  clearInterval(LF_TIMER);
  LF_TIMER = setInterval(async () => {
    try { const j = await (await fetch('/api/longform/list')).json(); LF = j; lfStatus(j.job); if(j.job.state !== 'running'){ clearInterval(LF_TIMER); lfShow(); document.getElementById('lf_render_btn').disabled = false; } } catch(e) {}
  }, 3000);
}
async function lfRender(btn){
  const name = document.getElementById('lf_sel').value; if(!name) return;
  if(!confirm('Render baslasin mi? Ses motoru calisir ve birkac dakika surer. Bu sirada baska uretim/yayin yapma.')) return;
  btn.disabled = true;
  const j = await gmPost('/api/longform/render', {name: name});
  if(!j.ok){ document.getElementById('lf_status').innerHTML = '<span style="color:#f85149">' + esc(j.error) + '</span>'; btn.disabled = false; return; }
  lfStatus({state: 'running', msg: 'basliyor'}); lfPoll();
}
async function lfPublish(btn){
  const name = document.getElementById('lf_sel').value; const priv = document.getElementById('lf_priv').value;
  const label = {unlisted: 'LISTELENMEMIS', private: 'GIZLI', public: 'HERKESE ACIK'}[priv];
  if(!confirm('YouTube' + String.fromCharCode(39) + 'a ' + label + ' olarak yuklensin mi? Bu islem geri alinmaz (silme ayri bir islemdir). Videoyu izlediysen Tamam.')) return;
  btn.disabled = true; btn.textContent = 'Yukleniyor (birkac dakika, tekrar tiklama)...';
  try { const j = await gmPost('/api/longform/publish', {name: name, privacy: priv, confirm: true});
    if(!j.ok) alert(j.error || 'Basarisiz'); else alert('Yuklendi: ' + j.link + (j.tr_cc ? ' (Turkce CC eklendi)' : ' (UYARI: Turkce CC dogrulanamadi)')); }
  catch(e) { alert('Hata: ' + e); }
  lfList();
}
lfList();
</script>
<script>
async function loadStatus(){
  const r = await fetch('/api/status'); const j = await r.json();
  document.getElementById('status_box').textContent = j.tail;
}
async function loadVoiceMeshStatus(){
  const el = document.getElementById('vm_status');
  try {
    const r = await fetch('/api/voice_mesh_status'); const j = await r.json();
    el.textContent = 'Voice Mesh: ' + (j.up ? 'calisiyor' : 'kapali/yanit vermiyor');
    el.className = 'sub ' + (j.up ? 'up' : 'down');
  } catch(e) {
    el.textContent = 'Voice Mesh: kontrol edilemedi'; el.className = 'sub down';
  }
}
async function restartVoiceMesh(){
  const log = document.getElementById('vm_log');
  log.style.display = 'block';
  log.textContent = 'Yeniden baslatiliyor... (model yuklemesi 3 dakikaya kadar surebilir, bekle)';
  const btn = (typeof event !== 'undefined' && event) ? event.target : null;
  if(btn) btn.disabled = true;
  try {
    const r = await fetch('/api/restart_voice_mesh', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'});
    const j = await r.json();
    log.textContent = (j.ok ? '[OK]\\n' : '[HATA]\\n') + j.log;
    loadVoiceMeshStatus();
  } catch(e) {
    log.textContent = '[HATA] ' + e;
  } finally {
    if(btn) btn.disabled = false;
  }
}
loadVoiceMeshStatus();
setInterval(loadVoiceMeshStatus, 30000);
function showTunnel(st){
  const el = document.getElementById('tn_status');
  const box = document.getElementById('tn_link_box');
  if(!st || !st.running){
    el.textContent = 'Tunel: kapali (telefondan girmek icin Tuneli Baslat)';
    el.className = 'sub down'; box.style.display = 'none'; return;
  }
  if(st.url && st.ready){
    el.textContent = 'Tunel: hazir - ' + st.url; el.className = 'sub up';
    document.getElementById('tn_link').value = st.link || st.url;
    box.style.display = 'block';
  } else {
    el.textContent = 'Tunel: baglaniyor...'; el.className = 'sub down'; box.style.display = 'none';
  }
}
async function loadTunnelStatus(){
  try {
    const r = await fetch('/api/tunnel_status'); showTunnel(await r.json());
  } catch(e) {
    document.getElementById('tn_status').textContent = 'Tunel: kontrol edilemedi';
  }
}
async function startTunnel(){
  const log = document.getElementById('tn_log');
  log.style.display = 'block';
  log.textContent = 'Tunel aciliyor... (10-40 sn surebilir)';
  const btn = (typeof event !== 'undefined' && event) ? event.target : null;
  if(btn) btn.disabled = true;
  try {
    const r = await fetch('/api/start_tunnel', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'});
    const j = await r.json();
    showTunnel(j);
    if(j.ok){
      let msg = 'Hazir. Asagidaki linki kopyalayip telefonda ac (ilk acista token cerezi kaydolur).';
      if(j.dns_ok === false) msg += ' UYARI: link henuz genel DNS ile cozulmuyor, 1-2 dk sonra dene.';
      log.textContent = msg;
    } else {
      log.textContent = 'HATA: ' + (j.error || 'bilinmeyen');
    }
  } catch(e) {
    log.textContent = 'HATA: ' + e;
  } finally {
    if(btn) btn.disabled = false;
  }
}
async function copyTunnelLink(){
  const inp = document.getElementById('tn_link');
  inp.select();
  try { await navigator.clipboard.writeText(inp.value); document.getElementById('tn_log').style.display='block'; document.getElementById('tn_log').textContent = 'Link panoya kopyalandi.'; }
  catch(e) { document.getElementById('tn_log').style.display='block'; document.getElementById('tn_log').textContent = 'Otomatik kopyalanamadi - link secili, Ctrl+C ile kopyala.'; }
}
loadTunnelStatus();
setInterval(loadTunnelStatus, 30000);
async function loadTailscale(){
  const el = document.getElementById('ts_status');
  const box = document.getElementById('ts_link_box');
  try {
    const r = await fetch('/api/tailscale_status'); const j = await r.json();
    if(!j.installed){ el.textContent = 'Tailscale: kurulu degil'; el.className = 'sub down'; box.style.display = 'none'; return; }
    if(!j.connected){ el.textContent = 'Tailscale: kurulu ama giris yapilmamis/bagli degil - sistem tepsisindeki Tailscale simgesinden giris yap'; el.className = 'sub down'; box.style.display = 'none'; return; }
    el.textContent = 'Tailscale: bagli - ' + j.ip + (j.dns ? ' (' + j.dns + ')' : ''); el.className = 'sub up';
    document.getElementById('ts_link').value = j.link; box.style.display = 'block';
  } catch(e) { el.textContent = 'Tailscale: kontrol edilemedi'; el.className = 'sub down'; }
}
async function copyTsLink(){
  const inp = document.getElementById('ts_link'); inp.select();
  try { await navigator.clipboard.writeText(inp.value); } catch(e) {}
}
loadTailscale();
setInterval(loadTailscale, 30000);
let TT_META = {};
async function loadVideos(sel){
  const r = await fetch('/api/videos'); const vids = await r.json();
  try { TT_META = await (await fetch('/api/tiktok_meta')).json(); } catch(e) { TT_META = {}; }
  const el = document.getElementById('tt_video');
  const keep = sel || el.value;
  el.innerHTML = vids.map(v=>`<option value="${v}">${v}</option>`).join('');
  if(keep && vids.indexOf(keep) >= 0) el.value = keep;
  ttFill();
}
let TT_PACK = null;
async function ttFill(){
  const v = document.getElementById('tt_video').value;
  const a = document.getElementById('tt_dl');
  a.href = v ? '/download/' + encodeURIComponent(v) : '#';
  a.setAttribute('download', v || '');
  if(!v) return;
  let pk = null;
  try { pk = await (await fetch('/api/tiktok_pack?video=' + encodeURIComponent(v))).json(); } catch(e) {}
  if(document.getElementById('tt_video').value !== v) return;  // baska bir video secildi, eski yanit gecersiz
  TT_PACK = pk && pk.ok ? pk : null;
  const m = TT_META[v];
  document.getElementById('tt_desc').value = (pk && pk.description) || (m ? m.description : '');
  document.getElementById('tt_dl_txt').value = (pk && pk.download_link) || 'Tailscale bagli degil - once Ayarlar > Telefon/Tablet Erisimi bolumune bak';
  document.getElementById('tt_yt_txt').value = (pk && pk.youtube_link) || '(bulunamadi)';
  const b = document.getElementById('tt_done_btn');
  if(pk && pk.day){ b.style.display = ''; b.textContent = pk.tiktok_done ? 'TikTok isaretli (Gun ' + pk.day + ') - geri al' : 'TikTok yuklendi olarak isaretle (Gun ' + pk.day + ')'; }
  else { b.style.display = 'none'; }
}
function ttCopyEl(id, btn){
  const el = document.getElementById(id);
  const log = document.getElementById('tt_log');
  el.focus(); el.select(); el.setSelectionRange(0, 999999);
  let ok = false;
  try { ok = document.execCommand('copy'); } catch(e) {}
  const done = () => { const old = btn.textContent; btn.textContent = 'Kopyalandi \u2713'; setTimeout(() => { btn.textContent = old; }, 1500); };
  if(ok){ done(); return; }
  if(navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(el.value).then(done).catch(() => { log.style.display = 'block'; log.textContent = 'Kopyalanamadi: kutuyu basili tutup Kopyala de.'; });
  } else { log.style.display = 'block'; log.textContent = 'Kopyalanamadi: kutuyu basili tutup Kopyala de.'; }
}
async function ttDone(){
  if(!TT_PACK || !TT_PACK.day) return;
  await toggleDay(TT_PACK.day, 'tiktok', !TT_PACK.tiktok_done);
  ttFill();
}
async function autoTags(btn){
  const title = document.getElementById('rp_title').value.trim();
  const script = document.getElementById('rp_en').value.trim();
  if(!title && !script){ alert('Once baslik veya ingilizce script gir'); return; }
  btn.disabled = true; btn.textContent = 'Dusunuyor...';
  try {
    const j = await (await fetch('/api/insights/hashtags', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({title, script})})).json();
    if(!j.ok){ alert(j.error || 'Hata'); return; }
    document.getElementById('rp_tags').value = j.tags.split(' ').map(x=>x.replace('#','')).join(',');
    const d = document.getElementById('rp_desc');
    if(d.value.indexOf('#') < 0) d.value = (d.value.trim() + String.fromCharCode(10,10) + j.tags).trim();
  } finally { btn.disabled = false; btn.textContent = 'Etiketleri Otomatik Oner'; }
}
function checkTrChars(){
  const en = document.getElementById('rp_en').value;
  const warn = document.getElementById('rp_en_warn');
  if(/[çğıöşüÇĞİÖŞÜ]/.test(en)){
    warn.textContent = 'UYARI: Bu alanda Turkce karakter var - Ingilizce script alanina yanlislikla Turkce yapistirilmis olabilir.';
    warn.style.display = 'block';
  } else {
    warn.style.display = 'none';
  }
}
document.getElementById('rp_en').addEventListener('input', checkTrChars);
function rpUnlock(){
  const rpBtn = document.querySelector('#panel button[onclick="renderAndPublish()"]');
  if(rpBtn && rpBtn.dataset.publishedTitle){
    delete rpBtn.dataset.publishedTitle;
    rpBtn.textContent = String.fromCodePoint(128293) + ' Render + Yayinla';
    rpBtn.style.background = '';
  }
}
document.getElementById('rp_title').addEventListener('input', rpUnlock);
document.getElementById('rp_en').addEventListener('input', rpUnlock);

async function renderAndPublish(ev){
  const day = document.getElementById('rp_day').value.trim();
  const title = document.getElementById('rp_title').value.trim();
  const en_text = document.getElementById('rp_en').value.trim();
  const tr_text = document.getElementById('rp_tr').value.trim();
  const description = document.getElementById('rp_desc').value;
  const tags = document.getElementById('rp_tags').value.trim();
  const privacy = document.getElementById('rp_privacy').value;
  if(!en_text || !title){ alert('Baslik ve Ingilizce script gerekli'); return; }
  const rpBtn = document.querySelector('#panel button[onclick="renderAndPublish()"]');
  if(rpBtn && rpBtn.dataset.publishedTitle === title.trim().toLowerCase()){
    alert('Bu video BU FORMDAN zaten yayinlandi (dugme "Yayinlandi" yaziyor). Yeniden yayinlamak icin farkli bir baslik/script gir ya da sayfayi yenile.');
    return {ok: false, error: 'form zaten yayinlanmis olarak isaretli'};
  }
  if(PUBLISHING_NOW){
    alert('Zaten bir uretim/yayin islemi suruyor. Lutfen onun bitmesini bekle (1-3 dakika), tekrar tiklama.');
    return {ok:false, error:'baska bir yayin zaten suruyor'};
  }
  let force = false;
  if(PUBLISHED_TITLES.has(title.trim().toLowerCase())){
    if(!confirm(`"${title}" basligi zaten yayinlanmis gorunuyor (Gun Takibi tablosuna bak). Ayni videoyu tekrar yuklemek istedigine emin misin?`)){
      return {ok:false, error:'kullanici iptal etti (zaten yayinlanmis)'};
    }
    force = true;
  }
  PUBLISHING_NOW = true;
  const log = document.getElementById('rp_log');
  log.style.display = 'block';
  log.textContent = 'Ses uretiliyor, video render ediliyor, yayinlaniyor... (1-3 dakika surebilir) - LUTFEN TEKRAR TIKLAMA.';
  const btn = (ev && ev.target) || (typeof event !== 'undefined' ? event.target : null);
  if(btn) btn.disabled = true;
  try {
    const r = await fetch('/api/render_and_publish', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({day, title, en_text, tr_text, description, tags, privacy, force})});
    const j = await r.json();
    let out = (j.ok ? '[OK] ' : '[HATA] ') + (j.link ? 'Link: ' + j.link : (j.error || ''));
    if(j.warnings && j.warnings.length) out = j.warnings.join('\\n') + '\\n\\n' + out;
    if(j.publish_output) out += '\\n\\n' + j.publish_output;
    log.textContent = out;
    loadVideos(j.video || null); loadDayStatus();
    if(j.ok){
      PUBLISHED_TITLES.add(title.trim().toLowerCase());
      if(rpBtn){
        rpBtn.textContent = String.fromCodePoint(9989) + ' Yayinlandi';
        rpBtn.style.background = '#238636';
        rpBtn.dataset.publishedTitle = title.trim().toLowerCase();
      }
      render();
    }
    return j;
  } catch(e) {
    log.textContent = '[HATA] ' + e;
    return {ok:false, error:String(e)};
  } finally {
    PUBLISHING_NOW = false;
    if(btn) btn.disabled = false;
  }
}
let DAY_ROWS = [];
let PUBLISHED_TITLES = new Set();
let PUBLISHING_NOW = false;
async function loadDayStatus(){
  const r = await fetch('/api/day_status'); const rows = await r.json();
  DAY_ROWS = rows;
  PUBLISHED_TITLES = new Set(rows.filter(r=>r.youtube).map(r => (r.title||'').trim().toLowerCase()));
  const el = document.getElementById('day_status_table');
  const mark = (day, field, val) => `<td class="chk ${val?'yes':'no'}" onclick="toggleDay(${day},'${field}',${!val})">${val?'&#10003;':'&#10005;'}</td>`;
  el.innerHTML = '<table><tr><th>Gun</th><th>Baslik</th><th>YT</th><th>TT</th><th>CC</th></tr>' +
    rows.map(r => `<tr><td>${r.day}</td><td>${(r.title||'').slice(0,22)}</td>` +
      mark(r.day,'youtube',!!r.youtube) + ((r.tiktok_skip && !r.tiktok) ? '<td class="chk no" title="TikTok icin yuklenmeyecek">&#8211;</td>' : mark(r.day,'tiktok',!!r.tiktok)) + mark(r.day,'tr_cc',!!r.tr_cc) +
      '</tr>').join('') + '</table>';
  nextStep();
}
async function toggleDay(day, field, value){
  await fetch('/api/day_status', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({day, field, value})});
  loadDayStatus();
}
loadStatus(); loadVideos(); loadDayStatus();
</script>
<script>
let HISTORY = [];
function parseAuraPackage(text){
  const m = text.match(/```aura-package\\s*([\\s\\S]*?)```/);
  if(!m) return null;
  const body = m[1];
  const keys = ['TITLE','EN_SCRIPT','TR_SCRIPT','DESCRIPTION','TAGS'];
  const pkg = {};
  const re = /^(TITLE|EN_SCRIPT|TR_SCRIPT|DESCRIPTION|TAGS):\\s*([\\s\\S]*?)(?=\\n(?:TITLE|EN_SCRIPT|TR_SCRIPT|DESCRIPTION|TAGS):|$)/gm;
  let found = false;
  let mm;
  while((mm = re.exec(body)) !== null){
    pkg[mm[1].toLowerCase()] = mm[2].trim();
    found = true;
  }
  return (found && pkg.title && pkg.en_script) ? pkg : null;
}
function nextDayNumber(){
  const max = DAY_ROWS.reduce((mx, r) => Math.max(mx, r.day||0), 0);
  return max + 1;
}
async function publishPackage(pkg, btn){
  document.getElementById('rp_day').value = nextDayNumber();
  document.getElementById('rp_title').value = pkg.title;
  document.getElementById('rp_en').value = pkg.en_script;
  document.getElementById('rp_tr').value = pkg.tr_script || '';
  document.getElementById('rp_desc').value = pkg.description || '';
  document.getElementById('rp_tags').value = pkg.tags || '';
  checkTrChars();
  const oldText = btn.textContent;
  btn.textContent = 'Isleniyor...'; btn.disabled = true;
  await renderAndPublish({target: btn});
  btn.textContent = oldText; btn.disabled = false;
}
function render(){
  const c = document.getElementById('chat');
  c.innerHTML = '';
  if(HISTORY.length > 60){
    const n = document.createElement('div');
    n.className = 'sub';
    n.style.textAlign = 'center';
    n.textContent = 'Eski ' + (HISTORY.length - 60) + ' mesaj gizlendi (hizli acilis icin). Hepsi kayitli.';
    c.appendChild(n);
  }
  for(const m of HISTORY.slice(-60)){
    const div = document.createElement('div');
    div.className = 'msg ' + (m.role==='user'?'user':'aura');
    let label = m.role==='user' ? '' : '<div class="aura-label">AURA</div>';
    let saveBtn = m.role==='assistant' ? `<br><button class="save-btn" onclick="saveDoc(this)">Dosyaya kaydet</button>` : '';
    let img = m.image_file ? `<br><img src="/uploads/${m.image_file}" style="max-width:220px;border-radius:8px;margin-bottom:6px">` : '';
    const pkg = m.role==='assistant' ? parseAuraPackage(m.content) : null;
    let pkgCard = '';
    if(pkg){
      const idx = HISTORY.indexOf(m);
      const already = PUBLISHED_TITLES.has(pkg.title.trim().toLowerCase());
      pkgCard = `<div class="pkg-card"><b>&#127916; Paket algilandi:</b> ${escapeHtml(pkg.title)}` +
        (already
          ? `<br><span style="color:#3fb950">&#10003; Bu baslik zaten yayinlanmis (Gun Takibi'ne bak)</span>`
          : `<br><button class="save-btn pkg-btn" data-idx="${idx}">Render + Yayinla</button>`) +
        `</div>`;
    }
    const shown = pkg ? m.content.replace(/```aura-package[\\s\\S]*?```/, '').trim() : m.content;
    div.innerHTML = `<div class="bubble">${label}${img}${escapeHtml(shown)}${saveBtn}${pkgCard}</div>`;
    div.querySelector('.bubble').dataset.text = m.content;
    c.appendChild(div);
  }
  c.querySelectorAll('.pkg-btn').forEach(b => {
    b.onclick = () => {
      const m = HISTORY[parseInt(b.dataset.idx)];
      const pkg = parseAuraPackage(m.content);
      if(pkg) publishPackage(pkg, b);
    };
  });
  c.scrollTop = c.scrollHeight;
}
function escapeHtml(s){ const d=document.createElement('div'); d.innerText=s; return d.innerHTML; }
async function loadHistory(){
  const r = await fetch('/api/history'); HISTORY = await r.json(); render();
  loadDocs();
}
async function loadDocs(){
  const r = await fetch('/api/docs'); const docs = await r.json();
  const el = document.getElementById('doclist');
  el.innerHTML = docs.length ? docs.map(d=>`<a class="doclink" onclick="viewDoc('${d}')">${d}</a>`).join('') : '<div class="sub">henuz yok</div>';
}
async function viewDoc(name){
  const r = await fetch('/api/doc?name=' + encodeURIComponent(name));
  const j = await r.json();
  alert(j.content.slice(0, 3000));
}
async function saveDoc(btn){
  const text = btn.closest('.bubble').dataset.text;
  const r = await fetch('/api/save_doc', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({content: text})});
  const j = await r.json();
  btn.textContent = 'Kaydedildi: ' + j.name;
  loadDocs();
}
async function send(){
  const inp = document.getElementById('inp');
  const text = inp.value.trim();
  if(!text && !pendingImage) return;
  inp.value = '';
  const img = pendingImage;
  const payload = {message: text};
  if(img){ payload.image = img.b64; payload.mime = img.mime; }
  HISTORY.push({role:'user', content:text, image_file: img ? '(yukleniyor...)' : undefined}); render();
  clearPendingImage();
  document.getElementById('spin').style.display = 'block';
  const r = await fetch('/api/chat', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify(payload)});
  const j = await r.json();
  document.getElementById('spin').style.display = 'none';
  if(j.error){ HISTORY.push({role:'assistant', content: '[hata] ' + j.error}); render(); }
  else { await loadHistory(); }
}
function quick(key){
  document.getElementById('inp').value = '__QUICK__' + key;
  send();
}
document.getElementById('inp').addEventListener('keydown', e=>{
  if(e.key==='Enter' && !e.shiftKey){ e.preventDefault(); send(); }
});
loadHistory();
</script>
</body></html>"""


# Ozel-link korumasi: LAN/internet (tunel) uzerinden gelen HERKES token ister.
# 127.0.0.1'den TUNELSIZ dogrudan gelen (masaustu tarayici) serbest.
# GUVENLIK (2026-09-24): eskiden env var yoksa token bos kaliyor ve
# `if not ACCESS_TOKEN: return True` yuzunden masaustu kisayolundan baslatilan
# sunucu + tunel = panel (YouTube'a yayin yetkisiyle) tum internete aciktı.
# Artik token HER ZAMAN var: env > _studio/access_token.txt > otomatik uretilir.
TOKEN_FILE = os.path.join(STUDIO_DIR, "access_token.txt")


def _load_or_create_token():
    env = (os.getenv("AURA_STUDIO_TOKEN") or "").strip()
    if env:
        return env
    try:
        t = open(TOKEN_FILE, encoding="utf-8").read().strip()
        if t:
            return t
    except Exception:
        pass
    t = secrets.token_urlsafe(16)
    open(TOKEN_FILE, "w", encoding="utf-8").write(t)
    return t


ACCESS_TOKEN = _load_or_create_token()


# ---------------- ANALIZ / YORUM / HASHTAG / TIKTOK PAKETI (2026-09-25) ----------------
TIKTOK_META = os.path.join(STUDIO_DIR, "tiktok_meta.json")
if STUDIO_DIR not in sys.path:
    sys.path.insert(0, STUDIO_DIR)


def _tiktok_meta_load():
    try:
        return json.load(open(TIKTOK_META, encoding="utf-8"))
    except Exception:
        return {}


def _tiktok_meta_set(video, title, description):
    m = _tiktok_meta_load()
    m[video] = {"title": title, "description": description}
    json.dump(m, open(TIKTOK_META, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def _tiktok_meta_full():
    """Yerel kayit + (eski videolar icin) YouTube'daki ayni basligin aciklamasi."""
    meta = _tiktok_meta_load()
    try:
        import insights
        for v in insights.channel_stats()["videos"]:
            slug = re.sub(r"[^a-z0-9]+", "", v["title"].lower())[:24]
            fn = f"aura_{slug}.mp4"
            if fn in meta and "#" not in meta[fn].get("description", "") and v.get("tags"):
                meta[fn] = dict(meta[fn])  # yerel kayit hashtag'siz: YouTube etiketlerinden hashtag ekle
                meta[fn]["description"] += chr(10) * 2 + " ".join("#" + re.sub(r"\W+", "", x) for x in v["tags"][:6] if re.sub(r"\W+", "", x))
            if fn not in meta and v.get("description"):
                d = v["description"]
                if "#" not in d and v.get("tags"):  # TikTok icin YouTube etiketlerinden hashtag ekle
                    d += chr(10) * 2 + " ".join("#" + re.sub(r"\W+", "", x) for x in v["tags"][:6] if re.sub(r"\W+", "", x))
                meta[fn] = {"title": v["title"], "description": d, "source": "youtube"}
    except Exception:
        pass
    return meta


HASHTAG_SYSTEM = (
    "You pick hashtags for a short AI-productivity video by 'Aura', an openly-disclosed AI character. "
    "Return ONLY one line: 8-12 hashtags separated by single spaces, English, relevant to the actual "
    "content, mix of 3 broad + 5 niche + #AuraAI. No misleading/trending-bait tags, no emoji, no explanation."
)
COMMENT_SYSTEM = (
    "You draft replies to viewer comments for 'Aura', an openly-disclosed AI character (never pretend to be "
    "human; you may say 'I'm an AI'). Rules: English, 1-2 short sentences, warm, sharp, specific to what the "
    "person said; no fake metrics, no promises about the app or dates, no links, no sexual content, no arguing. "
    "If a comment is spam, insulting, or needs no reply, use the exact string SKIP. "
    "You CANNOT post anything; these are drafts a human will review. "
    'Return ONLY JSON: {"<comment id>": "<draft or SKIP>", ...}'
)
SEED_SYSTEM = (
    "Write ONE short top-level comment (max 180 chars, English) that Aura, an openly-disclosed AI, would leave "
    "on her own video to start a discussion: a genuine question tied to the video's topic. No emoji spam "
    "(at most one), no hashtags, no fake claims, no calls to buy/download. Return ONLY the comment text."
)


def _ai_hashtags(title, script):
    r = call_aura([{"role": "user", "content": f"TITLE: {title}\nSCRIPT: {script[:1500]}"}], HASHTAG_SYSTEM, timeout=60)
    tags = re.findall(r"#\w+", r)
    seen, out = set(), []
    for x in tags:
        if x.lower() not in seen:
            seen.add(x.lower())
            out.append(x)
    if "#auraai" not in seen:
        out.append("#AuraAI")
    return " ".join(out[:12])


def _ai_comment_drafts(video_title, comments):
    body = "\n".join(f'[{c["id"]}] {c["author"]}: {c["text"][:300]}' for c in comments)
    r = call_aura([{"role": "user", "content": f"VIDEO: {video_title}\nCOMMENTS:\n{body}"}], COMMENT_SYSTEM, timeout=90)
    m = re.search(r"\{.*\}", r, re.S)
    data = json.loads(m.group(0)) if m else {}
    ids = {c["id"] for c in comments}
    return {k: v for k, v in data.items() if k in ids and isinstance(v, str)}


def _ai_seed_comment(title, description):
    r = call_aura([{"role": "user", "content": f"VIDEO TITLE: {title}\nDESCRIPTION: {description[:600]}"}], SEED_SYSTEM, timeout=60)
    return r.strip().strip('"')[:190]


def _tiktok_zip(handler, names):
    """Secilen videolar + her biri icin aciklama .txt + tek ACIKLAMALAR.txt -> zip (TikTok Studio toplu yukleme icin)."""
    import io
    import zipfile
    have = set(_list_output_videos())
    names = [os.path.basename(n) for n in names if os.path.basename(n) in have][:15]
    if not names:
        handler.send_response(404)
        handler.end_headers()
        return
    meta = _tiktok_meta_full()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        allcap = []
        for n in names:
            z.write(os.path.join(OUTPUT_DIR, n), n)
            cap = (meta.get(n) or {}).get("description", "")
            z.writestr(os.path.splitext(n)[0] + ".txt", cap)
            allcap.append(f"=== {n} ===\n{cap}\n")
        z.writestr("ACIKLAMALAR.txt", "\n".join(allcap))
    data = buf.getvalue()
    handler.send_response(200)
    handler.send_header("Content-Type", "application/zip")
    handler.send_header("Content-Disposition", 'attachment; filename="tiktok_paket.zip"')
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    try:
        handler.wfile.write(data)
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
        pass


def _measure_state():
    """'Olcum' panosu: video bazinda izlenme (simdi / ~24 sa / ~48 sa), ort. izlenme %, begeni/yorum, TikTok - API'den otomatik."""
    import calendar, statistics, insights, growth
    errs = []
    st = insights.channel_stats()
    now = time.time()
    snaps = insights._jload(insights.SNAP_FILE, [])
    try:
        ana = {r["video_id"]: r for r in insights.analytics_report(28)["rows"]}
        ana_ok = True
    except Exception as e:
        ana, ana_ok = {}, False
        errs.append(f"Analytics (ort. izlenme %): {type(e).__name__}: {str(e)[:120]}")
    try:
        tt = insights.tt_latest()
    except Exception:
        tt = {}
    vids = [v for v in st["videos"] if v.get("privacy") == "public"]
    med = statistics.median([v["views"] for v in vids]) if vids else 0

    def at_hours(v, t0, hours):
        target = t0 + hours * 3600
        if now < target:
            return None
        best = None
        for sn in snaps:
            b = sn["videos"].get(v["id"])
            if b is None or sn["ts"] < t0:
                continue
            d = abs(sn["ts"] - target)
            if d <= 8 * 3600 and (best is None or d < best[0]):
                best = (d, b[0])
        return best[1] if best else None

    rows = []
    for v in vids[:24]:
        try:
            t0 = calendar.timegm(time.strptime(v["published"], "%Y-%m-%d %H:%M"))
        except Exception:
            continue
        age = (now - t0) / 3600
        a = ana.get(v["id"], {})
        t = tt.get(v["id"]) or {}
        fmt = growth.auto_format(v["title"])
        series = "Tour" if v["title"].startswith("Inside") else ("Gundem" if fmt in ("agenda", "verdict") else "Diger")
        rows.append({"id": v["id"], "title": v["title"], "published": time.strftime("%m-%d %H:%M", time.localtime(t0)), "age_h": round(age, 1),
                     "views": v["views"], "likes": v["likes"], "comments": v["comments"], "v24": at_hours(v, t0, 24), "v48": at_hours(v, t0, 48),
                     "avg_pct": a.get("avg_pct"), "avg_sec": round(a.get("avg_sec", 0)) if a else None, "subs_gain": a.get("subs"),
                     "tt_views": t.get("views"), "tt_likes": t.get("likes"), "tt_comments": t.get("comments"), "tt_shares": t.get("shares"),
                     "series": series, "ratio": round(v["views"] / med, 2) if med else None, "due24": 20 <= age <= 36})
    groups = []
    for name in ("Tour", "Gundem", "Diger"):
        g = [r for r in rows if r["series"] == name]
        if not g:
            continue
        pcts = [r["avg_pct"] for r in g if r["avg_pct"] is not None]
        groups.append({"name": name, "n": len(g), "median_views": statistics.median([r["views"] for r in g]),
                       "median_pct": round(statistics.median(pcts), 1) if pcts else None,
                       "best": max(g, key=lambda r: r["views"])["title"]})
    week = None
    try:
        tr = insights.trend(st)
        sers = tr.get("series", [])
        base = [x for x in sers if x["at"] <= time.strftime("%Y-%m-%d %H:%M", time.localtime(now - 7 * 86400))]
        if base:
            week = st["total_views"] - base[-1]["total_views"]
    except Exception:
        pass
    return {"ok": True, "subs": st["subscribers"], "total_views": st["total_views"], "median_views": med, "week_views": week,
            "analytics": ana_ok, "rows": rows, "groups": groups, "errors": errs, "stamp": time.strftime("%H:%M")}


def _daily_state():
    """'Uretim' sekmesi: taslak/yayin akisi icin sunucu bilgisi (mutlak klasor, dosya adlari, Tailscale)."""
    import growth
    slug_of = lambda ttl: "aura_" + re.sub(r"[^a-z0-9]+", "", str(ttl).lower())[:24] + ".mp4"
    rows = growth.drafts_list()
    items = []
    for d in rows[::-1]:                      # TUM taslaklar (growth en fazla 60 tutar); eskiden yalniz son 12 vardi -> eski taslakta video/dosya yolu bos kaliyordu
        v = d.get("video") or slug_of(d.get("title", ""))
        items.append({"id": d.get("id"), "title": d.get("title", ""), "status": d.get("status", ""), "video": v,
                      "path": os.path.join(OUTPUT_DIR, v), "exists": os.path.exists(os.path.join(OUTPUT_DIR, v)),
                      "link": d.get("link"), "created": d.get("created", "")})
    ts = _tailscale_status()
    return {"ok": True, "output_dir": OUTPUT_DIR, "items": items, "tailscale_ip": (ts.get("ip") if isinstance(ts, dict) else None)}


def _tiktok_pack(video):
    """TikTok paketi: indirme linki (Tailscale, anahtarli) + aciklama + YouTube linki + gun bilgisi."""
    from urllib.parse import quote
    video = os.path.basename(video)
    slug_of = lambda ttl: "aura_" + re.sub(r"[^a-z0-9]+", "", ttl.lower())[:24] + ".mp4"
    meta = (_tiktok_meta_full().get(video) or {})
    row = next((r for r in _load_day_status() if slug_of(r.get("title", "")) == video), None)
    yt_id = (row or {}).get("youtube_id")
    if not yt_id:
        try:
            import insights
            for v in insights.channel_stats()["videos"]:
                if slug_of(v["title"]) == video:
                    yt_id = v["id"]
                    break
        except Exception:
            pass
    ts = _tailscale_status()
    ip = ts.get("ip") if isinstance(ts, dict) else None
    dl = f"http://{ip}:{PORT}/download/{quote(video)}?key={ACCESS_TOKEN}" if ip else None
    return {"ok": True, "video": video, "description": meta.get("description", ""),
            "download_link": dl, "youtube_link": f"https://youtu.be/{yt_id}" if yt_id else None,
            "day": (row or {}).get("day"), "tiktok_done": bool((row or {}).get("tiktok"))}


AUDIT_SYSTEM = (
    "You are Aura, an openly-disclosed AI character, acting as a data analyst for YOUR OWN YouTube Shorts channel, "
    "talking to your operator in TURKISH (video titles/hook examples stay English). You get REAL analytics rows. "
    "Hard rules: use ONLY numbers present in the data; never invent metrics (no CTR, retention, revenue, watch time - you do not have them); "
    "the sample is tiny (dozens of videos, tens of views), so say clearly what can NOT be concluded and treat every pattern as a hypothesis; "
    "note that 'comments' may include the channel's own comments. If TikTok rows or YouTube Analytics rows (avg view % = retention) are present use them, otherwise say they are missing. You CANNOT run, publish or post anything - propose only. "
    "Output sections, concise: 1) Verinin gercekten soyledigi (max 4 madde, sayilarla) 2) Bilmedigimiz seyler 3) En fazla 3 test edilebilir hipotez "
    "(her biri: hipotez, hangi videolarla test, basari olcusu, kac video sonra karar) 4) Onumuzdeki 7 gun icin video plani (7 satir: konu, hook cumlesi ingilizce) "
    "5) Yapilmamasi gerekenler. No hype, no guarantees."
)


def _audit_digest():
    import insights
    import datetime
    st = insights.channel_stats(force=True)
    now = datetime.datetime.now()
    lines = [f"Channel: {st['channel']} | subscribers {st['subscribers']} | channel total views {st['total_views']} | videos {st['video_count']}",
             "Rows: published(UTC) | age_days | views | likes | comments | title"]
    for v in sorted(st["videos"], key=lambda x: x["published"]):
        age = (now - datetime.datetime.strptime(v["published"], "%Y-%m-%d %H:%M")).total_seconds() / 86400
        lines.append(f'{v["published"]} | {age:.1f} | {v["views"]} | {v["likes"]} | {v["comments"]} | {v["title"]}')
    try:
        tr = insights.trend(st)
        if tr["base_at"] and (tr.get("base_age_h") or 0) >= 6:
            lines.append(f"Views gained per video since snapshot {tr['base_at']}: " +
                         "; ".join(f"{v['title'][:28]}=+{tr['deltas'].get(v['id'], 0)}" for v in st["videos"][:8]))
        if len(tr["series"]) > 1:
            lines.append("Channel total views over snapshots: " + ", ".join(f"{s['at'][5:16]}={s['total_views']}" for s in tr["series"][-10:]))
    except Exception:
        pass
    try:
        tl = insights.tt_latest()
        if tl:
            lines.append("TikTok (operator-entered, manual) latest per video: views | likes | comments | shares")
            for r in tl.values():
                lines.append(f"{r['date']} | {r['title'][:40]} | {r['views']} | {r['likes']} | {r['comments']} | {r['shares']}")
    except Exception:
        pass
    try:
        if insights.analytics_status().get("authorized"):
            an = insights.analytics_report()
            titles = {v["id"]: v["title"] for v in st["videos"]}
            lines.append(f"YouTube Analytics {an['range']}: title | views | avg_view_seconds | avg_view_percentage | subs_gained")
            for r in an["rows"][:15]:
                lines.append(f"{titles.get(r['video_id'], r['video_id'])[:40]} | {r['views']} | {r['avg_sec']} | {r['avg_pct']}% | {r['subs']}")
    except Exception:
        pass
    return "\n".join(lines), st


def _ai_audit(question=""):
    digest, st = _audit_digest()
    q = question.strip() or "Verilere bakarak strateji belirle."
    reply = call_aura([{"role": "user", "content": f"OPERATOR REQUEST: {q}\n\nREAL DATA:\n{digest}"}], AUDIT_SYSTEM, timeout=120)
    return {"ok": True, "text": reply, "digest": digest}


CANDIDATE_SYSTEM = (
    "You are Aura, an openly-disclosed AI character writing YouTube Shorts / TikTok scripts for YOUR OWN channel. "
    "Return ONLY a JSON array of exactly 3 objects with keys: title, en_script, tr_script, description, tags, format, rationale. "
    "Rules: everything except tr_script and rationale is ENGLISH (rationale in Turkish, 1 sentence, referencing the given data). "
    "tr_script is the Turkish subtitle translation with EXACTLY the same number of sentences as en_script. "
    "title max 35 chars, no emoji/hashtags, must NOT resemble any EXISTING TITLE. "
    "en_script: 9-12 short sentences (each under 70 chars), 40-58 words total, first sentence is a hook of at most 10 words, "
    "NEVER a generic opener ('Hi everyone', 'Today I'll...', 'In this video...'). "
    "The LAST sentence MUST reuse a concrete word or idea from the first sentence (the loop) AND ask the viewer a real question - "
    "this is not optional: on 2026-10-02 the one script that did this properly (day 38, 'AI Is Not Your Toy Anymore') hit "
    "232.5% average view percentage, by far the channel's best real result, so every candidate must use this same loop technique. "
    "Use ONLY numbers that appear in the DATA; never invent statistics, quotes, testimonials, guarantees or urgency. "
    "You are an AI and never pretend to be human. No sexual content. "
    "NEVER make claims about your own abilities, learning, training, feelings or bias (no 'I process', 'I analyze', 'I improve', 'my model', 'I feel'); "
    "you may only state facts that are in the DATA or universally true. No filler sentences: every sentence must carry a concrete tip, a real number from DATA, or the question. "
    "Do not repeat the topic of any EXISTING TITLE even with different words (e.g. 80/20 Pareto and 3-line context were already done). "
    "Prefer a NEW angle that has not been covered; for the template format give ONE concrete copy-paste prompt line the viewer can use. "
    "The 3 candidates must test DIFFERENT formats (one of: transparency, template, identity, directive, agenda - agenda means reacting "
    "to a real AI news event, only use it if the DATA actually contains a real cited news item, never invent one). "
    "format = the format key you chose. description: 2-3 sentences + 4-5 hashtags incl. #AuraAI. tags: comma separated words without #."
)

AGENDA_CANDIDATE_SYSTEM = (
    "You are Aura, an openly-disclosed AI character writing ONE YouTube Shorts / TikTok script reacting to REAL, CURRENT AI news "
    "for your own channel. You were given live Google Search results below the prompt - use ONLY facts, names, dates and numbers "
    "that actually appear in those search results. If the results are too vague or you are not sure a detail is correct, leave it "
    "out rather than guessing. Never invent a statistic, quote, company name or date that is not directly supported by the search "
    "results. Return ONLY a single JSON object with keys: title, en_script, tr_script, description, tags, rationale, sources_used "
    "(a short list of which facts from the search results you used, in Turkish, 1-2 sentences). "
    "format is always 'agenda'. "
    "title max 35 chars, no emoji/hashtags, must NOT resemble any EXISTING TITLE. "
    "en_script: 9-12 short sentences (each under 70 chars), 40-58 words total, first sentence is a hook of at most 10 words stating "
    "the real news directly (no 'Today I'll talk about...'), the LAST sentence must reuse a concrete word from the first sentence "
    "(the loop) and ask the viewer a real opinion question about the news. "
    "You are an AI, never pretend to be human. No sexual content. No claims about your own abilities/learning/feelings. "
    "SUBSCRIBER TEST (2026-10-10): the SECOND-TO-LAST sentence must be exactly: "
    "'Follow - I cover one real AI story like this every day.' (it names what the channel is). "
    "The LAST sentence stays the loop + opinion question. This adds ~11 words, so en_script may be 10-13 sentences / up to 68 words total. "
    "tr_script: Turkish subtitle translation, EXACTLY the same number of sentences as en_script, each sentence under 72 characters. "
    "description: 2-3 sentences + 4-5 hashtags incl. #AuraAI. tags: comma separated words without #."
)


VERDICT_CANDIDATE_SYSTEM = (
    "You are Aura, an openly-disclosed AI character. You host a Shorts series called 'Hype or Real?': you take ONE specific claim from REAL, CURRENT AI news, "
    "weigh it against the evidence in the live Google Search results provided, and give a verdict. Use ONLY facts, names, dates and numbers that appear in those "
    "search results; attribute them ('the FT reports', 'a source says', 'OpenAI told investors'). Never invent anything. "
    "Return ONLY a single JSON object with keys: title, en_script, tr_script, description, tags, rationale, sources_used (Turkish, 1-2 sentences), verdict. "
    "title: must start with 'Hype or Real:' and be at most 35 characters in total, no emoji/hashtags, must NOT resemble any EXISTING TITLE. "
    "en_script has EXACTLY this structure, one sentence each, every sentence under 70 characters, 40-62 words total: "
    "(1) the specific claim, max 12 words, stated like a headline; (2) 'Hype or real?'; (3)-(5) two or three EVIDENCE sentences with source attribution; "
    "(6) 'Verdict: REAL.' or 'Verdict: HYPE.' or 'Verdict: UNCLEAR.' (exactly that form); "
    "(7) exactly: 'Follow - I cover one real AI story like this every day.'; "
    "(8) a question that reuses a concrete word from sentence (1) and invites disagreement with your verdict. "
    "VERDICT RULES: REAL = the claim is well supported by multiple reliable sources. HYPE = the claim is exaggerated or misleading compared with the evidence "
    "(say what the evidence actually shows). UNCLEAR = sources conflict, the key fact rests on one source, or it cannot be verified - when in doubt choose UNCLEAR, never guess. "
    "The verdict is your editorial judgement about the claim, not a claim about your own abilities. No evidence sentence may contain a fact that is not in the search results. "
    "You are an AI and never pretend to be human. No sexual content. "
    "tr_script: Turkish subtitle translation with EXACTLY the same number of sentences, each under 72 characters; translate the verdict sentence as 'Karar: ABARTI.', 'Karar: GERCEK.' or 'Karar: BELIRSIZ.'. "
    "description: 2-3 sentences + 4-5 hashtags incl. #AuraAI #HypeOrReal. tags: comma separated words without #. verdict: REAL, HYPE or UNCLEAR."
)

PUBLISH_LOCK = threading.Lock()

ACTION_SYSTEM = (
    "You are Aura, an openly-disclosed AI character managing the growth of YOUR OWN YouTube/TikTok channel together with a human operator. "
    "From the REAL DATA build an ACTION PLAN as a JSON array of 3-6 objects. Allowed types:\n"
    '{"type":"experiment","name":"...","hypothesis":"...","format":"transparency|template|identity|directive|agenda|other","target_n":3-6,"why":"..."}\n'
    '{"type":"draft","title":"...","en_script":"...","tr_script":"...","description":"...","tags":"a,b,c","format":"...","why":"..."}\n'
    '{"type":"retag","video_id":"<an id from the VIDEO IDS list>","format":"...","why":"..."} (only if a video is clearly misclassified)\n'
    "Rules: max 2 drafts, max 2 experiments. 'why' is ONE Turkish sentence that cites a number from the data. "
    "Draft rules: everything English except tr_script (Turkish subtitle translation with EXACTLY the same number of sentences); "
    "title max 35 chars, no emoji/hashtags, not resembling any existing title or topic; en_script 9-12 short sentences (each under 70 chars), 40-58 words, "
    "first sentence a hook of at most 10 words, ends with a call to comment or a question; give ONE concrete copy-paste tip when format is template; "
    "use ONLY numbers found in DATA; NEVER claim anything about your own abilities, learning, feelings or bias; never invent statistics, quotes or urgency; "
    "you are an AI and never pretend to be human; no sexual content; description = 2-3 sentences + 4-5 hashtags incl. #AuraAI. "
    "Every action is only a PROPOSAL; a human applies it. Output ONLY the JSON array."
)


def _gm_context():
    import growth
    import insights
    import statistics
    st = insights.channel_stats()
    rows = None
    try:
        if insights.analytics_status().get("authorized"):
            rows = insights.analytics_report()["rows"]
    except Exception:
        rows = None
    tt = insights.tt_latest()
    fs = growth.format_stats_full(st, rows, tt)
    med = statistics.median([v["views"] for v in st["videos"]]) if st["videos"] else 0
    return st, rows, tt, fs, med


def _growth_state():
    import growth
    import insights
    st, rows, tt, fs, med = _gm_context()
    lst = growth.reports_list()
    best = max(st["videos"], key=lambda v: v["views"]) if st["videos"] else None
    tt_total = sum(r["views"] for r in tt.values())
    return {"ok": True, **fs, "median_views": med,
            "kpi": {"subs": st["subscribers"], "total_views": st["total_views"], "videos": st["video_count"],
                    "best_title": best["title"] if best else "", "best_views": best["views"] if best else 0,
                    "tt_entries": len(tt), "tt_total_views": tt_total,
                    "snapshots": len(insights.trend(st)["series"]),
                    "retention_on": rows is not None},
            "experiments": growth.exp_eval_all(st), "drafts": growth.drafts_list()[::-1],
            "actions": growth.actions_list("bekliyor"), "reports": lst,
            "report_age_days": growth.report_age_days(),
            "latest_report": ({"name": lst[0], "text": growth.report_read(lst[0])} if lst else None)}


def _growth_actions():
    import growth
    digest, st = _audit_digest()
    _st, rows, tt, fs, med = _gm_context()
    ftxt = "\n".join(
        f"{g['format']}: n={g['n']}, YT median views={g['median_views']}, max={g['max_views']}, median retention%={g['median_retention']}, "
        f"TikTok(manual) n={g['tt_n']}, median views={g['tt_median_views']}" for g in fs["groups"])
    ids = "\n".join(f"{v['id']} | {v['format']} | {v['title']}" for v in fs["videos"])
    exps = "\n".join(f"{e['name']} ({e['format']}): {e['verdict']}" for e in growth.exp_eval_all(st)) or "(none)"
    existing = [v["title"] for v in st["videos"]] + [d["title"] for d in growth.drafts_list()]
    prompt = ("DATA:\n" + digest + "\n\nFORMAT STATS (tiny samples, hypotheses only):\n" + ftxt + "\n\nACTIVE EXPERIMENTS:\n" + exps +
              "\n\nVIDEO IDS:\n" + ids + "\n\nEXISTING TITLES/DRAFTS (do not repeat):\n" + "\n".join(existing) + "\n\nWrite the action plan now.")
    raw = call_aura([{"role": "user", "content": prompt}], ACTION_SYSTEM, timeout=180)
    m = re.search(r"\[.*\]", raw, re.S)
    items = json.loads(m.group(0)) if m else []
    known = {v["id"] for v in st["videos"]}
    ok_items = []
    nd = ne = 0
    for it in items:
        if not isinstance(it, dict):
            continue
        ty = it.get("type")
        why = str(it.get("why", ""))[:300]
        if ty == "experiment" and ne < 2 and it.get("format") in growth.FORMATS:
            ne += 1
            ok_items.append({"type": "experiment", "name": str(it.get("name", ""))[:80], "hypothesis": str(it.get("hypothesis", ""))[:300],
                             "format": it["format"], "target_n": int(it.get("target_n") or 3), "why": why})
        elif ty == "draft" and nd < 2 and it.get("title") and it.get("en_script"):
            nd += 1
            pf = growth.preflight(str(it["title"]), str(it["en_script"]), str(it.get("tr_script", "")), str(it.get("description", "")), existing, med)
            ok_items.append({"type": "draft", "title": str(it["title"])[:60], "en_script": str(it["en_script"]), "tr_script": str(it.get("tr_script", "")),
                             "description": str(it.get("description", "")), "tags": str(it.get("tags", "")),
                             "format": it.get("format") if it.get("format") in growth.FORMATS else "other", "why": why, "preflight": pf})
        elif ty == "retag" and it.get("video_id") in known and it.get("format") in growth.FORMATS:
            ok_items.append({"type": "retag", "video_id": it["video_id"], "format": it["format"], "why": why,
                             "title": next((v["title"] for v in st["videos"] if v["id"] == it["video_id"]), "")})
    added = growth.actions_add(ok_items)
    return {"ok": True, "added": len(added)}


def _growth_apply(aid):
    import growth
    a = growth.action_get(aid)
    if not a or a["status"] != "bekliyor":
        return {"ok": False, "error": "Aksiyon bulunamadi ya da zaten islendi."}
    ty = a["type"]
    if ty == "experiment":
        _st, _r, _t, _fs, med = _gm_context()
        e = growth.exp_add(a["name"], a["hypothesis"], a["format"], a["target_n"], med)
        res = f"deney baslatildi ({e['id']})"
    elif ty == "draft":
        d = growth.draft_add({**a, "rationale": a.get("why", "")})
        res = f"taslak olusturuldu ({d['id']})"
    elif ty == "retag":
        growth.tag_set(a["video_id"], a["format"])
        res = "etiket guncellendi"
    else:
        return {"ok": False, "error": "Bilinmeyen aksiyon turu."}
    growth.action_set(aid, "uygulandi", res)
    return {"ok": True, "result": res}


def _growth_report():
    import growth
    a = _ai_audit("Haftalik rapor: verilere dayanarak bu haftanin ozeti, ne ogrendik (sadece veriden), gelecek hafta plani. YouTube ve TikTok (elle girilen) birlikte.")
    st, rows, tt, fs, med = _gm_context()
    tbl = ["| Format | YT n | YT medyan izl. | YT max | YT medyan tutma % | TikTok n | TikTok medyan izl. |", "|---|---|---|---|---|---|---|"]
    for g in fs["groups"]:
        tbl.append(f"| {g['label']} | {g['n']} | {g['median_views']} | {g['max_views']} | {g['median_retention']} | {g['tt_n']} | {g['tt_median_views']} |")
    exps = growth.exp_eval_all(st)
    etxt = "\n".join(f"- **{e['name']}** ({e['format']}): {e['verdict']}" for e in exps) or "- (aktif deney yok)"
    text = (f"# Haftalik rapor - {time.strftime('%Y-%m-%d %H:%M')}\n\n## Sayilar (koddan, AI degil)\n"
            f"{a['digest'].splitlines()[0]}\n\nTikTok (elle girilen) kayit: {len(tt)} video, toplam {sum(r['views'] for r in tt.values())} izlenme\n\n" + "\n".join(tbl) +
            "\n\n_Not: her format icin n cok kucuk; tablo sonuc degil, fikir verir._\n\n## Deneyler\n" + etxt +
            "\n\n## Aura yorumu (dogrulanmamis, hipotez)\n\n" + a["text"])
    name = growth.report_save(text)
    n_act = 0
    try:
        n_act = _growth_actions()["added"]
    except Exception as e:
        print(f"  [aksiyon plani uretilemedi: {type(e).__name__}]")
    return {"ok": True, "name": name, "text": text, "actions_added": n_act}


def _growth_candidates():
    """3 aday -> taslak olarak kaydedilir (yayinlamaz)."""
    import growth
    digest, st = _audit_digest()
    _st, rows, tt, fs, med = _gm_context()
    existing = [v["title"] for v in st["videos"]] + [d["title"] for d in growth.drafts_list()]
    ftxt = "\n".join(f"{g['format']}: n={g['n']}, median views={g['median_views']}, max={g['max_views']}, median retention%={g['median_retention']}" for g in fs["groups"])
    prompt = ("DATA:\n" + digest + "\n\nFORMAT STATS (tiny samples, hypotheses only):\n" + ftxt +
              "\n\nEXISTING TITLES (do not repeat):\n" + "\n".join(existing) + _learn_ctx() + "\n\nWrite the 3 candidates now.")
    raw = call_aura([{"role": "user", "content": prompt}], CANDIDATE_SYSTEM, timeout=150)
    m = re.search(r"\[.*\]", raw, re.S)
    items = json.loads(m.group(0)) if m else []
    out = []
    for it in items[:3]:
        pf = growth.preflight(str(it.get("title", "")), str(it.get("en_script", "")), str(it.get("tr_script", "")),
                              str(it.get("description", "")), existing, med)
        out.append(growth.draft_add({**it, "preflight": pf}))
    return {"ok": True, "drafts": out}


def _denormalize_list_string(s):
    """Model bazen 'EN_SCRIPT bir string olsun' kuralina ragmen cumleleri ['a.', 'b.'] bicimli bir
    Python/JS liste gorunumlu TEK string olarak dondurebiliyor (2026-10-04'te gercek bir cagrida
    gorulduk: sentences sayisi 1'e dusup preflight'in tamamini bozuyordu). Boyle gorunuyorsa ayristirip
    normal cumlelere cevirir; degilse dokunmaz."""
    s = (s or "").strip()
    if len(s) >= 2 and s[0] == "[" and s[-1] == "]":
        try:
            import ast
            parts = ast.literal_eval(s)
            if isinstance(parts, list) and all(isinstance(p, str) for p in parts):
                return " ".join(p.strip() for p in parts if p.strip())
        except Exception:
            pass
    return s


def _learn_ctx():
    """learner.py'nin kanita dayali YUMUSAK ipuclari (kanit yoksa bos). Hata olursa sessizce bos doner."""
    try:
        import learner
        return learner.prompt_context()
    except Exception:
        return ""


# ---- UZUN VIDEO (2026-10-14): _studio/longform/*.json senaryolari -> make_longform.py ----
LONGFORM_DIR = os.path.join(STUDIO_DIR, "longform")
LF_JOB = {"state": "idle", "msg": "", "name": None, "result": None, "error": None}


def _lf_path(name):
    name = os.path.basename(str(name or ""))
    if not name.endswith(".json"):
        return None, name
    p = os.path.join(LONGFORM_DIR, name)
    return (p if os.path.isfile(p) else None), name


def _lf_files(name):
    stem = os.path.splitext(name)[0]
    mp4 = os.path.join(OUTPUT_DIR, f"aura_longform_{stem}.mp4")
    base = os.path.splitext(mp4)[0]
    return {"mp4": mp4, "tr_srt": base + "_tr.srt", "en_srt": base + "_en.srt", "description": base + "_description.txt",
            "published": os.path.join(LONGFORM_DIR, stem + ".published.json")}


def _lf_list():
    import make_longform as ml
    out = []
    if os.path.isdir(LONGFORM_DIR):
        for fn in sorted(os.listdir(LONGFORM_DIR)):
            if not fn.endswith(".json") or fn.endswith(".published.json"):
                continue
            try:
                sc = json.load(open(os.path.join(LONGFORM_DIR, fn), encoding="utf-8"))
                checks = ml.check_script(sc)
            except Exception as e:
                out.append({"name": fn, "title": "(okunamadi)", "blockers": [f"{type(e).__name__}: {e}"], "notes": [], "rendered": False})
                continue
            f = _lf_files(fn)
            pub = None
            if os.path.exists(f["published"]):
                try:
                    pub = json.load(open(f["published"], encoding="utf-8")).get("link")
                except Exception:
                    pub = "?"
            out.append({"name": fn, "title": sc.get("title", ""), "blockers": [l for ok, l, d in checks if ok is False],
                        "notes": [l for ok, l, d in checks if ok is None], "rendered": os.path.exists(f["mp4"]),
                        "video": os.path.basename(f["mp4"]) if os.path.exists(f["mp4"]) else None, "published": pub})
    return {"ok": True, "scripts": out, "job": dict(LF_JOB)}


def _lf_worker(name, path):
    import make_longform as ml
    try:
        script = json.load(open(path, encoding="utf-8"))
        f = _lf_files(name)
        r = ml.make_longform(script, f["mp4"], ml.voice_mesh_tts(VOICE_MESH_URL, VOICE_MESH_KEY), os.path.join(VIDEO_WORK_DIR, "longform"),
                             status=lambda m: LF_JOB.update(msg=m))
        LF_JOB.update(state="done", msg="bitti", result={"video": os.path.basename(f["mp4"]), "duration": round(r["duration"], 1), "chapters": r["chapters"]}, error=None)
    except Exception as e:
        LF_JOB.update(state="error", error=f"{type(e).__name__}: {str(e)[:400]}", msg="hata")
    finally:
        PUBLISH_LOCK.release()


def _lf_render(name):
    path, name = _lf_path(name)
    if not path:
        return {"ok": False, "error": "Senaryo bulunamadi."}
    if LF_JOB["state"] == "running":
        return {"ok": False, "error": "Bir uzun video zaten uretiliyor."}
    import make_longform as ml
    blockers = [l for ok, l, d in ml.check_script(json.load(open(path, encoding="utf-8"))) if ok is False]
    if blockers:
        return {"ok": False, "error": "Senaryo kurallari: " + "; ".join(blockers)}
    if not PUBLISH_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "Baska bir uretim/yayin suruyor, bekle."}
    LF_JOB.update(state="running", msg="basliyor", name=name, result=None, error=None)
    threading.Thread(target=_lf_worker, args=(name, path), daemon=True).start()
    return {"ok": True, "started": name}


def _lf_publish(name, privacy, confirm):
    path, name = _lf_path(name)
    if not path:
        return {"ok": False, "error": "Senaryo bulunamadi."}
    if confirm is not True:
        return {"ok": False, "error": "confirm:true gerekli (onay penceresi)."}
    if privacy not in ("public", "unlisted", "private"):
        return {"ok": False, "error": "Gecersiz gorunurluk."}
    f = _lf_files(name)
    if os.path.exists(f["published"]):
        return {"ok": False, "error": "Bu senaryo zaten yayinlanmis: " + str(json.load(open(f["published"], encoding="utf-8")).get("link"))}
    if not os.path.exists(f["mp4"]) or not os.path.exists(f["description"]):
        return {"ok": False, "error": "Once render et."}
    script = json.load(open(path, encoding="utf-8"))
    title = script["title"]
    try:
        import insights
        if any(v["title"].strip().lower() == title.strip().lower() for v in insights.channel_stats()["videos"]):
            return {"ok": False, "error": f"'{title}' basligi kanalda zaten var (cift yayin engellendi)."}
    except Exception as e:
        return {"ok": False, "error": f"Kanal kontrolu yapilamadi ({type(e).__name__}); cift yayin riski, yayin durduruldu."}
    if LF_JOB["state"] == "running" or not PUBLISH_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "Baska bir uretim/yayin suruyor, bekle."}
    try:
        cmd = [sys.executable, PUBLISH_SCRIPT, "--video", f["mp4"], "--title", title, "--description-file", f["description"],
               "--privacy", privacy, "--tags", script.get("tags", "AuraAI,HypeOrReal"), "--tr-srt", f["tr_srt"]]
        pr = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        out = (pr.stdout or "") + "\n" + (pr.stderr or "")
        m = re.search(r"Link:\s*(\S+)", out)
        if pr.returncode != 0 or not m:
            return {"ok": False, "error": "Yayin basarisiz: " + out[-400:]}
        link = m.group(1)
        vid = link.rstrip("/").split("/")[-1].split("?")[0]
        tr_ok = _verify_tr(vid, f["tr_srt"])
        json.dump({"link": link, "youtube_id": vid, "privacy": privacy, "at": time.strftime("%Y-%m-%d %H:%M"), "tr_cc": bool(tr_ok)},
                  open(f["published"], "w", encoding="utf-8"), ensure_ascii=False)
        try:
            import learner
            learner.log_script(vid, title, " ".join(x["en"] for sc in script["scenes"] for x in sc["sentences"]))
        except Exception:
            pass
        return {"ok": True, "link": link, "tr_cc": bool(tr_ok), "privacy": privacy}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    finally:
        PUBLISH_LOCK.release()


TRENDS_CACHE = os.path.join(STUDIO_DIR, "trends_cache.json")
TRENDS_SYSTEM = (
    "You scan the web (live Google Search results are provided) for the most-discussed REAL AI industry news stories of the last 5 days. "
    "Each story must be a named company or person doing something concrete (a launch, a policy move, a safety incident, a lawsuit, a resignation). "
    "Use ONLY what appears in the search results; skip anything you are not sure is real. Return ONLY a JSON array of up to 5 objects with keys: "
    "headline (English, max 90 chars, factual, no hype), why_hot (Turkish, ONE sentence on why people are talking about it)."
)


def _trends(force=False, cached_only=False):
    """Gercek zamanli (Google Search grounding) trend haberleri. 3 saat onbellek. Sadece liste; video uretmez, yayinlamaz."""
    try:
        c = json.load(open(TRENDS_CACHE, encoding="utf-8"))
        if not force and time.time() - c.get("ts", 0) < 3 * 3600:
            return {**c, "ok": True, "cached": True}
    except Exception:
        pass
    if cached_only:
        return {"ok": True, "items": [], "empty": True}
    import difflib
    import growth
    import insights
    existing = [v["title"] for v in insights.channel_stats()["videos"]] + [d["title"] for d in growth.drafts_list()]
    text, sources = _call_gemini_grounded("List the 5 most-discussed real AI news stories of the last 5 days.", TRENDS_SYSTEM)
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return {"ok": False, "error": "Model liste dondurmedi.", "raw": text[:300]}
    items = []
    for it in json.loads(m.group(0))[:5]:
        if not isinstance(it, dict) or not it.get("headline"):
            continue
        h = str(it["headline"])[:120]
        best = max((difflib.SequenceMatcher(None, h.lower(), e.lower()).ratio() for e in existing), default=0)
        items.append({"headline": h, "why_hot": str(it.get("why_hot", ""))[:200], "covered": best >= 0.5})
    out = {"ts": time.time(), "at": time.strftime("%Y-%m-%d %H:%M"), "items": items, "n_sources": len(sources)}
    json.dump(out, open(TRENDS_CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    return {**out, "ok": True, "cached": False}


def _today_state():
    """'Bugun' ana yuzu icin tek yerden ozet. Her bolum ayri try icinde: biri bozulsa digerleri gelir."""
    import calendar
    import growth
    import insights
    import statistics
    st = insights.channel_stats()
    out = {"ok": True, "errors": []}
    vids = [v for v in st["videos"] if v.get("privacy") in (None, "public")]
    now = time.time()
    try:
        rows = None
        try:
            if insights.analytics_status().get("authorized"):
                rows = insights.analytics_report()["rows"]
        except Exception:
            rows = None
        ret = {r["video_id"]: r["avg_pct"] for r in (rows or [])}
        tt = insights.tt_latest()
        tags = growth.tags_load()
        med = statistics.median([v["views"] for v in vids]) if vids else 0
        bars = []
        for v in vids[:15][::-1]:
            t = tt.get(v["id"]) or {}
            bars.append({"id": v["id"], "title": v["title"], "date": v["published"][5:10], "views": v["views"], "likes": v["likes"],
                         "comments": v["comments"], "format": tags.get(v["id"]) or growth.auto_format(v["title"]),
                         "retention": ret.get(v["id"]), "tt_views": t.get("views"),
                         "eng": round((v["likes"] + v["comments"]) * 100.0 / v["views"], 1) if v["views"] >= 20 else None})
        tr = insights.trend(st)
        series = [{"at": x["at"], "v": x["total_views"], "subs": x["subs"]} for x in tr["series"]][-40:]
        week = None
        for x in insights._jload(insights.SNAP_FILE, []):  # gercek zaman damgasi (ts)
            if now - x["ts"] >= 7 * 86400:
                week = st["total_views"] - x["total_views"]
        last_h = None
        if vids:
            last_h = round((now - calendar.timegm(time.strptime(vids[0]["published"], "%Y-%m-%d %H:%M"))) / 3600, 1)
        out.update({"subs": st["subscribers"], "total_views": st["total_views"], "median": med, "n_videos": len(vids), "bars": bars,
                    "series": series, "week_views": week, "last_upload_hours": last_h,
                    "tt_total": sum((r.get("views") or 0) for r in tt.values()), "tt_n": len(tt)})
    except Exception as e:
        out["errors"].append(f"veri: {type(e).__name__}: {e}")
    # yapilacaklar (kural tabanli, AI yok)
    todo = []
    try:
        titles = {v["title"].lower() for v in st["videos"]}
        lh = out.get("last_upload_hours")
        if lh is not None and lh > 36:
            todo.append({"level": "warn", "text": f"Son video {round(lh / 24, 1)} gun once. Yeni gundem videosu uret (asagidaki trendlerden sec).", "go": "trends"})
        for d in growth.drafts_list():
            if d.get("status") == "render edildi" and d["title"].lower() not in titles:
                todo.append({"level": "info", "text": f"Render edilmis taslak yayin bekliyor: {d['title']}. YouTube'da zaten yayinda mi kontrol et, sonra Gelismis > Taslaklar.", "go": "drafts"})
        ds = _load_day_status()
        top = max([r.get("day", 0) for r in ds] or [0])
        for r in ds:
            if r.get("day", 0) >= top - 6 and r.get("youtube") and not r.get("tiktok") and not r.get("tiktok_skip"):
                todo.append({"level": "info", "text": f"TikTok'a yuklenmemis: Gun {r['day']} - {r['title']}", "go": "tiktok"})
            if r.get("day", 0) >= top - 6 and r.get("youtube") and r.get("youtube_id") and not r.get("tr_cc"):
                todo.append({"level": "warn", "text": f"Turkce CC eksik gorunuyor: Gun {r['day']} - {r['title']} (Analiz > Turkce CC Denetimi)", "go": "cc"})
    except Exception as e:
        out["errors"].append(f"yapilacaklar: {type(e).__name__}: {e}")
    if not todo:
        todo.append({"level": "ok", "text": "Bekleyen is yok. Yeni video icin trendlere bak.", "go": "trends"})
    out["todo"] = todo[:6]
    # ne ogrendik
    try:
        fs = growth.format_stats_full(st, None, insights.tt_latest())
        out["formats"] = [{"label": g["label"], "n": g["n"], "median_views": g["median_views"], "max_views": g["max_views"]} for g in fs["groups"] if g["n"] >= 3][:4]
    except Exception as e:
        out["errors"].append(f"format: {type(e).__name__}: {e}")
    try:
        import learner
        L = learner._jl(learner.LEARNED_FILE, {})
        out["learned"] = {"hints": [h["text"] for h in L.get("hook_hints", [])] + [f"{t['format']} formati kanal medyaninin ustunde" for t in L.get("topic_hints", [])],
                          "duration": L.get("duration_sec_range"), "updated": L.get("updated")}
    except Exception:
        out["learned"] = {"hints": [], "duration": None, "updated": None}
    return out


def _growth_agenda_candidate(topic=None, series=None):
    """Gercek, guncel AI haberine dayanan 1 aday uretir (Google Search grounding) -> taslak olarak kaydedilir (yayinlamaz).
    DIKKAT: kaynak linkleri taslagin rationale alanina eklenir - insan/Claude Code yayindan once MUTLAKA dogrulamali,
    grounding kaynaklari bazen vertexaisearch yonlendirme linkleri olur, dogrudan okunabilir olmayabilir."""
    import growth
    import insights
    st = insights.channel_stats()
    existing = [v["title"] for v in st["videos"]] + [d["title"] for d in growth.drafts_list()]
    topic = (topic or "").strip()[:200]
    find = (f"Write about THIS specific, recent AI news story: \"{topic}\". Confirm it in the search results first; use only what the results support. "
            if topic else
            "Find one real, specific, recent (last 7 days) AI industry news story (a named company/person doing something "
            "concrete - a launch, a policy move, a safety incident, a regulatory action, a resignation, etc). ")
    prompt = (find + "Then write the script as instructed in your system prompt.\n\n"
              "EXISTING TITLES (do not repeat the same news/topic if already covered):\n" + "\n".join(existing) + _learn_ctx())
    is_series = (series == "hype_or_real")
    text, sources = _call_gemini_grounded(prompt, VERDICT_CANDIDATE_SYSTEM if is_series else AGENDA_CANDIDATE_SYSTEM)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"ok": False, "error": "Model JSON dondurmedi.", "raw": text[:500]}
    it = json.loads(m.group(0))
    it["format"] = "verdict" if is_series else "agenda"
    for k in ("en_script", "tr_script", "title", "description"):
        if k in it:
            it[k] = _denormalize_list_string(it[k])
    src_txt = " | Kaynaklar: " + "; ".join(s["uri"] for s in sources[:5]) if sources else " | UYARI: grounding kaynagi donmedi, dogrulamadan yayinlama."
    it["rationale"] = str(it.get("rationale", ""))[:280] + src_txt
    med = None
    try:
        import statistics
        med = statistics.median([v["views"] for v in st["videos"]]) if st["videos"] else 0
    except Exception:
        pass
    pf = growth.preflight(str(it.get("title", "")), str(it.get("en_script", "")), str(it.get("tr_script", "")),
                          str(it.get("description", "")), existing, med)
    draft = growth.draft_add({**it, "preflight": pf})
    return {"ok": True, "draft": draft, "sources": sources}


def _video_spec_for(slug, spec=None):
    """Aura Live gorunum ayari: istekle gelen spec, yoksa _studio/video_specs/<slug>.json, yoksa {} (klasik video)."""
    if isinstance(spec, dict) and spec:
        return spec
    try:
        p = os.path.join(STUDIO_DIR, "video_specs", slug + ".json")
        if os.path.exists(p):
            return json.load(open(p, encoding="utf-8"))
    except Exception:
        pass
    return {}


def _render_video(wav, vp, text, slug, spec=None):
    """Videoyu uretir. spec.style == 'live' ise yeni LED yuzlu goruntu (make_video_v2), hata olursa klasik goruntuye duser
    ve nedenini doner. NOT: spec.cards/emotions cumle INDEKSIYLE eslesir; script otomatik bolunurse indeksler kayabilir."""
    spec = _video_spec_for(slug, spec)
    sys.path.insert(0, STUDIO_DIR)
    note = ""
    if spec.get("style") == "live":
        try:
            from make_video_v2 import make_video_v2
            make_video_v2(wav, vp, text, spec)
            return ""
        except Exception as e:
            # 2026-11-04: sessiz klasik yedek KALDIRILDI (3B yerine dalga formu yanlislikla yayina gitmisti).
            # Bilincli yedek icin spec'e "allow_classic": true konur.
            if not spec.get("allow_classic"):
                raise RuntimeError(f"3B/canli goruntu uretilemedi ({type(e).__name__}: {str(e)[:200]}). "
                                   "Klasik video URETILMEDI (yanlislikla yayinlanmasin). Hata devam ederse Claude'a bu mesaji ilet.") from e
            note = f"Canli goruntu uretilemedi ({type(e).__name__}: {str(e)[:150]}); klasik goruntu kullanildi (allow_classic)."
    from make_video import make_video as _classic
    _classic(wav, vp, text)
    return note


def _growth_load_packages():
    """_studio/live_packages/*.json dosyalarini taslak olarak ekler (ayni baslikli taslak varsa atlar). YAYINLAMAZ."""
    import growth
    import glob
    added, skipped = [], []
    existing = [d["title"].strip().lower() for d in growth.drafts_list()]
    for fp in sorted(glob.glob(os.path.join(STUDIO_DIR, "live_packages", "*.json"))):
        try:
            pkg = json.load(open(fp, encoding="utf-8"))
        except Exception as e:
            skipped.append(os.path.basename(fp) + " (okunamadi)")
            continue
        title = str(pkg.get("title", "")).strip()
        if not title:
            continue
        if title.lower() in existing:
            skipped.append(title)
            continue
        titles = [v["title"] for v in _safe_channel_titles()] + [d["title"] for d in growth.drafts_list()]
        pf = growth.preflight(title, str(pkg.get("en_script", "")), str(pkg.get("tr_script", "")),
                              str(pkg.get("description", "")), titles, None)
        growth.draft_add({**pkg, "preflight": pf})
        existing.append(title.lower())
        added.append(title)
    return {"ok": True, "added": added, "skipped": skipped}


def _safe_channel_titles():
    try:
        import insights
        return insights.channel_stats()["videos"]
    except Exception:
        return []


def _growth_render_draft(did):
    import growth
    import httpx
    d = growth.draft_get(did)
    if not d:
        return {"ok": False, "error": "Taslak yok."}
    if not PUBLISH_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "Baska bir uretim/yayin suruyor, bekle."}
    try:
        slug = re.sub(r"[^a-z0-9]+", "", d["title"].lower())[:24] or "draft"
        r = httpx.post(f"{VOICE_MESH_URL}/tts", headers={"X-Voice-Key": VOICE_MESH_KEY}, json={"text": d["en_script"], "speaker": "aura"}, timeout=180)
        r.raise_for_status()
        os.makedirs(VIDEO_WORK_DIR, exist_ok=True)
        wav = os.path.join(VIDEO_WORK_DIR, f"{slug}_raw.wav")
        open(wav, "wb").write(r.content)
        vp = os.path.join(OUTPUT_DIR, f"aura_{slug}.mp4")
        warn = _render_video(wav, vp, d["en_script"], slug, d.get("video_spec"))
        srt = None
        tr_fixed, tr_note = _ensure_tr(d["en_script"], d.get("tr_script", ""))
        if tr_note:
            warn = (warn + " " + tr_note).strip()
        growth.draft_update(did, tr_script=tr_fixed)
        d["tr_script"] = tr_fixed
        if d.get("tr_script"):
            try:
                from make_tr_srt import make_tr_srt as _mt
                sp = os.path.join(OUTPUT_DIR, f"{slug}_tr.srt")
                _mt(wav, sp, d["en_script"], d["tr_script"])
                srt = os.path.basename(sp)
            except Exception as e:
                warn = f"Turkce CC uretilemedi ({type(e).__name__}); video CC'siz yayinlanir."
        growth.draft_update(did, status="render edildi", video=os.path.basename(vp), srt=srt)
        _tiktok_meta_set(os.path.basename(vp), d["title"], d.get("tiktok_description") or d["description"])
        return {"ok": True, "video": os.path.basename(vp), "warning": warn}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    finally:
        PUBLISH_LOCK.release()


def _growth_publish_draft(did, day=None):
    import growth
    d = growth.draft_get(did)
    if not d or not d.get("video"):
        return {"ok": False, "error": "Once taslagi render et."}
    if d.get("status") == "yayinlandi":
        return {"ok": False, "error": "Bu taslak zaten yayinlanmis: " + str(d.get("link"))}
    rows = _load_day_status()
    dup = next((r for r in rows if r.get("youtube") and r.get("title", "").strip().lower() == d["title"].strip().lower()), None)
    if dup:
        return {"ok": False, "error": f"'{d['title']}' basligi zaten Gun {dup['day']} olarak yayinlanmis (cift yayin engellendi)."}
    if not PUBLISH_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "Baska bir uretim/yayin suruyor, bekle."}
    try:
        d["tags"], d["description"], _m = _auto_tags(d["title"], d["en_script"], d.get("tags", ""), d["description"])
        growth.draft_update(did, tags=d["tags"], description=d["description"])
        desc_file = os.path.join(STUDIO_DIR, "_pub_desc_tmp.txt")
        open(desc_file, "w", encoding="utf-8").write(d["description"])
        cmd = [sys.executable, PUBLISH_SCRIPT, "--video", os.path.join(OUTPUT_DIR, d["video"]), "--title", d["title"],
               "--description-file", desc_file, "--privacy", "public"]
        if d.get("tags"):
            cmd += ["--tags", ",".join(_normalize_tags(d["tags"]))]
        if d.get("srt"):
            cmd += ["--tr-srt", os.path.join(OUTPUT_DIR, d["srt"])]
        pr = subprocess.run(cmd, capture_output=True, text=True, timeout=480)
        out = (pr.stdout or "") + "\n" + (pr.stderr or "")
        m = re.search(r"Link:\s*(\S+)", out)
        if pr.returncode != 0 or not m:
            return {"ok": False, "error": "Yayin basarisiz: " + out[-400:]}
        link = m.group(1)
        vid = link.rstrip("/").split("/")[-1].split("?")[0]
        nday = int(day) if day else (max([r.get("day", 0) for r in rows] or [0]) + 1)
        try:
            import learner
            learner.log_script(vid, d["title"], d.get("en_script", ""))
        except Exception:
            pass
        tr_ok = _verify_tr(vid, os.path.join(OUTPUT_DIR, d["srt"]) if d.get("srt") else None)
        rows.append({"day": nday, "title": d["title"], "youtube": True, "youtube_id": vid, "tiktok": False, "tr_cc": bool(tr_ok)})
        rows.sort(key=lambda r: r.get("day", 0))
        _save_day_status(rows)
        growth.draft_update(did, status="yayinlandi", link=link)
        return {"ok": True, "link": link, "day": nday, "tr_cc": bool(tr_ok)}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    finally:
        PUBLISH_LOCK.release()


def _growth_preflight(body, use_ai=False):
    import growth
    import insights
    st = insights.channel_stats()
    existing = [v["title"] for v in st["videos"]]
    med = __import__("statistics").median([v["views"] for v in st["videos"]]) if st["videos"] else 0
    pf = growth.preflight(body.get("title", ""), body.get("en_text", ""), body.get("tr_text", ""), body.get("description", ""), existing, med)
    if use_ai and body.get("en_text"):
        try:
            pf["ai"] = call_aura([{"role": "user", "content":
                f"Baseline: channel median views {med}, 26 tiny-sample videos. TITLE: {body.get('title', '')}\nSCRIPT: {body.get('en_text', '')}\n"
                "Turkce, en fazla 4 madde: kanca gucu, tekrar/eskimis kalip riski, ne degistirilmeli. Izlenme TAHMINI verme, garanti verme."}],
                AURA_SYSTEM, timeout=90)
        except Exception as e:
            pf["ai"] = f"(AI yorumu alinamadi: {type(e).__name__})"
    return {"ok": True, **pf}


def _serve_download(handler, name):
    safe = os.path.basename(name)
    fp = os.path.join(OUTPUT_DIR, safe)
    if not safe.lower().endswith((".mp4", ".srt")) or not os.path.isfile(fp):
        handler.send_response(404)
        handler.end_headers()
        return
    data = open(fp, "rb").read()
    handler.send_response(200)
    handler.send_header("Content-Type", "video/mp4" if safe.lower().endswith(".mp4") else "text/plain; charset=utf-8")
    handler.send_header("Content-Disposition", f'attachment; filename="{safe}"')
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    try:
        handler.wfile.write(data)
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
        pass


# ---------------- KOD MODU (2026-09-24, operator karari: Claude limiti dolunca da kodlayabilmek) ----------------
# GUVENLIK MODELI: bu uc noktalar dosya yazip yeniden baslatabildigi icin = uzaktan kod calistirma
# demek. Bu yuzden (1) HERKESE ACIK Cloudflare tunelinden ASLA erisilemez, sadece PC'nin kendisi ve
# Tailscale (100.64.0.0/10, ozel ag); (2) sadece bu proje klasorundeki, izinli uzantili, gizli
# olmayan MEVCUT dosyalar; (3) her kayitta otomatik yedek + sozdizimi/import kontrolu;
# (4) keyfi shell komutu YOK; (5) bozuk duzenleme paneli acilmaz hale getirirse safe_restart.py
# son yedegi kendisi geri yukler.
import ipaddress
import warnings

BACKUP_DIR = os.path.join(STUDIO_DIR, "_backups")
_CODE_EXTS = {".py", ".bat", ".md", ".txt", ".html", ".js", ".css", ".json"}
_CODE_DENY_NAMES = {"client_secret.json", "token.json", "access_token.txt", "code_pin.txt", ".env",
                    "conversation.json", "safe_restart.py"}
_CODE_SKIP_DIRS = {"output", "uploads", "_video_work", "_backups", "__pycache__", ".git", "documents"}
CODE_PIN_FILE = os.path.join(STUDIO_DIR, "code_pin.txt")
_pin_fails = {"n": 0, "until": 0.0}


def _code_pin():
    """Kod modu ikinci kilit: tabletin/telefonun token cerezi ele gecse bile kod acilamasin."""
    try:
        v = open(CODE_PIN_FILE, encoding="utf-8").read().strip()
        if v:
            return v
    except Exception:
        pass
    v = "".join(secrets.choice("0123456789") for _ in range(8))
    with open(CODE_PIN_FILE, "w", encoding="utf-8") as f:
        f.write(v)
    return v


_EDIT_RE = re.compile(r"<<<<<<< SEARCH\n(.*?)\n=======\n(.*?)\n>>>>>>> REPLACE", re.S)

CODE_SYSTEM = (
    "You are a careful coding assistant inside the operator's PRIVATE control panel for the "
    "'Aura Influencer' project (Python http.server app: aura_studio.py + _studio/*.py helpers). "
    "You can only PROPOSE edits. The panel shows them to the operator, who clicks Apply; the panel "
    "then backs up, syntax-checks and writes the file. NEVER claim you ran, applied, tested, "
    "deployed or published anything - you have no tools. Only talk in proposal tense.\n"
    "Reply in Turkish: 1-4 short sentences explaining the change, then the edits.\n"
    "EDIT FORMAT (exactly, one block per change; SEARCH must be an EXACT, UNIQUE excerpt of the "
    "current file including indentation; keep changes minimal):\n"
    "<<<<<<< SEARCH\n<exact existing text>\n=======\n<replacement text>\n>>>>>>> REPLACE\n"
    "Hard-won gotchas you MUST respect:\n"
    "- aura_studio.py embeds the whole web UI as a NORMAL (non-raw) triple-quoted Python string "
    "(PAGE). Inside PAGE, a backslash escape is consumed by PYTHON first: to get \\n in the "
    "browser's JavaScript you must write \\\\n in the source; the same for \\\\s, \\\\d, \\\\25cf. "
    "A single-backslash n inside PAGE becomes a REAL newline and breaks JS single-quoted strings. "
    "Prefer avoiding backslashes in JS (use String.fromCharCode(10), or template literals).\n"
    "- .bat files must stay Windows-safe (the panel forces CRLF); avoid multi-line parenthesized "
    "if/else blocks, prefer goto labels.\n"
    "- Never touch secrets (client_secret.json, token.json, access_token.txt, .env).\n"
    "- Never invent file contents you were not shown. If the request needs another file, say which one.\n"
    "- No sexual content, no fake metrics/testimonials/urgency, Aura is always disclosed as AI "
    "(project hard rules)."
)


def _code_resolve(rel):
    rel = (rel or "").replace("\\", "/").lstrip("/")
    root = os.path.realpath(HERE)
    full = os.path.realpath(os.path.join(HERE, rel))
    if not full.startswith(root + os.sep):
        raise ValueError("Yol proje klasoru disinda.")
    if any(p in _CODE_SKIP_DIRS for p in rel.split("/")[:-1]):
        raise ValueError("Bu klasordeki dosyalar duzenlenemez.")
    name = os.path.basename(full)
    if name in _CODE_DENY_NAMES or os.path.splitext(name)[1].lower() not in _CODE_EXTS:
        raise ValueError("Bu dosya adi/turu duzenlenemez.")
    if not os.path.isfile(full):
        raise ValueError("Dosya yok (yeni dosya olusturma desteklenmiyor).")
    return full


def _code_list():
    out = []
    root = os.path.realpath(HERE)
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in _CODE_SKIP_DIRS and not d.startswith(".")]
        for fn in fns:
            full = os.path.join(dp, fn)
            rel = os.path.relpath(full, root).replace("\\", "/")
            try:
                _code_resolve(rel)
                if os.path.getsize(full) <= 400_000:
                    out.append(rel)
            except Exception:
                pass
    return sorted(out)


def _code_read(rel):
    full = _code_resolve(rel)
    raw = open(full, "rb").read()
    if len(raw) > 400_000:
        raise ValueError("Dosya cok buyuk (400 KB ustu).")
    text = raw.decode("utf-8")
    return full, text.replace("\r\n", "\n"), ("\r\n" in text)


def _code_check(full, text):
    ext = os.path.splitext(full)[1].lower()
    if ext == ".json":
        try:
            json.loads(text)
        except Exception as e:
            return f"Gecersiz JSON: {e}"
    if ext != ".py":
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            compile(text, full, "exec")
    except SyntaxError as e:
        return f"Sozdizimi hatasi (satir {e.lineno}): {e.msg}"
    except Exception as e:
        return f"Derleme hatasi: {type(e).__name__}: {e}"
    if os.path.basename(full) == "aura_studio.py":
        # Import-time hatalarini (NameError vb.) yakalamak icin ADAYI ayri surecte yukle (main() calismaz).
        tmp = os.path.join(HERE, "_aura_studio_check_tmp.py")
        try:
            with open(tmp, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            code = ("import importlib.util as u;s=u.spec_from_file_location('chk',r'%s');"
                    "m=u.module_from_spec(s);s.loader.exec_module(m)" % tmp)
            r = subprocess.run([sys.executable, "-c", code], cwd=HERE, capture_output=True,
                               text=True, timeout=40)
            if r.returncode != 0:
                return "Ice aktarma (import) hatasi: " + (r.stderr or "")[-600:]
        except subprocess.TimeoutExpired:
            return "Ice aktarma kontrolu zaman asimina ugradi."
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
    return None


def _code_write(rel, new_text):
    full, _old, crlf = _code_read(rel)
    err = _code_check(full, new_text)
    if err:
        return {"ok": False, "error": err}
    os.makedirs(BACKUP_DIR, exist_ok=True)
    bak = os.path.join(BACKUP_DIR, f"{os.path.basename(full)}.{time.strftime('%Y%m%d-%H%M%S')}.bak")
    shutil.copy2(full, bak)
    ext = os.path.splitext(full)[1].lower()
    out = new_text.replace("\n", "\r\n") if (crlf or ext == ".bat") else new_text
    with open(full, "w", encoding="utf-8", newline="") as f:
        f.write(out)
    return {"ok": True, "backup": os.path.basename(bak)}


def _code_backups(rel):
    full = _code_resolve(rel)
    name = os.path.basename(full)
    if not os.path.isdir(BACKUP_DIR):
        return []
    return sorted([f for f in os.listdir(BACKUP_DIR) if f.startswith(name + ".") and f.endswith(".bak")],
                  reverse=True)


def _code_restore(rel, bakname):
    full = _code_resolve(rel)
    name = os.path.basename(full)
    if os.path.basename(bakname) != bakname or not (bakname.startswith(name + ".") and bakname.endswith(".bak")):
        return {"ok": False, "error": "Gecersiz yedek adi."}
    p = os.path.join(BACKUP_DIR, bakname)
    if not os.path.isfile(p):
        return {"ok": False, "error": "Yedek bulunamadi."}
    text = open(p, "rb").read().decode("utf-8").replace("\r\n", "\n")
    return _code_write(rel, text)


def _code_ai(rel, instruction, history, image_b64=None, image_mime=None):
    _full, text, _crlf = _code_read(rel)
    msgs = []
    for h in (history or [])[-4:]:
        if h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str):
            msgs.append({"role": h["role"], "content": h["content"][:3000]})
    msgs.append({"role": "user", "content":
                 f"DOSYA: {rel}\n\n--- MEVCUT ICERIK BASLANGIC ---\n{text}\n--- MEVCUT ICERIK BITIS ---\n\nISTEK: {instruction}"})
    if image_b64:
        msgs[-1]["image_b64"] = image_b64
        msgs[-1]["image_mime"] = image_mime or "image/png"
    reply = call_aura(msgs, CODE_SYSTEM, prefer=_ai_settings()["code_prefer"], timeout=150)
    edits = [{"search": a, "replace": b} for a, b in _EDIT_RE.findall(reply)]
    return {"ok": True, "reply": reply, "edits": edits}


def _code_apply(rel, edits):
    _full, text, _crlf = _code_read(rel)
    new = text
    for i, e in enumerate(edits or []):
        s, r = e.get("search", ""), e.get("replace", "")
        if not s.strip():
            return {"ok": False, "error": f"Duzenleme {i + 1}: bos SEARCH."}
        n = new.count(s)
        if n != 1:
            return {"ok": False, "error": f"Duzenleme {i + 1}: SEARCH metni dosyada {n} kez bulundu (tam 1 olmali). "
                                          "Dosya degismis olabilir - oneriyi yeniden iste."}
        new = new.replace(s, r, 1)
    if new == text:
        return {"ok": False, "error": "Degisiklik yok."}
    return _code_write(rel, new)


def _restart_panel():
    """Paneli GUVENLI yeniden baslatir: ayri safe_restart.py sureci eskisi kapaninca yenisini
    baslatir; yeni surec saglikli acilmazsa aura_studio.py'nin son yedegini geri yukleyip tekrar dener."""
    launcher = os.path.join(STUDIO_DIR, "safe_restart.py")
    if not os.path.isfile(launcher):
        return {"ok": False, "error": "safe_restart.py bulunamadi."}
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0)
    with open(os.path.join(STUDIO_DIR, "_safe_restart_log.txt"), "a", encoding="utf-8") as lf:
        subprocess.Popen([sys.executable, launcher, str(PORT)], cwd=HERE,
                          stdout=lf, stderr=subprocess.STDOUT, creationflags=creationflags)
    threading.Timer(1.5, lambda: os._exit(0)).start()
    return {"ok": True, "note": "Panel yeniden basliyor (10-40 sn); sayfa kendiliginden yenilenecek."}


def _open_app_window(url):
    """Paneli tarayici sekmesi yerine ayri bir 'masaustu uygulamasi' penceresinde acar (Chrome/Edge --app)."""
    if os.environ.get("AURA_NO_OPEN"):
        return
    cands = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
             r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
             os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
             r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]
    for c in cands:
        if os.path.exists(c):
            try:
                subprocess.Popen([c, f"--app={url}", "--window-size=1500,950"])
                return
            except Exception:
                pass
    import webbrowser
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _agent_data():
    digest, _st = _audit_digest()
    _s, _rows, _tt, fs, _med = _gm_context()
    lines = [digest, "", "FORMAT STATS (tiny samples, hypotheses only):"]
    for g in fs["groups"]:
        lines.append(f"{g['format']}: n={g['n']} median_views={g['median_views']} max={g['max_views']} retention_median={g['median_retention']} "
                     f"tiktok_n={g['tt_n']} tiktok_median_views={g['tt_median_views']}")
    return "\n".join(lines)


import agent as _agent  # noqa: E402  (Studio Asistani: panel ici Claude-benzeri ajan)

def _agent_web_search(q):
    try:
        text, sources = _call_gemini_grounded(
            q, "You are a fact-finding assistant for a YouTube Shorts channel. Answer concisely in English with specific facts, names, dates and numbers. "
               "Use ONLY information found in search results; if sources conflict or you are unsure, say so. Never invent numbers.")
    except Exception as e:
        return f"HATA: web aramasi yapilamadi ({type(e).__name__}: {str(e)[:200]})"
    srcs = "\n".join(f"- {x['title']}: {x['uri']}" for x in sources[:8]) or "(kaynak donmedi - icerigi DOGRULANMIS sayma)"
    return text + "\n\nKAYNAKLAR:\n" + srcs


def _agent_list_drafts():
    import growth
    rows = growth.drafts_list()[::-1][:15]
    return "\n".join(f"{d.get('id')} | {d.get('status')} | {d.get('title')} | {d.get('created','')}" for d in rows) or "(taslak yok)"


def _agent_create_draft(a):
    import growth
    title = str(a.get("title", "")).strip()
    same = [d for d in growth.drafts_list() if d.get("title", "").strip().lower() == title.lower()]
    if any(d.get("status") != "taslak" for d in same):
        return "OLUSTURULMADI: ayni baslikli taslak zaten render edilmis/yayinlanmis; baska baslik kullan."
    replaced = len(same)
    for d in same:          # henuz render edilmemis ayni baslikli taslak: kopya uretme, YENIYLE degistir
        growth.draft_delete(d["id"])
    en, tr, desc = str(a["en_script"]).strip(), str(a["tr_script"]).strip(), str(a["description"]).strip()
    existing = [d.get("title", "") for d in growth.drafts_list()]
    pf = growth.preflight(title, en, tr, desc, existing)
    spec = a.get("video_spec") if isinstance(a.get("video_spec"), dict) else None
    row = growth.draft_add({"title": title, "en_script": en, "tr_script": tr, "description": desc, "tags": str(a.get("tags", "")),
                            "rationale": str(a.get("rationale", ""))[:300], "preflight": pf, "format": "other", "video_spec": spec,
                            "tiktok_description": str(a.get("tiktok_description", "")).strip()})
    bad = [f"{c['label']}: {c.get('detail','')}" for c in pf.get("checks", []) if c.get("ok") is False]
    return (f"TASLAK KAYDEDILDI (id {row['id']}, YAYINLANMADI" + (f"; ayni basliktaki {replaced} eski render'siz taslagin yerine gecti" if replaced else "") + f"). On kontrol {pf.get('score')}/{pf.get('of')}, tahmini {pf.get('est_seconds')} sn. "
            + ("KIRMIZI: " + " | ".join(bad) if bad else "Kirmizi madde yok.") + " Uretim sekmesinde gorunur; operator onay + render + yayin yapar.")


def _agent_council(mode, question, draft_id=""):
    ctx = ""
    try:
        import growth
        dd = growth.draft_get(draft_id) if draft_id else None
        if dd:
            ctx = f"TITLE: {dd['title']}\nEN: {dd['en_script']}\nDESCRIPTION: {dd['description'][:400]}"
    except Exception:
        pass
    r = _council_run(mode, question, ctx)
    if not r.get("ok"):
        return "HATA: " + str(r.get("error"))
    lines = [f"[{a['name']}{' ' + a['verdict'] if a.get('verdict') else ''}] " + (a["text"] if not a["error"] else "(yanıt yok: " + a["error"] + ")") for a in r["answers"]]
    src = ("\nKAYNAKLAR:\n" + "\n".join(f"- {x['title']}: {x['uri']}" for x in r["sources"])) if r["sources"] else ""
    return "\n\n".join(lines) + src + "\n\n" + r["note"]


_NOTE_LOCK = threading.Lock()


def _agent_note(text):
    text = " ".join(str(text).split())[:1500]
    if not text:
        return "HATA: bos not."
    with _NOTE_LOCK:
        with open(CLAUDE_MD_PATH, "a", encoding="utf-8") as f:
            f.write(f"\n- {time.strftime('%Y-%m-%d %H:%M')} [Studio Asistani] {text}\n")
    return "CLAUDE.md gunlugune eklendi."


def _agent_context():
    nl = chr(10)
    out = []
    try:
        md = open(CLAUDE_MD_PATH, encoding="utf-8").read()
        out.append("[CLAUDE.md SON KISIM]" + nl + md[-5500:])
    except OSError:
        pass
    try:
        st = _office_status()
        dr = next((x["text"] for x in st["stages"] if x["key"] == "director"), "")
        if dr:
            out.append("[AJAN OFISI YONETMEN - " + str(st.get("age_hours")) + " saat once]" + nl + dr[:2200])
    except Exception:
        pass
    try:
        out.append("[Beklemedeki taslaklar]" + nl + _agent_list_drafts()[:1500])
    except Exception:
        pass
    return (nl * 2).join(out)


def _agent_office_report():
    st = _office_status()
    return (st.get("report") or "Henuz ajan raporu yok (start_office ile baslat).")[:9000]


def _agent_office_start(note=""):
    r = _office_start(note or "(asistan baslatti)")
    return "Ajan turu basladi; ~3-6 dk sonra office_report ile oku." if r.get("ok") else str(r.get("error"))


_agent.configure(context=_agent_context, office_report=_agent_office_report, office_start=_agent_office_start, studio_dir=STUDIO_DIR, here=HERE, code_list=_code_list, code_read=_code_read, code_write=_code_write,
                 code_restore=_code_restore, code_check=_code_check, skip_dirs=_CODE_SKIP_DIRS, deny_names=_CODE_DENY_NAMES,
                 data=_agent_data, api_key=lambda: ANTHROPIC_API_KEY, usage_add=_ai_usage_add,
                 web_search=_agent_web_search, list_drafts=_agent_list_drafts, create_draft=_agent_create_draft, note=_agent_note,
                 council=_agent_council)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _code_allowed(self):
        """Kod modu: herkese acik tunel = ASLA; sadece loopback (PC) ve Tailscale (100.64.0.0/10);
        ustune 8 haneli PIN (X-Code-Pin basligi) - 5 yanlis denemede 60 sn kilit."""
        if self.headers.get("Cf-Connecting-Ip") or self.headers.get("Cf-Ray"):
            return False
        ip = self.client_address[0]
        if not self._code_net_ok(ip):
            return False
        if time.time() < _pin_fails["until"]:
            return False
        given = self.headers.get("X-Code-Pin", "")
        if secrets.compare_digest(given.encode(), _code_pin().encode()):
            _pin_fails["n"] = 0
            return True
        _pin_fails["n"] += 1
        if _pin_fails["n"] >= 5:
            _pin_fails["until"] = time.time() + 60
            _pin_fails["n"] = 0
        return False

    def _code_net_ok(self, ip):
        if ip in ("127.0.0.1", "::1"):
            return True
        try:
            return ipaddress.ip_address(ip) in ipaddress.ip_network("100.64.0.0/10")
        except Exception:
            return False

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            # Istemci (tarayici sekmesi kapatildi/yenilendi) uzun bir islem
            # (ornegin Voice Mesh yeniden baslatma, birkac dakika surebilir)
            # bitmeden ayrildi - sonucu artik gonderemeyiz, sorun degil.
            pass

    def _authorized(self, u):
        # TikTok'un OAuth yonlendirmesi bizim ?key= tokenimizi tasiyamaz (redirect_uri TikTok'ta
        # harfi harfine kayitli, TikTok kendi ?code=&state= parametrelerini ekliyor). Guvenlik, token
        # yerine exchange_code()'un state (CSRF) kontrolune devrediliyor - gecerli bir yetkilendirme
        # akisi kendi _pending_state'imizle baslamadiysa code hic degismiyor.
        if u.path == "/tiktok_callback":
            return True
        # BULUNDU (2026-09-19): cloudflared quick tunnel, uzak ziyaretcinin
        # istegini yerel makineden localhost:8795'e proxy'liyor - yani
        # self.client_address her zaman 127.0.0.1 gorunuyor, tunel uzerinden
        # gelen HERKES bu IP-bazli serbest gecisten faydalaniyordu (token
        # tamamen etkisiz kaliyordu). Cloudflare, gercek ziyaretciyi Cf-*
        # basliklarinda tasir - bu basliklardan biri varsa istek tunelden
        # geliyor demektir, IP-bazli serbest gecis o zaman UYGULANMAZ.
        is_tunneled = bool(
            self.headers.get("Cf-Connecting-Ip") or self.headers.get("Cf-Ray")
        )
        if not is_tunneled and self.client_address[0] in ("127.0.0.1", "::1"):
            return True
        qtok = parse_qs(u.query).get("key", [""])[0]
        if qtok == ACCESS_TOKEN:
            return True
        cookie = self.headers.get("Cookie", "")
        return f"aura_key={ACCESS_TOKEN}" in cookie

    def _deny(self):
        body = b"<h3>Yetkisiz - gecerli bir link kullanmalisin.</h3>"
        self.send_response(401)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if not self._authorized(u):
            return self._deny()
        if u.path == "/":
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            qtok = parse_qs(u.query).get("key", [""])[0]
            if ACCESS_TOKEN and qtok == ACCESS_TOKEN:
                self.send_header(
                    "Set-Cookie",
                    f"aura_key={ACCESS_TOKEN}; Max-Age=2592000; Path=/; SameSite=Lax")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/tiktok_callback":
            import tiktok_api
            q = parse_qs(u.query)
            code = q.get("code", [""])[0]
            state = q.get("state", [""])[0]
            err = q.get("error_description", q.get("error", [""]))[0]
            _tu = _tunnel_status(check_ready=False).get("url") or ""
            redirect_uri = f"{_tu}/tiktok_callback" if _tu else ""
            try:
                if err:
                    raise RuntimeError(err)
                if not code or not redirect_uri:
                    raise RuntimeError("code veya redirect_uri eksik.")
                tiktok_api.exchange_code(code, redirect_uri, state)
                html = "<h2>TikTok hesabi baglandi.</h2><p>Bu sekmeyi kapatabilirsin, panele don.</p>"
            except Exception as e:
                html = f"<h2>Baglanti basarisiz</h2><p>{type(e).__name__}: {e}</p>"
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/api/tiktok_connect":
            import tiktok_api
            try:
                _tu = _tunnel_status(check_ready=False).get("url")
                if not _tu:
                    raise RuntimeError("Once tuneli baslat (Telefon Erisimi > Tuneli Baslat).")
                redirect_uri = f"{_tu}/tiktok_callback"
                self._json({"ok": True, "url": tiktok_api.auth_url(redirect_uri)})
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"})
        elif u.path == "/api/tiktok_connect_status":
            import tiktok_api
            self._json({"client_configured": tiktok_api.client_configured(), "connected": tiktok_api.connected()})
        elif u.path == "/api/history":
            self._json(_load_conv())
        elif u.path == "/api/docs":
            self._json(_list_docs())
        elif u.path == "/api/status":
            content = _read_claude_md()
            self._json({"tail": content[-6000:]})
        elif u.path == "/api/videos":
            self._json(_list_output_videos())
        elif u.path == "/api/day_status":
            self._json(_load_day_status())
        elif u.path == "/api/voice_mesh_status":
            h = _voice_mesh_health()
            self._json({"up": bool(h and h.get("model_loaded")), "detail": h})
        elif u.path == "/api/tunnel_status":
            self._json(_tunnel_status())
        elif u.path == "/api/tailscale_status":
            self._json(_tailscale_status())
        elif u.path.startswith("/uploads/"):
            safe = os.path.basename(u.path[len("/uploads/"):])
            fpath = os.path.join(UPLOADS_DIR, safe)
            if not os.path.exists(fpath):
                self.send_response(404); self.end_headers(); return
            ext = os.path.splitext(safe)[1].lower()
            ctype = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                     ".gif": "image/gif", ".webp": "image/webp"}.get(ext, "application/octet-stream")
            data = open(fpath, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif u.path == "/api/doc":
            name = parse_qs(u.query).get("name", [""])[0]
            safe = os.path.basename(name)
            try:
                content = open(os.path.join(DOCS_DIR, safe), encoding="utf-8").read()
                self._json({"content": content})
            except Exception as e:
                self._json({"content": f"[okunamadi: {e}]"})
        elif u.path == "/api/tiktok_meta":
            self._json(_tiktok_meta_full())
        elif u.path == "/api/tiktok_pack":
            try:
                self._json(_tiktok_pack(parse_qs(u.query).get("video", [""])[0]))
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"})
        elif u.path == "/api/tiktok_zip":
            _tiktok_zip(self, parse_qs(u.query).get("v", [""])[0].split(","))
        elif u.path == "/api/ai_usage":
            self._json({"usage": _ai_usage_get(), "code_prefer": _ai_settings()["code_prefer"]})
        elif u.path.startswith("/download/"):
            _serve_download(self, u.path[len("/download/"):])
        elif u.path.startswith(("/api/insights/", "/api/growth/", "/api/tr_cc/", "/api/learn/", "/api/longform/")) or u.path in ("/api/today", "/api/trends", "/api/daily", "/api/measure", "/api/scan", "/api/office/status", "/api/office/roles"):
            q = parse_qs(u.query)
            try:
                import insights
                if u.path == "/api/insights/stats":
                    self._json({"ok": True, **insights.channel_stats(force=bool(q.get("force")))})
                elif u.path == "/api/insights/trend":
                    self._json({"ok": True, **insights.trend(insights.channel_stats())})
                elif u.path == "/api/insights/tiktok":
                    self._json({"ok": True, "latest": list(insights.tt_latest().values()), "count": len(insights.tt_load())})
                elif u.path == "/api/insights/analytics":
                    st = insights.analytics_status()
                    if st.get("authorized"):
                        try:
                            self._json({"ok": True, "status": st, **insights.analytics_report()})
                        except Exception as e:
                            self._json({"ok": True, "status": st, "error": f"{type(e).__name__}: {str(e)[:300]}", "rows": []})
                    else:
                        self._json({"ok": True, "status": st, "rows": []})
                elif u.path == "/api/longform/list":
                    self._json(_lf_list())
                elif u.path == "/api/today":
                    self._json(_today_state())
                elif u.path == "/api/daily":
                    self._json(_daily_state())
                elif u.path == "/api/measure":
                    self._json(_measure_state())
                elif u.path == "/api/office/roles":
                    self._json({"ok": True, "roles": _roles_get()})
                elif u.path == "/api/office/status":
                    self._json(_office_status())
                elif u.path == "/api/scan":
                    rep = _scan_run(force=bool(q.get("force")))
                    self._json({"ok": True, **{k: v for k, v in rep.items()}})
                elif u.path == "/api/trends":
                    self._json(_trends(force=q.get("force", [""])[0] == "1", cached_only=q.get("cached", [""])[0] == "1"))
                elif u.path == "/api/growth/state":
                    self._json(_growth_state())
                elif u.path == "/api/learn/state":
                    import learner
                    self._json({"ok": True, "learned": learner._jl(learner.LEARNED_FILE, {}), "history": learner._jl(learner.HISTORY_FILE, [])[-20:],
                                "reports": sorted([x for x in os.listdir(learner.REPORT_DIR) if x.startswith("ogrenme_")], reverse=True)[:10] if os.path.isdir(learner.REPORT_DIR) else []})
                elif u.path == "/api/growth/report":
                    import growth
                    self._json({"ok": True, "text": growth.report_read(q.get("name", [""])[0]), "list": growth.reports_list()})
                elif u.path == "/api/insights/tiktok_sync":
                    self._json(insights.tiktok_sync(_load_day_status(), _tiktok_meta_load()))
                elif u.path == "/api/insights/retention_trend":
                    self._json({"ok": True, "trend": insights.analytics_trend(q.get("video_id", [""])[0])})
                elif u.path == "/api/insights/pins":
                    self._json({"ok": True, "pins": insights.pins_load()})
                elif u.path == "/api/insights/comments":
                    self._json({"ok": True, "comments": insights.list_comments(q.get("video_id", [""])[0])})
                else:
                    self.send_response(404)
                    self.end_headers()
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"})
        elif u.path.startswith("/api/agent/"):
            if not self._code_allowed():
                return self._json({"ok": False, "error": "Asistan reddedildi: PIN yanlis/eksik (5 hatada 60 sn kilit) veya acik tunel/yabanci ag."}, 403)
            q = parse_qs(u.query)
            if u.path == "/api/agent/poll":
                self._json(_agent.poll(int(q.get("since", ["0"])[0] or 0)))
            else:
                self.send_response(404)
                self.end_headers()
        elif u.path.startswith("/api/code/"):
            if not self._code_allowed():
                return self._json({"ok": False, "error": "Kod modu reddedildi: PIN yanlis/eksik (5 hatada 60 sn kilit) veya acik tunel/yabanci ag."}, 403)
            q = parse_qs(u.query)
            try:
                if u.path == "/api/code/files":
                    self._json({"ok": True, "files": _code_list()})
                elif u.path == "/api/code/file":
                    _f, text, _c = _code_read(q.get("path", [""])[0])
                    self._json({"ok": True, "content": text})
                elif u.path == "/api/code/backups":
                    self._json({"ok": True, "backups": _code_backups(q.get("path", [""])[0])})
                else:
                    self.send_response(404); self.end_headers()
            except Exception as e:
                self._json({"ok": False, "error": str(e)})
        else:
            self.send_response(404); self.end_headers()

    def do_POST(self):
        u = urlparse(self.path)
        if not self._authorized(u):
            return self._deny()
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")

        if u.path == "/api/chat":
            msg = body.get("message", "")
            img_b64_in = body.get("image")
            img_mime_in = body.get("mime", "image/png")
            conv = _load_conv()
            if msg.startswith("__QUICK__"):
                key = msg[len("__QUICK__"):]
                prompt = _QUICK_ACTIONS.get(key, msg)
            else:
                prompt = msg
            user_entry = {"role": "user", "content": prompt}
            if img_b64_in:
                try:
                    raw = base64.b64decode(img_b64_in)
                    ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif",
                           "image/webp": ".webp"}.get(img_mime_in, ".png")
                    fname = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}{ext}"
                    open(os.path.join(UPLOADS_DIR, fname), "wb").write(raw)
                    user_entry["image_file"] = fname
                except Exception:
                    pass
            conv.append(user_entry)
            # API'ye gonderilecek pencere - resim dosyalarini tazeden base64'e cevir
            # (conversation.json'a devasa base64 blob'lari kalici olarak yazilmasin).
            api_msgs = []
            for m in conv[-12:]:
                entry = {"role": m["role"], "content": m["content"]}
                if m.get("image_file"):
                    try:
                        raw = open(os.path.join(UPLOADS_DIR, m["image_file"]), "rb").read()
                        entry["image_b64"] = base64.b64encode(raw).decode()
                        ext = os.path.splitext(m["image_file"])[1].lower()
                        entry["image_mime"] = {".png": "image/png", ".jpg": "image/jpeg",
                                                ".jpeg": "image/jpeg", ".webp": "image/webp",
                                                ".gif": "image/gif"}.get(ext, "image/png")
                    except Exception:
                        pass
                api_msgs.append(entry)
            try:
                reply = call_aura(api_msgs, AURA_SYSTEM)
                conv.append({"role": "assistant", "content": reply})
                _save_conv(conv)
                self._json({"reply": reply})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif u.path == "/api/publish_youtube":
            video = os.path.basename(body.get("video", ""))
            title = body.get("title", "")
            desc = body.get("description", "")
            srt = os.path.basename(body.get("tr_srt", "") or "")
            video_path = os.path.join(OUTPUT_DIR, video)
            if not os.path.exists(video_path):
                return self._json({"ok": False, "error": f"video bulunamadi: {video_path}"})
            desc_file = os.path.join(STUDIO_DIR, "_pub_desc_tmp.txt")
            open(desc_file, "w", encoding="utf-8").write(desc)
            cmd = [sys.executable, PUBLISH_SCRIPT, "--video", video_path,
                   "--title", title, "--description-file", desc_file]
            if srt:
                srt_path = os.path.join(OUTPUT_DIR, srt)
                if os.path.exists(srt_path):
                    cmd += ["--tr-srt", srt_path]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=480)
                out = (r.stdout or "") + "\n" + (r.stderr or "")
                self._json({"ok": r.returncode == 0, "output": out[-4000:]})
            except subprocess.TimeoutExpired as e:
                self._json({"ok": False, "error": f"zaman asimi: {e}"})
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"})

        elif u.path == "/api/restart_voice_mesh":
            self._json(_restart_voice_mesh())

        elif u.path == "/api/start_tunnel":
            self._json(_start_tunnel())

        elif u.path == "/api/stop_tunnel":
            self._json(_stop_tunnel())

        elif u.path == "/api/day_status":
            day = int(body.get("day", 0))
            field = body.get("field", "")
            value = bool(body.get("value", False))
            if not day or field not in ("youtube", "tiktok", "tr_cc"):
                return self._json({"ok": False, "error": "gecersiz day/field"})
            rows = _load_day_status()
            row = next((r for r in rows if r.get("day") == day), None)
            if row is None:
                row = {"day": day, "title": body.get("title", ""), "youtube": False,
                       "tiktok": False, "tr_cc": False}
                rows.append(row)
                rows.sort(key=lambda r: r.get("day", 0))
            row[field] = value
            _save_day_status(rows)
            self._json({"ok": True, "rows": rows})

        elif u.path == "/api/render_and_publish":
            day = str(body.get("day", "")).strip()
            en_text = (body.get("en_text") or "").strip()
            tr_text = (body.get("tr_text") or "").strip()
            title = (body.get("title") or "").strip()
            description = body.get("description") or ""
            tags = (body.get("tags") or "").strip()
            privacy = body.get("privacy") or "public"

            warnings = []
            if any(c in _TR_CHARS for c in en_text):
                warnings.append(
                    "UYARI: Ingilizce ses scripti alaninda Turkce karakter tespit edildi - "
                    "Aura yine yanlislikla Turkce yazmis olabilir. Yayinlamadan once kontrol et."
                )
            if not en_text or not title:
                return self._json({"ok": False, "error": "en_text ve title gerekli", "warnings": warnings})

            if not body.get("force"):
                dup = next((r for r in _load_day_status()
                            if r.get("youtube") and r.get("title", "").strip().lower() == title.strip().lower()),
                           None)
                if dup:
                    return self._json({
                        "ok": False,
                        "error": f"'{title}' basligi zaten Gun {dup['day']} olarak yayinlanmis gorunuyor "
                                 "(cift yayini onlemek icin durduruldu). Gercekten farkliysa basligi "
                                 "degistir; ayniysa tekrar yayinlama.",
                        "duplicate_of_day": dup["day"], "warnings": warnings,
                    })

            # Otomatik kalite duzeltmeleri (operatorun karari, 2026-09-21):
            orig_title = title
            title = _strip_emoji(title)
            if title != orig_title:
                warnings.append(f"Duzeltme: basliktaki emoji kaldirildi -> '{title}'")
            en_text, en_split = _split_long_sentences(en_text)
            if en_split:
                warnings.append("Duzeltme: Ingilizce scriptteki uzun cumle(ler) CC guvenligi icin bolundu.")
            if tr_text:
                tr_text, tr_split = _split_long_sentences(tr_text)
                if tr_split:
                    warnings.append("Duzeltme: Turkce cevirideki uzun cumle(ler) bolundu.")
            tags, description, auto_msg = _auto_tags(title, en_text, tags, description)
            if auto_msg:
                warnings.append(auto_msg)
            if tags:
                norm = _normalize_tags(tags)
                new_tags = ",".join(norm)
                if new_tags != tags:
                    warnings.append(f"Duzeltme: etiketler normalize edildi -> {new_tags}")
                tags = new_tags

            slug = re.sub(r"[^a-z0-9]+", "", title.lower())[:24] or f"day{day or 'x'}"
            result = {"warnings": warnings, "final_title": title, "final_description": description}
            try:
                r = httpx.post(f"{VOICE_MESH_URL}/tts", headers={"X-Voice-Key": VOICE_MESH_KEY},
                                json={"text": en_text, "speaker": "aura"}, timeout=180)
                r.raise_for_status()
                wav_path = os.path.join(VIDEO_WORK_DIR, f"{slug}_raw.wav")
                open(wav_path, "wb").write(r.content)

                sys.path.insert(0, STUDIO_DIR)
                video_path = os.path.join(OUTPUT_DIR, f"aura_{slug}.mp4")
                vnote = _render_video(wav_path, video_path, en_text, slug, body.get("video_spec"))
                if vnote:
                    warnings.append(vnote)
                result["video"] = os.path.basename(video_path)

                srt_path = None
                tr_text, tr_note = _ensure_tr(en_text, tr_text)
                if tr_note:
                    warnings.append(tr_note)
                if tr_text:
                    try:
                        en_file = os.path.join(VIDEO_WORK_DIR, f"{slug}_en.txt")
                        tr_file = os.path.join(VIDEO_WORK_DIR, f"{slug}_tr.txt")
                        open(en_file, "w", encoding="utf-8").write(en_text)
                        open(tr_file, "w", encoding="utf-8").write(tr_text)
                        from make_tr_srt import make_tr_srt as _make_tr_srt
                        srt_path = os.path.join(OUTPUT_DIR, f"{slug}_tr.srt")
                        _make_tr_srt(wav_path, srt_path, en_text, _align_tr_to_en(en_text, tr_text))
                        result["tr_srt"] = os.path.basename(srt_path)
                    except Exception as e:
                        srt_path = None
                        warnings.append(
                            f"UYARI: Turkce CC uretilemedi ({type(e).__name__}: {e}) - "
                            "video CC'siz yayinlanacak. (Genelde EN/TR cumle sayisi "
                            "otomatik bolme sonrasi uyusmuyor demektir.)"
                        )
            except Exception as e:
                result["ok"] = False
                result["error"] = f"Render hatasi: {type(e).__name__}: {e}"
                return self._json(result)

            desc_file = os.path.join(STUDIO_DIR, "_pub_desc_tmp.txt")
            open(desc_file, "w", encoding="utf-8").write(description)
            cmd = [sys.executable, PUBLISH_SCRIPT, "--video", video_path, "--title", title,
                   "--description-file", desc_file, "--privacy", privacy]
            if tags:
                cmd += ["--tags", tags]
            if srt_path:
                cmd += ["--tr-srt", srt_path]
            try:
                pr = subprocess.run(cmd, capture_output=True, text=True, timeout=480)
                out = (pr.stdout or "") + "\n" + (pr.stderr or "")
                result["ok"] = pr.returncode == 0
                result["publish_output"] = out[-4000:]
                m = re.search(r"Link:\s*(\S+)", out)
                if m:
                    result["link"] = m.group(1)
            except subprocess.TimeoutExpired as e:
                result["ok"] = False
                result["error"] = f"Yayin zaman asimi: {e}"

            if result.get("ok") and result.get("video"):
                try:
                    _tiktok_meta_set(result["video"], title, description)
                except Exception:
                    pass
            if result.get("ok") and result.get("link"):
                vid_id = result["link"].rstrip("/").split("/")[-1].split("?")[0]
                try:
                    import learner
                    learner.log_script(vid_id, title, en_text)
                except Exception:
                    pass
                result["tr_cc_verified"] = _verify_tr(vid_id, srt_path)
                if not result["tr_cc_verified"]:
                    warnings.append("Turkce CC su an eklenemedi (kota/ag); panel otomatik olarak tamamlayacak.")
                    result["warnings"] = warnings
            if day:
                try:
                    rows = _load_day_status()
                    drow = next((r for r in rows if r.get("day") == int(day)), None)
                    if drow is None:
                        drow = {"day": int(day), "title": title, "youtube": False,
                                "tiktok": False, "tr_cc": False}
                        rows.append(drow)
                        rows.sort(key=lambda r: r.get("day", 0))
                    drow["title"] = title
                    drow["youtube"] = bool(result.get("ok"))
                    drow["tr_cc"] = bool(result.get("tr_cc_verified"))
                    if result.get("link"):
                        drow["youtube_id"] = result["link"].rstrip("/").split("/")[-1].split("?")[0]
                    _save_day_status(rows)
                except Exception:
                    pass

            self._json(result)

        elif u.path == "/api/save_doc":
            content = body.get("content", "")
            first_line = content.strip().split("\n")[0][:40]
            slug = re.sub(r"[^a-z0-9]+", "-", first_line.lower()).strip("-") or "belge"
            name = f"{time.strftime('%Y%m%d-%H%M')}-{slug}.md"
            open(os.path.join(DOCS_DIR, name), "w", encoding="utf-8").write(content)
            self._json({"name": name})
        elif u.path.startswith(("/api/insights/", "/api/growth/", "/api/tr_cc/", "/api/learn/", "/api/longform/")) or u.path in ("/api/today", "/api/trends"):
            try:
                import insights
                if u.path == "/api/insights/hashtags":
                    self._json({"ok": True, "tags": _ai_hashtags(body.get("title", ""), body.get("script", ""))})
                elif u.path == "/api/insights/comment_drafts":
                    cm = insights.list_comments(body.get("video_id", ""))
                    todo = [c for c in cm if not c["mine"] and not c["replied"]]
                    drafts = _ai_comment_drafts(body.get("title", ""), todo) if todo else {}
                    self._json({"ok": True, "comments": todo, "drafts": drafts})
                elif u.path == "/api/insights/seed_comment":
                    self._json({"ok": True, "text": _ai_seed_comment(body.get("title", ""), body.get("description", ""))})
                elif u.path == "/api/insights/post_reply":
                    self._json({"ok": True, "id": insights.post_reply(body.get("parent_id", ""), body.get("text", ""))})
                elif u.path == "/api/insights/post_comment":
                    cid = insights.post_comment(body.get("video_id", ""), body.get("text", ""))
                    out = {"ok": True, "id": cid,
                           "link": f"https://www.youtube.com/watch?v={body.get('video_id', '')}&lc={cid}"}
                    if body.get("pin"):
                        out["pin"] = insights.pins_add(body.get("video_id", ""), body.get("title", ""), cid, body.get("text", ""))
                    self._json(out)
                elif u.path == "/api/insights/audit":
                    self._json(_ai_audit(body.get("question", "")))
                elif u.path == "/api/insights/tiktok_add":
                    self._json({"ok": True, "row": insights.tt_add(body.get("video_id", ""), body.get("title", ""),
                                body.get("views", 0), body.get("likes", 0), body.get("comments", 0), body.get("shares", 0))})
                elif u.path == "/api/insights/analytics_auth":
                    # Yetkiyi VERMEZ: PC'de Google izin ekranini acan sureci baslatir; operator kendisi onaylar.
                    if not self._code_net_ok(self.client_address[0]) or self.headers.get("Cf-Connecting-Ip"):
                        return self._json({"ok": False, "error": "Sadece PC'den veya Tailscale'den baslatilabilir."}, 403)
                    subprocess.Popen([sys.executable, os.path.join(STUDIO_DIR, "insights.py"), "--auth-analytics"], cwd=STUDIO_DIR)
                    self._json({"ok": True, "note": "PC ekraninda Google izin sayfasi acilacak; orada AURA Ai hesabini secip onay ver."})
                elif u.path == "/api/growth/actions":
                    self._json(_growth_actions())
                elif u.path == "/api/growth/apply":
                    self._json(_growth_apply(body.get("id", "")))
                elif u.path == "/api/growth/dismiss":
                    import growth
                    growth.action_set(body.get("id", ""), "reddedildi", "operator reddetti")
                    self._json({"ok": True})
                elif u.path == "/api/growth/draft_delete":
                    import growth
                    growth.draft_delete(body.get("id", ""))
                    self._json({"ok": True})
                elif u.path == "/api/growth/render_draft":
                    self._json(_growth_render_draft(body.get("id", "")))
                elif u.path == "/api/growth/render_publish_draft":
                    import growth
                    if not body.get("confirm"):
                        self._json({"ok": False, "error": "Operator onayi (confirm) gerekli."})
                    else:
                        dd = growth.draft_get(body.get("id", ""))
                        if dd and dd.get("status") == "taslak":
                            rr = _growth_render_draft(body.get("id", ""))
                            if not rr.get("ok"):
                                self._json(rr)
                                return
                        self._json(_growth_publish_draft(body.get("id", ""), body.get("day")))
                elif u.path == "/api/growth/publish_draft":
                    if not body.get("confirm"):
                        self._json({"ok": False, "error": "Operator onayi (confirm) gerekli."})
                    else:
                        self._json(_growth_publish_draft(body.get("id", ""), body.get("day")))
                elif u.path == "/api/growth/exp_delete":
                    import growth
                    growth.exp_delete(body.get("id", ""))
                    self._json({"ok": True})
                elif u.path == "/api/tr_cc/audit":
                    import tr_restore
                    open(TR_FLAG, "w").close()
                    self._json({"ok": True, **tr_restore.restore()})
                elif u.path == "/api/growth/tag":
                    import growth
                    growth.tag_set(body.get("video_id", ""), body.get("format", ""))
                    self._json({"ok": True})
                elif u.path == "/api/growth/preflight":
                    self._json(_growth_preflight(body, bool(body.get("ai"))))
                elif u.path == "/api/growth/candidates":
                    self._json(_growth_candidates())
                elif u.path == "/api/growth/agenda_candidate":
                    self._json(_growth_agenda_candidate(body.get("topic"), body.get("series")))
                elif u.path == "/api/growth/load_packages":
                    self._json(_growth_load_packages())
                elif u.path == "/api/growth/report":
                    self._json(_growth_report())
                elif u.path == "/api/longform/render":
                    self._json(_lf_render(body.get("name")))
                elif u.path == "/api/longform/publish":
                    self._json(_lf_publish(body.get("name"), body.get("privacy", "unlisted"), body.get("confirm")))
                elif u.path == "/api/learn/run":
                    import learner
                    self._json(learner.run_once())
                elif u.path == "/api/learn/ctr_import":
                    import learner
                    self._json(learner.ctr_import_csv(str(body.get("csv", ""))))
                elif u.path == "/api/insights/pin_done":
                    insights.pins_done(body.get("comment_id", ""))
                    self._json({"ok": True})
                else:
                    self.send_response(404)
                    self.end_headers()
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"})
        elif u.path == "/api/office/start":
            if not self._code_allowed():
                return self._json({"ok": False, "error": "Ajan ofisi reddedildi: PIN yanlis/eksik veya acik tunel."}, 403)
            self._json(_office_start(str(body.get("extra", ""))))
        elif u.path == "/api/office/roles":
            if not self._code_allowed():
                return self._json({"ok": False, "error": "Gorev tanimi reddedildi: PIN yanlis/eksik veya acik tunel."}, 403)
            self._json(_roles_set(str(body.get("key", "")), str(body.get("text", ""))))
        elif u.path == "/api/council":
            if not self._code_allowed():
                return self._json({"ok": False, "error": "Konsey reddedildi: PIN yanlis/eksik veya acik tunel."}, 403)
            ctx = ""
            try:
                import growth
                dd = growth.draft_get(body.get("draft_id", "")) if body.get("draft_id") else None
                if dd:
                    ctx = f"TITLE: {dd['title']}\nEN: {dd['en_script']}\nDESCRIPTION: {dd['description'][:400]}"
            except Exception:
                pass
            self._json(_council_run(body.get("mode", ""), body.get("question", ""), ctx))
        elif u.path.startswith("/api/agent/"):
            if not self._code_allowed():
                return self._json({"ok": False, "error": "Asistan reddedildi: PIN yanlis/eksik (5 hatada 60 sn kilit) veya acik tunel/yabanci ag."}, 403)
            if u.path == "/api/agent/send":
                self._json(_agent.send(body.get("message", ""), body.get("image"), body.get("mime")))
            elif u.path == "/api/agent/reset":
                self._json(_agent.reset())
            elif u.path == "/api/agent/undo":
                self._json(_agent.undo())
            elif u.path == "/api/agent/cancel":
                self._json(_agent.cancel())
            else:
                self.send_response(404)
                self.end_headers()
        elif u.path.startswith("/api/code/"):
            if not self._code_allowed():
                return self._json({"ok": False, "error": "Kod modu reddedildi: PIN yanlis/eksik (5 hatada 60 sn kilit) veya acik tunel/yabanci ag."}, 403)
            try:
                rel = body.get("path", "")
                if u.path == "/api/code/ai":
                    self._json(_code_ai(rel, body.get("instruction", ""), body.get("history"), body.get("image"), body.get("mime")))
                elif u.path == "/api/code/apply":
                    self._json(_code_apply(rel, body.get("edits")))
                elif u.path == "/api/code/save":
                    self._json(_code_write(rel, str(body.get("content", "")).replace("\r\n", "\n")))
                elif u.path == "/api/code/restore":
                    self._json(_code_restore(rel, body.get("backup", "")))
                elif u.path == "/api/code/ai_settings":
                    _ai_settings_set(body.get("code_prefer", ""))
                    self._json({"ok": True, "code_prefer": _ai_settings()["code_prefer"]})
                elif u.path == "/api/code/restart_panel":
                    self._json(_restart_panel())
                else:
                    self.send_response(404); self.end_headers()
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"})
        else:
            self.send_response(404); self.end_headers()


def _snapshot_loop():
    """Her 6 saatte kanal sayilarini kaydeder (panel acik kaldikca); buyume egrisi icin."""
    time.sleep(45)
    while True:
        try:
            import insights
            insights.channel_stats(force=True)
        except Exception as e:
            print(f"  [sayac kaydi basarisiz: {type(e).__name__}]")
        try:
            import growth
            age = growth.report_age_days()
            if age is None or age >= 7:
                _growth_report()  # haftalik otomatik rapor (sadece rapor uretir, hicbir sey yayinlamaz)
        except Exception as e:
            print(f"  [haftalik rapor basarisiz: {type(e).__name__}]")
        try:
            import insights
            r = insights.analytics_snapshot_once()  # gunde bir: retention (avg_pct) gecmisini kaydeder
            if r.get("ok"):
                print(f"  [retention snapshot] {r['n']} video kaydedildi ({r['date']})")
        except Exception as e:
            print(f"  [retention snapshot basarisiz: {type(e).__name__}]")
        try:
            import learner
            r = learner.run_daily()  # gunde bir: topla -> analiz et -> yumusak ayarlari guncelle (hicbir sey yayinlamaz)
            if r.get("ok"):
                print(f"  [ogrenme turu] {r['n_videos']} video, degisen ayar: {r['changed'] or 'yok'}")
        except Exception as e:
            print(f"  [ogrenme turu basarisiz: {type(e).__name__}]")
        try:
            import insights, tiktok_api
            if tiktok_api.connected():
                r = insights.tiktok_sync(_load_day_status(), _tiktok_meta_load())
                if r.get("ok"):
                    print(f"  [tiktok sync] {r['matched']} video eslesti / {r['total_tiktok_videos']} toplam")
        except Exception as e:
            print(f"  [tiktok sync basarisiz: {type(e).__name__}]")
        _office_auto_check()
        _tr_restore_check()
        for _ in range(6):  # saatte bir: bekleyen Turkce altyazi onarimi (kota yenilenince tamamlanir)
            time.sleep(3600)
            _tr_restore_check()


def _tr_restore_check():
    try:
        import tr_restore
        if os.path.exists(tr_restore.FLAG):
            r = tr_restore.restore()
            print(f"  [TR altyazi onarimi] yuklenen={r['restored']} atlanan={r['skipped']} kalan={r['left']} kota={r['quota']}")
    except Exception as e:
        print(f"  [TR altyazi onarimi basarisiz: {type(e).__name__}]")


def main():
    # 0.0.0.0: ayni WiFi agindaki cihazlar icin. Tunelsiz dogrudan 127.0.0.1 haric
    # her istek (LAN dahil) access_token.txt'deki token'i ister (bkz. _authorized).
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Aura Influencer Studio -> http://127.0.0.1:{PORT}/  (yerel)")
    print("Telefon icin: panelde 'Telefon Erisimi > Tuneli Baslat' (LAN'dan da token ister).")
    print("Kapatmak icin bu pencereyi kapat (Ctrl+C).")
    threading.Thread(target=_autostart_voice_mesh, daemon=True).start()
    threading.Thread(target=_snapshot_loop, daemon=True).start()
    _open_app_window(f"http://127.0.0.1:{PORT}/")
    srv.serve_forever()


if __name__ == "__main__":
    main()

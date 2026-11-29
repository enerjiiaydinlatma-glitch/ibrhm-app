"""Windows'ta alt surecler (ffmpeg, tailscale, isci surecler) konsol penceresi ACMASIN.
import nowin  # yeterli; Popen'a varsayilan CREATE_NO_WINDOW ekler. DETACHED_PROCESS verilen cagrilara ve Windows disina dokunmaz."""
import os
import subprocess

_DONE = False


def install():
    global _DONE
    if _DONE or os.name != "nt":
        return
    _DONE = True
    orig = subprocess.Popen.__init__

    def init(self, *a, **kw):
        fl = kw.get("creationflags", 0) or 0
        if not (fl & 0x00000008):          # DETACHED_PROCESS ile birlikte kullanilamaz
            kw["creationflags"] = fl | 0x08000000   # CREATE_NO_WINDOW
        orig(self, *a, **kw)
    subprocess.Popen.__init__ = init


install()

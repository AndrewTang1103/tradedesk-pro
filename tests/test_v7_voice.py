# -*- coding: utf-8 -*-
"""v7.0 纯本地离线语音转文字（SenseVoice int8 + 全局接口）验收测试。"""
import base64
import io
import json
import sys
import tempfile
import threading
import urllib.request
import wave
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

TMP = Path(tempfile.mkdtemp(prefix="crm_voice_test_"))
import core  # noqa: E402

core.DB_PATH = TMP / "t.db"
core.DATA = TMP
core.CONFIG_PATH = TMP / "config.json"

import accounts  # noqa: E402
import app  # noqa: E402
import voice_asr  # noqa: E402

PASS, FAIL = [], []


def check(name, ok, extra=None):
    (PASS if ok else FAIL).append(name)
    print(("  [OK]   " if ok else "  [FAIL] ") + name + ("" if ok else " -> " + repr(extra)))


def make_wav(duration_sec: float, sr: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x00\x00" * int(duration_sec * sr))
    return buf.getvalue()


core.init_db()
with core.DB_LOCK, core.connect() as _c:
    accounts.ensure(_c)

st = voice_asr.status()
check("status reports runtime installed", st["runtime_installed"] is True, st)
check("status reports model ready", st["model_ready"] is True, st)
check("status reports engine ready", st["ready"] is True, st)

self_res = voice_asr.self_test()
check("self_test passes offline", self_res.get("ok") is True and bool(self_res.get("text")), self_res)

mdir = voice_asr.get_model_dir()
zh_wav = (mdir / "test_wavs" / "zh.wav").read_bytes()
en_wav = (mdir / "test_wavs" / "en.wav").read_bytes()

rz = voice_asr.transcribe_b64(base64.b64encode(zh_wav).decode("ascii"), language="auto", use_itn=True)
check("zh.wav transcribed cleanly", rz.get("ok") and len(rz.get("text", "")) >= 3 and "<|" not in rz["text"], rz)

re_ = voice_asr.transcribe_b64(base64.b64encode(en_wav).decode("ascii"), language="auto", use_itn=True)
check("en.wav transcribed cleanly", re_.get("ok") and any(c.isascii() and c.isalpha() for c in re_.get("text", "")), re_)

short_res = voice_asr.transcribe_b64(base64.b64encode(make_wav(0.1)).decode("ascii"))
check("too_short audio rejected cleanly", short_res.get("ok") is False and short_res.get("code") == "too_short", short_res)

silent_res = voice_asr.transcribe_b64(base64.b64encode(make_wav(1.0)).decode("ascii"))
check("silence audio rejected cleanly", silent_res.get("ok") is False and silent_res.get("code") == "silence", silent_res)

bad_res = voice_asr.transcribe_b64("not_valid_base64!!!")
check("corrupt base64 rejected cleanly", bad_res.get("ok") is False and bad_res.get("code") == "bad_base64", bad_res)

sv = voice_asr.save_settings({"enabled": True, "language": "zh", "use_itn": False})
check("save_settings persists", sv.get("ok") and sv["settings"]["language"] == "zh" and sv["settings"]["use_itn"] is False, sv)
voice_asr.save_settings({"enabled": True, "language": "auto", "use_itn": True})

# Isolated HTTP server endpoints check
srv = app._QuietHTTPServer(("127.0.0.1", 0), app.Handler)
port = srv.server_address[1]
t = threading.Thread(target=srv.serve_forever, daemon=True)
t.start()
try:
    with urllib.request.urlopen("http://127.0.0.1:%d/api/voice/status" % port, timeout=5) as r:
        d = json.loads(r.read().decode("utf-8"))
        check("HTTP GET /api/voice/status ok", r.status == 200 and d.get("ready") is True, d)

    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/voice/test" % port,
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        d2 = json.loads(r.read().decode("utf-8"))
        check("HTTP POST /api/voice/test ok", r.status == 200 and d2.get("ok") is True and bool(d2.get("text")), d2)

    req2 = urllib.request.Request(
        "http://127.0.0.1:%d/api/voice/transcribe" % port,
        data=json.dumps({"audio_b64": base64.b64encode(zh_wav).decode("ascii")}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req2, timeout=20) as r:
        d3 = json.loads(r.read().decode("utf-8"))
        check("HTTP POST /api/voice/transcribe ok", r.status == 200 and d3.get("ok") is True and bool(d3.get("text")), d3)
finally:
    srv.shutdown()
    srv.server_close()

print("\nPassed: %d, Failed: %d" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)

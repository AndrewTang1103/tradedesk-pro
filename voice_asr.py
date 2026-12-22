# -*- coding: utf-8 -*-
"""InquiryCRM 纯本地离线语音转文字（SenseVoice-Small int8 · sherpa-onnx）。

所有录音仅在本机进程内完成识别，不上传任何云端接口；模型默认存放在
BASE / "models" / "sense-voice/"，并自动处理 Windows 中文路径兼容。
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import wave
from pathlib import Path

from core import BASE, load_config, log, save_config

MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2"
)
VALID_LANGS = ("auto", "zh", "en", "yue", "ja", "ko")
_TAG_RE = re.compile(r"<\|[^|]+\|>")

_LOCK = threading.Lock()
_REC = None
_REC_KEY = None

_DL_LOCK = threading.Lock()
_DL_STATE = {
    "downloading": False,
    "progress": 0,
    "error": "",
    "stage": "",
}


def get_model_dir() -> Path:
    env = (os.environ.get("CRM_VOICE_MODEL_DIR") or "").strip()
    if env:
        return Path(env).expanduser()
    return BASE / "models" / "sense-voice"


def _find_model_files(mdir: Path):
    model_file = mdir / "model.int8.onnx"
    if not model_file.exists():
        model_file = mdir / "model.onnx"
    tokens_file = mdir / "tokens.txt"
    return model_file, tokens_file


def model_ready(mdir: Path | None = None) -> bool:
    d = mdir or get_model_dir()
    mf, tf = _find_model_files(d)
    return mf.is_file() and mf.stat().st_size > 1_000_000 and tf.is_file() and tf.stat().st_size > 100


def runtime_info() -> tuple[bool, str]:
    try:
        import sherpa_onnx  # noqa: PLC0415

        return True, getattr(sherpa_onnx, "__version__", "installed")
    except Exception:
        return False, ""


def _safe_ascii_dir(mdir: Path) -> Path:
    """为含中文/非 ASCII 路径的 Windows 目录解析纯 ASCII 入口，避免 C++ ONNX 打开失败。"""
    resolved = mdir.resolve()
    s = str(resolved)
    if s.isascii():
        return resolved
    if os.name == "nt":
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = ctypes.windll.kernel32.GetShortPathNameW(s, buf, 1024)
            if n and buf.value.isascii() and Path(buf.value).exists():
                return Path(buf.value)
        except Exception:
            pass
        try:
            h = hashlib.sha1(s.encode("utf-8")).hexdigest()[:10]
            junc = Path(tempfile.gettempdir()) / ("inquirycrm_sv_" + h)
            if junc.exists():
                try:
                    if junc.resolve() == resolved:
                        return junc
                except Exception:
                    pass
                if (junc / "tokens.txt").exists():
                    return junc
            else:
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(junc), s],
                    check=True,
                    capture_output=True,
                    creationflags=flags,
                )
                if junc.exists():
                    return junc
        except Exception:
            pass
    return resolved


def get_settings() -> dict:
    cfg = load_config()
    v = cfg.get("voice") or {}
    lang = str(v.get("language") or "auto").strip().lower()
    if lang not in VALID_LANGS:
        lang = "auto"
    return {
        "enabled": bool(v.get("enabled", True)),
        "language": lang,
        "use_itn": bool(v.get("use_itn", True)),
    }


def save_settings(body: dict) -> dict:
    cfg = load_config()
    cur = get_settings()
    if "enabled" in body:
        cur["enabled"] = bool(body["enabled"])
    if "language" in body:
        lang = str(body["language"] or "auto").strip().lower()
        if lang not in VALID_LANGS:
            lang = "auto"
        cur["language"] = lang
    if "use_itn" in body:
        cur["use_itn"] = bool(body["use_itn"])
    cfg["voice"] = cur
    save_config(cfg)
    return {"ok": True, "settings": cur, "status": status(), "message": "离线语音设置已保存"}


def status() -> dict:
    mdir = get_model_dir()
    rt_ok, rt_ver = runtime_info()
    m_ok = model_ready(mdir)
    mf, _ = _find_model_files(mdir)
    size_mb = round(mf.stat().st_size / (1024 * 1024), 1) if mf.exists() else 0.0
    st = get_settings()
    with _DL_LOCK:
        dl = dict(_DL_STATE)
    return {
        "ok": True,
        "engine": "SenseVoice-Small (int8 ONNX)",
        "ready": bool(rt_ok and m_ok),
        "enabled": st["enabled"],
        "runtime_installed": rt_ok,
        "runtime_version": rt_ver,
        "model_ready": m_ok,
        "model_dir": str(mdir),
        "model_size_mb": size_mb,
        "language": st["language"],
        "use_itn": st["use_itn"],
        "downloading": dl["downloading"],
        "progress": dl["progress"],
        "download_stage": dl["stage"],
        "error": dl["error"],
    }


def _get_recognizer(language: str, use_itn: bool):
    import sherpa_onnx  # noqa: PLC0415

    mdir = _safe_ascii_dir(get_model_dir())
    mf, tf = _find_model_files(mdir)
    if not mf.is_file() or not tf.is_file():
        raise FileNotFoundError("离线语音模型未安装")
    api_lang = "" if language in ("", "auto") else language
    key = (str(mf), str(tf), api_lang, bool(use_itn))
    global _REC, _REC_KEY
    with _LOCK:
        if _REC is None or _REC_KEY != key:
            threads = min(4, max(1, (os.cpu_count() or 2) // 2))
            _REC = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(mf),
                tokens=str(tf),
                num_threads=threads,
                language=api_lang,
                use_itn=bool(use_itn),
                provider="cpu",
                debug=False,
            )
            _REC_KEY = key
        return _REC


def decode_wav_bytes(raw: bytes) -> tuple:
    """将标准 16-bit PCM WAV 解码并重采样为 16kHz 单声道 float32 numpy 数组。"""
    import numpy as np  # noqa: PLC0415

    with wave.open(io.BytesIO(raw), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        nframes = wf.getnframes()
        pcm = wf.readframes(nframes)
    if channels not in (1, 2) or sampwidth != 2 or framerate <= 0:
        raise ValueError("仅支持 16-bit 单声道或立体声 WAV 音频")
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    if channels == 2:
        samples = samples.reshape(-1, 2).mean(axis=1)
    if samples.size == 0:
        raise ValueError("音频为空")
    dur = float(samples.size) / float(framerate)
    if framerate != 16000:
        new_len = max(1, int(round(samples.size * 16000.0 / float(framerate))))
        x_old = np.linspace(0.0, 1.0, samples.size, endpoint=False)
        x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
        samples = np.interp(x_new, x_old, samples).astype(np.float32)
    rms = float(np.sqrt(np.mean(samples * samples)))
    return samples, 16000, dur, rms


def _clean_text(text: str) -> str:
    cleaned = _TAG_RE.sub("", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def transcribe_wav_bytes(raw: bytes, language: str | None = None, use_itn: bool | None = None) -> dict:
    st = get_settings()
    lang = (language or st["language"] or "auto").strip().lower()
    if lang not in VALID_LANGS:
        lang = "auto"
    itn = st["use_itn"] if use_itn is None else bool(use_itn)

    rt_ok, _ = runtime_info()
    if not rt_ok:
        return {"ok": False, "code": "no_runtime", "message": "本机未安装 sherpa-onnx 离线识别运行时"}
    if not model_ready():
        return {"ok": False, "code": "no_model", "message": "离线语音模型尚未下载，请先在「系统设置 → 界面与网络」一键下载"}

    try:
        samples, sr, dur, rms = decode_wav_bytes(raw)
    except Exception as e:
        return {"ok": False, "code": "bad_audio", "message": "音频格式无效：%s" % e}

    if dur < 0.25:
        return {"ok": False, "code": "too_short", "message": "录音太短，请稍多说几个字"}
    if dur > 180.0:
        return {"ok": False, "code": "too_long", "message": "单段录音超过 3 分钟上限"}
    if rms < 0.0015:
        return {"ok": False, "code": "silence", "message": "未检测到清晰人声，请检查麦克风是否静音"}

    t0 = time.perf_counter()
    try:
        rec = _get_recognizer(lang, itn)
        with _LOCK:
            stream = rec.create_stream()
            stream.accept_waveform(sr, samples)
            rec.decode_stream(stream)
            raw_text = stream.result.text
            det_lang = getattr(stream.result, "lang", "") or lang
    except Exception as e:
        log("ERROR", "离线语音识别失败：%s" % e)
        return {"ok": False, "code": "infer_failed", "message": "离线识别失败：%s" % e}

    text = _clean_text(raw_text)
    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
    if not text:
        return {"ok": False, "code": "empty", "message": "未识别出有效文字，请靠近麦克风重试"}
    return {
        "ok": True,
        "text": text,
        "language": _clean_text(str(det_lang)) or lang,
        "duration_sec": round(dur, 2),
        "elapsed_ms": elapsed_ms,
    }


def transcribe_b64(audio_b64: str, language: str | None = None, use_itn: bool | None = None) -> dict:
    s = (audio_b64 or "").strip()
    if not s:
        return {"ok": False, "code": "empty_payload", "message": "未收到录音数据"}
    if "," in s and s.lower().startswith("data:"):
        s = s.split(",", 1)[1]
    try:
        raw = base64.b64decode(s, validate=True)
    except Exception:
        return {"ok": False, "code": "bad_base64", "message": "录音编码无效"}
    return transcribe_wav_bytes(raw, language=language, use_itn=use_itn)


def self_test() -> dict:
    rt_ok, _ = runtime_info()
    if not rt_ok:
        return {"ok": False, "message": "本机未安装 sherpa-onnx"}
    mdir = get_model_dir()
    if not model_ready(mdir):
        return {"ok": False, "message": "离线模型尚未安装，请先下载模型"}
    wav_dir = mdir / "test_wavs"
    sample = next((wav_dir / n for n in ("zh.wav", "en.wav") if (wav_dir / n).is_file()), None)
    if sample is None:
        _get_recognizer(get_settings()["language"], get_settings()["use_itn"])
        return {"ok": True, "text": "", "elapsed_ms": 0, "sample": "", "message": "离线引擎加载正常"}
    res = transcribe_wav_bytes(sample.read_bytes(), language="auto", use_itn=True)
    if not res.get("ok"):
        return res
    res["sample"] = sample.name
    res["message"] = "离线自检通过（%s · %d ms）：%s" % (sample.name, res["elapsed_ms"], res["text"])
    return res


def _download_worker() -> None:
    mdir = get_model_dir()
    mdir.mkdir(parents=True, exist_ok=True)
    tbz = mdir / "sense-voice.tar.bz2.part"
    try:
        with _DL_LOCK:
            _DL_STATE.update({"downloading": True, "progress": 1, "error": "", "stage": "正在连接模型源…"})

        def _update_prog(got: int, total: int) -> None:
            if total > 0:
                pct = min(88, max(2, int(got * 88 / total)))
                with _DL_LOCK:
                    _DL_STATE.update({"progress": pct, "stage": "下载模型中（%d / %d MB）" % (got // 1048576, total // 1048576)})

        try:
            import requests  # noqa: PLC0415

            with requests.get(MODEL_URL, stream=True, timeout=(15, 30), headers={"User-Agent": "InquiryCRM/7.0"}) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("Content-Length") or 0)
                got = 0
                with open(tbz, "wb") as f:
                    for buf in resp.iter_content(chunk_size=512 * 1024):
                        if buf:
                            f.write(buf)
                            got += len(buf)
                            _update_prog(got, total)
        except ImportError:
            import urllib.request  # noqa: PLC0415

            req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "InquiryCRM/7.0"})
            with urllib.request.urlopen(req, timeout=30) as resp, open(tbz, "wb") as f:
                total = int(resp.headers.get("Content-Length") or 0)
                got = 0
                while True:
                    buf = resp.read(512 * 1024)
                    if not buf:
                        break
                    f.write(buf)
                    got += len(buf)
                    _update_prog(got, total)

        with _DL_LOCK:
            _DL_STATE.update({"progress": 90, "stage": "正在解压模型文件…"})
        with tarfile.open(tbz, "r:bz2") as tf:
            for m in tf.getmembers():
                parts = Path(m.name).parts
                rel = Path(*parts[1:]) if len(parts) > 1 else Path(m.name)
                if not rel or rel.name == "." or ".." in rel.parts:
                    continue
                target = mdir / rel
                if m.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif m.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tf.extractfile(m) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
        tbz.unlink(missing_ok=True)
        with _DL_LOCK:
            _DL_STATE.update({"downloading": False, "progress": 100, "error": "", "stage": "离线模型已就绪"})
    except Exception as e:
        tbz.unlink(missing_ok=True)
        log("ERROR", "下载离线语音模型失败：%s" % e)
        with _DL_LOCK:
            _DL_STATE.update({"downloading": False, "progress": 0, "error": str(e), "stage": "下载失败"})


def start_download() -> dict:
    if model_ready():
        return {"ok": True, "already": True, "status": status(), "message": "离线模型已就绪，无需重复下载"}
    with _DL_LOCK:
        if _DL_STATE["downloading"]:
            return {"ok": True, "downloading": True, "status": status(), "message": "模型正在后台下载中"}
        _DL_STATE.update({"downloading": True, "progress": 1, "error": "", "stage": "准备下载…"})
    t = threading.Thread(target=_download_worker, daemon=True)
    t.start()
    return {"ok": True, "started": True, "status": status(), "message": "已开始后台下载 SenseVoice 离线模型（约 155MB）"}

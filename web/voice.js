/* ============================================================
   InquiryCRM v7 · 全局纯本地离线语音输入（SenseVoice · Alt + V）
   - 任意可见输入框 / 多行文本框 / contenteditable 获得焦点时，
     自动在右下方浮出极简「语音」胶囊；
   - 使用浏览器原生 Web Audio API 采集 16kHz 单声道 WAV，
     经本机 /api/voice/transcribe 离线转写后插入光标处并触发 input 事件。
   ============================================================ */
(() => {
  'use strict';

  const LANG_CYCLE = [
    ['auto', '中英'],
    ['zh', '中文'],
    ['en', '英文'],
  ];

  const state = {
    status: null,
    target: null,
    lang: 'auto',
    recording: false,
    busy: false,
    hideTimer: null,
    mediaStream: null,
    audioCtx: null,
    processor: null,
    analyser: null,
    chunks: [],
    actualRate: 16000,
    startedAt: 0,
    meterRaf: null,
    timerId: null,
    dlTimer: null,
  };

  let dock = null;

  function say(msg) {
    if (typeof window.toast === 'function') window.toast(msg);
  }

  function alertBox(msg, title) {
    if (typeof window.tdAlert === 'function') return window.tdAlert(msg, title || '离线语音输入');
    say(msg);
    return Promise.resolve();
  }

  function isVoiceTarget(el) {
    if (!el || el.nodeType !== 1) return false;
    if (!state.status || state.status.enabled === false) return false;
    if (el.closest('#v7VoiceDock') || el.closest('[data-no-voice="1"]')) return false;
    if (el.disabled || el.readOnly) return false;
    const tag = el.tagName;
    let ok = false;
    if (tag === 'TEXTAREA') {
      ok = true;
    } else if (tag === 'INPUT') {
      const t = (el.type || 'text').toLowerCase();
      ok = ['', 'text', 'search', 'email', 'url', 'tel'].includes(t);
    } else if (el.isContentEditable) {
      ok = true;
    }
    if (!ok) return false;
    const r = el.getBoundingClientRect();
    return r.width >= 88 && r.height >= 22;
  }

  function ensureDock() {
    if (dock) return dock;
    dock = document.createElement('div');
    dock.id = 'v7VoiceDock';
    dock.className = 'v7-voice-dock';
    dock.hidden = true;
    dock.setAttribute('role', 'region');
    dock.setAttribute('aria-label', '离线语音输入');
    dock.addEventListener('mousedown', (e) => {
      // 阻止点击胶囊按钮时把焦点从当前文本框偷走
      e.preventDefault();
    });
    document.body.appendChild(dock);
    return dock;
  }

  function langLabel(code) {
    const found = LANG_CYCLE.find((x) => x[0] === code);
    return found ? found[1] : '中英';
  }

  function formatSec(sec) {
    const s = Math.max(0, Math.floor(sec));
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return String(m).padStart(2, '0') + ':' + String(rem).padStart(2, '0');
  }

  function renderDock() {
    const el = ensureDock();
    if (!state.target) {
      el.hidden = true;
      return;
    }
    if (state.busy) {
      el.innerHTML = '<span class="v7-vd-busy">离线识别中…</span>';
    } else if (state.recording) {
      el.innerHTML =
        '<div class="v7-vd-rec">' +
          '<span class="v7-vd-dot" aria-hidden="true"></span>' +
          '<span class="v7-vd-bars" id="v7VdBars" aria-hidden="true">' +
            '<i class="v7-vd-bar"></i><i class="v7-vd-bar"></i><i class="v7-vd-bar"></i><i class="v7-vd-bar"></i><i class="v7-vd-bar"></i>' +
          '</span>' +
          '<span class="v7-vd-timer" id="v7VdTimer">00:00</span>' +
          '<button type="button" class="v7-vd-lang" id="v7VdLang" title="点击切换识别语言">' + langLabel(state.lang) + '</button>' +
          '<button type="button" class="v7-vd-act v7-vd-stop" id="v7VdStop" aria-label="完成录音并转写">完成</button>' +
          '<button type="button" class="v7-vd-act v7-vd-cancel" id="v7VdCancel" title="取消录音 (Esc)" aria-label="取消录音">✕</button>' +
        '</div>';
      const bLang = el.querySelector('#v7VdLang');
      const bStop = el.querySelector('#v7VdStop');
      const bCancel = el.querySelector('#v7VdCancel');
      if (bLang) bLang.onclick = cycleLang;
      if (bStop) bStop.onclick = stopAndTranscribe;
      if (bCancel) bCancel.onclick = cancelRecording;
    } else {
      el.innerHTML =
        '<button type="button" class="v7-vd-btn" id="v7VdStart" aria-label="点击开始语音输入 (Alt+V)">' +
          '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
            '<rect x="9" y="2" width="6" height="11" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><line x1="12" y1="17" x2="12" y2="21"/><line x1="8" y1="21" x2="16" y2="21"/>' +
          '</svg>' +
          '<span>语音</span>' +
        '</button>' +
        '<span class="v7-vd-kbd" aria-hidden="true">Alt+V</span>';
      const bStart = el.querySelector('#v7VdStart');
      if (bStart) bStart.onclick = () => startRecording(state.target);
    }
    el.hidden = false;
    repositionDock();
  }

  function repositionDock() {
    if (!dock || dock.hidden || !state.target) return;
    if (!document.body.contains(state.target)) {
      state.target = null;
      dock.hidden = true;
      return;
    }
    const r = state.target.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0 || r.bottom < 0 || r.top > window.innerHeight) {
      if (!state.recording && !state.busy) dock.hidden = true;
      return;
    }
    const dw = dock.offsetWidth || 118;
    const dh = dock.offsetHeight || 38;
    const isMulti = state.target.tagName === 'TEXTAREA' || r.height >= 72;
    let left = Math.round(r.right - dw - (isMulti ? 10 : 0));
    let top = isMulti ? Math.round(r.bottom - dh - 8) : Math.round(r.bottom + 6);
    if (!isMulti && top + dh > window.innerHeight - 10) {
      top = Math.round(r.top - dh - 6);
    }
    left = Math.max(8, Math.min(left, window.innerWidth - dw - 8));
    top = Math.max(8, Math.min(top, window.innerHeight - dh - 8));
    dock.style.transform = 'translate(' + left + 'px,' + top + 'px)';
  }

  function cycleLang() {
    const idx = LANG_CYCLE.findIndex((x) => x[0] === state.lang);
    const next = LANG_CYCLE[(idx + 1) % LANG_CYCLE.length];
    state.lang = next[0];
    const btn = document.getElementById('v7VdLang');
    if (btn) btn.textContent = next[1];
  }

  function cleanupAudio() {
    if (state.meterRaf) {
      cancelAnimationFrame(state.meterRaf);
      state.meterRaf = null;
    }
    if (state.timerId) {
      clearInterval(state.timerId);
      state.timerId = null;
    }
    if (state.processor) {
      try { state.processor.disconnect(); } catch (_) {}
      state.processor = null;
    }
    if (state.mediaStream) {
      try { state.mediaStream.getTracks().forEach((t) => t.stop()); } catch (_) {}
      state.mediaStream = null;
    }
    if (state.audioCtx) {
      try { state.audioCtx.close(); } catch (_) {}
      state.audioCtx = null;
    }
    state.analyser = null;
  }

  function downsampleTo16k(chunks, srcRate) {
    let totalLen = 0;
    for (let i = 0; i < chunks.length; i++) totalLen += chunks[i].length;
    const merged = new Float32Array(totalLen);
    let offset = 0;
    for (let i = 0; i < chunks.length; i++) {
      merged.set(chunks[i], offset);
      offset += chunks[i].length;
    }
    if (srcRate === 16000 || totalLen === 0) return merged;
    const ratio = srcRate / 16000;
    const outLen = Math.max(1, Math.round(totalLen / ratio));
    const out = new Float32Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const start = Math.floor(i * ratio);
      const end = Math.min(totalLen, Math.floor((i + 1) * ratio));
      let sum = 0;
      let cnt = 0;
      for (let j = start; j < end; j++) {
        sum += merged[j];
        cnt++;
      }
      out[i] = cnt ? (sum / cnt) : merged[Math.min(start, totalLen - 1)];
    }
    return out;
  }

  function encodeWav16kBase64(samples) {
    const dataLen = samples.length * 2;
    const buf = new ArrayBuffer(44 + dataLen);
    const v = new DataView(buf);
    const writeStr = (off, str) => {
      for (let i = 0; i < str.length; i++) v.setUint8(off + i, str.charCodeAt(i));
    };
    writeStr(0, 'RIFF');
    v.setUint32(4, 36 + dataLen, true);
    writeStr(8, 'WAVE');
    writeStr(12, 'fmt ');
    v.setUint32(16, 16, true);
    v.setUint16(20, 1, true);
    v.setUint16(22, 1, true);
    v.setUint32(24, 16000, true);
    v.setUint32(28, 32000, true);
    v.setUint16(32, 2, true);
    v.setUint16(34, 16, true);
    writeStr(36, 'data');
    v.setUint32(40, dataLen, true);
    let pos = 44;
    for (let i = 0; i < samples.length; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      v.setInt16(pos, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      pos += 2;
    }
    const bytes = new Uint8Array(buf);
    let bin = '';
    const step = 8192;
    for (let i = 0; i < bytes.length; i += step) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + step));
    }
    return btoa(bin);
  }

  function insertTextAtCursor(el, rawText) {
    const text = String(rawText || '');
    if (!el || !text) return;
    el.focus();
    if (el.isContentEditable) {
      try {
        document.execCommand('insertText', false, text);
      } catch (_) {
        el.textContent = (el.textContent || '') + text;
      }
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return;
    }
    const prev = el.value || '';
    const start = typeof el.selectionStart === 'number' ? el.selectionStart : prev.length;
    const end = typeof el.selectionEnd === 'number' ? el.selectionEnd : prev.length;
    const needSpace = start > 0 && /[A-Za-z0-9]$/.test(prev.slice(0, start)) && /^[A-Za-z0-9]/.test(text);
    const ins = (needSpace ? ' ' : '') + text;
    let ok = false;
    try {
      el.setSelectionRange(start, end);
      ok = document.execCommand('insertText', false, ins);
    } catch (_) {
      ok = false;
    }
    if (!ok || el.value === prev) {
      if (typeof el.setRangeText === 'function') {
        el.setRangeText(ins, start, end, 'end');
      } else {
        el.value = prev.slice(0, start) + ins + prev.slice(end);
        const pos = start + ins.length;
        el.setSelectionRange(pos, pos);
      }
    }
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  async function refreshStatus() {
    try {
      const r = await fetch('/api/voice/status', { cache: 'no-store' });
      const d = await r.json();
      if (d && d.ok) {
        state.status = d;
        state.lang = d.language || 'auto';
        renderSettingsPanel();
      }
      return d;
    } catch (_) {
      return null;
    }
  }

  async function startRecording(targetEl) {
    const el = isVoiceTarget(targetEl) ? targetEl : state.target;
    if (!el) {
      say('请先点击需要输入的文本框，再点击语音或按 Alt + V');
      return;
    }
    if (state.recording || state.busy) return;
    state.target = el;

    const st = state.status || await refreshStatus();
    if (st && !st.ready) {
      alertBox(
        '离线语音模型尚未准备就绪。请先前往「系统设置 → 界面与网络 → 离线语音输入」下载离线模型或检查本地运行时。',
        '离线语音尚未就绪'
      );
      return;
    }

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      alertBox(
        '当前浏览地址非本机（127.0.0.1 / localhost）或 HTTPS，浏览器安全策略限制调用麦克风。请改用本机地址访问后重试。',
        '无法访问麦克风'
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      if (ctx.state === 'suspended') await ctx.resume();
      const src = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      const proc = ctx.createScriptProcessor(4096, 1, 1);

      state.mediaStream = stream;
      state.audioCtx = ctx;
      state.analyser = analyser;
      state.processor = proc;
      state.actualRate = ctx.sampleRate || 16000;
      state.chunks = [];
      state.startedAt = Date.now();
      state.recording = true;

      proc.onaudioprocess = (ev) => {
        if (!state.recording) return;
        const ch = ev.inputBuffer.getChannelData(0);
        state.chunks.push(new Float32Array(ch));
      };
      src.connect(analyser);
      analyser.connect(proc);
      proc.connect(ctx.destination);

      renderDock();
      const freq = new Uint8Array(analyser.frequencyBinCount);
      const stepMeter = () => {
        if (!state.recording || !state.analyser) return;
        state.analyser.getByteFrequencyData(freq);
        const bars = document.querySelectorAll('#v7VdBars .v7-vd-bar');
        if (bars.length) {
          for (let i = 0; i < bars.length; i++) {
            const val = freq[2 + i * 3] || 0;
            const h = Math.max(4, Math.min(16, Math.round(4 + (val / 255) * 12)));
            bars[i].style.height = h + 'px';
          }
        }
        state.meterRaf = requestAnimationFrame(stepMeter);
      };
      state.meterRaf = requestAnimationFrame(stepMeter);

      state.timerId = setInterval(() => {
        if (!state.recording) return;
        const sec = (Date.now() - state.startedAt) / 1000;
        const tm = document.getElementById('v7VdTimer');
        if (tm) tm.textContent = formatSec(sec);
        if (sec >= 120) {
          say('单段录音已达 120 秒上限，正在自动识别');
          stopAndTranscribe();
        }
      }, 250);
    } catch (e) {
      cleanupAudio();
      state.recording = false;
      renderDock();
      const name = (e && e.name) || '';
      if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
        alertBox('浏览器拒绝了麦克风权限，请在地址栏左侧允许使用麦克风后再试。', '需要麦克风权限');
      } else if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
        alertBox('未检测到可用的麦克风设备，请确认电脑已连接麦克风。', '未找到麦克风');
      } else {
        alertBox('打开麦克风失败：' + (e && e.message ? e.message : String(e)), '录音启动失败');
      }
    }
  }

  function cancelRecording() {
    if (!state.recording) return;
    state.recording = false;
    state.chunks = [];
    cleanupAudio();
    renderDock();
    say('已取消本次录音');
  }

  async function stopAndTranscribe() {
    if (!state.recording || state.busy) return;
    state.recording = false;
    const chunks = state.chunks.slice();
    const rate = state.actualRate;
    const target = state.target;
    state.chunks = [];
    cleanupAudio();

    if (!chunks.length) {
      renderDock();
      say('未录到音频，请重试');
      return;
    }

    state.busy = true;
    renderDock();
    try {
      const pcm16k = downsampleTo16k(chunks, rate);
      const b64 = encodeWav16kBase64(pcm16k);
      const resp = await fetch('/api/voice/transcribe', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          audio_b64: b64,
          language: state.lang,
          use_itn: state.status ? state.status.use_itn : true,
        }),
      });
      const res = await resp.json();
      state.busy = false;
      renderDock();
      if (!res || !res.ok) {
        say((res && res.message) || '离线识别失败，请重试');
        return;
      }
      insertTextAtCursor(target, res.text);
      say('已输入 ' + res.text.length + ' 字（离线 ' + (res.elapsed_ms || 0) + ' ms）');
    } catch (e) {
      state.busy = false;
      renderDock();
      say('离线转写请求异常：' + (e && e.message ? e.message : String(e)));
    }
  }

  /* ================= 设置页：离线语音面板控制 ================= */
  function renderSettingsPanel() {
    const st = state.status;
    if (!st) return;
    const en = document.getElementById('sVoiceEnabled');
    const lg = document.getElementById('sVoiceLang');
    const itn = document.getElementById('sVoiceItn');
    const box = document.getElementById('voiceStatusBox');
    const dlBtn = document.getElementById('btnVoiceDownload');
    const testBtn = document.getElementById('btnVoiceTest');

    if (en) en.checked = st.enabled !== false;
    if (lg && st.language) lg.value = st.language;
    if (itn) itn.checked = st.use_itn !== false;

    if (box) {
      if (st.downloading) {
        box.innerHTML =
          '<div><b>' + (st.download_stage || '正在下载离线语音模型…') + '</b></div>' +
          '<span class="v7-vstat-badge warn">' + (st.progress || 0) + '%</span>';
      } else if (st.ready) {
        box.innerHTML =
          '<div><b>' + st.engine + '</b> · 模型已就绪（' + st.model_size_mb + ' MB · 全程离线运行）</div>' +
          '<span class="v7-vstat-badge">已就绪</span>';
      } else {
        const lack = !st.runtime_installed
          ? '未检测到 sherpa-onnx 运行时'
          : '离线模型尚未下载（约 155 MB）';
        box.innerHTML =
          '<div><b>' + st.engine + '</b> · ' + lack + (st.error ? '（' + st.error + '）' : '') + '</div>' +
          '<span class="v7-vstat-badge warn">未就绪</span>';
      }
    }
    if (dlBtn) {
      dlBtn.hidden = !!st.ready;
      dlBtn.disabled = !!st.downloading || !st.runtime_installed;
      dlBtn.textContent = st.downloading ? ('下载中 ' + (st.progress || 0) + '%') : '下载离线模型';
    }
    if (testBtn) {
      testBtn.disabled = !st.ready;
    }
  }

  function initSettingsPanel() {
    const btnSave = document.getElementById('btnVoiceSave');
    const btnTest = document.getElementById('btnVoiceTest');
    const btnDl = document.getElementById('btnVoiceDownload');
    if (btnSave) {
      btnSave.onclick = async () => {
        const enabled = !!(document.getElementById('sVoiceEnabled') && document.getElementById('sVoiceEnabled').checked);
        const language = (document.getElementById('sVoiceLang') && document.getElementById('sVoiceLang').value) || 'auto';
        const use_itn = !!(document.getElementById('sVoiceItn') && document.getElementById('sVoiceItn').checked);
        const r = await fetch('/api/voice/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled, language, use_itn }),
        });
        const d = await r.json();
        if (d && d.ok) {
          state.status = d.status || state.status;
          state.lang = language;
          if (!enabled && state.target) {
            state.target = null;
            renderDock();
          }
          renderSettingsPanel();
          say(d.message || '语音设置已保存');
        }
      };
    }
    if (btnTest) {
      btnTest.onclick = async () => {
        btnTest.disabled = true;
        const oldTxt = btnTest.textContent;
        btnTest.textContent = '自检识别中…';
        try {
          const r = await fetch('/api/voice/test', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: '{}',
          });
          const d = await r.json();
          const tip = document.getElementById('voiceTip');
          if (d && d.ok) {
            if (tip) tip.textContent = d.message;
            say('离线自检通过（' + (d.elapsed_ms || 0) + ' ms）');
          } else {
            say((d && d.message) || '离线自检失败');
          }
        } finally {
          btnTest.disabled = false;
          btnTest.textContent = oldTxt;
        }
      };
    }
    if (btnDl) {
      btnDl.onclick = async () => {
        const r = await fetch('/api/voice/download', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: '{}',
        });
        const d = await r.json();
        if (d && d.status) {
          state.status = d.status;
          renderSettingsPanel();
        }
        if (d && d.message) say(d.message);
        if (state.dlTimer) clearInterval(state.dlTimer);
        state.dlTimer = setInterval(async () => {
          const st = await refreshStatus();
          if (st && !st.downloading) {
            clearInterval(state.dlTimer);
            state.dlTimer = null;
          }
        }, 1200);
      };
    }
  }

  function boot() {
    ensureDock();
    initSettingsPanel();
    refreshStatus();

    document.addEventListener('focusin', (e) => {
      if (state.recording || state.busy) return;
      if (state.hideTimer) {
        clearTimeout(state.hideTimer);
        state.hideTimer = null;
      }
      if (isVoiceTarget(e.target)) {
        state.target = e.target;
        renderDock();
      }
    });

    document.addEventListener('focusout', (e) => {
      if (state.recording || state.busy) return;
      if (state.hideTimer) clearTimeout(state.hideTimer);
      state.hideTimer = setTimeout(() => {
        const active = document.activeElement;
        if (active && isVoiceTarget(active)) {
          state.target = active;
          renderDock();
        } else if (!active || !active.closest('#v7VoiceDock')) {
          state.target = null;
          renderDock();
        }
      }, 180);
    });

    document.addEventListener('keydown', (e) => {
      if (e.altKey && !e.ctrlKey && !e.metaKey && e.code === 'KeyV') {
        e.preventDefault();
        if (state.recording) {
          stopAndTranscribe();
        } else {
          const active = document.activeElement;
          startRecording(isVoiceTarget(active) ? active : state.target);
        }
        return;
      }
      if (e.key === 'Escape' && state.recording) {
        e.preventDefault();
        e.stopPropagation();
        cancelRecording();
      }
    }, true);

    window.addEventListener('scroll', () => {
      if (dock && !dock.hidden) repositionDock();
    }, true);
    window.addEventListener('resize', () => {
      if (dock && !dock.hidden) repositionDock();
    });

    const settingsView = document.getElementById('view-settings');
    if (settingsView && typeof MutationObserver !== 'undefined') {
      new MutationObserver(() => {
        if (settingsView.classList.contains('active')) refreshStatus();
      }).observe(settingsView, { attributes: true, attributeFilter: ['class'] });
    }
  }

  window.TDVoice = {
    status: () => state.status,
    refreshStatus,
    start: (el) => startRecording(el || state.target),
    stop: stopAndTranscribe,
    cancel: cancelRecording,
    reposition: repositionDock,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();

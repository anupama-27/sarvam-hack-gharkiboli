/* Shared helpers: API calls, DOM building, microphone recording, WAV conversion. */
window.Awaaz = (() => {
  async function api(path, options = {}) {
    const response = await fetch(path, options);
    let body = null;
    try { body = await response.json(); } catch (_) { /* non-JSON error body */ }
    if (!response.ok) {
      const detail = body && body.detail;
      throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status})`);
    }
    return body;
  }

  function form(fields) {
    const data = new FormData();
    for (const [key, value] of Object.entries(fields)) {
      if (value instanceof Blob) data.append(key, value, key === "audio" ? "message" + extFor(value) : "file");
      else data.append(key, value);
    }
    return data;
  }

  function extFor(blob) {
    const type = blob.type;
    if (type.includes("webm")) return ".webm";
    if (type.includes("mp4")) return ".m4a";
    if (type.includes("ogg")) return ".ogg";
    if (type.includes("wav")) return ".wav";
    return ".webm";
  }

  // Build DOM with textContent only, so message text can never inject HTML.
  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else if (value !== null && value !== undefined && value !== false) node.setAttribute(key, value);
    }
    for (const child of children.flat()) {
      if (child !== null && child !== undefined && child !== false) {
        node.append(child.nodeType ? child : document.createTextNode(child));
      }
    }
    return node;
  }

  async function startRecording() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error("Microphone needs HTTPS. Open the https:// link, or localhost.");
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      if (err.name === "NotAllowedError") {
        throw new Error("Microphone is blocked. Open this page in Chrome or Safari (not an embedded/VS Code browser), allow the mic from the address bar, and check macOS Settings > Privacy > Microphone.");
      }
      if (err.name === "NotFoundError") throw new Error("No microphone found.");
      throw err;
    }
    const mime = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm", "audio/ogg"]
      .find((type) => window.MediaRecorder && MediaRecorder.isTypeSupported(type));
    const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    const chunks = [];
    const startedAt = performance.now();
    recorder.ondataavailable = (event) => event.data.size && chunks.push(event.data);
    recorder.start();
    const release = () => stream.getTracks().forEach((track) => track.stop());
    return {
      stop: () => new Promise((resolve) => {
        recorder.onstop = () => {
          release();
          resolve({ blob: new Blob(chunks, { type: recorder.mimeType }), seconds: (performance.now() - startedAt) / 1000 });
        };
        if (recorder.state !== "inactive") recorder.stop(); else recorder.onstop();
      }),
      cancel: () => { recorder.onstop = release; if (recorder.state !== "inactive") recorder.stop(); else release(); },
    };
  }

  // Voice cloning wants a clean WAV; browsers record webm/mp4, so convert here (mono, 16 kHz).
  async function toWav(blob) {
    const context = new (window.AudioContext || window.webkitAudioContext)();
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    context.close();
    const rate = 16000;
    const offline = new OfflineAudioContext(1, Math.ceil(decoded.duration * rate), rate);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const samples = (await offline.startRendering()).getChannelData(0);
    const buffer = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buffer);
    const write = (offset, text) => [...text].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
    write(0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true); write(8, "WAVEfmt ");
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true);
    view.setUint16(34, 16, true); write(36, "data"); view.setUint32(40, samples.length * 2, true);
    samples.forEach((sample, i) => {
      const clamped = Math.max(-1, Math.min(1, sample));
      view.setInt16(44 + i * 2, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    });
    return new Blob([buffer], { type: "audio/wav" });
  }

  // Static, trusted SVG markup for a few line icons.
  const ICONS = {
    mic: '<svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>',
    stop: '<svg viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>',
    send: '<svg viewBox="0 0 24 24"><path d="M4 12 20 4l-5 16-3-7-8-1z"/></svg>',
  };
  function icon(name) {
    const span = document.createElement("span");
    span.className = "icon";
    span.innerHTML = ICONS[name];
    return span;
  }

  // One shared <audio> so only one clip plays at a time; each player is a compact button.
  const shared = new Audio();
  let active = null;
  function voice(url, label, rate = 1) {
    const fill = el("span", { class: "vp-fill" });
    const button = el("button", { class: "vp", type: "button", "aria-label": `Play: ${label}` },
      el("span", { class: "vp-btn" }), el("span", { class: "vp-track" }, fill), el("span", { text: label }));
    button.addEventListener("click", () => {
      if (active && active.button === button && !shared.paused) return shared.pause();
      if (!active || active.button !== button) {
        if (active) active.button.classList.remove("playing");
        active = { button, fill };
        shared.src = url;
      }
      shared.preservesPitch = true;
      shared.playbackRate = rate;
      shared.play().catch(() => {});
    });
    return button;
  }
  shared.addEventListener("play", () => active && active.button.classList.add("playing"));
  shared.addEventListener("pause", () => active && active.button.classList.remove("playing"));
  shared.addEventListener("timeupdate", () => {
    if (active && shared.duration) active.fill.style.width = `${(shared.currentTime / shared.duration) * 100}%`;
  });
  shared.addEventListener("ended", () => active && (active.fill.style.width = "0"));

  return { api, form, el, startRecording, toWav, icon, voice };
})();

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
        throw new Error("Microphone is blocked. Open http://localhost:8777 in Chrome or Safari (not an embedded/VS Code browser), allow the mic in the address bar, and check macOS Settings > Privacy > Microphone.");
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

  return { api, form, el, startRecording, toWav };
})();

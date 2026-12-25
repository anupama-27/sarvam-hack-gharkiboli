(() => {
  const { api, form, el, startRecording } = Awaaz;
  const code = location.pathname.split("/")[2];
  const $ = (id) => document.getElementById(id);
  const SILENT_WAV = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=";
  const MIN_SECONDS = 0.8;
  const EMOJI = { start: "▶️", hold: "🎙️", listening: "🔴", sending: "⏳", replay: "🔁", waiting: "" };

  const player = new Audio();
  let family = null;
  let ui = {};
  let current = null;
  let queue = [];
  let playing = false;
  const seen = new Set();

  // Her labels were translated into her language at setup; icons alone if that was unavailable.
  const label = (key) => [EMOJI[key], ui[key]].filter(Boolean).join(" ");

  async function playNext() {
    if (playing || !queue.length) return;
    playing = true;
    current = queue.shift();
    showCurrent();
    try {
      player.src = current.audio_url;
      await player.play();
      api(`/api/families/${code}/messages/${current.id}/played`, { method: "POST" }).catch(() => {});
    } catch (_) {
      playing = false; // autoplay blocked or offline: the replay button stays visible
    }
  }
  player.addEventListener("ended", () => { playing = false; playNext(); });

  function showCurrent() {
    $("say").textContent = current ? current.translated_text : "";
    $("replay").hidden = !current;
  }

  async function poll() {
    let messages;
    try { messages = await api(`/api/families/${code}/messages?viewer=grandma`); } catch (_) { return; }
    for (const message of messages) {
      if (seen.has(message.id)) continue;
      seen.add(message.id);
      if (!message.played) queue.push(message);
    }
    if (!current && !queue.length && messages.length) { current = messages[messages.length - 1]; showCurrent(); }
    playNext();
  }

  $("replay").addEventListener("click", () => {
    if (!current) return;
    player.pause();
    playing = true;
    player.src = current.audio_url;
    player.play().catch(() => { playing = false; });
  });

  // ---- hold to talk ----
  const talk = $("talk");
  let session = null;
  let holding = false;
  let busy = false;

  talk.addEventListener("contextmenu", (event) => event.preventDefault());
  talk.addEventListener("pointerdown", async (event) => {
    event.preventDefault();
    if (busy || holding) return;
    holding = true;
    try { talk.setPointerCapture(event.pointerId); } catch (_) { /* not supported */ }
    player.pause();
    playing = false;
    $("status").textContent = "";
    let started;
    try { started = await startRecording(); }
    catch (_) { holding = false; $("status").textContent = "⚠️🎙️"; return; }
    if (!holding) { started.cancel(); return; } // finger lifted while the mic was starting
    session = started;
    talk.classList.add("live");
    talk.textContent = label("listening");
  });

  async function release() {
    holding = false;
    if (!session) return;
    const finished = session;
    session = null;
    talk.classList.remove("live");
    talk.textContent = label("hold");
    const { blob, seconds } = await finished.stop();
    if (seconds < MIN_SECONDS) return;
    busy = true;
    talk.textContent = label("sending");
    try {
      await api(`/api/families/${code}/messages/to-child`, { method: "POST", body: form({ audio: blob }) });
      $("status").textContent = "✅";
    } catch (_) {
      $("status").textContent = "⚠️";
    } finally {
      busy = false;
      talk.textContent = label("hold");
      setTimeout(() => ($("status").textContent = ""), 3000);
    }
  }
  talk.addEventListener("pointerup", release);
  talk.addEventListener("pointercancel", release);

  // ---- start ----
  $("start").addEventListener("click", async () => {
    player.src = SILENT_WAV; // a user tap unlocks audio so later messages can autoplay
    player.play().catch(() => {});
    try { (await navigator.mediaDevices.getUserMedia({ audio: true })).getTracks().forEach((t) => t.stop()); }
    catch (_) { /* she will be asked again when she first holds the button */ }
    $("start").hidden = true;
    talk.hidden = false;
    talk.textContent = label("hold");
    poll();
    setInterval(poll, 4000);
    document.addEventListener("visibilitychange", () => !document.hidden && poll());
  });

  async function init() {
    try { family = await api(`/api/families/${code}`); } catch (_) { return; }
    ui = family.ui || {};
    document.documentElement.lang = family.grandma_lang;
    document.title = family.child_name;
    $("portrait").replaceWith(family.photo_url
      ? el("img", { id: "portrait", class: "portrait", src: family.photo_url, alt: family.child_name })
      : el("div", { id: "portrait", class: "portrait", text: family.child_name.charAt(0).toUpperCase() }));
    $("who").textContent = family.child_name;
    $("start").textContent = label("start");
    $("replay").textContent = label("replay");
  }
  init();
})();

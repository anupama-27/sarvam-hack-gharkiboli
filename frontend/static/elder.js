(() => {
  const { api, form, el, startRecording } = Awaaz;
  const token = location.pathname.split("/")[2];
  const base = `/api/e/${token}`;
  const $ = (id) => document.getElementById(id);
  const SILENT_WAV = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=";
  const MIN_SECONDS = 0.8;
  const EMOJI = { start: "▶️", hold: "🎙️", listening: "🔴", sending: "⏳", replay: "🔁", home: "🏠" };

  const player = new Audio();
  let me = null;
  let ui = {};
  let child = null;
  let current = null;
  let queue = [];
  let playing = false;
  let seen = new Set();

  // Labels were translated into her language at setup; icons alone if that was unavailable.
  const label = (key) => [EMOJI[key], ui[key]].filter(Boolean).join(" ");

  function show(view) {
    for (const name of ["startView", "homeView", "talkView"]) $(name).hidden = name !== view;
  }

  function face(person, cls) {
    return person.photo_url
      ? el("img", { class: cls, src: person.photo_url, alt: person.name })
      : el("div", { class: cls, text: person.name.charAt(0).toUpperCase() });
  }

  function renderTiles() {
    $("tiles").replaceChildren(...me.children.map((c) => el("button", { class: "tile", type: "button", onclick: () => open(c.id) },
      face(c, "tile-photo"),
      el("div", { class: "tile-name", text: c.name }),
      c.unplayed ? el("span", { class: "badge", text: String(c.unplayed) }) : null)));
  }

  // ---------- one grandchild's messages ----------
  function open(childId) {
    child = me.children.find((c) => c.id === childId);
    player.pause();
    playing = false;
    current = null;
    queue = [];
    seen = new Set();
    $("portrait").replaceWith(Object.assign(face(child, "portrait"), { id: "portrait" }));
    $("who").textContent = child.name;
    $("homeBtn").hidden = me.children.length < 2;
    showCurrent();
    show("talkView");
    pollMessages();
  }

  function goHome() {
    child = null;
    player.pause();
    playing = false;
    renderTiles();
    show("homeView");
  }
  $("homeBtn").addEventListener("click", goHome);

  function showCurrent() {
    $("say").textContent = current ? current.native : "";
    $("note").textContent = current && current.note ? current.note : "";
    $("replay").hidden = !current;
  }

  async function playNext() {
    if (playing || !queue.length) return;
    playing = true;
    current = queue.shift();
    showCurrent();
    try {
      player.src = current.audio_url;
      await player.play();
      api(`${base}/messages/${current.id}/played`, { method: "POST" }).catch(() => {});
    } catch (_) {
      playing = false; // autoplay blocked or offline: the replay button stays visible
    }
  }
  player.addEventListener("ended", () => { playing = false; playNext(); });

  async function pollMessages() {
    if (!child) return;
    const forChild = child.id;
    let messages;
    try { messages = await api(`${base}/messages?child_id=${forChild}`); } catch (_) { return; }
    if (!child || child.id !== forChild) return;
    for (const m of messages) {
      if (seen.has(m.id)) continue;
      seen.add(m.id);
      if (!m.played) queue.push(m);
    }
    if (!current && !queue.length && messages.length) { current = messages[messages.length - 1]; showCurrent(); }
    playNext();
  }

  async function poll() {
    try { me = await api(base); } catch (_) { return; }
    if (child) pollMessages();
    else if (!$("homeView").hidden) renderTiles();
  }

  $("replay").addEventListener("click", () => {
    if (!current) return;
    player.pause();
    playing = true;
    player.src = current.audio_url;
    player.play().catch(() => { playing = false; });
  });

  // ---------- hold to talk ----------
  const talk = $("talk");
  let session = null;
  let holding = false;
  let busy = false;

  talk.addEventListener("contextmenu", (event) => event.preventDefault());
  talk.addEventListener("pointerdown", async (event) => {
    event.preventDefault();
    if (busy || holding || !child) return;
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
      await api(`${base}/messages`, { method: "POST", body: form({ audio: blob, child_id: child.id }) });
      $("status").textContent = "✅";
    } catch (_) {
      $("status").textContent = "⚠️";
    } finally {
      busy = false;
      talk.textContent = label("hold");
      setTimeout(() => { $("status").textContent = ""; }, 3000);
    }
  }
  talk.addEventListener("pointerup", release);
  talk.addEventListener("pointercancel", release);

  // ---------- start ----------
  $("start").addEventListener("click", async () => {
    player.src = SILENT_WAV; // a tap unlocks audio so later messages can play by themselves
    player.play().catch(() => {});
    try { (await navigator.mediaDevices.getUserMedia({ audio: true })).getTracks().forEach((t) => t.stop()); }
    catch (_) { /* she'll be asked again the first time she holds the button */ }
    talk.textContent = label("hold");
    if (me.children.length === 1) open(me.children[0].id);
    else goHome();
    setInterval(poll, 4000);
    document.addEventListener("visibilitychange", () => !document.hidden && poll());
  });

  async function init() {
    try { me = await api(base); } catch (_) { return; }
    ui = me.ui || {};
    document.documentElement.lang = me.lang;
    $("start").textContent = label("start");
    $("replay").textContent = label("replay");
    $("homeBtn").textContent = label("home");
  }
  init();
})();

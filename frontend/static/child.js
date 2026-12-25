(() => {
  const { api, form, el, startRecording, toWav } = Awaaz;
  const code = location.pathname.split("/")[2];
  const $ = (id) => document.getElementById(id);
  const ALERT_AT = 0.6;
  const MAX_REFERENCE_SECONDS = 15;
  const MIN_REFERENCE_SECONDS = 8;
  let family = null;
  let timelineSignature = "";

  function showError(message) {
    $("error").textContent = message;
    $("error").hidden = !message;
  }

  async function guarded(button, label, work) {
    const original = button.textContent;
    button.disabled = true;
    button.textContent = label;
    showError("");
    try { return await work(); }
    catch (error) { showError(error.message); }
    finally { button.disabled = false; button.textContent = original; }
  }

  function render() {
    $("subtitle").textContent = `Talking with ${family.grandma_name} in ${family.grandma_lang_label}`;
    $("voiceCard").hidden = family.has_voice;
    $("shareCard").hidden = false;
    $("shareTitle").textContent = family.has_voice ? "Give her the link" : "2. Give her the link";
    $("chatCard").hidden = !family.has_voice;
    $("podcastCard").hidden = !family.has_voice;
    $("link").value = `${location.origin}/g/${code}`;
  }

  // ---- voice setup ----
  let reference = null;
  let session = null;
  let ticker = null;

  async function stopReference() {
    clearInterval(ticker);
    const { blob, seconds } = await session.stop();
    session = null;
    $("recBtn").textContent = "🎙️ Record again";
    $("recBar").style.width = "0";
    reference = { blob, seconds };
    $("preview").src = URL.createObjectURL(blob);
    $("preview").hidden = false;
    const long = seconds >= MIN_REFERENCE_SECONDS;
    $("useBtn").hidden = !long;
    $("recStatus").textContent = long ? `${seconds.toFixed(0)} seconds recorded` : "Too short. Please record at least 10 seconds.";
  }

  $("recBtn").addEventListener("click", async () => {
    showError("");
    if (session) return stopReference();
    try { session = await startRecording(); } catch (error) { return showError(error.message); }
    $("recBtn").textContent = "⏹️ Stop";
    $("useBtn").hidden = true;
    const startedAt = performance.now();
    ticker = setInterval(() => {
      const elapsed = (performance.now() - startedAt) / 1000;
      $("recBar").style.width = `${Math.min(100, (elapsed / MAX_REFERENCE_SECONDS) * 100)}%`;
      $("recStatus").textContent = `${elapsed.toFixed(0)}s`;
      if (elapsed >= MAX_REFERENCE_SECONDS) stopReference();
    }, 200);
  });

  $("useBtn").addEventListener("click", () => guarded($("useBtn"), "Cloning your voice...", async () => {
    if (!$("consent").checked) throw new Error("Please tick the consent box first.");
    const wav = await toWav(reference.blob);
    family = await api(`/api/families/${code}/voice`, { method: "POST", body: form({ audio: wav, consent: "true" }) });
    render();
    refreshStarters();
  }));

  // ---- share + photo ----
  $("copyBtn").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("link").value);
    $("copyBtn").textContent = "Copied ✓";
    setTimeout(() => ($("copyBtn").textContent = "Copy"), 1500);
  });
  $("photo").addEventListener("change", async () => {
    const file = $("photo").files[0];
    if (!file) return;
    $("photoStatus").textContent = "Uploading...";
    try {
      await api(`/api/families/${code}/photo`, { method: "POST", body: form({ photo: file }) });
      $("photoStatus").textContent = "Photo saved ✓";
    } catch (error) { $("photoStatus").textContent = ""; showError(error.message); }
  });

  // ---- timeline ----
  function audioPlayer(url, label) {
    return url ? el("div", {}, el("small", { text: label }), el("audio", { controls: true, preload: "none", src: url })) : null;
  }

  function bubble(message) {
    if (message.direction === "to_grandma") {
      return el("div", { class: "bubble mine" },
        el("div", { text: message.original_text }),
        el("div", { class: "native", lang: family.grandma_lang, text: message.translated_text }),
        audioPlayer(message.audio_url, "What she hears (your cloned voice)"),
        el("div", { class: "meta" }, el("span", { class: "tag", text: "AI voice" }), " ",
          message.played ? el("span", { class: "ok", text: `✓ ${family.grandma_name} heard it` }) : "Not heard yet"));
    }
    const badges = [];
    if ((message.flags.health || 0) >= ALERT_AT) badges.push(el("span", { class: "tag alert", text: `Possible health mention (${Math.round(message.flags.health * 100)}%)` }));
    if ((message.flags.lonely || 0) >= ALERT_AT) badges.push(el("span", { class: "tag alert", text: `May be feeling lonely (${Math.round(message.flags.lonely * 100)}%)` }));
    return el("div", { class: "bubble" },
      el("div", { text: message.translated_text }),
      el("div", { class: "native", lang: family.grandma_lang, text: message.original_text }),
      audioPlayer(message.original_audio_url, `${family.grandma_name}'s own voice`),
      badges.length ? el("div", { class: "meta" }, ...badges) : null);
  }

  async function refreshTimeline() {
    const messages = await api(`/api/families/${code}/messages`);
    const signature = messages.map((m) => `${m.id}:${m.played}`).join(",");
    if (signature === timelineSignature) return;
    timelineSignature = signature;
    const box = $("timeline");
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
    box.replaceChildren(...(messages.length
      ? messages.map(bubble)
      : [el("div", { class: "empty", text: "No messages yet. Say hello 👋" })]));
    if (atBottom) box.scrollTop = box.scrollHeight;
  }

  // ---- composing ----
  async function send(payload, button, label) {
    await guarded(button, label, async () => {
      await api(`/api/families/${code}/messages/to-grandma`, { method: "POST", body: form(payload) });
      $("text").value = "";
      $("sendStatus").textContent = "Sent ✓";
      await refreshTimeline();
      refreshStarters();
    });
  }

  $("sendBtn").addEventListener("click", () => {
    const text = $("text").value.trim();
    if (!text) return showError("Type a message first.");
    $("sendStatus").textContent = "";
    send({ text }, $("sendBtn"), "Translating & speaking...");
  });

  let message = null;
  $("micBtn").addEventListener("click", async () => {
    showError("");
    if (message) {
      const { blob, seconds } = await message.stop();
      message = null;
      $("micBtn").textContent = "🎙️ Speak";
      if (seconds < 0.7) return showError("That was too short.");
      return send({ audio: blob }, $("micBtn"), "Sending...");
    }
    try { message = await startRecording(); } catch (error) { return showError(error.message); }
    $("micBtn").textContent = "⏹️ Stop & send";
  });

  async function refreshStarters() {
    if (!family.has_voice) return;
    const { starters } = await api(`/api/families/${code}/starters`);
    $("chips").replaceChildren(...starters.map((s) => el("button", {
      class: "chip", type: "button", text: s, onclick: () => { $("text").value = s; $("text").focus(); },
    })));
  }

  // ---- podcast ----
  function showPodcast(podcast) {
    $("podResult").replaceChildren(
      el("audio", { controls: true, src: podcast.audio_url }),
      el("div", { class: "script", text: podcast.script_en }));
    $("podBtn").hidden = true;
  }
  $("podBtn").addEventListener("click", () => guarded($("podBtn"), "Writing and recording...", async () => {
    showPodcast((await api(`/api/families/${code}/podcast`, { method: "POST" })).podcast);
  }));

  async function init() {
    try {
      family = await api(`/api/families/${code}`);
    } catch (error) { return showError(error.message); }
    $("title").textContent = `Ghar Ki Boli 🏡 — ${family.child_name}`;
    render();
    if (family.has_voice) {
      refreshStarters();
      const { podcast } = await api(`/api/families/${code}/podcast`);
      if (podcast) showPodcast(podcast);
    }
    await refreshTimeline();
    setInterval(() => family.has_voice && refreshTimeline().catch(() => {}), 5000);
  }
  init();
})();

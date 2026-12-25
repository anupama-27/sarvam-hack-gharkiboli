(() => {
  const { api, form, el, startRecording, toWav } = Awaaz;
  const token = location.pathname.split("/")[2];
  const base = `/api/c/${token}`;
  const $ = (id) => document.getElementById(id);
  const ALERT_AT = 0.6;
  const MAX_REFERENCE_SECONDS = 15;
  const MIN_REFERENCE_SECONDS = 8;
  const pct = (value) => `${Math.round((value || 0) * 100)}%`;
  let home = null;
  let elder = null;
  let attached = null; // a learned phrase that goes out in the real voice
  let signature = "";
  const results = {}; // last practice result per phrase

  localStorage.setItem("gkb_token", token);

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

  const setAll = (cls, text) => document.querySelectorAll(`.${cls}`).forEach((node) => { node.textContent = text; });

  document.addEventListener("click", async (event) => {
    const button = event.target.closest(".copy");
    if (!button) return;
    await navigator.clipboard.writeText($(button.dataset.target).value);
    button.textContent = "Copied ✓";
    setTimeout(() => { button.textContent = "Copy"; }, 1500);
  });

  // ---------- layout ----------
  function renderTabs() {
    $("tabs").replaceChildren(
      ...home.elders.map((e) => el("button", {
        class: `tab${elder && e.id === elder.id ? " on" : ""}`, type: "button",
        text: `${e.name} · ${e.lang_label}${e.whatsapp_connected ? " · WhatsApp" : ""}`, onclick: () => selectElder(e.id),
      })),
      el("button", { class: "tab add", type: "button", text: "+ Grandparent", onclick: () => { $("addElder").hidden = !$("addElder").hidden; } }));
  }

  function renderPage() {
    const hasVoice = home.me.has_voice;
    $("title").textContent = `Ghar Ki Boli 🏡 · ${home.me.name}`;
    $("subtitle").textContent = home.children.length > 1 ? `Family: ${home.children.map((c) => c.name).join(", ")}` : "";
    $("voiceCard").hidden = hasVoice;
    $("forgetVoice").hidden = !hasVoice;
    for (const id of ["chatCard", "learnCard", "careCard", "weeklyCard"]) $(id).hidden = !hasVoice;
    setAll("elderName", elder.name);
    setAll("langName", elder.lang_label);
    $("webLink").value = location.origin + elder.web_link;
    $("joinLink").value = location.origin + home.join_link;
    renderWhatsApp();
  }

  function renderWhatsApp() {
    const box = $("waBox");
    if (!home.whatsapp_enabled) {
      box.replaceChildren(el("p", { class: "sub", text: "WhatsApp isn't connected on this server yet, so use the web link below." }));
    } else if (elder.whatsapp_connected) {
      box.replaceChildren(el("p", { class: "ok", text: `✓ ${elder.name} gets your messages as WhatsApp voice notes, and replies the same way.` }));
    } else if (elder.whatsapp_link) {
      const share = `https://wa.me/?text=${encodeURIComponent(`Tap this link and press send, then my voice messages will come on WhatsApp 🙏 ${elder.whatsapp_link}`)}`;
      box.replaceChildren(
        el("p", { class: "sub", text: `Easiest for ${elder.name}: nothing to install or open later. Send them this link; they tap it and press send once.` }),
        el("div", { class: "row" },
          el("input", { id: "waLink", class: "grow", type: "text", readonly: true, value: elder.whatsapp_link }),
          el("button", { class: "btn ghost copy", "data-target": "waLink", type: "button", text: "Copy" }),
          el("a", { class: "btn", href: share, target: "_blank", rel: "noopener", text: "Share on WhatsApp" })));
    }
  }

  async function selectElder(id) {
    elder = home.elders.find((e) => e.id === id) || home.elders[0];
    localStorage.setItem("gkb_elder", String(elder.id));
    attached = null;
    signature = "";
    renderAttached();
    renderTabs();
    renderPage();
    $("weeklyResult").replaceChildren();
    $("timeline").replaceChildren();
    if (!home.me.has_voice) return;
    await Promise.all([refreshTimeline(), refreshProgress(), refreshCare(), refreshStarters()].map((p) => p.catch(() => {})));
  }

  async function reload(selectId) {
    home = await api(base);
    await selectElder(selectId ?? Number(localStorage.getItem("gkb_elder")));
  }

  // ---------- voice setup ----------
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
    await api(`${base}/voice`, { method: "POST", body: form({ audio: wav, consent: "true" }) });
    await reload(elder.id);
  }));

  $("forgetVoice").addEventListener("click", () => guarded($("forgetVoice"), "Deleting...", async () => {
    if (!confirm("Delete your AI voice? You can record it again later.")) return;
    await api(`${base}/voice`, { method: "DELETE" });
    await reload(elder.id);
  }));

  // ---------- family ----------
  $("addElder").addEventListener("submit", (event) => {
    event.preventDefault();
    guarded(event.submitter || $("addElder"), "Adding...", async () => {
      const added = await api(`${base}/elders`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: $("newName").value, lang: $("newLang").value }),
      });
      $("addElder").hidden = true;
      $("newName").value = "";
      await reload(added.id);
    });
  });

  $("photo").addEventListener("change", async () => {
    const file = $("photo").files[0];
    if (!file) return;
    $("photoStatus").textContent = "Uploading...";
    try {
      await api(`${base}/photo`, { method: "POST", body: form({ photo: file }) });
      $("photoStatus").textContent = "Photo saved ✓";
    } catch (error) { $("photoStatus").textContent = ""; showError(error.message); }
  });

  // ---------- conversation ----------
  function player(url, label) {
    return url ? el("div", {}, el("small", { text: label }), el("audio", { controls: true, preload: "none", src: url })) : null;
  }

  function bubble(m) {
    if (m.direction === "to_elder") {
      const tags = [];
      if (m.kind === "weekly") tags.push(el("span", { class: "tag", text: "Weekly note · narrator voice" }));
      else {
        if (m.real_share > 0) tags.push(el("span", { class: "tag real", text: `🎉 ${pct(m.real_share)} your real voice` }));
        if (m.real_share < 1) tags.push(el("span", { class: "tag", text: "AI voice" }));
      }
      const wa = { sent: "WhatsApp ✓", pending: "WhatsApp: waiting for them to reply", failed: "WhatsApp failed" }[m.whatsapp];
      if (wa) tags.push(el("span", { class: "tag", text: wa }));
      return el("div", { class: `bubble mine${m.kind === "weekly" ? " weekly" : ""}` },
        el("div", { text: m.english }),
        el("div", { class: "native", lang: elder.lang, text: m.native }),
        player(m.audio_url, `What ${elder.name} hears`),
        el("div", { class: "meta" }, ...tags, " ",
          m.played ? el("span", { class: "ok", text: `✓ ${elder.name} heard it` }) : "Not heard yet"));
    }
    const badges = [];
    if ((m.flags.health || 0) >= ALERT_AT) badges.push(el("span", { class: "tag alert", text: `🩺 Possible health worry (${pct(m.flags.health)})` }));
    if ((m.flags.lonely || 0) >= ALERT_AT) badges.push(el("span", { class: "tag alert", text: `🫂 May be feeling lonely (${pct(m.flags.lonely)})` }));
    return el("div", { class: "bubble" },
      el("div", { text: m.english }),
      el("div", { class: "native", lang: elder.lang, text: m.native }),
      player(m.original_audio_url, `${elder.name}'s own voice`),
      badges.length ? el("div", { class: "meta" }, ...badges) : null);
  }

  async function refreshTimeline() {
    const messages = await api(`${base}/elders/${elder.id}/messages`);
    const next = `${elder.id}|${messages.map((m) => `${m.id}:${m.played}:${m.whatsapp}`).join(",")}`;
    if (next === signature) return false;
    signature = next;
    const box = $("timeline");
    box.replaceChildren(...(messages.length
      ? messages.map(bubble)
      : [el("div", { class: "empty", text: `No messages yet. Say hello to ${elder.name} 👋` })]));
    box.scrollTop = box.scrollHeight;
    return true;
  }

  function renderAttached() {
    const box = $("attached");
    box.hidden = !attached;
    if (!attached) return box.replaceChildren();
    box.replaceChildren(
      el("span", { text: "🎙️ In your real voice: " }),
      el("b", { lang: elder.lang, text: attached.native }),
      el("span", { text: ` (${attached.english}) ` }),
      el("button", { class: "chip", type: "button", text: "✕", onclick: () => { attached = null; renderAttached(); } }));
  }

  async function send(payload, button, label) {
    await guarded(button, label, async () => {
      if (attached) payload.phrase_id = attached.id;
      await api(`${base}/elders/${elder.id}/messages`, { method: "POST", body: form(payload) });
      $("text").value = "";
      attached = null;
      renderAttached();
      $("sendStatus").textContent = "Sent ✓";
      setTimeout(() => { $("sendStatus").textContent = ""; }, 2500);
      await refreshTimeline();
      refreshProgress().catch(() => {});
      refreshStarters().catch(() => {});
    });
  }

  $("sendBtn").addEventListener("click", () => {
    const text = $("text").value.trim();
    if (!text && !attached) return showError("Type a message, or add a phrase you've learned.");
    send({ text }, $("sendBtn"), attached ? "Stitching your real voice..." : "Translating & speaking...");
  });

  let recording = null;
  $("micBtn").addEventListener("click", async () => {
    showError("");
    if (recording) {
      const { blob, seconds } = await recording.stop();
      recording = null;
      $("micBtn").textContent = "🎙️ Speak";
      if (seconds < 0.7) return showError("That was too short.");
      return send({ audio: blob }, $("micBtn"), "Sending...");
    }
    try { recording = await startRecording(); } catch (error) { return showError(error.message); }
    $("micBtn").textContent = "⏹️ Stop & send";
  });

  async function refreshStarters() {
    const { starters } = await api(`${base}/elders/${elder.id}/starters`);
    $("chips").replaceChildren(...starters.map((s) => el("button", {
      class: "chip", type: "button", text: s, onclick: () => { $("text").value = s; $("text").focus(); },
    })));
  }

  // ---------- learning ----------
  function phraseCard(p) {
    const result = results[p.id];
    const button = el("button", { class: "btn ghost", type: "button", text: "🎙️ Say it" });
    let attempt = null;
    button.addEventListener("click", async () => {
      showError("");
      if (!attempt) {
        try { attempt = await startRecording(); } catch (error) { return showError(error.message); }
        button.textContent = "⏹️ Stop & check";
        return;
      }
      const current = attempt;
      attempt = null;
      button.disabled = true;
      button.textContent = "Checking...";
      try {
        const { blob } = await current.stop();
        results[p.id] = await api(`${base}/phrases/${p.id}/practice`, { method: "POST", body: form({ audio: blob }) });
        await refreshProgress();
      } catch (error) {
        showError(error.message);
        button.disabled = false;
        button.textContent = "🎙️ Say it";
      }
    });
    const status = p.learned
      ? el("span", { class: "tag real", text: `✓ Learned · best ${pct(p.best)}` })
      : (p.best ? el("small", { text: `Best so far ${pct(p.best)}` }) : null);
    return el("div", { class: `phrase${p.learned ? " learned" : ""}` },
      el("div", { class: "native phrase-text", lang: elder.lang, text: p.native }),
      p.roman ? el("div", { class: "roman", text: `“${p.roman}”` }) : null,
      el("div", { class: "meaning", text: p.english }),
      p.audio_url ? player(p.audio_url, "Hear it slowly") : null,
      el("div", { class: "row" }, button, status,
        p.learned ? el("button", { class: "chip real", type: "button", text: "Add to my message", onclick: () => { attached = p; renderAttached(); $("chatCard").scrollIntoView({ behavior: "smooth" }); } }) : null),
      result ? el("div", { class: result.passed ? "ok" : "warn",
        text: `${result.passed ? "✓" : "✗"} ${pct(result.score)} match. Sarvam heard “${result.heard}”.${result.passed ? " Now you can send it in your real voice!" : " Listen again and retry."}` }) : null);
  }

  async function refreshProgress() {
    const progress = await api(`${base}/elders/${elder.id}/progress`);
    $("streak").textContent = progress.streak;
    $("learnedCount").textContent = progress.learned;
    $("realNow").textContent = pct(progress.weeks[progress.weeks.length - 1].real_share);
    const last = progress.weeks.length - 1;
    $("meter").replaceChildren(...progress.weeks.map((w, i) => el("div", { class: "col" },
      el("div", { class: "track" }, el("div", { class: "fill", style: `height:${Math.max(3, w.real_share * 100)}%` })),
      el("b", { text: w.messages ? pct(w.real_share) : "–" }),
      el("small", { text: i === last ? "This week" : `${last - i} wk ago` }))));
    const learned = progress.phrases.filter((p) => p.learned);
    $("learnedRow").hidden = !learned.length;
    $("learnedChips").replaceChildren(...learned.map((p) => el("button", {
      class: "chip real", type: "button", lang: elder.lang, title: p.english, text: `🎙️ ${p.native}`,
      onclick: () => { attached = p; renderAttached(); },
    })));
    $("phrases").replaceChildren(...(progress.phrases.length
      ? progress.phrases.map(phraseCard)
      : [el("p", { class: "empty", text: `When ${elder.name} sends a voice note, one phrase from it appears here for you to learn.` })]));
  }

  // ---------- family care ----------
  async function refreshCare() {
    const w = await api(`${base}/elders/${elder.id}/wellbeing`);
    $("nudge").hidden = !w.nudge;
    $("nudge").textContent = w.nudge ? `👋 ${w.nudge}` : "";
    const last = w.weeks.length - 1;
    const header = el("div", { class: "care-row head" }, el("span", { class: "lbl" }),
      ...w.weeks.map((x, i) => el("span", { class: "cell", text: i === last ? "This week" : `${last - i} wk ago` })));
    const counts = el("div", { class: "care-row" }, el("span", { class: "lbl", text: "💬 Messages from them" }),
      ...w.weeks.map((x) => el("span", { class: "cell", text: String(x.messages) })));
    const rows = [["health", "🩺 Health worries"], ["lonely", "🫂 Loneliness"]].map(([key, label]) =>
      el("div", { class: "care-row" }, el("span", { class: "lbl", text: label }),
        ...w.weeks.map((x) => el("span", { class: `cell${(x[key] || 0) >= ALERT_AT ? " hot" : ""}`, text: x[key] == null ? "–" : pct(x[key]) }))));
    const alerts = w.alerts.length
      ? el("div", {}, el("small", { text: "Recent messages worth a call:" }),
        ...w.alerts.map((a) => el("div", { class: "alert-line", text: `⚠️ “${a.english}”` })))
      : el("small", { class: "ok", text: "No worrying messages in the last 4 weeks." });
    $("care").replaceChildren(el("div", { class: "care" }, header, counts, ...rows), alerts);
  }

  // ---------- weekly note ----------
  $("weeklyBtn").addEventListener("click", () => guarded($("weeklyBtn"), "Writing and recording...", async () => {
    const m = await api(`${base}/elders/${elder.id}/weekly`, { method: "POST" });
    $("weeklyResult").replaceChildren(
      el("div", { class: "script", text: m.english }),
      el("div", { class: "native", lang: elder.lang, text: m.native }),
      el("audio", { controls: true, src: m.audio_url }));
    await refreshTimeline();
  }));

  // ---------- start ----------
  async function init() {
    try { home = await api(base); } catch (error) { return showError(error.message); }
    const langs = await api("/api/languages");
    $("newLang").replaceChildren(...Object.entries(langs).map(([code, name]) => el("option", { value: code, text: name })));
    await selectElder(Number(localStorage.getItem("gkb_elder")));
    setInterval(async () => {
      if (document.hidden || !home.me.has_voice) return;
      try {
        if (await refreshTimeline()) {
          refreshCare().catch(() => {});
          // her phrase is picked in the background a few seconds after her message lands
          setTimeout(() => refreshProgress().catch(() => {}), 6000);
        }
      } catch (_) { /* offline: try again next tick */ }
    }, 5000);
  }
  init();
})();

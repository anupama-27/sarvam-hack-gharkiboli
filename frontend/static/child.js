(() => {
  const { api, form, el, startRecording, toWav, icon, voice } = Awaaz;
  const token = location.pathname.split("/")[2];
  const base = `/api/c/${token}`;
  const $ = (id) => document.getElementById(id);
  const ALERT_AT = 0.6;
  const MAX_REFERENCE_SECONDS = 15;
  const MIN_REFERENCE_SECONDS = 8;
  const pct = (value) => `${Math.round((value || 0) * 100)}%`;
  const day = (ts) => new Date(`${ts.replace(" ", "T")}Z`).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  let home = null;
  let elder = null;
  let attached = null; // a learned phrase that goes out in the real voice
  let signature = "";
  const results = {}; // last practice result per phrase
  const breakdowns = {}; // open word-by-word breakdowns per phrase

  localStorage.setItem("gkb_token", token);
  $("micBtn").append(icon("mic"));
  if (token === "demo-aarav" && localStorage.getItem("gkb_tour") !== "hidden") $("tour").hidden = false;
  $("tourClose").addEventListener("click", () => { $("tour").hidden = true; localStorage.setItem("gkb_tour", "hidden"); });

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
    const copy = event.target.closest(".copy");
    if (copy) {
      await navigator.clipboard.writeText($(copy.dataset.target).value);
      copy.textContent = "Copied";
      setTimeout(() => { copy.textContent = "Copy"; }, 1500);
    }
    const tab = event.target.closest(".tab");
    if (tab) showTab(tab.dataset.tab);
  });

  function showTab(name) {
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.dataset.tab === name));
    document.querySelectorAll(".panel").forEach((p) => { p.hidden = p.dataset.panel !== name; });
    if (name === "learn" && quizFor !== elder.id) refreshQuiz().catch((error) => showError(error.message));
  }

  // ---------- Paati quizzes you ----------
  let quizFor = null;
  let quizResult = null;

  async function refreshQuiz(skip = false) {
    quizFor = elder.id;
    quizResult = null;
    $("quizBox").replaceChildren(el("p", { class: "muted", text: `Getting a question from ${elder.name}…` }));
    const { quiz } = await api(`${base}/elders/${elder.id}/quiz${skip ? "/next" : ""}`, { method: skip ? "POST" : "GET" });
    renderQuiz(quiz);
  }

  function renderQuiz(q) {
    const box = $("quizBox");
    if (!q) {
      return box.replaceChildren(el("span", { class: "eyebrow", text: `${elder.name} asks you` }),
        el("p", { class: "muted", text: `When ${elder.name} sends a voice message, ${elder.name} will ask you something here, in their own voice.` }));
    }
    const answer = el("button", { class: "btn primary", type: "button" }, icon("mic"), `Answer in ${elder.lang_label}`);
    let attempt = null;
    answer.addEventListener("click", async () => {
      showError("");
      if (!attempt) {
        try { attempt = await startRecording(); } catch (error) { return showError(error.message); }
        answer.classList.add("recording");
        answer.replaceChildren(icon("stop"), "Stop and check");
        return;
      }
      const current = attempt;
      attempt = null;
      answer.disabled = true;
      answer.classList.remove("recording");
      answer.textContent = "Listening…";
      try {
        const { blob } = await current.stop();
        quizResult = await api(`${base}/quiz/${q.id}/answer`, { method: "POST", body: form({ audio: blob }) });
        renderQuiz(quizResult.quiz);
        refreshProgress().catch(() => {});
      } catch (error) {
        showError(error.message);
        answer.disabled = false;
        answer.replaceChildren(icon("mic"), `Answer in ${elder.lang_label}`);
      }
    });
    const hint = el("div", { class: "quiz-hint", hidden: true },
      el("div", { class: "script", lang: elder.lang, text: q.answer }),
      q.roman ? el("div", { class: "roman", text: q.roman }) : null,
      el("div", { class: "meaning", text: q.english }),
      q.hint_audio_url ? voice(q.hint_audio_url, "Slowly") : null);
    const passed = q.state === "passed";
    const send = el("button", { class: "btn primary", type: "button", text: `Send it to ${elder.name} in your voice` });
    send.addEventListener("click", () => guarded(send, "Sending…", async () => {
      await api(`${base}/elders/${elder.id}/messages`, { method: "POST", body: form({ phrase_id: q.phrase_id }) });
      send.replaceWith(el("span", { class: "ok", text: `Sent. ${elder.name} will hear you say it yourself.` }));
      refreshTimeline().catch(() => {});
      refreshProgress().catch(() => {});
    }));
    const r = quizResult && quizResult.quiz.id === q.id ? quizResult : null;
    box.replaceChildren(...[
      el("div", { class: "row", style: "justify-content:space-between" },
        el("span", { class: "eyebrow", text: `${elder.name} asks you` }),
        el("button", { class: "link", type: "button", text: passed ? "Next question" : "Another question",
          onclick: () => refreshQuiz(true).catch((error) => showError(error.message)) })),
      el("p", { class: "quiz-q", text: q.question }),
      el("div", { class: "row" }, q.her_audio_url ? voice(q.her_audio_url, `${elder.name}'s voice`) : null,
        el("span", { class: "muted", lang: elder.lang, text: q.her_words })),
      passed ? null : el("div", { class: "row", style: "margin-top:14px" }, answer,
        el("button", { class: "link", type: "button", text: "Show a hint",
          onclick: (event) => { hint.hidden = false; event.target.remove(); } })),
      passed ? null : hint,
      r ? feedback(r, "Well said!", "Try the hint and answer again.") : null,
      passed ? el("div", { class: "row", style: "margin-top:10px" },
        el("span", { lang: elder.lang, class: "token", text: q.answer }), send) : null].filter(Boolean));
  }

  // ---------- layout ----------
  function renderPeople() {
    $("people").replaceChildren(
      ...home.elders.map((e) => el("button", {
        class: `person${elder && e.id === elder.id ? " on" : ""}`, type: "button", onclick: () => selectElder(e.id),
      }, e.name, el("small", { text: e.lang_label }))),
      el("button", { class: "link add-person", type: "button", text: "Add a grandparent",
        onclick: () => { $("addElder").hidden = !$("addElder").hidden; } }));
  }

  function renderPage() {
    const hasVoice = home.me.has_voice;
    $("meName").textContent = home.children.length > 1 ? `${home.me.name} · with ${home.children.length - 1} cousins` : home.me.name;
    $("voiceCard").hidden = hasVoice;
    $("app").hidden = !hasVoice;
    setAll("elderName", elder.name);
    setAll("langName", elder.lang_label);
    $("webLink").value = location.origin + elder.web_link;
    $("joinLink").value = location.origin + home.join_link;
    $("text").placeholder = `Write to ${elder.name} in English…`;
    renderWhatsApp();
  }

  function renderWhatsApp() {
    const box = $("waBox");
    if (!home.whatsapp_enabled) {
      box.replaceChildren(el("p", { class: "muted", text: "WhatsApp isn't connected on this server yet." }));
    } else if (elder.whatsapp_connected) {
      box.replaceChildren(el("p", { class: "ok", text: `Connected. ${elder.name} gets voice notes on WhatsApp and replies the same way.` }));
    } else if (elder.whatsapp_link) {
      const share = `https://wa.me/?text=${encodeURIComponent(`Tap this link and press send, then my voice messages will come on WhatsApp 🙏 ${elder.whatsapp_link}`)}`;
      box.replaceChildren(
        el("p", { class: "muted", text: `Send ${elder.name} this link. They tap it and press send once; that's all.` }),
        el("div", { class: "row", style: "margin-top:8px" },
          el("input", { id: "waLink", class: "grow", type: "text", readonly: true, value: elder.whatsapp_link }),
          el("a", { class: "btn primary", href: share, target: "_blank", rel: "noopener", text: "Share on WhatsApp" })));
    }
  }

  async function selectElder(id) {
    elder = home.elders.find((e) => e.id === id) || home.elders[0];
    localStorage.setItem("gkb_elder", String(elder.id));
    attached = null;
    signature = "";
    renderAttached();
    renderPeople();
    renderPage();
    $("weeklyResult").replaceChildren();
    $("timeline").replaceChildren();
    if (!home.me.has_voice) return;
    if (!document.querySelector('[data-panel="learn"]').hidden) refreshQuiz().catch(() => {});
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
    $("recBtn").classList.remove("recording");
    $("recBtn").textContent = "Record again";
    $("recBar").style.width = "0";
    reference = { blob, seconds };
    $("preview").src = URL.createObjectURL(blob);
    $("preview").hidden = false;
    const long = seconds >= MIN_REFERENCE_SECONDS;
    $("useBtn").hidden = !long;
    $("recStatus").textContent = long ? `${seconds.toFixed(0)} seconds. Listen back, then use it.` : "Too short. Please read for at least 10 seconds.";
  }

  $("recBtn").addEventListener("click", async () => {
    showError("");
    if (session) return stopReference();
    try { session = await startRecording(); } catch (error) { return showError(error.message); }
    $("recBtn").textContent = "Stop";
    $("recBtn").classList.add("recording");
    $("useBtn").hidden = true;
    const startedAt = performance.now();
    ticker = setInterval(() => {
      const elapsed = (performance.now() - startedAt) / 1000;
      $("recBar").style.width = `${Math.min(100, (elapsed / MAX_REFERENCE_SECONDS) * 100)}%`;
      $("recStatus").textContent = `${elapsed.toFixed(0)}s`;
      if (elapsed >= MAX_REFERENCE_SECONDS) stopReference();
    }, 200);
  });

  $("useBtn").addEventListener("click", () => guarded($("useBtn"), "Making your AI voice...", async () => {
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
      $("photoStatus").textContent = "Saved";
    } catch (error) { $("photoStatus").textContent = ""; showError(error.message); }
  });

  // ---------- conversation ----------
  function mix(share) {
    const real = Math.round(share * 100);
    return el("span", { class: "mix", title: `${real}% your real voice, ${100 - real}% AI copy` },
      el("span", { class: "mix-bar" }, el("span", { style: `width:${real}%` })),
      real ? `${real}% your voice` : "AI voice");
  }

  function bubble(m) {
    if (m.direction === "to_elder") {
      const weekly = m.kind === "weekly";
      const heard = m.played ? el("span", { class: "ok", text: "Heard" }) : el("span", { text: "Not heard yet" });
      const wa = { sent: "via WhatsApp", pending: "WhatsApp: waiting for a reply", failed: "WhatsApp failed" }[m.whatsapp];
      return el("article", { class: `msg ${weekly ? "weekly" : "mine"}` },
        el("div", { class: "who", text: weekly ? "Weekly note · narrator voice" : `You → ${elder.name}` }),
        el("div", { class: "en", text: m.english }),
        el("div", { class: "native", lang: elder.lang, text: m.native }),
        el("div", { class: "foot" },
          m.audio_url ? voice(m.audio_url, `What ${elder.name} hears`) : null,
          el("span", { class: "row" }, weekly ? null : mix(m.real_share), wa ? el("span", { text: wa }) : null, heard)));
    }
    const flags = [];
    if ((m.flags.health || 0) >= ALERT_AT) flags.push(el("span", { class: "flag", text: `Health worry ${pct(m.flags.health)}` }));
    if ((m.flags.lonely || 0) >= ALERT_AT) flags.push(el("span", { class: "flag", text: `Sounds lonely ${pct(m.flags.lonely)}` }));
    return el("article", { class: "msg hers" },
      el("div", { class: "who", text: elder.name }),
      el("div", { class: "en", text: m.english }),
      el("div", { class: "native", lang: elder.lang, text: m.native }),
      el("div", { class: "foot" },
        m.original_audio_url ? voice(m.original_audio_url, `${elder.name}'s voice`) : null,
        flags.length ? el("span", { class: "row" }, ...flags) : null));
  }

  async function refreshTimeline() {
    const messages = await api(`${base}/elders/${elder.id}/messages`);
    const next = `${elder.id}|${messages.map((m) => `${m.id}:${m.played}:${m.whatsapp}`).join(",")}`;
    if (next === signature) return false;
    signature = next;
    const nodes = [];
    let lastDay = "";
    for (const m of messages) {
      const label = day(m.created_at);
      if (label !== lastDay) nodes.push(el("div", { class: "day", text: label }));
      lastDay = label;
      nodes.push(bubble(m));
    }
    const box = $("timeline");
    box.replaceChildren(...(nodes.length ? nodes : [el("div", { class: "empty", text: `Say hello to ${elder.name}.` })]));
    box.scrollTop = box.scrollHeight;
    return true;
  }

  function renderAttached() {
    const box = $("attached");
    box.hidden = !attached;
    if (!attached) return box.replaceChildren();
    box.replaceChildren(
      el("span", { class: "grow" }, "In your real voice: ", el("b", { lang: elder.lang, text: attached.native }), ` (${attached.english})`),
      el("button", { class: "link", type: "button", text: "Remove", onclick: () => { attached = null; renderAttached(); } }));
  }

  async function send(payload, button, label) {
    await guarded(button, label, async () => {
      if (attached) payload.phrase_id = attached.id;
      await api(`${base}/elders/${elder.id}/messages`, { method: "POST", body: form(payload) });
      $("text").value = "";
      attached = null;
      renderAttached();
      await refreshTimeline();
      refreshProgress().catch(() => {});
      refreshStarters().catch(() => {});
    });
  }

  $("sendBtn").addEventListener("click", () => {
    const text = $("text").value.trim();
    if (!text && !attached) return showError("Write something, or add a phrase you've learned.");
    send({ text }, $("sendBtn"), attached ? "Stitching…" : "Sending…");
  });
  $("text").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); $("sendBtn").click(); }
  });
  $("text").addEventListener("input", () => {
    $("text").style.height = "auto";
    $("text").style.height = `${Math.min(160, $("text").scrollHeight)}px`;
  });

  let recording = null;
  $("micBtn").addEventListener("click", async () => {
    showError("");
    const button = $("micBtn");
    if (recording) {
      const { blob, seconds } = await recording.stop();
      recording = null;
      button.classList.remove("recording");
      button.replaceChildren(icon("mic"));
      if (seconds < 0.7) return showError("That was too short.");
      return send({ audio: blob }, $("sendBtn"), "Sending…");
    }
    try { recording = await startRecording(); } catch (error) { return showError(error.message); }
    button.classList.add("recording");
    button.replaceChildren(icon("stop"));
  });

  async function refreshStarters() {
    const { starters } = await api(`${base}/elders/${elder.id}/starters`);
    $("chips").replaceChildren(el("span", { class: "label", text: "Try:" }), ...starters.map((s) => el("button", {
      class: "link", type: "button", text: s, onclick: () => { $("text").value = s; $("text").focus(); },
    })));
  }

  // ---------- phrasebook ----------
  function phraseCard(p) {
    const result = results[p.id];
    const practise = el("button", { class: "btn quiet", type: "button" }, icon("mic"), "Practise");
    let attempt = null;
    practise.addEventListener("click", async () => {
      showError("");
      if (!attempt) {
        try { attempt = await startRecording(); } catch (error) { return showError(error.message); }
        practise.classList.add("recording");
        practise.replaceChildren(icon("stop"), "Stop and check");
        return;
      }
      const current = attempt;
      attempt = null;
      practise.disabled = true;
      practise.classList.remove("recording");
      practise.textContent = "Listening…";
      try {
        const { blob } = await current.stop();
        results[p.id] = await api(`${base}/phrases/${p.id}/practice`, { method: "POST", body: form({ audio: blob }) });
        await refreshProgress();
      } catch (error) {
        showError(error.message);
        practise.disabled = false;
        practise.replaceChildren(icon("mic"), "Practise");
      }
    });
    const wordsLink = el("button", { class: "link", type: "button", text: breakdowns[p.id] ? "Hide words" : "Word by word" });
    wordsLink.addEventListener("click", async () => {
      if (breakdowns[p.id]) { delete breakdowns[p.id]; return refreshProgress(); }
      wordsLink.textContent = "Breaking it down…";
      try {
        breakdowns[p.id] = p.words || (await api(`${base}/phrases/${p.id}/words`)).words;
      } catch (error) { showError(error.message); }
      refreshProgress().catch(() => {});
    });
    return el("div", { class: `phrase${p.learned ? " learned" : ""}` },
      p.learned ? el("span", { class: "stamp" }, "Learned", el("br"), pct(p.best)) : null,
      el("div", { class: "script", lang: elder.lang, text: p.native }),
      p.roman ? el("div", { class: "roman", text: p.roman }) : null,
      el("div", { class: "meaning", text: p.english }),
      breakdowns[p.id] ? wordList(breakdowns[p.id], result && result.words) : null,
      el("div", { class: "actions" },
        p.her_audio_url ? voice(p.her_audio_url, `${elder.name} says it`) : null,
        p.her_audio_url ? voice(p.her_audio_url, "Slowly", 0.75) : (p.audio_url ? voice(p.audio_url, "Slowly") : null),
        p.real_audio_url ? voice(p.real_audio_url, `${home.me.name}'s try`) : null),
      el("div", { class: "actions" },
        practise,
        wordsLink,
        p.learned ? el("button", { class: "link", type: "button", text: "Use in a message",
          onclick: () => { attached = p; renderAttached(); showTab("talk"); $("text").focus(); } }) : null),
      result ? feedback(result, "It's yours now, and it'll go out in your real voice.", "Listen again and retry.") : null);
  }

  // Each word as a small card: script, how to say it, meaning. After a try, green = heard, red = missed.
  function wordList(words, checked) {
    if (!words.length) return el("p", { class: "muted", text: "Couldn't break this one down. Try the slow audio." });
    const heard = (word) => checked && checked.find((c) => c.word && (word.includes(c.word) || c.word.includes(word)));
    return el("div", { class: "words" }, ...words.map((w) => {
      const c = heard(w.word);
      return el("span", { class: `word${c ? (c.ok ? " hit" : " miss") : ""}` },
        el("b", { lang: elder.lang, text: w.word }), el("i", { text: w.roman }), el("small", { text: w.meaning }));
    }));
  }

  function feedback(r, good, bad) {
    return el("div", { class: `result ${r.passed ? "ok" : "warn"}` },
      el("div", { text: `${pct(r.score)} match. ${r.passed ? good : bad}` }),
      r.words && r.words.length ? el("div", { class: "checked" },
        el("small", { class: "muted", text: "Sarvam heard: " }),
        ...r.words.map((w) => el("span", { class: w.ok ? "hit" : "miss", lang: elder.lang, text: w.word }))) : null);
  }

  async function refreshProgress() {
    const progress = await api(`${base}/elders/${elder.id}/progress`);
    const last = progress.weeks.length - 1;
    $("streak").textContent = progress.streak;
    $("learnedCount").textContent = progress.learned;
    $("realNow").textContent = pct(progress.weeks[last].real_share);
    $("meter").replaceChildren(...progress.weeks.map((w) => el("div", { class: "col", title: w.week },
      el("div", { class: "bar" }, el("div", { class: "fill", style: `height:${w.real_share * 100}%` })))));
    $("meterLabels").replaceChildren(...progress.weeks.map((w, i) => el("span", {},
      el("b", { text: w.messages ? pct(w.real_share) : "–" }), i === last ? "now" : `${last - i}w ago`)));
    const learned = progress.phrases.filter((p) => p.learned);
    const fresh = progress.phrases.length - learned.length;
    $("newCount").textContent = fresh ? String(fresh) : "";
    $("learnedRow").hidden = !learned.length;
    $("learnedChips").replaceChildren(...learned.map((p) => el("button", {
      class: "token", type: "button", lang: elder.lang, title: p.english, text: p.native,
      onclick: () => { attached = p; renderAttached(); },
    })));
    $("phrases").replaceChildren(...(progress.phrases.length
      ? progress.phrases.map(phraseCard)
      : [el("p", { class: "empty", text: `When ${elder.name} replies, a phrase from their words appears here.` })]));
  }

  // ---------- family care ----------
  function level(value) {
    if (value == null) return el("td", { class: "muted", text: "–" });
    return el("td", { class: value >= ALERT_AT ? "hot" : "" },
      el("span", { class: "level" }, el("span", { style: `width:${value * 100}%` })), pct(value));
  }

  async function refreshCare() {
    const w = await api(`${base}/elders/${elder.id}/wellbeing`);
    $("nudge").hidden = !w.nudge;
    $("nudge").textContent = w.nudge || "";
    $("alertCount").textContent = w.alerts.length ? String(w.alerts.length) : "";
    const last = w.weeks.length - 1;
    const table = el("table", { class: "care-table" },
      el("tr", {}, el("th", {}), ...w.weeks.map((x, i) => el("th", { text: i === last ? "This week" : `${last - i} weeks ago` }))),
      el("tr", {}, el("td", { text: "Messages" }), ...w.weeks.map((x) => el("td", { text: String(x.messages) }))),
      el("tr", {}, el("td", { text: "Health worry" }), ...w.weeks.map((x) => level(x.health))),
      el("tr", {}, el("td", { text: "Loneliness" }), ...w.weeks.map((x) => level(x.lonely))));
    const quotes = w.alerts.length
      ? el("div", { class: "quotes" }, el("span", { class: "eyebrow", text: "Worth a call" }),
        ...w.alerts.map((a) => el("blockquote", { class: "quote" }, a.english, el("small", { text: day(a.created_at) }))))
      : el("p", { class: "ok", style: "margin-top:18px", text: "Nothing worrying in the last four weeks." });
    $("care").replaceChildren(table, quotes);
  }

  // ---------- weekly note ----------
  $("weeklyBtn").addEventListener("click", () => guarded($("weeklyBtn"), "Writing and recording…", async () => {
    const m = await api(`${base}/elders/${elder.id}/weekly`, { method: "POST" });
    $("weeklyResult").replaceChildren(bubble(m));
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

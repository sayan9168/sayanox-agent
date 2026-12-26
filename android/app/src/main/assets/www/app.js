(function () {
  "use strict";

  const STORAGE_SETTINGS = "sayanox_settings_v2";
  const STORAGE_CHAT = "sayanox_chat_v2";
  const STORAGE_LOCAL_FACTS = "sayanox_local_facts_v2";

  const defaultSettings = {
    mode: "server",
    url: window.location.protocol.startsWith("http")
      ? window.location.origin
      : "http://127.0.0.1:8000",
    model: "qwen2.5:7b",
    apiKey: "lm-studio",
    lang: "en-US",
    autoSpeak: false,
    theme: "dark",
  };

  let settings = loadJSON(STORAGE_SETTINGS, defaultSettings);
  let chatHistory = loadArray(STORAGE_CHAT);
  let localFacts = loadArray(STORAGE_LOCAL_FACTS);
  let sending = false;

  const $ = (id) => document.getElementById(id);

  function loadJSON(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? { ...fallback, ...JSON.parse(raw) } : fallback;
    } catch {
      return fallback;
    }
  }

  function loadArray(key) {
    try {
      const raw = localStorage.getItem(key);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveSettings() {
    localStorage.setItem(STORAGE_SETTINGS, JSON.stringify(settings));
  }

  function saveChat() {
    localStorage.setItem(STORAGE_CHAT, JSON.stringify(chatHistory.slice(-80)));
  }

  function saveLocalFacts() {
    localStorage.setItem(STORAGE_LOCAL_FACTS, JSON.stringify(localFacts));
  }

  function notify(msg) {
    if (window.SayanoxNative && window.SayanoxNative.toast) {
      window.SayanoxNative.toast(msg);
    }
  }

  function escapeHtml(text) {
    return String(text || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderMarkdownLite(text) {
    let html = escapeHtml(text);
    html = html.replace(/```([\s\S]*?)```/g, "<pre><code>$1</code></pre>");
    html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
    html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/\*([^*]+)\*/g, "<em>$1</em>");
    html = html.replace(/\n/g, "<br>");
    return html;
  }

  function speakText(text) {
    const clean = String(text || "").replace(/[#*`]/g, "").slice(0, 600);
    if (!clean) return;
    if (window.SayanoxNative && window.SayanoxNative.speak) {
      window.SayanoxNative.speak(clean, settings.lang);
      return;
    }
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      const utt = new SpeechSynthesisUtterance(clean);
      utt.lang = settings.lang;
      window.speechSynthesis.speak(utt);
    }
  }

  function copyText(text) {
    if (window.SayanoxNative && window.SayanoxNative.copyText) {
      window.SayanoxNative.copyText(text);
      return;
    }
    if (navigator.clipboard) {
      navigator.clipboard.writeText(text).catch(() => {});
    }
  }

  function apiUrl(path) {
    return settings.url.replace(/\/+$/, "") + path;
  }

  async function fetchJSON(url, opts = {}) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 90000);
    try {
      const resp = await fetch(url, {
        ...opts,
        signal: controller.signal,
        headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      });
      if (!resp.ok) {
        const body = await resp.text();
        throw new Error(`HTTP ${resp.status}: ${body.slice(0, 200)}`);
      }
      return await resp.json();
    } finally {
      clearTimeout(timer);
    }
  }

  function applyTheme() {
    document.body.classList.toggle("theme-light", settings.theme === "light");
    document.body.classList.toggle("theme-dark", settings.theme !== "light");
  }

  function renderMessages() {
    const container = $("messages");
    if (!chatHistory.length) {
      return;
    }
    container.innerHTML = "";
    for (const msg of chatHistory) {
      const el = document.createElement("div");
      el.className = `msg ${msg.role}`;
      el.innerHTML = msg.role === "assistant" ? renderMarkdownLite(msg.content) : escapeHtml(msg.content);
      if (msg.role === "assistant") {
        const actions = document.createElement("div");
        actions.className = "msg-actions";
        const speakBtn = document.createElement("button");
        speakBtn.className = "mini-btn";
        speakBtn.textContent = "🔊 Speak";
        speakBtn.onclick = () => speakText(msg.content);
        const copyBtn = document.createElement("button");
        copyBtn.className = "mini-btn";
        copyBtn.textContent = "📋 Copy";
        copyBtn.onclick = () => copyText(msg.content);
        actions.append(speakBtn, copyBtn);
        el.appendChild(actions);
      }
      container.appendChild(el);
    }
    container.scrollTop = container.scrollHeight;
  }

  function appendMessage(role, content) {
    chatHistory.push({ role, content, ts: Date.now() });
    saveChat();
    renderMessages();
  }

  async function checkHealth() {
    const statusEl = $("connection-status");
    try {
      if (settings.mode === "server") {
        const data = await fetchJSON(apiUrl("/api/health"));
        statusEl.textContent = `Connected · ${data.model}`;
        statusEl.classList.add("online");
      } else if (settings.mode === "ollama") {
        const data = await fetchJSON(apiUrl("/api/tags"));
        const count = (data.models || []).length;
        statusEl.textContent = `Ollama · ${count} models`;
        statusEl.classList.add("online");
      } else {
        statusEl.textContent = `OpenAI-compat · ${settings.model}`;
        statusEl.classList.add("online");
      }
    } catch {
      statusEl.textContent = "Offline / unreachable";
      statusEl.classList.remove("online");
    }
  }

  async function sendChat(text) {
    const trimmed = (text || "").trim();
    if (!trimmed || sending) return;
    sending = true;
    $("send-btn").disabled = true;
    $("chat-input").value = "";
    appendMessage("user", trimmed);
    if (window.SayanoxNative && window.SayanoxNative.vibrate) {
      window.SayanoxNative.vibrate();
    }

    const thinkingEl = document.createElement("div");
    thinkingEl.className = "msg system-note";
    thinkingEl.textContent = "Thinking…";
    $("messages").appendChild(thinkingEl);
    $("messages").scrollTop = $("messages").scrollHeight;

    try {
      let reply = "";
      if (settings.mode === "server") {
        const data = await fetchJSON(apiUrl("/api/chat"), {
          method: "POST",
          body: JSON.stringify({ message: trimmed, model: settings.model || undefined }),
        });
        reply = data.reply || "(empty response)";
      } else if (settings.mode === "ollama") {
        const msgs = chatHistory
          .filter((m) => m.role === "user" || m.role === "assistant")
          .slice(-16)
          .map((m) => ({ role: m.role, content: m.content }));
        const data = await fetchJSON(apiUrl("/api/chat"), {
          method: "POST",
          body: JSON.stringify({ model: settings.model, messages: msgs, stream: false }),
        });
        reply = (data.message && data.message.content) || "(empty response)";
      } else {
        const base = settings.url.replace(/\/+$/, "").endsWith("/v1")
          ? settings.url.replace(/\/+$/, "")
          : settings.url.replace(/\/+$/, "") + "/v1";
        const msgs = chatHistory
          .filter((m) => m.role === "user" || m.role === "assistant")
          .slice(-16)
          .map((m) => ({ role: m.role, content: m.content }));
        const data = await fetchJSON(`${base}/chat/completions`, {
          method: "POST",
          headers: settings.apiKey ? { Authorization: `Bearer ${settings.apiKey}` } : {},
          body: JSON.stringify({ model: settings.model, messages: msgs }),
        });
        reply = data.choices?.[0]?.message?.content || "(empty response)";
      }

      thinkingEl.remove();
      appendMessage("assistant", reply);
      if (settings.autoSpeak) speakText(reply);
    } catch (err) {
      thinkingEl.remove();
      appendMessage(
        "assistant",
        `Connection error: ${err.message}\n\nTip: Check Settings → Endpoint URL (e.g. http://127.0.0.1:8000 for Termux Sayanox server or http://127.0.0.1:11434 for Ollama).`
      );
    } finally {
      sending = false;
      $("send-btn").disabled = false;
    }
  }

  // Voice input callback invoked by native Android SpeechRecognizer
  window.onSayanoxVoiceResult = function (transcript) {
    if (transcript) {
      $("chat-input").value = transcript;
      sendChat(transcript);
    }
  };

  function startVoiceInput() {
    if (window.SayanoxNative && window.SayanoxNative.startListening) {
      window.SayanoxNative.startListening(settings.lang);
      return;
    }
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      notify("Voice recognition not supported here");
      return;
    }
    const rec = new SR();
    rec.lang = settings.lang;
    rec.onresult = (e) => {
      const text = e.results?.[0]?.[0]?.transcript || "";
      if (text) {
        $("chat-input").value = text;
        sendChat(text);
      }
    };
    rec.start();
  }

  async function runTeam() {
    const task = $("team-input").value.trim();
    const mode = $("team-mode").value;
    if (!task) return;
    const out = $("team-output");
    out.innerHTML = `<div class="panel-card"><p class="muted">Running specialist team (${mode})…</p></div>`;
    try {
      const data = await fetchJSON(apiUrl("/api/agents/run"), {
        method: "POST",
        body: JSON.stringify({ task, mode }),
      });
      out.innerHTML = "";
      const finalCard = document.createElement("div");
      finalCard.className = "panel-card";
      finalCard.innerHTML = `<h4>Final Synthesis</h4><div>${renderMarkdownLite(data.final_answer)}</div>`;
      out.appendChild(finalCard);
      for (const s of data.steps || []) {
        const card = document.createElement("div");
        card.className = "panel-card";
        card.innerHTML = `<span class="badge">${escapeHtml(s.agent)}</span><div class="muted">${escapeHtml(s.subtask)}</div><div>${renderMarkdownLite(s.output)}</div>`;
        out.appendChild(card);
      }
    } catch (err) {
      out.innerHTML = `<div class="panel-card"><p class="muted">Team mode requires Sayanox Server mode: ${escapeHtml(err.message)}</p></div>`;
    }
  }

  async function loadFacts() {
    const list = $("facts-list");
    list.innerHTML = "";
    try {
      if (settings.mode === "server") {
        const data = await fetchJSON(apiUrl("/api/memory/facts"));
        if (data.summary && data.summary.summary) {
          $("summary-card").classList.remove("hidden");
          $("summary-text").textContent = data.summary.summary;
        } else {
          $("summary-card").classList.add("hidden");
        }
        renderFactCards(data.facts || [], true);
        return;
      }
    } catch {
      // fall through to local offline facts
    }
    renderFactCards(localFacts, false);
  }

  function renderFactCards(facts, isServer) {
    const list = $("facts-list");
    list.innerHTML = "";
    if (!facts.length) {
      list.innerHTML = `<div class="panel-card"><p class="muted">No long-term facts stored yet.</p></div>`;
      return;
    }
    for (const f of facts) {
      const card = document.createElement("div");
      card.className = "panel-card";
      card.innerHTML = `<div class="row-gap" style="justify-content:space-between"><span class="badge">${escapeHtml(f.category || "general")}</span><button class="mini-btn">Delete</button></div><div>${escapeHtml(f.fact)}</div>`;
      card.querySelector("button").onclick = async () => {
        if (isServer && f.id) {
          await fetchJSON(apiUrl(`/api/memory/facts/${f.id}`), { method: "DELETE" });
        } else {
          localFacts = localFacts.filter((x) => x !== f);
          saveLocalFacts();
        }
        loadFacts();
      };
      list.appendChild(card);
    }
  }

  async function addFact() {
    const fact = $("fact-input").value.trim();
    const category = $("fact-category").value;
    if (!fact) return;
    $("fact-input").value = "";
    if (settings.mode === "server") {
      try {
        await fetchJSON(apiUrl("/api/memory/facts"), {
          method: "POST",
          body: JSON.stringify({ fact, category, source: "android_app" }),
        });
        loadFacts();
        return;
      } catch {}
    }
    localFacts.unshift({ fact, category, id: Date.now() });
    saveLocalFacts();
    loadFacts();
  }

  async function summarizeMemory() {
    if (settings.mode !== "server") {
      notify("Connect Sayanox server for summarization");
      return;
    }
    try {
      const data = await fetchJSON(apiUrl("/api/memory/summarize"), {
        method: "POST",
        body: JSON.stringify({ prune: false }),
      });
      $("summary-card").classList.remove("hidden");
      $("summary-text").textContent = data.summary || "";
    } catch (err) {
      notify("Summarize failed: " + err.message);
    }
  }

  async function loadToolsAndMCP() {
    const toolsEl = $("tools-list");
    const mcpEl = $("mcp-list");
    toolsEl.innerHTML = "";
    mcpEl.innerHTML = "";
    try {
      const tData = await fetchJSON(apiUrl("/api/tools"));
      for (const t of tData.tools || []) {
        const card = document.createElement("div");
        card.className = "panel-card";
        card.innerHTML = `<strong>${escapeHtml(t.name)}</strong><p class="muted">${escapeHtml(t.description)}</p>`;
        toolsEl.appendChild(card);
      }
      const mData = await fetchJSON(apiUrl("/api/mcp/servers"));
      $("mcp-meta").textContent = `MCP SDK installed: ${mData.sdk_available ? "Yes" : "No"} · Servers: ${(mData.servers || []).length}`;
      for (const s of mData.servers || []) {
        const card = document.createElement("div");
        card.className = "panel-card";
        card.innerHTML = `<div class="row-gap" style="justify-content:space-between"><strong>${escapeHtml(s.name)}</strong><span class="badge">${s.connected ? "connected" : "offline"}</span></div><p class="muted">${escapeHtml(s.transport)} · ${escapeHtml(s.target || "")}</p>`;
        mcpEl.appendChild(card);
      }
    } catch {
      $("mcp-meta").textContent = "Server offline — quick offline calculator is still available above.";
    }
  }

  function safeOfflineCalc() {
    const expr = $("quick-calc-input").value.trim();
    const out = $("quick-calc-result");
    if (!expr) return;
    if (!/^[0-9+\-*/().%\s]+$/.test(expr)) {
      out.textContent = "Allowed offline characters: 0-9 + - * / ( ) . %";
      return;
    }
    try {
      // Safe because input is strictly validated to arithmetic characters only
      const value = Function(`"use strict"; return (${expr});`)();
      out.textContent = `Result: ${value}`;
    } catch (e) {
      out.textContent = "Invalid expression";
    }
  }

  function populateSettings() {
    $("setting-mode").value = settings.mode;
    $("setting-url").value = settings.url;
    $("setting-model").value = settings.model;
    $("setting-apikey").value = settings.apiKey || "";
    $("setting-lang").value = settings.lang;
    $("setting-autospeak").checked = Boolean(settings.autoSpeak);
    if (window.SayanoxNative && window.SayanoxNative.getAppInfo) {
      try {
        const info = JSON.parse(window.SayanoxNative.getAppInfo());
        $("app-info").textContent = `Sayanox Agent Android v${info.version} (SDK ${info.sdk})`;
      } catch {}
    } else {
      $("app-info").textContent = "Sayanox Agent Web/Mobile Client v0.2.0";
    }
  }

  // Bind navigation
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`tab-${target}`).classList.add("active");
      if (target === "memory") loadFacts();
      if (target === "tools") loadToolsAndMCP();
    });
  });

  // Bind prompt chips & preset URL chips
  document.querySelectorAll("[data-prompt]").forEach((btn) => {
    btn.addEventListener("click", () => sendChat(btn.dataset.prompt));
  });
  document.querySelectorAll("[data-url]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("setting-url").value = btn.dataset.url;
      if (btn.dataset.mode) $("setting-mode").value = btn.dataset.mode;
    });
  });

  $("send-btn").addEventListener("click", () => sendChat($("chat-input").value));
  $("chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendChat($("chat-input").value);
    }
  });
  $("mic-btn").addEventListener("click", startVoiceInput);
  $("team-run-btn").addEventListener("click", runTeam);
  $("add-fact-btn").addEventListener("click", addFact);
  $("summarize-btn").addEventListener("click", summarizeMemory);
  $("clear-memory-btn").addEventListener("click", async () => {
    if (settings.mode === "server") {
      try { await fetchJSON(apiUrl("/api/memory/clear"), { method: "POST" }); } catch {}
    }
    localFacts = [];
    saveLocalFacts();
    loadFacts();
    notify("Memory cleared");
  });
  $("refresh-tools-btn").addEventListener("click", loadToolsAndMCP);
  $("quick-calc-btn").addEventListener("click", safeOfflineCalc);
  $("health-btn").addEventListener("click", checkHealth);
  $("theme-toggle").addEventListener("click", () => {
    settings.theme = settings.theme === "dark" ? "light" : "dark";
    saveSettings();
    applyTheme();
  });
  $("save-settings-btn").addEventListener("click", () => {
    settings.mode = $("setting-mode").value;
    settings.url = $("setting-url").value.trim() || defaultSettings.url;
    settings.model = $("setting-model").value.trim() || "qwen2.5:7b";
    settings.apiKey = $("setting-apikey").value.trim();
    settings.lang = $("setting-lang").value;
    settings.autoSpeak = $("setting-autospeak").checked;
    saveSettings();
    notify("Settings saved");
    checkHealth();
  });
  $("clear-chat-btn").addEventListener("click", () => {
    chatHistory = [];
    saveChat();
    location.reload();
  });

  applyTheme();
  populateSettings();
  renderMessages();
  checkHealth();
})();

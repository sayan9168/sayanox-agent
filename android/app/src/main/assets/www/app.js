(function () {
  "use strict";

  const STORAGE_SETTINGS = "sayanox_settings_v3";
  const STORAGE_CHAT = "sayanox_chat_v3";
  const STORAGE_LOCAL_FACTS = "sayanox_local_facts_v3";
  const STORAGE_LOCAL_NOTES = "sayanox_local_notes_v3";
  const STORAGE_LOCAL_REMINDERS = "sayanox_local_reminders_v3";

  const defaultSettings = {
    mode: "server",
    url: window.location.protocol.startsWith("http")
      ? window.location.origin
      : "http://127.0.0.1:8000",
    model: "qwen2.5:7b",
    apiKey: "",
    lang: "en-US",
    autoSpeak: false,
    theme: "dark",
  };

  let settings = loadJSON(STORAGE_SETTINGS, defaultSettings);
  let chatHistory = loadArray(STORAGE_CHAT);
  let localFacts = loadArray(STORAGE_LOCAL_FACTS);
  let localNotes = loadArray(STORAGE_LOCAL_NOTES);
  let localReminders = loadArray(STORAGE_LOCAL_REMINDERS);
  let allConnectors = [];
  let activeConfigSlug = null;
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

  const saveSettings = () => localStorage.setItem(STORAGE_SETTINGS, JSON.stringify(settings));
  const saveChat = () => localStorage.setItem(STORAGE_CHAT, JSON.stringify(chatHistory.slice(-80)));
  const saveLocalFacts = () => localStorage.setItem(STORAGE_LOCAL_FACTS, JSON.stringify(localFacts));
  const saveLocalNotes = () => localStorage.setItem(STORAGE_LOCAL_NOTES, JSON.stringify(localNotes));
  const saveLocalReminders = () => localStorage.setItem(STORAGE_LOCAL_REMINDERS, JSON.stringify(localReminders));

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
    if (navigator.clipboard) navigator.clipboard.writeText(text).catch(() => {});
  }

  function apiUrl(path) {
    return settings.url.replace(/\/+$/, "") + path;
  }

  function normalizeOpenAIBase(rawUrl) {
    let u = String(rawUrl || "").trim().replace(/\/+$/, "");
    u = u.replace(/\/v1\/chat\/completions$/i, "");
    u = u.replace(/\/chat\/completions$/i, "");
    u = u.replace(/\/v1\/completions$/i, "");
    u = u.replace(/\/v1\/models$/i, "");
    u = u.replace(/\/+$/, "");
    if (!u.endsWith("/v1")) u += "/v1";
    return u;
  }

  function buildChatErrorHint(errMsg) {
    const msg = String(errMsg || "");
    if (/HTTP 404/i.test(msg)) {
      return "Tip: Check Settings → Mode (use 'OpenAI-Compatible' for llama.cpp / llama-server) and Endpoint URL (use http://127.0.0.1:8080, not /chat/completions).";
    }
    if (/HTTP 401/i.test(msg)) {
      return "Tip: Check Settings → API Key (leave empty if llama-server has no --api-key).";
    }
    if (/HTTP (400|500)/i.test(msg)) {
      return "Tip: Start llama-server with --jinja and enough context (-c 2048 or 4096), or verify the Model Name.";
    }
    if (/timeout|abort|timed out/i.test(msg)) {
      return "Tip: Local model took too long (>180s). Try a smaller GGUF model or lower context (-c 1024/2048).";
    }
    return "Tip: Make sure Termux llama-server is running on --host 127.0.0.1 --port 8080 (with Termux not killed in background).";
  }

  const pendingNativeHttp = new Map();
  let nativeHttpSeq = 0;

  window.__sayanoxHttpCallback = function (reqId, payloadStr) {
    const entry = pendingNativeHttp.get(reqId);
    if (!entry) return;
    pendingNativeHttp.delete(reqId);
    clearTimeout(entry.timer);
    try {
      const res = typeof payloadStr === "string" ? JSON.parse(payloadStr) : payloadStr;
      if (res.error) {
        entry.reject(new Error(res.error));
      } else if (!res.ok) {
        entry.reject(new Error(`HTTP ${res.status}: ${String(res.body || "").slice(0, 220)}`));
      } else {
        entry.resolve(JSON.parse(res.body || "{}"));
      }
    } catch (e) {
      entry.reject(e);
    }
  };

  async function fetchJSON(url, opts = {}) {
    const timeoutMs = Number(opts.timeoutMs || 180000);
    const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
    const method = (opts.method || "GET").toUpperCase();
    const body = typeof opts.body === "string" ? opts.body : "";

    // Prefer native Android HTTP bridge inside APK to avoid WebView file:// CORS blocks on Termux llama-server
    if (window.SayanoxNative && typeof window.SayanoxNative.httpRequest === "function") {
      return new Promise((resolve, reject) => {
        const reqId = `req_${++nativeHttpSeq}_${Date.now()}`;
        const timer = setTimeout(() => {
          pendingNativeHttp.delete(reqId);
          reject(new Error(`Request timeout after ${Math.round(timeoutMs / 1000)}s`));
        }, timeoutMs + 2000);
        pendingNativeHttp.set(reqId, { resolve, reject, timer });
        try {
          window.SayanoxNative.httpRequest(reqId, method, url, JSON.stringify(headers), body, timeoutMs);
        } catch (err) {
          pendingNativeHttp.delete(reqId);
          clearTimeout(timer);
          reject(err);
        }
      });
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const resp = await fetch(url, {
        ...opts,
        signal: controller.signal,
        headers,
      });
      if (!resp.ok) {
        const text = await resp.text();
        throw new Error(`HTTP ${resp.status}: ${text.slice(0, 220)}`);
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
    if (!chatHistory.length) return;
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
        const data = await fetchJSON(apiUrl("/api/health"), { timeoutMs: 8000 });
        const activeConn = data.connectors ? data.connectors.active : 0;
        statusEl.textContent = `Online · ${data.model} · ${activeConn} apps`;
        statusEl.classList.add("online");
      } else if (settings.mode === "ollama") {
        const data = await fetchJSON(apiUrl("/api/tags"), { timeoutMs: 8000 });
        statusEl.textContent = `Ollama · ${(data.models || []).length} models`;
        statusEl.classList.add("online");
      } else {
        const base = normalizeOpenAIBase(settings.url);
        const key = (settings.apiKey || "").trim();
        const headers = key ? { Authorization: `Bearer ${key}` } : {};
        try {
          const data = await fetchJSON(`${base}/models`, { headers, timeoutMs: 8000 });
          const modelList = Array.isArray(data.data) ? data.data : [];
          const activeModel = (modelList[0] && modelList[0].id) || settings.model || "local";
          statusEl.textContent = `Online · ${activeModel}`;
          statusEl.classList.add("online");
        } catch {
          // Fallback for llama-server /health endpoint
          const root = base.replace(/\/v1$/, "");
          await fetchJSON(`${root}/health`, { timeoutMs: 8000 });
          statusEl.textContent = `Online · ${settings.model || "llama.cpp"}`;
          statusEl.classList.add("online");
        }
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
    if (window.SayanoxNative && window.SayanoxNative.vibrate) window.SayanoxNative.vibrate();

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
        const base = normalizeOpenAIBase(settings.url);
        const key = (settings.apiKey || "").trim();
        const msgs = chatHistory
          .filter((m) => m.role === "user" || m.role === "assistant")
          .slice(-16)
          .map((m) => ({ role: m.role, content: m.content }));
        const data = await fetchJSON(`${base}/chat/completions`, {
          method: "POST",
          timeoutMs: 180000,
          headers: key ? { Authorization: `Bearer ${key}` } : {},
          body: JSON.stringify({ model: settings.model || "local", messages: msgs, stream: false }),
        });
        const msgObj = data.choices?.[0]?.message || {};
        reply = msgObj.content || msgObj.reasoning_content || "(empty response)";
      }

      thinkingEl.remove();
      appendMessage("assistant", reply);
      if (settings.autoSpeak) speakText(reply);
    } catch (err) {
      thinkingEl.remove();
      appendMessage("assistant", `Connection error: ${err.message}\n\n${buildChatErrorHint(err.message)}`);
    } finally {
      sending = false;
      $("send-btn").disabled = false;
    }
  }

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
      if (text) sendChat(text);
    };
    rec.start();
  }

  // ---- Connectors & MCP Catalog ----
  async function loadConnectors() {
    const list = $("connectors-list");
    const mcpList = $("mcp-catalog-list");
    try {
      const data = await fetchJSON(apiUrl("/api/connectors/catalog"));
      allConnectors = data.connectors || [];
      renderConnectors();
      mcpList.innerHTML = "";
      for (const m of data.mcp_templates || []) {
        const el = document.createElement("div");
        el.className = "panel-mini";
        el.innerHTML = `<strong>${escapeHtml(m.title)}</strong> <span class="badge">${escapeHtml(m.transport)}</span>\n${escapeHtml(m.description)}`;
        mcpList.appendChild(el);
      }
    } catch (err) {
      list.innerHTML = `<div class="panel-card"><p class="muted">Connect to Sayanox Server API in Settings to manage all 40 connectors. (${escapeHtml(err.message)})</p></div>`;
    }
  }

  function renderConnectors() {
    const query = $("conn-search").value.trim().toLowerCase();
    const cat = $("conn-category").value;
    const list = $("connectors-list");
    list.innerHTML = "";
    const activeCount = allConnectors.filter((c) => c.enabled && c.configured).length;
    $("connector-count-badge").textContent = `${activeCount} active`;

    const filtered = allConnectors.filter((c) => {
      if (cat && c.category !== cat) return false;
      if (query && !`${c.name} ${c.slug} ${c.description}`.toLowerCase().includes(query)) return false;
      return true;
    });

    for (const c of filtered) {
      const card = document.createElement("div");
      card.className = "panel-card";
      const badgeCls = c.enabled && c.configured ? "ok" : (c.enabled ? "warn" : "");
      const badgeTxt = c.enabled && c.configured ? "active" : (c.enabled ? "needs config" : "off");
      card.innerHTML = `
        <div class="conn-card-head">
          <div class="conn-title"><span>${escapeHtml(c.icon)}</span><span>${escapeHtml(c.name)}</span></div>
          <span class="badge ${badgeCls}">${badgeTxt}</span>
        </div>
        <p class="muted">${escapeHtml(c.description)}</p>
        <div class="conn-actions">
          <button class="secondary-btn toggle-conn">${c.enabled ? "Disable" : "Enable"}</button>
          <button class="primary-btn cfg-conn">Configure</button>
          <button class="secondary-btn test-conn">Test</button>
        </div>
      `;
      card.querySelector(".toggle-conn").onclick = async () => {
        await fetchJSON(apiUrl(`/api/connectors/${c.slug}/toggle`), {
          method: "POST",
          body: JSON.stringify({ enabled: !c.enabled }),
        });
        loadConnectors();
        checkHealth();
      };
      card.querySelector(".cfg-conn").onclick = () => openConfigDrawer(c);
      card.querySelector(".test-conn").onclick = async () => {
        const res = await fetchJSON(apiUrl(`/api/connectors/${c.slug}/test`), { method: "POST" });
        notify(res.message || (res.ok ? "OK" : "Failed"));
        $("quick-conn-output").classList.remove("hidden");
        $("quick-conn-output").textContent = `${c.name}: ${res.message}`;
      };
      list.appendChild(card);
    }
  }

  function openConfigDrawer(c) {
    activeConfigSlug = c.slug;
    $("cfg-title").textContent = `${c.icon} Configure ${c.name}`;
    $("cfg-status").textContent = "";
    const fields = $("cfg-fields");
    fields.innerHTML = "";
    for (const f of c.fields || []) {
      const label = document.createElement("label");
      label.className = "field-label";
      label.textContent = `${f.label}${f.required ? " *" : ""}`;
      const input = document.createElement("input");
      input.type = f.secret ? "password" : "text";
      input.dataset.key = f.key;
      input.placeholder = (c.config && c.config[f.key]) || f.placeholder || f.env_var || "";
      fields.append(label, input);
    }
    $("connector-config-drawer").classList.remove("hidden");
    $("connector-config-drawer").scrollIntoView({ behavior: "smooth" });
  }

  async function saveConnectorConfig() {
    if (!activeConfigSlug) return;
    const payload = {};
    $("cfg-fields").querySelectorAll("input[data-key]").forEach((inp) => {
      if (inp.value.trim()) payload[inp.dataset.key] = inp.value.trim();
    });
    const res = await fetchJSON(apiUrl(`/api/connectors/${activeConfigSlug}/configure`), {
      method: "POST",
      body: JSON.stringify({ config: payload, enabled: true }),
    });
    $("cfg-status").textContent = res.configured ? "Saved & active!" : "Saved (missing required field).";
    loadConnectors();
    checkHealth();
  }

  async function runQuickConnector(slug, action, args) {
    const out = $("quick-conn-output");
    out.classList.remove("hidden");
    out.textContent = "Loading…";
    try {
      const data = await fetchJSON(apiUrl(`/api/connectors/${slug}/execute`), {
        method: "POST",
        body: JSON.stringify({ action, arguments: args }),
      });
      out.textContent = data.output || "(empty)";
    } catch (err) {
      out.textContent = `Error: ${err.message}`;
    }
  }

  // ---- Multi-Agent Team & Workflows ----
  async function loadWorkflows() {
    const box = $("workflows-list");
    try {
      const data = await fetchJSON(apiUrl("/api/workflows"));
      box.innerHTML = "";
      for (const wf of data.workflows || []) {
        const btn = document.createElement("button");
        btn.className = "chip";
        btn.textContent = `${wf.icon} ${wf.name}`;
        btn.onclick = async () => {
          const input = $("team-input").value.trim() || "Kolkata";
          const out = $("team-output");
          out.innerHTML = `<div class="panel-card"><p class="muted">Running ${escapeHtml(wf.name)}…</p></div>`;
          try {
            const res = await fetchJSON(apiUrl(`/api/workflows/${wf.id}/run`), {
              method: "POST",
              body: JSON.stringify({ input }),
            });
            out.innerHTML = `<div class="panel-card"><h4>${escapeHtml(wf.icon)} ${escapeHtml(wf.name)}</h4><div>${renderMarkdownLite(res.output)}</div></div>`;
          } catch (err) {
            out.innerHTML = `<div class="panel-card"><p class="muted">${escapeHtml(err.message)}</p></div>`;
          }
        };
        box.appendChild(btn);
      }
    } catch {
      box.innerHTML = `<span class="muted">Connect server to load workflows.</span>`;
    }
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
      out.innerHTML = `<div class="panel-card"><h4>Final Synthesis</h4><div>${renderMarkdownLite(data.final_answer)}</div></div>`;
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

  // ---- Memory, Notes & Reminders ----
  async function loadFacts() {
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
        loadNotesAndReminders();
        return;
      }
    } catch {}
    renderFactCards(localFacts, false);
    renderNotes(localNotes, false);
    renderReminders(localReminders, false);
  }

  function renderFactCards(facts, isServer) {
    const list = $("facts-list");
    list.innerHTML = facts.length ? "" : `<div class="panel-card"><p class="muted">No long-term facts stored yet.</p></div>`;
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

  async function loadNotesAndReminders() {
    try {
      const nData = await fetchJSON(apiUrl("/api/notes"));
      renderNotes(nData.notes || [], true);
      const rData = await fetchJSON(apiUrl("/api/reminders"));
      renderReminders(rData.reminders || [], true);
    } catch {
      renderNotes(localNotes, false);
      renderReminders(localReminders, false);
    }
  }

  function renderNotes(notes, isServer) {
    const box = $("notes-list");
    box.innerHTML = notes.length ? "" : `<p class="muted">No notes yet.</p>`;
    for (const n of notes) {
      const row = document.createElement("div");
      row.className = "panel-mini row-gap";
      row.style.justifyContent = "space-between";
      row.innerHTML = `<span>${escapeHtml(n.content || n.title)}</span><button class="mini-btn">✕</button>`;
      row.querySelector("button").onclick = async () => {
        if (isServer && n.id) await fetchJSON(apiUrl(`/api/notes/${n.id}`), { method: "DELETE" });
        else { localNotes = localNotes.filter((x) => x !== n); saveLocalNotes(); }
        loadNotesAndReminders();
      };
      box.appendChild(row);
    }
  }

  function renderReminders(items, isServer) {
    const box = $("reminders-list");
    box.innerHTML = items.length ? "" : `<p class="muted">No pending reminders.</p>`;
    for (const r of items) {
      const row = document.createElement("div");
      row.className = "panel-mini row-gap";
      row.style.justifyContent = "space-between";
      row.innerHTML = `<span>☐ ${escapeHtml(r.title)}</span><button class="mini-btn">Done</button>`;
      row.querySelector("button").onclick = async () => {
        if (isServer && r.id) await fetchJSON(apiUrl(`/api/reminders/${r.id}/complete`), { method: "POST" });
        else { localReminders = localReminders.filter((x) => x !== r); saveLocalReminders(); }
        loadNotesAndReminders();
      };
      box.appendChild(row);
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

  async function loadToolsAndSystem() {
    const toolsEl = $("tools-list");
    const sysEl = $("system-info-box");
    toolsEl.innerHTML = "";
    try {
      const sys = await fetchJSON(apiUrl("/api/system/info"));
      sysEl.textContent = `${sys.os} ${sys.machine} · Python ${sys.python} · LAN ${sys.local_ip} · Free ${sys.disk_free_gb} GB`;
      const tData = await fetchJSON(apiUrl("/api/tools"));
      for (const t of tData.tools || []) {
        const el = document.createElement("div");
        el.className = "panel-mini";
        el.innerHTML = `<strong>${escapeHtml(t.name)}</strong>\n${escapeHtml(t.description)}`;
        toolsEl.appendChild(el);
      }
    } catch {
      sysEl.textContent = "Server offline — offline calculator still works above.";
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
      out.textContent = `Result: ${Function(`"use strict"; return (${expr});`)()}`;
    } catch {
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
      $("app-info").textContent = "Sayanox Agent Web/Mobile Client v0.5.1";
    }
  }

  // Navigation
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`tab-${target}`).classList.add("active");
      if (target === "connectors") loadConnectors();
      if (target === "team") loadWorkflows();
      if (target === "memory") loadFacts();
      if (target === "settings") loadToolsAndSystem();
    });
  });

  document.querySelectorAll("[data-prompt]").forEach((btn) => {
    btn.addEventListener("click", () => sendChat(btn.dataset.prompt));
  });
  document.querySelectorAll("[data-url]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("setting-url").value = btn.dataset.url;
      if (btn.dataset.mode) $("setting-mode").value = btn.dataset.mode;
    if (btn.dataset.apikey !== undefined) $("setting-apikey").value = btn.dataset.apikey;
    if (btn.dataset.model) $("setting-model").value = btn.dataset.model;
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
  $("conn-search").addEventListener("input", renderConnectors);
  $("conn-category").addEventListener("change", renderConnectors);
  $("refresh-conn-btn").addEventListener("click", loadConnectors);
  $("cfg-close-btn").addEventListener("click", () => $("connector-config-drawer").classList.add("hidden"));
  $("cfg-save-btn").addEventListener("click", saveConnectorConfig);
  $("cfg-test-btn").addEventListener("click", async () => {
    if (!activeConfigSlug) return;
    const res = await fetchJSON(apiUrl(`/api/connectors/${activeConfigSlug}/test`), { method: "POST" });
    $("cfg-status").textContent = res.message || (res.ok ? "OK" : "Failed");
  });
  $("quick-weather-btn").addEventListener("click", () => runQuickConnector("weather", "current", { city: "Kolkata" }));
  $("quick-wiki-btn").addEventListener("click", () => {
    const lang = settings.lang.startsWith("bn") ? "bn" : "en";
    const topic = lang === "bn" ? "পশ্চিমবঙ্গ" : "Artificial intelligence";
    runQuickConnector("wikipedia", "summary", { topic, lang });
  });
  $("quick-rss-btn").addEventListener("click", () => runQuickConnector("rss", "fetch", { limit: 5 }));
  $("quick-currency-btn").addEventListener("click", () => runQuickConnector("currency", "convert", { amount: 1, from_currency: "USD", to_currency: "INR" }));
  $("quick-crypto-btn").addEventListener("click", () => runQuickConnector("crypto", "price", { ids: "bitcoin,ethereum,solana", vs_currencies: "usd,inr" }));
  $("quick-reddit-btn").addEventListener("click", () => runQuickConnector("reddit", "top", { subreddit: "LocalLLaMA", limit: 5 }));
  $("quick-hn-btn").addEventListener("click", () => runQuickConnector("hackernews", "top", { limit: 6 }));
  $("quick-ip-btn").addEventListener("click", () => runQuickConnector("ip_info", "lookup", {}));
  $("quick-quote-btn").addEventListener("click", () => runQuickConnector("quotes", "random", {}));
  $("set-persona-btn").addEventListener("click", async () => {
    const pid = $("persona-select").value;
    try {
      const res = await fetchJSON(apiUrl("/api/personas/set"), {
        method: "POST",
        body: JSON.stringify({ persona_id: pid }),
      });
      notify(`Persona: ${res.persona.name}`);
    } catch (err) {
      notify("Persona error: " + err.message);
    }
  });
  $("export-backup-btn").addEventListener("click", async () => {
    try {
      const data = await fetchJSON(apiUrl("/api/backup/export"));
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "sayanox_backup.json";
      a.click();
      URL.revokeObjectURL(url);
      notify("Backup exported");
    } catch (err) {
      notify("Backup failed: " + err.message);
    }
  });
  $("kb-add-btn").addEventListener("click", async () => {
    const title = $("kb-title-input").value.trim() || "Note";
    const content = $("kb-content-input").value.trim();
    if (!content) return;
    try {
      const res = await fetchJSON(apiUrl("/api/kb/text"), {
        method: "POST",
        body: JSON.stringify({ title, content }),
      });
      $("kb-title-input").value = "";
      $("kb-content-input").value = "";
      notify(`Indexed ${res.chunks} chunk(s)`);
    } catch (err) {
      notify("KB error: " + err.message);
    }
  });
  $("kb-search-btn").addEventListener("click", async () => {
    const q = $("kb-search-input").value.trim();
    const box = $("kb-results");
    if (!q) return;
    box.innerHTML = "";
    try {
      const data = await fetchJSON(apiUrl(`/api/kb/search?q=${encodeURIComponent(q)}&limit=4`));
      const hits = data.results || [];
      if (!hits.length) {
        box.innerHTML = `<p class="muted">No KB matches.</p>`;
        return;
      }
      for (const h of hits) {
        const el = document.createElement("div");
        el.className = "panel-mini";
        el.innerHTML = `<strong>${escapeHtml(h.title)}</strong>\n${escapeHtml(h.content.slice(0, 260))}`;
        box.appendChild(el);
      }
    } catch (err) {
      box.innerHTML = `<p class="muted">${escapeHtml(err.message)}</p>`;
    }
  });
  $("refresh-audit-btn").addEventListener("click", async () => {
    const box = $("audit-list");
    box.innerHTML = "";
    try {
      const data = await fetchJSON(apiUrl("/api/audit?limit=15"));
      const events = data.events || [];
      if (!events.length) {
        box.innerHTML = `<p class="muted">No tool events recorded yet.</p>`;
        return;
      }
      for (const ev of events) {
        const el = document.createElement("div");
        el.className = "panel-mini";
        el.innerHTML = `<strong>${escapeHtml(ev.tool_name)}</strong> <span class="badge">${escapeHtml(ev.status)}</span> (${ev.duration_ms}ms)`;
        box.appendChild(el);
      }
    } catch (err) {
      box.innerHTML = `<p class="muted">${escapeHtml(err.message)}</p>`;
    }
  });
  $("team-run-btn").addEventListener("click", runTeam);
  $("add-fact-btn").addEventListener("click", addFact);
  $("summarize-btn").addEventListener("click", async () => {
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
  });
  $("clear-memory-btn").addEventListener("click", async () => {
    if (settings.mode === "server") {
      try { await fetchJSON(apiUrl("/api/memory/clear"), { method: "POST" }); } catch {}
    }
    localFacts = [];
    saveLocalFacts();
    loadFacts();
    notify("Memory cleared");
  });
  $("add-note-btn").addEventListener("click", async () => {
    const content = $("note-input").value.trim();
    if (!content) return;
    $("note-input").value = "";
    try {
      await fetchJSON(apiUrl("/api/notes"), {
        method: "POST",
        body: JSON.stringify({ title: content.slice(0, 40), content }),
      });
    } catch {
      localNotes.unshift({ content, id: Date.now() });
      saveLocalNotes();
    }
    loadNotesAndReminders();
  });
  $("add-reminder-btn").addEventListener("click", async () => {
    const title = $("reminder-input").value.trim();
    if (!title) return;
    $("reminder-input").value = "";
    try {
      await fetchJSON(apiUrl("/api/reminders"), {
        method: "POST",
        body: JSON.stringify({ title }),
      });
    } catch {
      localReminders.unshift({ title, id: Date.now() });
      saveLocalReminders();
    }
    loadNotesAndReminders();
  });
  $("refresh-tools-btn").addEventListener("click", loadToolsAndSystem);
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

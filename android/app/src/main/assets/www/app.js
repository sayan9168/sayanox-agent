(function () {
  "use strict";

  const STORAGE_SETTINGS = "sayanox_settings_v3";
  const STORAGE_CHAT = "sayanox_chat_v3";
  const STORAGE_LOCAL_FACTS = "sayanox_local_facts_v3";
  const STORAGE_LOCAL_NOTES = "sayanox_local_notes_v3";
  const STORAGE_LOCAL_REMINDERS = "sayanox_local_reminders_v3";
  const STORAGE_CONN_STATE = "sayanox_local_connector_state_v1";

  const defaultSettings = {
    mode: "server",
    url: window.location.protocol.startsWith("http")
      ? window.location.origin
      : "http://127.0.0.1:8000",
    // Sayanox Server (connectors/tools/memory) — SEPARATE from the LLM endpoint above.
    // v0.5.1 bug: apiUrl() used settings.url, so in llama.cpp mode (:8080) every
    // /api/connectors/* call hit llama-server and returned HTTP 404.
    serverUrl: "http://127.0.0.1:8000",
    model: "qwen2.5:7b",
    apiKey: "",
    lang: "en-US",
    autoSpeak: false,
    jarvisMode: true,
    jarvisSpeak: true,
    theme: "dark",
  };

  let settings = loadJSON(STORAGE_SETTINGS, defaultSettings);
  let chatHistory = loadArray(STORAGE_CHAT);
  let localFacts = loadArray(STORAGE_LOCAL_FACTS);
  let localNotes = loadArray(STORAGE_LOCAL_NOTES);
  let localReminders = loadArray(STORAGE_LOCAL_REMINDERS);
  let localConnState = loadJSON(STORAGE_CONN_STATE, {});
  let allConnectors = [];
  let connectorsOffline = false;
  let cachedJarvisApps = [];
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

  // Base URL of the Sayanox Python server (connectors/tools/memory/backup...).
  // This must NEVER be the LLM endpoint: in llama.cpp mode settings.url is
  // http://127.0.0.1:8080, and http://127.0.0.1:8080/api/connectors/catalog
  // is exactly the HTTP 404 the user saw. Chat uses settings.url; every
  // /api/* feature call uses serverBase().
  function serverBase() {
    const clean = (v) => String(v || "").trim().replace(/\/+$/, "");
    if (settings.mode === "server") {
      // Server mode: the (single) endpoint is the Sayanox server itself.
      // serverUrl is kept in sync with it by the Save handler.
      return clean(settings.url) || clean(settings.serverUrl) || "http://127.0.0.1:8000";
    }
    const su = clean(settings.serverUrl);
    if (su) return su;
    if (/:(8000)(\/|$)/.test(settings.url || "")) return clean(settings.url);
    return "http://127.0.0.1:8000";
  }

  function apiUrl(path) {
    return serverBase() + path;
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
      } else if (entry.raw) {
        // fetchText(): resolve with the raw response body (XML feeds etc.)
        entry.resolve(res.body || "");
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

  // Raw-text fetch through the same native bridge (for RSS/XML endpoints
  // that fetchJSON's JSON parsing would reject).
  async function fetchText(url, opts = {}) {
    const timeoutMs = Number(opts.timeoutMs || 20000);
    if (window.SayanoxNative && typeof window.SayanoxNative.httpRequest === "function") {
      return new Promise((resolve, reject) => {
        const reqId = `req_${++nativeHttpSeq}_${Date.now()}`;
        const timer = setTimeout(() => {
          pendingNativeHttp.delete(reqId);
          reject(new Error(`Request timeout after ${Math.round(timeoutMs / 1000)}s`));
        }, timeoutMs + 2000);
        pendingNativeHttp.set(reqId, { resolve, reject, timer, raw: true });
        try {
          window.SayanoxNative.httpRequest(reqId, "GET", url, JSON.stringify({ Accept: "application/xml, text/xml, text/plain, */*" }), "", timeoutMs);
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
      const resp = await fetch(url, { signal: controller.signal });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      return await resp.text();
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
        const data = await fetchJSON(`${String(settings.url || "").replace(/\/+$/, "")}/api/tags`, { timeoutMs: 8000 });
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

  // ---- Jarvis Mode (v0.6.0): voice/text phone control ----
  // Direct commands ("YouTube খোলো", "WhatsApp open koro", "tap Search",
  // "type hello", "scroll down", "home e jao") are executed instantly by the
  // Android native bridge — no LLM round-trip needed. Free-form requests go
  // to the LLM with a system prompt that makes it emit
  // [[SAYANOX_ACTION:<action>:<target>]] tags, which we execute here too.
  const JARVIS_SYSTEM_PROMPT =
    "You are Sayanox Jarvis, a phone assistant. If the user asks you to open an app or website, play or search on YouTube, dial a number, tap or type on the screen, scroll, go Home/Back, read the screen, or open an Android setting, include ONE action tag on its own line like [[SAYANOX_ACTION:open_app:YouTube]] and briefly confirm in words what you are doing. Available actions: open_app:<app name>, open_url:<url>, dial:<number>, go_home, back, recents, notifications, tap_text:<visible on-screen text>, type_text:<text to type>, scroll:<up|down>, read_screen, screenshot, open_setting:<wifi|bluetooth|display|battery|apps|accessibility|settings>. Do not explain the tag syntax to the user.";

  function nativeJson(method, ...args) {
    try {
      const fn = window.SayanoxNative && window.SayanoxNative[method];
      if (typeof fn !== "function") return null;
      const raw = fn(...args);
      return raw ? JSON.parse(raw) : {};
    } catch {
      return null;
    }
  }

  function jarvisSpeak(text) {
    if (settings.jarvisSpeak) speakText(text);
  }

  function parseJarvisCommand(raw) {
    let text = String(raw || "").trim();
    if (!text) return null;
    const wake = text.match(/^(?:hey\s+|ok\s+)?(?:jarvis|sayanox)\b[\s,:-]*/i);
    if (wake) text = text.slice(wake[0].length).trim();
    if (!text) return null;
    const low = text.toLowerCase();
    let m;

    // Local time / date (no LLM, no server)
    if (/^(what('|\s)i?s\s+(the\s+)?date|ajke(r)?\s+(ki|koto)|today('|s)?\s+date|tarikh\s+koto|আজকের\s*তারিখ|আজ\s*কী\s*বার|তারিখ\s*কী)/i.test(text)) {
      return { action: "datetime", arg: "date" };
    }
    if (/^(what\s+time|time\s+koto|somoy\s+koto|koto\s+baje|current\s+time|.*সময়\s*কী|.*কটা\s*বাজে|.*সময়\s*কত)/i.test(text) && text.length < 50) {
      return { action: "datetime", arg: "time" };
    }

    // YouTube search / play -> open results page directly in the browser/app
    m = text.match(/^(?:play|search|chalao|bajao|shono)\s+(.+?)\s+(?:on\s+)?youtube\b/i)
      || text.match(/^youtube\s*(?:e|তে|এ)?\s+(.+?)\s*(?:search\s*(?:koro|koren)?|chalao|bajao|play)$/i);
    if (m) {
      const q = m[1].trim();
      return { action: "open_url", arg: `https://www.youtube.com/results?search_query=${encodeURIComponent(q)}`, label: `YouTube: ${q}` };
    }

    // Screenshot (accessibility, Android 11+)
    if (/(screenshot|screen\s*shot|স্ক্রিনশট)/i.test(text) && text.length < 60) {
      return { action: "screenshot", arg: "" };
    }

    // Read screen (accessibility)
    if (/(screen\s*e\s*ki|read\s+(the\s+)?screen|what('|s)?\s+(is\s+)?on\s+(the\s+)?screen|screen\s*(e|এ)\s*ki\s*ache|porday\s*ki)/i.test(text) && text.length < 70) {
      return { action: "read_screen", arg: "" };
    }

    // System navigation
    if (/^(home|go\s+home|home\s*e\s*jao|home\s*screen|homepage|shuru\s*te\s*jao|হোমে\s*যাও)/i.test(text)) {
      return { action: "go_home", arg: "" };
    }
    if (/^(back|go\s+back|pichone\s*jao|fire\s*jao|পিছনে\s*যাও)/i.test(text)) {
      return { action: "back", arg: "" };
    }
    if (/recent\s*apps?|recents/i.test(text) && text.length < 40) {
      return { action: "recents", arg: "" };
    }
    if (/notifications?\s*(khulo|open|dekhao|koro)?\s*$/i.test(text) && text.length < 45) {
      return { action: "notifications", arg: "" };
    }

    // Type into focused field
    m = text.match(/^(?:type|likhe\s*dao|lekho|type\s*koro)\s+(.+)$/i)
      || text.match(/^(.+?)\s+type\s+koro$/i);
    if (m) return { action: "type_text", arg: m[1].trim() };

    // Tap on-screen element by visible text
    m = text.match(/^(?:tap|click|chapo|press)\s+(?:on\s+)?(.+)$/i)
      || text.match(/^(.+?)\s+(?:tap|click)\s+koro$/i);
    if (m) return { action: "tap_text", arg: m[1].trim() };

    // Scroll
    m = text.match(/scroll\s*(?:kor[ou])?\s*(up|down|upore|niche)/i) || text.match(/^(upore|niche)\s*(tolo|namo|scroll)/i);
    if (m) {
      const d = /up|upore/i.test(m[1]) ? "up" : "down";
      return { action: "scroll", arg: d };
    }

    // Call / dial (opens dialer; the user presses call to confirm)
    m = text.match(/^(?:call|dial|phone\s*koro|call\s*koro)\s+([+0-9][0-9\s-]{2,})$/i);
    if (m) return { action: "dial", arg: m[1].trim() };

    // Android settings screens
    m = text.match(/^(?:open|kholo)\s+(wifi|wi-fi|bluetooth|display|battery|accessibility|sound|security|settings?)\s*(settings?)?\s*(koro|khulo)?$/i);
    if (m) return { action: "open_setting", arg: m[1].replace("wi-fi", "wifi").replace(/s$/, "") };

    // Website by domain
    m = text.match(/^(?:open|go\s+to|visit|kholo|khol[ou]n?)\s+((?:[\w-]+\.)+(?:com|in|org|net|io|ai|co|dev)(?:\/\S*)?)\s*$/i);
    if (m) return { action: "open_url", arg: `https://${m[1]}` };

    // Open app: "open YouTube" / "YouTube kholo" / "WhatsApp open koro"
    m = text.match(/^(?:open|launch|start|khol[ou]n?|khulo|chalao|chalu\s*koro)\s+(?:the\s+)?(.+)$/i)
      || text.match(/^(.+?)\s*(?:খোলো|খুলো|khol[ou]n?|khulo|kholen|open\s+koro|chalao)\s*$/i);
    if (m) {
      let app = m[1].trim().replace(/\s+(app|application)\s*$/i, "").replace(/[.!?]+$/, "").trim();
      const appLow = app.toLowerCase();
      if (app && !/^(what|how|why|ke|kobe|kothay|ekhon|ajke)\b/i.test(appLow) && app.length <= 40) {
        return { action: "open_app", arg: app };
      }
    }
    return null;
  }

  async function executeJarvisCommand(cmd) {
    const action = cmd.action;
    const arg = String(cmd.arg || "").trim();
    if (action === "datetime") {
      const now = new Date();
      return arg === "date"
        ? `📅 আজ ${now.toLocaleDateString(settings.lang || "bn-IN", { weekday: "long", year: "numeric", month: "long", day: "numeric" })}`
        : `⏰ এখন ${now.toLocaleTimeString(settings.lang || "bn-IN", { hour: "2-digit", minute: "2-digit" })}`;
    }
    if (!window.SayanoxNative) {
      return "⚡ Jarvis device actions শুধু Android APK-তে কাজ করে (web browser-এ নেই)।";
    }
    let res = null;
    if (action === "open_app") {
      res = nativeJson("openAppByName", arg);
      if (res && res.ok) return `⚡ ${res.message || `Opened ${arg}`}`;
      return `⚡ '${arg}' app-টা এই phone-এ পাইনি${res && res.message ? `: ${res.message}` : ""}। Apps tab-এ গিয়ে Load Apps চাপলে install থাকা সব app দেখবেন।`;
    }
    if (action === "open_url") {
      res = nativeJson("openUrl", arg);
      return res && res.ok ? `⚡ ${res.message || "Opened link"}` : `⚡ Link খুলতে পারলাম না${res && res.message ? `: ${res.message}` : ""}।`;
    }
    if (action === "dial") {
      res = nativeJson("dialNumber", arg);
      return res && res.ok ? `⚡ ${res.message}` : `⚡ Dialer খুলতে পারলাম না${res && res.message ? `: ${res.message}` : ""}।`;
    }
    if (action === "open_setting") {
      res = nativeJson("openAndroidSetting", arg);
      return res && res.ok ? `⚡ ${res.message || "Opened settings"}` : `⚡ Settings খুলতে পারলাম না${res && res.message ? `: ${res.message}` : ""}।`;
    }
    if (action === "go_home") {
      res = nativeJson("goHome");
      if (res && res.ok) return `⚡ ${res.message || "Went Home"}`;
      res = nativeJson("jarvisGlobal", "home");
      return res && res.ok ? "⚡ Home screen-এ গেলাম।" : `⚡ Home-এ যেতে পারলাম না${res && res.message ? `: ${res.message}` : ""}।`;
    }
    if (action === "back" || action === "recents" || action === "notifications") {
      res = nativeJson("jarvisGlobal", action);
      return res && res.ok ? `⚡ Done: ${action}` : `⚡ ${res && res.message ? res.message : `Could not do ${action}`}`;
    }
    if (action === "tap_text") {
      res = nativeJson("jarvisTapByText", arg);
      if (res && res.ok) return `⚡ Tap করলাম: ${arg}`;
      return `⚡ ${res && res.message ? res.message : `'${arg}' স্ক্রিনে পাইনি।`}`;
    }
    if (action === "type_text") {
      res = nativeJson("jarvisTypeText", arg);
      if (res && res.ok) return `⚡ Type করলাম: ${arg}`;
      return `⚡ ${res && res.message ? res.message : "Type করতে পারলাম না।"}`;
    }
    if (action === "scroll") {
      res = nativeJson("jarvisScroll", arg || "down");
      return res && res.ok ? `⚡ Scroll ${arg || "down"} করলাম।` : `⚡ ${res && res.message ? res.message : "Scroll করতে পারলাম না।"}`;
    }
    if (action === "screenshot") {
      res = nativeJson("jarvisScreenshot");
      if (res && res.ok) return `📸 ${res.message || "Screenshot saved"}`;
      return `⚡ ${res && res.message ? res.message : "Screenshot নিতে পারলাম না।"}`;
    }
    if (action === "read_screen") {
      res = nativeJson("jarvisReadScreen");
      if (res && res.ok) {
        const body = String(res.text || "").slice(0, 650);
        return `📖 Screen (${res.package || "current app"}): ${body || "(স্ক্রিনে পড়ার মতো text নেই)"}`;
      }
      return `⚡ ${res && res.message ? res.message : "Screen পড়তে পারলাম না।"}`;
    }
    return `⚡ Unknown Jarvis action: ${action}`;
  }

  async function handleJarvisTags(reply) {
    const text = String(reply || "");
    const tagRe = /\[\[SAYANOX_ACTION:([a-z_]+)(?::([^\]]*))?\]\]/g;
    if (!settings.jarvisMode) {
      return { clean: text.replace(tagRe, "").trim() || text, results: [] };
    }
    const results = [];
    let m;
    while ((m = tagRe.exec(text)) !== null) {
      const out = await executeJarvisCommand({ action: m[1], arg: (m[2] || "").trim() });
      results.push(out);
      if (settings.jarvisSpeak) speakText(out);
    }
    const clean = text.replace(/\[\[SAYANOX_ACTION:[^\]]*\]\]/g, "").replace(/\n{3,}/g, "\n\n").trim();
    return { clean: clean || results[0] || text, results };
  }

  function refreshJarvisStatus() {
    const el = $("jarvis-status");
    if (!el) return;
    el.classList.remove("ok", "warn");
    if (!settings.jarvisMode) {
      el.textContent = "Jarvis OFF (Settings)";
      el.classList.add("warn");
      return;
    }
    if (!window.SayanoxNative) {
      el.textContent = "APK-তে পাওয়া যাবে";
      el.classList.add("warn");
      return;
    }
    let on = false;
    try { on = Boolean(window.SayanoxNative.isAccessibilityEnabled()); } catch {}
    if (on) {
      el.textContent = "Accessibility ON";
      el.classList.add("ok");
    } else {
      el.textContent = "Accessibility OFF";
      el.classList.add("warn");
    }
  }

  function renderJarvisApps(query) {
    const box = $("jarvis-apps-list");
    if (!box) return;
    const q = String(query || "").toLowerCase().trim();
    const apps = cachedJarvisApps.filter((a) => !q || String(a.label || "").toLowerCase().includes(q));
    box.innerHTML = "";
    if (!apps.length) {
      box.innerHTML = `<span class="muted">${cachedJarvisApps.length ? "মিলছে না — অন্য নাম লিখুন।" : "Load Apps চাপুন।"}</span>`;
      return;
    }
    for (const app of apps.slice(0, 80)) {
      const chip = document.createElement("button");
      chip.className = "chip jarvis-app-chip";
      chip.textContent = app.label;
      chip.onclick = async () => {
        const out = await executeJarvisCommand({ action: "open_app", arg: app.label });
        notify(out.replace(/^⚡\s*/, ""));
        jarvisSpeak(`Opening ${app.label}`);
      };
      box.appendChild(chip);
    }
  }

  function loadJarvisApps() {
    const box = $("jarvis-apps-list");
    if (!box) return;
    if (!window.SayanoxNative || typeof window.SayanoxNative.getInstalledApps !== "function") {
      box.innerHTML = `<span class="muted">📱 Jarvis app list শুধু Android APK-তে পাওয়া যাবে।</span>`;
      return;
    }
    box.innerHTML = `<span class="muted">Loading installed apps…</span>`;
    const res = nativeJson("getInstalledApps");
    if (!res || !res.ok) {
      box.innerHTML = `<span class="muted">${escapeHtml((res && res.message) || "Apps load হয়নি।")}</span>`;
      cachedJarvisApps = [];
      return;
    }
    cachedJarvisApps = Array.isArray(res.apps) ? res.apps : [];
    renderJarvisApps($("jarvis-app-search") ? $("jarvis-app-search").value : "");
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
      const jarvisCmd = settings.jarvisMode ? parseJarvisCommand(trimmed) : null;
      if (jarvisCmd) {
        // Jarvis direct command: execute on the phone immediately, no LLM needed.
        reply = await executeJarvisCommand(jarvisCmd);
        thinkingEl.remove();
        appendMessage("assistant", reply);
        jarvisSpeak(reply);
        return;
      }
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
        if (settings.jarvisMode) msgs.unshift({ role: "system", content: JARVIS_SYSTEM_PROMPT });
        const data = await fetchJSON(`${String(settings.url || "").replace(/\/+$/, "")}/api/chat`, {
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
        if (settings.jarvisMode) msgs.unshift({ role: "system", content: JARVIS_SYSTEM_PROMPT });
        const data = await fetchJSON(`${base}/chat/completions`, {
          method: "POST",
          timeoutMs: 180000,
          headers: key ? { Authorization: `Bearer ${key}` } : {},
          body: JSON.stringify({ model: settings.model || "local", messages: msgs, stream: false }),
        });
        const msgObj = data.choices?.[0]?.message || {};
        reply = msgObj.content || msgObj.reasoning_content || "(empty response)";
      }

      // Execute any Jarvis action tags the LLM emitted, then show results.
      const tagOutcome = await handleJarvisTags(reply);
      thinkingEl.remove();
      appendMessage("assistant", tagOutcome.clean);
      for (const r of tagOutcome.results) {
        appendMessage("assistant", r);
      }
      if (settings.autoSpeak) speakText(tagOutcome.clean);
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
  // Built-in catalog fallback (generated from src/connectors/manager.py):
  // shown when the Sayanox Server (:8000) is offline, so the Connectors tab
  // always lists all 40 connectors instead of a raw HTTP 404 / error card.
  const LOCAL_CONNECTORS = [{"slug": "weather", "name": "Weather (Open-Meteo)", "category": "information", "icon": "🌤️", "description": "Live weather and 5-day forecast for any city worldwide. No API key required.", "enabled": true, "configured": true}, {"slug": "wikipedia", "name": "Wikipedia (EN & বাংলা)", "category": "information", "icon": "📚", "description": "Search and read article summaries from English or Bengali Wikipedia. No API key needed.", "enabled": true, "configured": true}, {"slug": "rss", "name": "RSS / Atom Feeds", "category": "information", "icon": "📰", "description": "Read latest headlines from any RSS or Atom news/blog feed. No API key needed.", "enabled": true, "configured": true}, {"slug": "youtube", "name": "YouTube", "category": "information", "icon": "▶️", "description": "Get video info via oEmbed (no key) or search YouTube via Data API v3 (optional key).", "enabled": false, "configured": true}, {"slug": "gmail", "name": "Gmail / Email (IMAP/SMTP)", "category": "communication", "icon": "📧", "description": "Read recent/unread emails via IMAP and send emails via SMTP (use an App Password).", "enabled": false, "configured": false}, {"slug": "telegram", "name": "Telegram Bot", "category": "communication", "icon": "✈️", "description": "Send messages and read updates via a Telegram Bot token.", "enabled": false, "configured": false}, {"slug": "discord", "name": "Discord", "category": "communication", "icon": "💬", "description": "Post messages to Discord channels via Webhook URL.", "enabled": false, "configured": false}, {"slug": "slack", "name": "Slack", "category": "communication", "icon": "💼", "description": "Post messages and list channels using a Slack Bot Token or Webhook URL.", "enabled": false, "configured": false}, {"slug": "whatsapp", "name": "WhatsApp Cloud API", "category": "communication", "icon": "📱", "description": "Send WhatsApp messages via Meta WhatsApp Business Cloud API.", "enabled": false, "configured": false}, {"slug": "github", "name": "GitHub", "category": "developer", "icon": "🐙", "description": "Browse repos, issues, pull requests, and create issues via GitHub REST API.", "enabled": false, "configured": true}, {"slug": "vercel", "name": "Vercel", "category": "developer", "icon": "▲", "description": "List Vercel projects and check deployment statuses.", "enabled": false, "configured": false}, {"slug": "docker", "name": "Docker Engine", "category": "developer", "icon": "🐳", "description": "Inspect containers and images via a local Docker Engine HTTP endpoint.", "enabled": false, "configured": true}, {"slug": "notion", "name": "Notion", "category": "productivity", "icon": "📝", "description": "Search Notion pages/databases and append notes via Notion API.", "enabled": false, "configured": false}, {"slug": "google_calendar", "name": "Google Calendar", "category": "productivity", "icon": "📅", "description": "List upcoming events and create calendar events with an OAuth access token.", "enabled": false, "configured": false}, {"slug": "google_drive", "name": "Google Drive", "category": "productivity", "icon": "📁", "description": "Search and list files stored in Google Drive.", "enabled": false, "configured": false}, {"slug": "linear", "name": "Linear", "category": "productivity", "icon": "📐", "description": "List teams/issues and create issues via Linear GraphQL API.", "enabled": false, "configured": false}, {"slug": "todoist", "name": "Todoist", "category": "productivity", "icon": "✅", "description": "List, create, and complete tasks in Todoist.", "enabled": false, "configured": false}, {"slug": "home_assistant", "name": "Home Assistant", "category": "automation", "icon": "🏠", "description": "Read smart-home sensor states and trigger services on your local Home Assistant.", "enabled": false, "configured": false}, {"slug": "n8n", "name": "n8n Workflows", "category": "automation", "icon": "⚡", "description": "Trigger local or cloud n8n automations via webhook or REST API.", "enabled": false, "configured": false}, {"slug": "webhook", "name": "Custom Webhook / REST", "category": "automation", "icon": "🪝", "description": "Send authenticated HTTP GET/POST JSON calls to any custom automation endpoint.", "enabled": false, "configured": false}, {"slug": "currency", "name": "Currency Exchange", "category": "information", "icon": "💱", "description": "Live currency conversion (USD, INR, BDT, EUR, GBP, etc.) via Frankfurter API. No API key needed.", "enabled": true, "configured": true}, {"slug": "dictionary", "name": "Dictionary", "category": "information", "icon": "📖", "description": "Word definitions, phonetics, and examples via Free Dictionary API. No API key needed.", "enabled": true, "configured": true}, {"slug": "crypto", "name": "Crypto Prices (CoinGecko)", "category": "information", "icon": "🪙", "description": "Live cryptocurrency prices in USD/INR via public CoinGecko API. No API key needed.", "enabled": true, "configured": true}, {"slug": "reddit", "name": "Reddit", "category": "information", "icon": "👽", "description": "Read top posts from any public subreddit. No API key needed.", "enabled": true, "configured": true}, {"slug": "gitlab", "name": "GitLab", "category": "developer", "icon": "🦊", "description": "List GitLab projects and issues via GitLab REST API.", "enabled": false, "configured": false}, {"slug": "jira", "name": "Jira Cloud", "category": "productivity", "icon": "🗂️", "description": "Search and create issues on Atlassian Jira Cloud.", "enabled": false, "configured": false}, {"slug": "trello", "name": "Trello", "category": "productivity", "icon": "📋", "description": "List boards and create cards on Trello.", "enabled": false, "configured": false}, {"slug": "airtable", "name": "Airtable", "category": "productivity", "icon": "🧮", "description": "Query and append records inside Airtable bases.", "enabled": false, "configured": false}, {"slug": "supabase", "name": "Supabase", "category": "developer", "icon": "⚡", "description": "Query rows from Supabase tables via PostgREST API.", "enabled": false, "configured": false}, {"slug": "spotify", "name": "Spotify", "category": "information", "icon": "🎵", "description": "Check currently playing track and search songs via Spotify Web API.", "enabled": false, "configured": false}, {"slug": "ip_info", "name": "IP & Network Info", "category": "information", "icon": "🌍", "description": "Lookup geolocation, ISP, country, and timezone for any public IP address. No API key needed.", "enabled": true, "configured": true}, {"slug": "hackernews", "name": "Hacker News", "category": "information", "icon": "🟧", "description": "Read live top/best stories from Hacker News Firebase API. No API key needed.", "enabled": true, "configured": true}, {"slug": "github_public", "name": "GitHub Public Search", "category": "developer", "icon": "🔎", "description": "Search public GitHub repositories and read repo stats with no API token required.", "enabled": true, "configured": true}, {"slug": "quotes", "name": "Daily Quotes", "category": "information", "icon": "💭", "description": "Get inspiring quotes online (with offline Bengali/English fallback). No API key needed.", "enabled": true, "configured": true}, {"slug": "cloudflare", "name": "Cloudflare", "category": "developer", "icon": "☁️", "description": "List Cloudflare zones and DNS records via Cloudflare REST API.", "enabled": false, "configured": false}, {"slug": "netlify", "name": "Netlify", "category": "developer", "icon": "💠", "description": "List Netlify sites and latest deploy statuses.", "enabled": false, "configured": false}, {"slug": "huggingface", "name": "Hugging Face Hub", "category": "developer", "icon": "🤗", "description": "Search open-weight AI models (GGUF/Ollama/Whisper) on Hugging Face Hub.", "enabled": false, "configured": true}, {"slug": "twilio", "name": "Twilio SMS", "category": "communication", "icon": "📨", "description": "Send SMS messages via Twilio REST API (requires confirmation in confirm mode).", "enabled": false, "configured": false}, {"slug": "resend", "name": "Resend Email", "category": "communication", "icon": "✉️", "description": "Send transactional emails cleanly via Resend API.", "enabled": false, "configured": false}, {"slug": "dropbox", "name": "Dropbox", "category": "productivity", "icon": "📦", "description": "List and search files in your Dropbox via Dropbox API v2.", "enabled": false, "configured": false}];

  // Zero-key connectors that can run entirely on the phone (public APIs via
  // the native bridge) — no Sayanox Server and no API key required.
  const LOCAL_ZERO_KEY = ["weather", "wikipedia", "rss", "currency", "dictionary", "crypto", "reddit", "hackernews", "ip_info", "github_public", "quotes"];

  const saveLocalConnState = () => {
    try { localStorage.setItem(STORAGE_CONN_STATE, JSON.stringify(localConnState)); } catch {}
  };

  // Merge phone-local enable/config overrides over any catalog (server or built-in).
  function applyLocalConnectorState(list) {
    return (list || []).map((c) => {
      const st = localConnState[c.slug];
      if (!st) return c;
      const configured = c.configured || LOCAL_ZERO_KEY.includes(c.slug) || !!(st.config && Object.keys(st.config).length);
      return { ...c, enabled: st.enabled !== undefined ? st.enabled : c.enabled, configured };
    });
  }

  function connectorDefaultArgs(slug) {
    const q = ($("conn-search") && $("conn-search").value.trim()) || "";
    switch (slug) {
      case "weather": return { city: q || "Kolkata" };
      case "wikipedia": return { topic: q || "Artificial intelligence", lang: settings.lang.startsWith("bn") ? "bn" : "en" };
      case "rss": return { limit: 5 };
      case "currency": return { amount: 1, from_currency: "USD", to_currency: "INR" };
      case "dictionary": return { word: q || "serendipity" };
      case "crypto": return { ids: "bitcoin,ethereum,solana", vs_currencies: "usd,inr" };
      case "reddit": return { subreddit: q || "LocalLLaMA", limit: 5 };
      case "hackernews": return { limit: 6 };
      case "ip_info": return {};
      case "quotes": return {};
      case "github_public": return { query: q || "llama.cpp", limit: 6 };
      case "youtube": return { query: q || "lofi songs", max_results: 5 };
      default: return {};
    }
  }

  function connectorDefaultAction(slug) {
    return {
      weather: "current", wikipedia: "summary", rss: "fetch", currency: "convert",
      dictionary: "define", crypto: "price", reddit: "top", hackernews: "top",
      ip_info: "lookup", quotes: "random", github_public: "search", youtube: "search",
    }[slug] || "current";
  }

  function setConnectorServerStatus(online, checkedUrl) {
    const el = $("connectors-server-status");
    if (!el) return;
    if (online) {
      el.textContent = `🟢 Sayanox Server ONLINE (${checkedUrl}) — live mode: sob connector server diye cholbe`;
      el.className = "muted conn-online";
    } else {
      el.textContent = `🟡 Sayanox Server OFFLINE (${checkedUrl}) — Local mode: 11 zero-key connector phone thekei cholbe; baki-gulor jonno Termux-e 'sayanox serve' chalun`;
      el.className = "muted conn-offline";
    }
  }

  async function loadConnectors() {
    const list = $("connectors-list");
    const mcpList = $("mcp-catalog-list");
    try {
      const data = await fetchJSON(apiUrl("/api/connectors/catalog"), { timeoutMs: 12000 });
      connectorsOffline = false;
      setConnectorServerStatus(true, serverBase());
      allConnectors = applyLocalConnectorState(data.connectors || []);
      renderConnectors();
      mcpList.innerHTML = "";
      for (const m of data.mcp_templates || []) {
        const el = document.createElement("div");
        el.className = "panel-mini";
        el.innerHTML = `<strong>${escapeHtml(m.title)}</strong> <span class="badge">${escapeHtml(m.transport)}</span>\n${escapeHtml(m.description)}`;
        mcpList.appendChild(el);
      }
    } catch (err) {
      // Server offline (e.g. only llama.cpp on :8080 is running): show the
      // built-in catalog instead of an error — no more raw "HTTP 404" here.
      connectorsOffline = true;
      setConnectorServerStatus(false, serverBase());
      allConnectors = applyLocalConnectorState(LOCAL_CONNECTORS.map((c) => ({ ...c, fields: c.fields || [], config: {} })));
      renderConnectors();
      mcpList.innerHTML = `<div class="panel-mini">MCP catalog live দেখতে Sayanox Server চালু করুন (Termux: <code>sayanox serve</code> → ${escapeHtml(serverBase())})।</div>`;
    }
  }

  function renderConnectors() {
    const query = $("conn-search").value.trim().toLowerCase();
    const cat = $("conn-category").value;
    const list = $("connectors-list");
    list.innerHTML = "";
    if (connectorsOffline) {
      const note = document.createElement("div");
      note.className = "panel-card";
      note.innerHTML = `<p class="muted">⚡ Sayanox Server (${escapeHtml(serverBase())}) offline — built-in catalog দেখাচ্ছি। Live execution-এর জন্য Termux-এ <code>sayanox serve</code> চালু করুন। Weather / Wiki / Currency-এর মতো ⚡ quick actions এখনই সরাসরি online-এ চলবে (server লাগবে না)।</p>`;
      list.appendChild(note);
    }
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
          <button class="primary-btn run-conn">⚡ Run</button>
          <button class="secondary-btn toggle-conn">${c.enabled ? "Disable" : "Enable"}</button>
          <button class="secondary-btn cfg-conn">Configure</button>
          <button class="secondary-btn test-conn">Test</button>
        </div>
      `;
      card.querySelector(".run-conn").onclick = () => runConnectorCard(c);
      card.querySelector(".toggle-conn").onclick = async () => {
        const next = !c.enabled;
        try {
          await fetchJSON(apiUrl(`/api/connectors/${c.slug}/toggle`), {
            method: "POST",
            timeoutMs: 8000,
            body: JSON.stringify({ enabled: next }),
          });
        } catch (err) {
          // Server offline: toggle persists on the phone (local state).
          notify(`${c.name} ${next ? "ON" : "OFF"} (local — server offline)`);
        }
        localConnState[c.slug] = { ...(localConnState[c.slug] || {}), enabled: next };
        saveLocalConnState();
        loadConnectors();
        checkHealth();
      };
      card.querySelector(".cfg-conn").onclick = () => openConfigDrawer(c);
      card.querySelector(".test-conn").onclick = async () => {
        $("quick-conn-output").classList.remove("hidden");
        if (LOCAL_ZERO_KEY.includes(c.slug)) {
          // Zero-key connectors are tested directly from the phone.
          try {
            const out = await runLocalQuickAction(c.slug, connectorDefaultArgs(c.slug));
            $("quick-conn-output").textContent = out !== null
              ? `✅ ${c.name}: OK (local test) — ${String(out).split("\n")[0].slice(0, 140)}`
              : `${c.name}: local test available নেই।`;
          } catch (err) {
            $("quick-conn-output").textContent = `⚠️ ${c.name}: local test fail (${err.message}) — internet connection check korun।`;
          }
          return;
        }
        try {
          const res = await fetchJSON(apiUrl(`/api/connectors/${c.slug}/test`), { method: "POST", timeoutMs: 15000 });
          notify(res.message || (res.ok ? "OK" : "Failed"));
          $("quick-conn-output").textContent = `${c.name}: ${res.message}`;
        } catch (err) {
          $("quick-conn-output").textContent = `${c.name}: Server offline (${serverBase()}) — Termux-এ 'sayanox serve' চালু করে আবার Test করুন।`;
        }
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
    if (!(c.fields && c.fields.length)) {
      const note = document.createElement("p");
      note.className = "muted";
      note.textContent = LOCAL_ZERO_KEY.includes(c.slug)
        ? "এই connector zero-key — কোনো API key লাগে না। ⚡ Run চাপলেই phone থেকে সরাসরি চলবে।"
        : "এই connector সার্ভার-সাইড — key সংরক্ষণ ও live run-এর জন্য Sayanox Server (Termux: sayanox serve, :8000) চালু করুন।";
      fields.appendChild(note);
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
    try {
      const res = await fetchJSON(apiUrl(`/api/connectors/${activeConfigSlug}/configure`), {
        method: "POST",
        body: JSON.stringify({ config: payload, enabled: true }),
      });
      $("cfg-status").textContent = res.configured ? "Saved & active!" : "Saved (missing required field).";
    } catch (err) {
      // Server offline: persist the config on the phone (local state).
      localConnState[activeConfigSlug] = {
        ...(localConnState[activeConfigSlug] || {}),
        config: payload,
        enabled: true,
      };
      saveLocalConnState();
      $("cfg-status").textContent = "Saved on this phone (Local). Server চালু হলে live হবে।";
      allConnectors = applyLocalConnectorState(allConnectors);
      renderConnectors();
      return;
    }
    loadConnectors();
    checkHealth();
  }

  // Zero-key connectors executed directly from the phone (no Sayanox Server
  // needed) via public APIs + the native HTTP bridge. Returns null when the
  // slug has no local implementation.
  async function runLocalQuickAction(slug, args = {}) {
    if (slug === "weather") {
      const city = args.city || "Kolkata";
      const geo = await fetchJSON(`https://geocoding-api.open-meteo.com/v1/search?name=${encodeURIComponent(city)}&count=1&language=en`, { timeoutMs: 15000 });
      const r = (geo.results || [])[0];
      if (!r) return `City '${city}' not found.`;
      const wx = await fetchJSON(`https://api.open-meteo.com/v1/forecast?latitude=${r.latitude}&longitude=${r.longitude}&current_weather=true&timezone=auto`, { timeoutMs: 15000 });
      const cw = wx.current_weather || {};
      return `🌤️ ${r.name}, ${r.country || ""}: ${cw.temperature}°C, wind ${cw.windspeed} km/h, weather code ${cw.weathercode}, time ${cw.time || ""}.`;
    }
    if (slug === "wikipedia") {
      const lang = args.lang || "en";
      const topic = args.topic || "Artificial intelligence";
      const d = await fetchJSON(`https://${lang}.wikipedia.org/api/rest_v1/page/summary/${encodeURIComponent(String(topic).replace(/\s+/g, "_"))}`, { timeoutMs: 15000 });
      return `📚 ${d.title}: ${(d.extract || d.description || "").slice(0, 850)}`;
    }
    if (slug === "currency") {
      const from = String(args.from_currency || "USD").toUpperCase();
      const to = String(args.to_currency || "INR").toUpperCase();
      const amt = Number(args.amount || 1);
      const d = await fetchJSON(`https://open.er-api.com/v6/latest/${from}`, { timeoutMs: 15000 });
      const rate = d.rates && d.rates[to];
      if (!rate) return `💱 Rate ${from}→${to} পাওয়া যায়নি।`;
      return `💱 ${amt} ${from} = ${(amt * rate).toFixed(2)} ${to} (1 ${from} = ${rate} ${to})`;
    }
    if (slug === "crypto") {
      const ids = args.ids || "bitcoin,ethereum,solana";
      const vs = args.vs_currencies || "usd,inr";
      const d = await fetchJSON(`https://api.coingecko.com/api/v3/simple/price?ids=${encodeURIComponent(ids)}&vs_currencies=${encodeURIComponent(vs)}`, { timeoutMs: 15000 });
      const parts = Object.entries(d).map(([k, v]) => `${k}: ${Object.entries(v).map(([c, n]) => `${c.toUpperCase()} ${n}`).join(", ")}`);
      return parts.length ? `🪙 ${parts.join(" | ")}` : "🪙 Crypto price পাওয়া যায়নি।";
    }
    if (slug === "hackernews") {
      const d = await fetchJSON("https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=6", { timeoutMs: 15000 });
      const hits = d.hits || [];
      return hits.length ? `🟧 HN Top:\n${hits.map((h, i) => `${i + 1}. ${h.title} (${h.points || 0} pts)`).join("\n")}` : "🟧 HN story পাওয়া যায়নি।";
    }
    if (slug === "quotes") {
      try {
        const d = await fetchJSON("https://dummyjson.com/quotes/random", { timeoutMs: 15000 });
        return `💭 "${d.quote}" — ${d.author}`;
      } catch {
        const d = await fetchJSON("https://api.quotable.io/random", { timeoutMs: 15000 });
        return `💭 "${d.content}" — ${d.author}`;
      }
    }
    if (slug === "ip_info") {
      try {
        const d = await fetchJSON("https://ipapi.co/json/", { timeoutMs: 15000 });
        return `🌍 IP ${d.ip} · ${d.city}, ${d.region}, ${d.country_name} · ${d.org}`;
      } catch {
        const d = await fetchJSON("http://ip-api.com/json/", { timeoutMs: 15000 });
        return `🌍 IP ${d.query} · ${d.city}, ${d.regionName}, ${d.country} · ${d.isp}`;
      }
    }
    if (slug === "rss") {
      const feed = "https://feeds.bbci.co.uk/news/world/rss.xml";
      let xml = "";
      try {
        const d = await fetchJSON(`https://api.allorigins.win/get?url=${encodeURIComponent(feed)}`, { timeoutMs: 20000 });
        xml = String(d.contents || "");
      } catch (proxyErr) {
        // Fallback: raw feed through a public CORS proxy via fetchText.
        xml = await fetchText(`https://api.codetabs.com/v1/proxy?quest=${encodeURIComponent(feed)}`, { timeoutMs: 20000 });
      }
      const titles = [...String(xml).matchAll(/<title>(?:<!\[CDATA\[)?([^\]<]+)/g)].map((m) => m[1].trim()).filter(Boolean).slice(1, 7);
      return titles.length ? `📰 BBC World:\n${titles.map((t, i) => `${i + 1}. ${t}`).join("\n")}` : "📰 RSS feed পাওয়া যায়নি।";
    }
    if (slug === "reddit") {
      const sub = args.subreddit || "LocalLLaMA";
      const d = await fetchJSON(`https://www.reddit.com/r/${encodeURIComponent(sub)}/top.json?limit=5`, { timeoutMs: 15000 });
      const posts = (d.data && d.data.children) || [];
      return posts.length ? `👽 r/${sub}:\n${posts.map((p, i) => `${i + 1}. ${p.data.title}`).join("\n")}` : `👽 r/${sub}-এ post পাওয়া যায়নি।`;
    }
    if (slug === "dictionary") {
      const word = String(args.word || args.topic || "serendipity").trim();
      const d = await fetchJSON(`https://api.dictionaryapi.dev/api/v2/entries/en/${encodeURIComponent(word)}`, { timeoutMs: 15000 });
      const entry = (Array.isArray(d) ? d[0] : d) || {};
      const lines = [`📖 ${entry.word || word} ${entry.phonetic || ""}`.trim()];
      for (const meaning of (entry.meanings || []).slice(0, 3)) {
        const defs = meaning.definitions || [];
        if (defs[0]) lines.push(`- (${meaning.partOfSpeech || ""}) ${defs[0].definition}`);
      }
      return lines.join("\n");
    }
    if (slug === "github_public") {
      const q = String(args.query || "llama.cpp");
      const d = await fetchJSON(`https://api.github.com/search/repositories?q=${encodeURIComponent(q)}&sort=stars&per_page=6`, { timeoutMs: 15000, headers: { Accept: "application/vnd.github+json" } });
      const items = d.items || [];
      return items.length
        ? `🐙 GitHub: "${q}"\n${items.map((r) => `- ${r.full_name} (★ ${r.stargazers_count || 0}) — ${r.description || ""}\n  ${r.html_url}`).join("\n")}`
        : `🐙 "${q}"-এর কোনো repo পাইনি।`;
    }
    return null;
  }

  // ⚡ Run button on every connector card: zero-key connectors execute
  // directly on the phone; the rest go through the Sayanox Server when it
  // is reachable, with a clear explanation when it is not.
  async function runConnectorCard(c) {
    const out = $("quick-conn-output");
    out.classList.remove("hidden");
    out.textContent = `⚡ ${c.name} running…`;
    const args = connectorDefaultArgs(c.slug);
    if (LOCAL_ZERO_KEY.includes(c.slug)) {
      try {
        const local = await runLocalQuickAction(c.slug, args);
        if (local !== null) {
          out.textContent = `${c.icon} ${c.name} (Local):\n${local}`;
          return;
        }
      } catch (e) {
        out.textContent = `⚠️ ${c.name} local run fail: ${e.message}\nInternet connection check kore abar ⚡ Run chapen।`;
        return;
      }
    }
    try {
      const data = await fetchJSON(apiUrl(`/api/connectors/${c.slug}/execute`), {
        method: "POST",
        timeoutMs: 30000,
        body: JSON.stringify({ action: connectorDefaultAction(c.slug), arguments: args }),
      });
      out.textContent = `${c.icon} ${c.name}:\n${data.output || "(empty)"}`;
    } catch (err) {
      out.textContent = `⚠️ ${c.name}-এর জন্য Sayanox Server + API key দরকার।\nTermux-এ 'sayanox serve' চালু করুন (${serverBase()}) অথবা Settings → Sayanox Server URL ঠিক করুন।\n(Server error: ${err.message})`;
    }
  }

  async function runQuickConnector(slug, action, args) {
    const out = $("quick-conn-output");
    out.classList.remove("hidden");
    out.textContent = "Loading…";
    try {
      const data = await fetchJSON(apiUrl(`/api/connectors/${slug}/execute`), {
        method: "POST",
        timeoutMs: 30000,
        body: JSON.stringify({ action, arguments: args }),
      });
      out.textContent = data.output || "(empty)";
    } catch (err) {
      // Sayanox Server offline — run zero-key connectors directly online.
      try {
        const local = await runLocalQuickAction(slug, args);
        if (local !== null) {
          out.textContent = `⚡ Local (server off): ${local}`;
          return;
        }
      } catch {}
      out.textContent = `Error: ${err.message}\nTip: Termux-এ 'sayanox serve' চালু করুন (${serverBase()}) অথবা Settings → Sayanox Server URL ঠিক করুন।`;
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
      // Try the Sayanox Server (serverBase) in every mode; fall back to local storage.
      const data = await fetchJSON(apiUrl("/api/memory/facts"), { timeoutMs: 10000 });
      if (data.summary && data.summary.summary) {
        $("summary-card").classList.remove("hidden");
        $("summary-text").textContent = data.summary.summary;
      } else {
        $("summary-card").classList.add("hidden");
      }
      renderFactCards(data.facts || [], true);
      loadNotesAndReminders();
      return;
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
    try {
      await fetchJSON(apiUrl("/api/memory/facts"), {
        method: "POST",
        timeoutMs: 10000,
        body: JSON.stringify({ fact, category, source: "android_app" }),
      });
      loadFacts();
      return;
    } catch {}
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
    $("setting-serverurl").value = settings.serverUrl || serverBase();
    $("setting-model").value = settings.model;
    $("setting-apikey").value = settings.apiKey || "";
    $("setting-lang").value = settings.lang;
    $("setting-autospeak").checked = Boolean(settings.autoSpeak);
    $("setting-jarvis").checked = settings.jarvisMode !== false;
    $("setting-jarvis-speak").checked = settings.jarvisSpeak !== false;
    if (window.SayanoxNative && window.SayanoxNative.getAppInfo) {
      try {
        const info = JSON.parse(window.SayanoxNative.getAppInfo());
        $("app-info").textContent = `Sayanox Agent Android v${info.version} (SDK ${info.sdk})`;
      } catch {}
    } else {
      $("app-info").textContent = "Sayanox Agent Web/Mobile Client v0.7.0 (Jarvis)";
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
      if (target === "chat") refreshJarvisStatus();
      if (target === "connectors") {
        loadConnectors();
        if (!cachedJarvisApps.length) loadJarvisApps();
        else renderJarvisApps($("jarvis-app-search") ? $("jarvis-app-search").value : "");
      }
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
      if (btn.dataset.serverurl !== undefined) $("setting-serverurl").value = btn.dataset.serverurl;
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
  if ($("jarvis-say-btn")) $("jarvis-say-btn").addEventListener("click", startVoiceInput);
  if ($("jarvis-a11y-btn")) {
    $("jarvis-a11y-btn").addEventListener("click", () => {
      if (window.SayanoxNative && window.SayanoxNative.openAccessibilitySettings) {
        window.SayanoxNative.openAccessibilitySettings();
      } else {
        notify("Accessibility শুধু Android APK-তে — Accessibility Settings খুলুন");
      }
    });
  }
  if ($("jarvis-apps-btn")) $("jarvis-apps-btn").addEventListener("click", loadJarvisApps);
  if ($("jarvis-app-search")) {
    $("jarvis-app-search").addEventListener("input", (e) => {
      if (cachedJarvisApps.length) renderJarvisApps(e.target.value);
    });
  }
  $("conn-search").addEventListener("input", renderConnectors);
  $("conn-category").addEventListener("change", renderConnectors);
  $("refresh-conn-btn").addEventListener("click", loadConnectors);
  $("cfg-close-btn").addEventListener("click", () => $("connector-config-drawer").classList.add("hidden"));
  $("cfg-save-btn").addEventListener("click", saveConnectorConfig);
  $("cfg-test-btn").addEventListener("click", async () => {
    if (!activeConfigSlug) return;
    try {
      const res = await fetchJSON(apiUrl(`/api/connectors/${activeConfigSlug}/test`), { method: "POST" });
      $("cfg-status").textContent = res.message || (res.ok ? "OK" : "Failed");
    } catch (err) {
      $("cfg-status").textContent = `Server offline (${serverBase()}) — Termux-এ 'sayanox serve' চালু করুন।`;
    }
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
  $("quick-dictionary-btn").addEventListener("click", () => runQuickConnector("dictionary", "define", { word: ($("conn-search").value.trim() || "serendipity") }));
  $("quick-github-btn").addEventListener("click", () => runQuickConnector("github_public", "search", { query: ($("conn-search").value.trim() || "llama.cpp"), limit: 6 }));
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
    try { await fetchJSON(apiUrl("/api/memory/clear"), { method: "POST", timeoutMs: 10000 }); } catch {}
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
    settings.serverUrl = $("setting-serverurl").value.trim() || "http://127.0.0.1:8000";
    if (settings.mode === "server") {
      // In server mode the LLM endpoint IS the Sayanox server — keep in sync.
      settings.serverUrl = settings.url;
    }
    settings.model = $("setting-model").value.trim() || "qwen2.5:7b";
    settings.apiKey = $("setting-apikey").value.trim();
    settings.lang = $("setting-lang").value;
    settings.autoSpeak = $("setting-autospeak").checked;
    settings.jarvisMode = $("setting-jarvis").checked;
    settings.jarvisSpeak = $("setting-jarvis-speak").checked;
    saveSettings();
    notify("Settings saved");
    refreshJarvisStatus();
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
  refreshJarvisStatus();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") refreshJarvisStatus();
  });
  checkHealth();
})();

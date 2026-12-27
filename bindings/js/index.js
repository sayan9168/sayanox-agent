/**
 * Zero-dependency JavaScript SDK for Sayanox Agent REST API.
 * Works in Node.js 18+, browsers, React Native, and WebViews.
 */
class SayanoxAgentClient {
  constructor(baseUrl = "http://127.0.0.1:8000") {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  async _request(path, options = {}) {
    const resp = await fetch(`${this.baseUrl}${path}`, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    if (!resp.ok) {
      const text = await resp.text();
      throw new Error(`Sayanox API error (${resp.status}): ${text}`);
    }
    return resp.json();
  }

  health() {
    return this._request("/api/health");
  }

  chat(message, model) {
    return this._request("/api/chat", {
      method: "POST",
      body: JSON.stringify(model ? { message, model } : { message }),
    });
  }

  runTeam(task, mode = "sequential") {
    return this._request("/api/agents/run", {
      method: "POST",
      body: JSON.stringify({ task, mode }),
    });
  }

  listTools() {
    return this._request("/api/tools");
  }

  executeTool(name, argumentsObj = {}) {
    return this._request("/api/tools/execute", {
      method: "POST",
      body: JSON.stringify({ name, arguments: argumentsObj }),
    });
  }

  listFacts(limit = 50) {
    return this._request(`/api/memory/facts?limit=${encodeURIComponent(limit)}`);
  }

  addFact(fact, category = "general") {
    return this._request("/api/memory/facts", {
      method: "POST",
      body: JSON.stringify({ fact, category, source: "js_sdk" }),
    });
  }

  summarizeMemory(prune = false) {
    return this._request("/api/memory/summarize", {
      method: "POST",
      body: JSON.stringify({ prune }),
    });
  }

  clearMemory() {
    return this._request("/api/memory/clear", { method: "POST" });
  }
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { SayanoxAgentClient };
}
if (typeof window !== "undefined") {
  window.SayanoxAgentClient = SayanoxAgentClient;
}

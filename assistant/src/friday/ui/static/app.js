(() => {
  const params = new URLSearchParams(window.location.search);
  const token = params.get("token") || "";
  if (token && window.history.replaceState) {
    window.history.replaceState({}, document.title, window.location.pathname);
  }

  const sessionId =
    window.crypto && typeof window.crypto.randomUUID === "function"
      ? window.crypto.randomUUID()
      : "tab-" + Math.random().toString(36).slice(2, 12);

  const messagesEl = document.getElementById("messages");
  const emptyStateEl = document.getElementById("empty-state");
  const formEl = document.getElementById("chat-form");
  const inputEl = document.getElementById("prompt-input");
  const sendBtn = document.getElementById("send-btn");
  const stopBtn = document.getElementById("stop-btn");
  const newChatBtn = document.getElementById("new-chat-btn");
  const refreshStatusBtn = document.getElementById("refresh-status-btn");
  const retryStatusBtn = document.getElementById("retry-status-btn");
  const personaTitleEl = document.getElementById("persona-title");
  const ollamaDotEl = document.getElementById("ollama-dot");
  const statusTextEl = document.getElementById("status-text");
  const ramTextEl = document.getElementById("ram-text");
  const bannerEl = document.getElementById("ollama-banner");
  const fixCmdEl = document.getElementById("fix-cmd");

  let activeAbort = null;

  function apiHeaders(extra = {}) {
    return { "X-Friday-Token": token, ...extra };
  }

  function escapeHtml(text) {
    return text
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderInline(escaped) {
    return escaped
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  }

  function renderMarkdown(raw) {
    const parts = raw.split(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g);
    let html = "";
    for (let i = 0; i < parts.length; i += 3) {
      const textBlock = parts[i] || "";
      const lines = textBlock.split("\n");
      let inList = false;
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) {
          if (inList) { html += "</ul>"; inList = false; }
          continue;
        }
        if (/^[-*]\s+/.test(trimmed)) {
          if (!inList) { html += "<ul>"; inList = true; }
          html += "<li>" + renderInline(escapeHtml(trimmed.replace(/^[-*]\s+/, ""))) + "</li>";
        } else {
          if (inList) { html += "</ul>"; inList = false; }
          if (/^###\s+/.test(trimmed)) {
            html += "<h3>" + renderInline(escapeHtml(trimmed.slice(4))) + "</h3>";
          } else if (/^##\s+/.test(trimmed)) {
            html += "<h2>" + renderInline(escapeHtml(trimmed.slice(3))) + "</h2>";
          } else if (/^#\s+/.test(trimmed)) {
            html += "<h1>" + renderInline(escapeHtml(trimmed.slice(2))) + "</h1>";
          } else {
            html += "<p>" + renderInline(escapeHtml(trimmed)) + "</p>";
          }
        }
      }
      if (inList) html += "</ul>";

      if (i + 2 < parts.length) {
        const code = escapeHtml(parts[i + 2]);
        html += `<pre><code>${code}</code></pre>`;
      }
    }
    return html || "<p></p>";
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function setStreaming(isStreaming) {
    sendBtn.disabled = isStreaming;
    stopBtn.classList.toggle("hidden", !isStreaming);
    inputEl.disabled = false;
  }

  function addUserBubble(text) {
    emptyStateEl.classList.add("hidden");
    const row = document.createElement("div");
    row.className = "bubble-row user";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;
    row.appendChild(bubble);
    messagesEl.appendChild(row);
    scrollToBottom();
  }

  function createAssistantBubble() {
    emptyStateEl.classList.add("hidden");
    const row = document.createElement("div");
    row.className = "bubble-row assistant";

    const bubble = document.createElement("div");
    bubble.className = "bubble";

    const statusEl = document.createElement("div");
    statusEl.className = "search-status hidden";

    const bodyEl = document.createElement("div");
    bodyEl.className = "markdown-body";

    const sourcesEl = document.createElement("div");
    sourcesEl.className = "sources hidden";

    bubble.appendChild(statusEl);
    bubble.appendChild(bodyEl);
    bubble.appendChild(sourcesEl);

    const metaEl = document.createElement("div");
    metaEl.className = "bubble-meta";
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn-ghost btn-xs";
    copyBtn.textContent = "Copy";

    let rawText = "";
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(rawText);
        copyBtn.textContent = "Copied";
        setTimeout(() => { copyBtn.textContent = "Copy"; }, 1200);
      } catch {
        copyBtn.textContent = "Copy failed";
      }
    });

    metaEl.appendChild(copyBtn);
    row.appendChild(bubble);
    row.appendChild(metaEl);
    messagesEl.appendChild(row);
    scrollToBottom();

    return {
      setStatus(msg) {
        statusEl.textContent = msg;
        statusEl.classList.toggle("hidden", !msg);
        scrollToBottom();
      },
      appendToken(chunk) {
        rawText += chunk;
        bodyEl.innerHTML = renderMarkdown(rawText);
        scrollToBottom();
      },
      setSources(items) {
        if (!items || !items.length) return;
        sourcesEl.innerHTML = "<strong>Sources</strong>";
        const ul = document.createElement("ul");
        items.forEach((item, idx) => {
          const li = document.createElement("li");
          const a = document.createElement("a");
          a.href = item.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = `[${idx + 1}] ${item.title || item.url}`;
          li.appendChild(a);
          ul.appendChild(li);
        });
        sourcesEl.appendChild(ul);
        sourcesEl.classList.remove("hidden");
        scrollToBottom();
      },
      setError(msg) {
        rawText = msg;
        bodyEl.textContent = msg;
        scrollToBottom();
      },
    };
  }

  async function refreshStatus() {
    try {
      const resp = await fetch("/api/status", { headers: apiHeaders() });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      personaTitleEl.textContent = data.persona || "Friday";
      ollamaDotEl.className = "dot " + (data.ollama_reachable ? "online" : "offline");
      const loaded = data.loaded_model ? ` | Loaded: ${data.loaded_model}` : "";
      statusTextEl.textContent = `${data.model} (${data.ollama_reachable ? "online" : "offline"})${loaded}`;
      ramTextEl.textContent = `Friday RAM: ${data.friday_ram_mb} MB`;
      fixCmdEl.textContent = data.fix_command || "ollama serve";
      bannerEl.classList.toggle("hidden", Boolean(data.ollama_reachable));
    } catch {
      ollamaDotEl.className = "dot offline";
      statusTextEl.textContent = "Status unavailable";
    }
  }

  async function sendMessage(text) {
    addUserBubble(text);
    const assistantView = createAssistantBubble();
    setStreaming(true);

    const controller = new AbortController();
    activeAbort = controller;

    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ message: text, session_id: sessionId }),
        signal: controller.signal,
      });
      if (!resp.ok || !resp.body) {
        assistantView.setError(`Request failed (HTTP ${resp.status}).`);
        return;
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const blocks = buffer.split("\n\n");
        buffer = blocks.pop() || "";

        for (const block of blocks) {
          let eventType = "message";
          let dataLine = "";
          for (const line of block.split("\n")) {
            if (line.startsWith("event:")) eventType = line.slice(6).trim();
            else if (line.startsWith("data:")) dataLine += line.slice(5).trim();
          }
          if (!dataLine) continue;
          const payload = JSON.parse(dataLine);
          if (eventType === "status") {
            assistantView.setStatus(payload.message || "Working...");
          } else if (eventType === "token") {
            assistantView.appendToken(payload.text || "");
          } else if (eventType === "sources") {
            assistantView.setSources(payload.items || []);
          } else if (eventType === "error") {
            assistantView.setError(payload.message || "Error generating response.");
          }
        }
      }
    } catch (err) {
      if (err && err.name === "AbortError") {
        assistantView.setStatus("Stopped.");
      } else {
        assistantView.setError("Connection to Friday server lost.");
      }
    } finally {
      activeAbort = null;
      setStreaming(false);
      refreshStatus();
    }
  }

  formEl.addEventListener("submit", (e) => {
    e.preventDefault();
    if (activeAbort) return;
    const text = inputEl.value.trim();
    if (!text) return;
    inputEl.value = "";
    inputEl.style.height = "auto";
    sendMessage(text);
  });

  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      formEl.requestSubmit();
    }
  });

  inputEl.addEventListener("input", () => {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(inputEl.scrollHeight, 160) + "px";
  });

  stopBtn.addEventListener("click", async () => {
    try {
      await fetch("/api/stop", {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ session_id: sessionId }),
      });
    } catch {
      /* ignore */
    }
    if (activeAbort) activeAbort.abort();
  });

  newChatBtn.addEventListener("click", async () => {
    if (activeAbort) activeAbort.abort();
    await fetch("/api/new", {
      method: "POST",
      headers: apiHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ session_id: sessionId }),
    }).catch(() => {});
    messagesEl.innerHTML = "";
    messagesEl.appendChild(emptyStateEl);
    emptyStateEl.classList.remove("hidden");
  });

  refreshStatusBtn.addEventListener("click", refreshStatus);
  retryStatusBtn.addEventListener("click", refreshStatus);

  refreshStatus();
})();

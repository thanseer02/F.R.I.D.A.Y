(() => {
  "use strict";

  const PAGE_LIMIT = 200;
  const SETTINGS_KEY = "friday_ui_settings_v1";
  const DB_NAME = "friday_chats_db";
  const DB_STORE = "chats";

  const params = new URLSearchParams(window.location.search);
  const authToken = params.get("token") || "";
  if (authToken && window.history.replaceState) {
    window.history.replaceState({}, document.title, window.location.pathname);
  }

  const els = {
    shell: document.getElementById("app-shell"),
    backdrop: document.getElementById("drawer-backdrop"),
    sidebarClose: document.getElementById("sidebar-close-btn"),
    sidebarOpen: document.getElementById("sidebar-open-btn"),
    newChat: document.getElementById("new-chat-btn"),
    chatList: document.getElementById("chat-list"),
    chatTitle: document.getElementById("chat-title"),
    renameActive: document.getElementById("rename-active-btn"),
    ollamaDot: document.getElementById("ollama-dot"),
    statusModel: document.getElementById("status-model"),
    statusRam: document.getElementById("status-ram"),
    refreshStatus: document.getElementById("refresh-status-btn"),
    retryStatus: document.getElementById("retry-status-btn"),
    ollamaBanner: document.getElementById("ollama-banner"),
    fixCmd: document.getElementById("fix-cmd"),
    storageNotice: document.getElementById("storage-notice"),
    chatScroll: document.getElementById("chat-scroll"),
    loadEarlierWrap: document.getElementById("load-earlier-wrap"),
    loadEarlierBtn: document.getElementById("load-earlier-btn"),
    emptyState: document.getElementById("empty-state"),
    chips: document.getElementById("suggestion-chips"),
    messageList: document.getElementById("message-list"),
    jumpBtn: document.getElementById("jump-latest-btn"),
    chatForm: document.getElementById("chat-form"),
    promptInput: document.getElementById("prompt-input"),
    sendStopBtn: document.getElementById("send-stop-btn"),
    openSettings: document.getElementById("open-settings-btn"),
    closeSettings: document.getElementById("close-settings-btn"),
    settingsModal: document.getElementById("settings-modal"),
    settingTheme: document.getElementById("setting-theme"),
    settingFontSize: document.getElementById("setting-font-size"),
    settingWebSearch: document.getElementById("setting-web-search"),
    settingShowSources: document.getElementById("setting-show-sources"),
    brandName: document.getElementById("brand-name"),
  };

  function uid() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID();
    }
    return "id-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8);
  }

  function apiHeaders(extra = {}) {
    return { "X-Friday-Token": authToken, ...extra };
  }

  /* ---------------- Settings (localStorage with safe fallback) ---------------- */
  const defaultSettings = {
    theme: "system",
    fontSize: "medium",
    webSearch: true,
    showSources: true,
  };

  function loadSettings() {
    try {
      const raw = window.localStorage.getItem(SETTINGS_KEY);
      if (!raw) return { ...defaultSettings };
      return { ...defaultSettings, ...JSON.parse(raw) };
    } catch {
      return { ...defaultSettings };
    }
  }

  function saveSettings(settings) {
    try {
      window.localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
    } catch {
      /* storage unavailable */
    }
  }

  let settings = loadSettings();

  function applySettings() {
    document.documentElement.setAttribute("data-theme", settings.theme);
    document.documentElement.setAttribute("data-font-size", settings.fontSize);
    els.settingTheme.value = settings.theme;
    els.settingFontSize.value = settings.fontSize;
    els.settingWebSearch.checked = Boolean(settings.webSearch);
    els.settingShowSources.checked = Boolean(settings.showSources);
  }

  /* ---------------- IndexedDB Storage with In-Memory Fallback ---------------- */
  const memoryFallback = new Map();
  let dbPromise = null;
  let storageAvailable = true;

  function openDB() {
    if (dbPromise) return dbPromise;
    dbPromise = new Promise((resolve) => {
      if (!("indexedDB" in window)) {
        storageAvailable = false;
        resolve(null);
        return;
      }
      try {
        const req = window.indexedDB.open(DB_NAME, 1);
        req.onupgradeneeded = () => {
          const db = req.result;
          if (!db.objectStoreNames.contains(DB_STORE)) {
            db.createObjectStore(DB_STORE, { keyPath: "id" });
          }
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => {
          storageAvailable = false;
          resolve(null);
        };
      } catch {
        storageAvailable = false;
        resolve(null);
      }
    });
    return dbPromise;
  }

  async function dbGetAllChats() {
    const db = await openDB();
    if (!db) {
      els.storageNotice.classList.remove("hidden");
      return Array.from(memoryFallback.values()).sort((a, b) => b.updatedAt - a.updatedAt);
    }
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(DB_STORE, "readonly");
        const req = tx.objectStore(DB_STORE).getAll();
        req.onsuccess = () => {
          const rows = Array.isArray(req.result) ? req.result : [];
          rows.sort((a, b) => b.updatedAt - a.updatedAt);
          resolve(rows);
        };
        req.onerror = () => resolve([]);
      } catch {
        resolve([]);
      }
    });
  }

  async function dbPutChat(chat) {
    memoryFallback.set(chat.id, chat);
    const db = await openDB();
    if (!db) return;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(DB_STORE, "readwrite");
        tx.objectStore(DB_STORE).put(chat);
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      } catch {
        resolve();
      }
    });
  }

  async function dbDeleteChat(chatId) {
    memoryFallback.delete(chatId);
    const db = await openDB();
    if (!db) return;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(DB_STORE, "readwrite");
        tx.objectStore(DB_STORE).delete(chatId);
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      } catch {
        resolve();
      }
    });
  }

  /* ---------------- Markdown + Syntax Highlighting + Citations ---------------- */
  function escapeHtml(text) {
    return text
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  const KW_RE =
    /^(?:async|await|break|case|class|const|continue|def|default|elif|else|export|false|finally|for|from|function|if|import|in|let|None|null|raise|return|switch|true|True|False|try|typeof|var|while|with|yield)$/;

  function highlightCode(rawCode) {
    const tokenRe =
      /(#.*$|\/\/.*$|\/\*[\s\S]*?\*\/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\b\d+(?:\.\d+)?\b|\b(?:async|await|break|case|class|const|continue|def|default|elif|else|export|false|finally|for|from|function|if|import|in|let|None|null|raise|return|switch|true|True|False|try|typeof|var|while|with|yield)\b)/gm;
    let out = "";
    let lastIdx = 0;
    let match;
    while ((match = tokenRe.exec(rawCode)) !== null) {
      out += escapeHtml(rawCode.slice(lastIdx, match.index));
      const tok = match[0];
      const escaped = escapeHtml(tok);
      if (tok.startsWith("#") || tok.startsWith("//") || tok.startsWith("/*")) {
        out += `<span class="tok-com">${escaped}</span>`;
      } else if (tok.startsWith('"') || tok.startsWith("'") || tok.startsWith("`")) {
        out += `<span class="tok-str">${escaped}</span>`;
      } else if (/^\d/.test(tok)) {
        out += `<span class="tok-num">${escaped}</span>`;
      } else if (KW_RE.test(tok)) {
        out += `<span class="tok-kw">${escaped}</span>`;
      } else {
        out += escaped;
      }
      lastIdx = tokenRe.lastIndex;
    }
    out += escapeHtml(rawCode.slice(lastIdx));
    return out;
  }

  function renderInline(raw, sources) {
    const codeSpans = [];
    let str = raw.replace(/`([^`]+)`/g, (_, code) => {
      const idx = codeSpans.length;
      codeSpans.push(`<code>${escapeHtml(code)}</code>`);
      return `\u0000CODE${idx}\u0000`;
    });

    str = escapeHtml(str)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>")
      .replace(
        /\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g,
        '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
      )
      .replace(/\[(\d+)\]/g, (full, numStr) => {
        const idx = Number(numStr) - 1;
        const src = sources && sources[idx];
        if (!src || !src.url) return full;
        const safeUrl = escapeHtml(src.url);
        const safeTitle = escapeHtml(src.title || src.url);
        return `<a class="citation-badge" href="${safeUrl}" target="_blank" rel="noopener noreferrer" title="${safeTitle}">[${numStr}]</a>`;
      });

    return str.replace(/\u0000CODE(\d+)\u0000/g, (_, idx) => codeSpans[Number(idx)]);
  }

  function isTableRow(line) {
    return line.includes("|") && line.trim().startsWith("|");
  }

  function isTableSep(line) {
    return /^\s*\|(?:\s*:?-+:?\s*\|)+\s*$/.test(line);
  }

  function splitTableCells(line) {
    return line
      .trim()
      .replace(/^\|/, "")
      .replace(/\|$/, "")
      .split("|")
      .map((c) => c.trim());
  }

  function renderTextBlocks(text, sources) {
    const lines = text.split("\n");
    let html = "";
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      if (!trimmed) {
        i += 1;
        continue;
      }

      if (isTableRow(line) && i + 1 < lines.length && isTableSep(lines[i + 1])) {
        const headers = splitTableCells(line);
        i += 2;
        let tableHtml = '<div class="md-table-wrap"><table><thead><tr>';
        for (const h of headers) tableHtml += `<th>${renderInline(h, sources)}</th>`;
        tableHtml += "</tr></thead><tbody>";
        while (i < lines.length && isTableRow(lines[i])) {
          const cells = splitTableCells(lines[i]);
          tableHtml += "<tr>";
          for (const c of cells) tableHtml += `<td>${renderInline(c, sources)}</td>`;
          tableHtml += "</tr>";
          i += 1;
        }
        tableHtml += "</tbody></table></div>";
        html += tableHtml;
        continue;
      }

      if (/^[-*]\s+/.test(trimmed)) {
        html += "<ul>";
        while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
          html += `<li>${renderInline(lines[i].trim().replace(/^[-*]\s+/, ""), sources)}</li>`;
          i += 1;
        }
        html += "</ul>";
        continue;
      }

      if (/^\d+\.\s+/.test(trimmed)) {
        html += "<ol>";
        while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
          html += `<li>${renderInline(lines[i].trim().replace(/^\d+\.\s+/, ""), sources)}</li>`;
          i += 1;
        }
        html += "</ol>";
        continue;
      }

      if (/^###\s+/.test(trimmed)) {
        html += `<h3>${renderInline(trimmed.slice(4), sources)}</h3>`;
      } else if (/^##\s+/.test(trimmed)) {
        html += `<h2>${renderInline(trimmed.slice(3), sources)}</h2>`;
      } else if (/^#\s+/.test(trimmed)) {
        html += `<h1>${renderInline(trimmed.slice(2), sources)}</h1>`;
      } else {
        html += `<p>${renderInline(trimmed, sources)}</p>`;
      }
      i += 1;
    }

    return html;
  }

  function renderMarkdown(raw, sources) {
    const parts = raw.split(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g);
    let html = "";
    for (let i = 0; i < parts.length; i += 3) {
      if (parts[i]) html += renderTextBlocks(parts[i], sources);
      if (i + 2 < parts.length) {
        const lang = escapeHtml(parts[i + 1] || "code");
        const codeText = parts[i + 2];
        const highlighted = highlightCode(codeText);
        html +=
          `<div class="code-block">` +
          `<div class="code-header"><span>${lang}</span>` +
          `<button type="button" class="action-link code-copy-btn" aria-label="Copy code block">Copy</button>` +
          `</div><pre><code>${highlighted}</code></pre></div>`;
      }
    }
    return html || "<p></p>";
  }

  /* ---------------- State ---------------- */
  let chats = [];
  let activeChatId = null;
  let visibleLimit = PAGE_LIMIT;
  let autoScroll = true;
  let ollamaOnline = true;
  let activeAbort = null;
  let personaName = "Friday";

  function getActiveChat() {
    return chats.find((c) => c.id === activeChatId) || null;
  }

  function formatTime(ts) {
    try {
      return new Date(ts).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    } catch {
      return "";
    }
  }

  function dateGroupLabel(ts) {
    const now = new Date();
    const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    const oneDay = 86400000;
    if (ts >= startOfToday) return "Today";
    if (ts >= startOfToday - oneDay) return "Yesterday";
    if (ts >= startOfToday - 7 * oneDay) return "Previous 7 days";
    return "Older";
  }

  function domainOf(url) {
    try {
      return new URL(url).hostname.replace(/^www\./, "");
    } catch {
      return url;
    }
  }

  function buildSourcesCard(sources) {
    if (!settings.showSources || !sources || !sources.length) return null;
    const details = document.createElement("details");
    details.className = "sources-card";

    const summary = document.createElement("summary");
    summary.className = "sources-summary";
    summary.textContent = `Sources (${sources.length})`;
    details.appendChild(summary);

    const list = document.createElement("div");
    list.className = "sources-list";
    sources.forEach((src, idx) => {
      const link = document.createElement("a");
      link.className = "source-link";
      link.href = src.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";

      const titleSpan = document.createElement("span");
      titleSpan.className = "source-title";
      titleSpan.textContent = `[${idx + 1}] ${src.title || src.url}`;

      const domainSpan = document.createElement("span");
      domainSpan.className = "source-domain";
      domainSpan.textContent = domainOf(src.url);

      link.appendChild(titleSpan);
      link.appendChild(domainSpan);
      list.appendChild(link);
    });
    details.appendChild(list);
    return details;
  }

  function updateAutoScroll() {
    if (!autoScroll) return;
    els.chatScroll.scrollTop = els.chatScroll.scrollHeight;
  }

  function createMessageNode(msg, isLastAssistant) {
    const row = document.createElement("div");
    row.className = `msg-row ${msg.role}`;

    if (msg.role === "user") {
      const bubble = document.createElement("div");
      bubble.className = "user-bubble";
      bubble.textContent = msg.content;
      row.appendChild(bubble);

      const actions = document.createElement("div");
      actions.className = "msg-actions";
      const timeSpan = document.createElement("span");
      timeSpan.textContent = formatTime(msg.timestamp);
      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "action-link";
      copyBtn.textContent = "Copy";
      copyBtn.setAttribute("aria-label", "Copy message");
      copyBtn.addEventListener("click", () => copyText(msg.content, copyBtn));
      actions.appendChild(timeSpan);
      actions.appendChild(copyBtn);
      row.appendChild(actions);
      return { row };
    }

    const wrap = document.createElement("div");
    wrap.className = "assistant-wrap";

    const avatar = document.createElement("div");
    avatar.className = "assistant-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = personaName.slice(0, 1).toUpperCase() || "F";

    const body = document.createElement("div");
    body.className = "assistant-body";

    const pillEl = document.createElement("div");
    pillEl.className = "search-pill hidden";
    if (msg.searchQuery && (!msg.sources || !msg.sources.length)) {
      pillEl.textContent = `Searching the web for: ${msg.searchQuery}`;
      pillEl.classList.remove("hidden");
    }
    body.appendChild(pillEl);

    const sourcesSlot = document.createElement("div");
    const existingCard = buildSourcesCard(msg.sources);
    if (existingCard) sourcesSlot.appendChild(existingCard);
    body.appendChild(sourcesSlot);

    const typingEl = document.createElement("div");
    typingEl.className = "typing-dots hidden";
    typingEl.innerHTML = "<span></span><span></span><span></span>";
    body.appendChild(typingEl);

    const mdEl = document.createElement("div");
    mdEl.className = "md-content";
    if (msg.content) {
      mdEl.innerHTML = renderMarkdown(msg.content, msg.sources);
    }
    body.appendChild(mdEl);

    const actions = document.createElement("div");
    actions.className = "msg-actions";
    const timeSpan = document.createElement("span");
    timeSpan.textContent = formatTime(msg.timestamp);
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "action-link";
    copyBtn.textContent = "Copy";
    copyBtn.setAttribute("aria-label", "Copy reply");
    copyBtn.addEventListener("click", () => copyText(msg.content, copyBtn));

    actions.appendChild(timeSpan);
    actions.appendChild(copyBtn);

    if (isLastAssistant) {
      const regenBtn = document.createElement("button");
      regenBtn.type = "button";
      regenBtn.className = "action-link regen-btn";
      regenBtn.textContent = "Regenerate";
      regenBtn.setAttribute("aria-label", "Regenerate last reply");
      regenBtn.addEventListener("click", () => regenerateLastReply());
      actions.appendChild(regenBtn);
    }

    body.appendChild(actions);
    wrap.appendChild(avatar);
    wrap.appendChild(body);
    row.appendChild(wrap);

    return { row, pillEl, sourcesSlot, typingEl, mdEl, actions };
  }

  async function copyText(text, btn) {
    try {
      await navigator.clipboard.writeText(text);
      const prev = btn.textContent;
      btn.textContent = "Copied";
      setTimeout(() => { btn.textContent = prev; }, 1200);
    } catch {
      btn.textContent = "Failed";
    }
  }

  function renderSidebar() {
    els.chatList.innerHTML = "";
    const groups = new Map();
    for (const chat of chats) {
      const label = dateGroupLabel(chat.updatedAt);
      if (!groups.has(label)) groups.set(label, []);
      groups.get(label).push(chat);
    }

    for (const [label, groupChats] of groups.entries()) {
      const heading = document.createElement("div");
      heading.className = "chat-group-label";
      heading.textContent = label;
      els.chatList.appendChild(heading);

      for (const chat of groupChats) {
        const item = document.createElement("div");
        item.className = "chat-item" + (chat.id === activeChatId ? " active" : "");

        const selectBtn = document.createElement("button");
        selectBtn.type = "button";
        selectBtn.className = "chat-item-btn";
        selectBtn.textContent = chat.title || "New chat";
        selectBtn.setAttribute("aria-label", `Open chat ${chat.title || "New chat"}`);
        selectBtn.addEventListener("click", () => switchToChat(chat.id));

        const actions = document.createElement("div");
        actions.className = "chat-item-actions";

        const renameBtn = document.createElement("button");
        renameBtn.type = "button";
        renameBtn.className = "icon-btn";
        renameBtn.setAttribute("aria-label", `Rename ${chat.title || "chat"}`);
        renameBtn.title = "Rename";
        renameBtn.innerHTML =
          '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>';
        renameBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          renameChat(chat.id);
        });

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "icon-btn";
        delBtn.setAttribute("aria-label", `Delete ${chat.title || "chat"}`);
        delBtn.title = "Delete";
        delBtn.innerHTML =
          '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/></svg>';
        delBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          deleteChat(chat.id);
        });

        actions.appendChild(renameBtn);
        actions.appendChild(delBtn);
        item.appendChild(selectBtn);
        item.appendChild(actions);
        els.chatList.appendChild(item);
      }
    }
  }

  function renderActiveChat() {
    const chat = getActiveChat();
    els.messageList.innerHTML = "";
    els.loadEarlierWrap.classList.add("hidden");

    if (!chat || chat.messages.length === 0) {
      els.chatTitle.textContent = chat ? chat.title : "New chat";
      els.renameActive.classList.toggle("hidden", !chat);
      els.emptyState.classList.remove("hidden");
      return;
    }

    els.chatTitle.textContent = chat.title;
    els.renameActive.classList.remove("hidden");
    els.emptyState.classList.add("hidden");

    const total = chat.messages.length;
    const startIdx = Math.max(0, total - visibleLimit);
    if (startIdx > 0) {
      els.loadEarlierWrap.classList.remove("hidden");
    }

    const slice = chat.messages.slice(startIdx);
    let lastAssistantIdx = -1;
    for (let i = slice.length - 1; i >= 0; i -= 1) {
      if (slice[i].role === "assistant") {
        lastAssistantIdx = i;
        break;
      }
    }

    slice.forEach((msg, idx) => {
      const node = createMessageNode(msg, idx === lastAssistantIdx);
      els.messageList.appendChild(node.row);
    });
    autoScroll = true;
    updateAutoScroll();
  }

  async function ensureActiveChat(firstMessageText) {
    let chat = getActiveChat();
    if (!chat) {
      const title = firstMessageText.slice(0, 48) + (firstMessageText.length > 48 ? "..." : "");
      chat = {
        id: uid(),
        title: title || "New chat",
        createdAt: Date.now(),
        updatedAt: Date.now(),
        messages: [],
      };
      chats.unshift(chat);
      activeChatId = chat.id;
    }
    return chat;
  }

  async function switchToChat(chatId) {
    if (activeAbort) await stopGeneration();
    activeChatId = chatId;
    visibleLimit = PAGE_LIMIT;
    renderSidebar();
    renderActiveChat();
    closeMobileDrawer();
  }

  async function startNewChat() {
    if (activeAbort) await stopGeneration();
    if (activeChatId) {
      fetch("/api/new", {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ session_id: activeChatId }),
      }).catch(() => {});
    }
    activeChatId = null;
    visibleLimit = PAGE_LIMIT;
    renderSidebar();
    renderActiveChat();
    closeMobileDrawer();
    els.promptInput.focus();
  }

  async function renameChat(chatId) {
    const chat = chats.find((c) => c.id === chatId);
    if (!chat) return;
    const next = window.prompt("Rename chat", chat.title);
    if (!next || !next.trim()) return;
    chat.title = next.trim().slice(0, 80);
    await dbPutChat(chat);
    renderSidebar();
    if (chat.id === activeChatId) {
      els.chatTitle.textContent = chat.title;
    }
  }

  async function deleteChat(chatId) {
    if (chatId === activeChatId && activeAbort) await stopGeneration();
    chats = chats.filter((c) => c.id !== chatId);
    await dbDeleteChat(chatId);
    if (chatId === activeChatId) {
      activeChatId = chats.length ? chats[0].id : null;
      visibleLimit = PAGE_LIMIT;
    }
    renderSidebar();
    renderActiveChat();
  }

  function setGeneratingUI(isGenerating) {
    els.sendStopBtn.classList.toggle("is-stop", isGenerating);
    els.sendStopBtn.type = isGenerating ? "button" : "submit";
    els.sendStopBtn.setAttribute("aria-label", isGenerating ? "Stop generating" : "Send message");
    els.sendStopBtn.title = isGenerating ? "Stop generating" : "Send message";
    els.sendStopBtn.querySelector(".icon-send").classList.toggle("hidden", isGenerating);
    els.sendStopBtn.querySelector(".icon-stop").classList.toggle("hidden", !isGenerating);
    els.sendStopBtn.disabled = !isGenerating && !ollamaOnline;
  }

  async function stopGeneration() {
    if (activeChatId) {
      fetch("/api/stop", {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ session_id: activeChatId }),
      }).catch(() => {});
    }
    if (activeAbort) {
      activeAbort.abort();
      activeAbort = null;
    }
  }

  async function sendTurn(text, priorMessagesOverride = null) {
    if (!ollamaOnline) return;
    const chat = await ensureActiveChat(text);
    const priorHistory = (priorMessagesOverride || chat.messages).map((m) => ({
      role: m.role,
      content: m.content,
    }));

    const userMsg = {
      id: uid(),
      role: "user",
      content: text,
      timestamp: Date.now(),
    };
    chat.messages.push(userMsg);
    chat.updatedAt = Date.now();
    await dbPutChat(chat);

    els.emptyState.classList.add("hidden");
    els.chatTitle.textContent = chat.title;
    els.renameActive.classList.remove("hidden");
    renderSidebar();

    // Remove previous Regenerate button if present before appending new turn
    const oldRegen = els.messageList.querySelector(".regen-btn");
    if (oldRegen) oldRegen.remove();

    els.messageList.appendChild(createMessageNode(userMsg, false).row);

    const assistantMsg = {
      id: uid(),
      role: "assistant",
      content: "",
      timestamp: Date.now(),
      sources: [],
      searchQuery: "",
    };
    const streamView = createMessageNode(assistantMsg, true);
    streamView.typingEl.classList.remove("hidden");
    streamView.mdEl.classList.add("streaming-cursor");
    els.messageList.appendChild(streamView.row);
    autoScroll = true;
    updateAutoScroll();

    const controller = new AbortController();
    activeAbort = controller;
    setGeneratingUI(true);

    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          message: text,
          session_id: chat.id,
          web_search: Boolean(settings.webSearch),
          history: priorHistory,
        }),
        signal: controller.signal,
      });

      if (!resp.ok || !resp.body) {
        throw new Error(`HTTP ${resp.status}`);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let firstToken = false;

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
            if (payload.phase === "searching" && payload.query) {
              assistantMsg.searchQuery = payload.query;
              streamView.pillEl.textContent = `Searching the web for: ${payload.query}`;
            } else {
              streamView.pillEl.textContent = payload.message || "Working...";
            }
            streamView.pillEl.classList.remove("hidden");
            updateAutoScroll();
          } else if (eventType === "token") {
            if (!firstToken) {
              firstToken = true;
              streamView.typingEl.classList.add("hidden");
            }
            assistantMsg.content += payload.text || "";
            streamView.mdEl.innerHTML = renderMarkdown(assistantMsg.content, assistantMsg.sources);
            updateAutoScroll();
          } else if (eventType === "sources") {
            assistantMsg.sources = payload.items || [];
            if (assistantMsg.sources.length) {
              streamView.pillEl.classList.add("hidden");
              streamView.sourcesSlot.innerHTML = "";
              const card = buildSourcesCard(assistantMsg.sources);
              if (card) streamView.sourcesSlot.appendChild(card);
              if (assistantMsg.content) {
                streamView.mdEl.innerHTML = renderMarkdown(assistantMsg.content, assistantMsg.sources);
              }
              updateAutoScroll();
            }
          } else if (eventType === "error") {
            streamView.typingEl.classList.add("hidden");
            assistantMsg.content = payload.message || "Error generating response.";
            streamView.mdEl.textContent = assistantMsg.content;
          }
        }
      }
    } catch (err) {
      streamView.typingEl.classList.add("hidden");
      if (err && err.name === "AbortError") {
        if (!assistantMsg.content) {
          assistantMsg.content = "_Generation stopped._";
          streamView.mdEl.innerHTML = renderMarkdown(assistantMsg.content, []);
        }
      } else {
        assistantMsg.content = "Could not reach Friday server.";
        streamView.mdEl.textContent = assistantMsg.content;
      }
    } finally {
      activeAbort = null;
      streamView.typingEl.classList.add("hidden");
      streamView.mdEl.classList.remove("streaming-cursor");
      setGeneratingUI(false);

      if (assistantMsg.content) {
        assistantMsg.timestamp = Date.now();
        chat.messages.push(assistantMsg);
        chat.updatedAt = Date.now();
        await dbPutChat(chat);
        renderSidebar();
      } else {
        chat.messages.pop();
        await dbPutChat(chat);
      }
      refreshStatus();
    }
  }

  async function regenerateLastReply() {
    if (activeAbort) return;
    const chat = getActiveChat();
    if (!chat || chat.messages.length < 2) return;

    const last = chat.messages[chat.messages.length - 1];
    const prevUser = chat.messages[chat.messages.length - 2];
    if (last.role !== "assistant" || prevUser.role !== "user") return;

    const promptText = prevUser.content;
    chat.messages.splice(chat.messages.length - 2, 2);
    await dbPutChat(chat);
    renderActiveChat();
    await sendTurn(promptText, chat.messages);
  }

  async function refreshStatus() {
    try {
      const resp = await fetch("/api/status", { headers: apiHeaders() });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      personaName = data.persona || "Friday";
      els.brandName.textContent = personaName;
      ollamaOnline = Boolean(data.ollama_reachable);

      els.ollamaDot.className = "status-dot " + (ollamaOnline ? "online" : "offline");
      els.statusModel.textContent = `${data.model} (${ollamaOnline ? "online" : "offline"})`;
      els.statusRam.textContent = `RAM: ${data.friday_ram_mb} MB`;
      els.fixCmd.textContent = data.fix_command || "ollama serve";
      els.ollamaBanner.classList.toggle("hidden", ollamaOnline);
      els.promptInput.disabled = !ollamaOnline;
      els.promptInput.placeholder = ollamaOnline
        ? `Message ${personaName}...`
        : "Ollama is offline — start Ollama to chat";
      setGeneratingUI(Boolean(activeAbort));
    } catch {
      ollamaOnline = false;
      els.ollamaDot.className = "status-dot offline";
      els.statusModel.textContent = "Server offline";
      els.promptInput.disabled = true;
      setGeneratingUI(false);
    }
  }

  /* ---------------- Sidebar, Drawer, Modal, Scroll & Events ---------------- */
  function closeMobileDrawer() {
    els.shell.classList.remove("drawer-open");
    els.backdrop.classList.add("hidden");
  }

  els.sidebarOpen.addEventListener("click", () => {
    if (window.innerWidth <= 760) {
      const open = !els.shell.classList.contains("drawer-open");
      els.shell.classList.toggle("drawer-open", open);
      els.backdrop.classList.toggle("hidden", !open);
    } else {
      els.shell.classList.toggle("sidebar-collapsed");
    }
  });

  els.sidebarClose.addEventListener("click", () => {
    if (window.innerWidth <= 760) closeMobileDrawer();
    else els.shell.classList.add("sidebar-collapsed");
  });

  els.backdrop.addEventListener("click", closeMobileDrawer);
  els.newChat.addEventListener("click", startNewChat);
  els.renameActive.addEventListener("click", () => activeChatId && renameChat(activeChatId));
  els.refreshStatus.addEventListener("click", refreshStatus);
  els.retryStatus.addEventListener("click", refreshStatus);

  els.loadEarlierBtn.addEventListener("click", () => {
    const prevHeight = els.chatScroll.scrollHeight;
    visibleLimit += PAGE_LIMIT;
    renderActiveChat();
    els.chatScroll.scrollTop = els.chatScroll.scrollHeight - prevHeight;
  });

  els.chatScroll.addEventListener("scroll", () => {
    const distance = els.chatScroll.scrollHeight - els.chatScroll.scrollTop - els.chatScroll.clientHeight;
    autoScroll = distance < 64;
    els.jumpBtn.classList.toggle("hidden", autoScroll);
  });

  els.jumpBtn.addEventListener("click", () => {
    autoScroll = true;
    els.jumpBtn.classList.add("hidden");
    els.chatScroll.scrollTo({ top: els.chatScroll.scrollHeight, behavior: "smooth" });
  });

  els.messageList.addEventListener("click", (e) => {
    const btn = e.target.closest(".code-copy-btn");
    if (!btn) return;
    const codeEl = btn.closest(".code-block")?.querySelector("pre code");
    if (codeEl) copyText(codeEl.textContent || "", btn);
  });

  els.chips.addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip || activeAbort) return;
    const prompt = chip.getAttribute("data-prompt");
    if (prompt) sendTurn(prompt);
  });

  els.chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    if (activeAbort) return;
    const text = els.promptInput.value.trim();
    if (!text) return;
    els.promptInput.value = "";
    els.promptInput.style.height = "auto";
    sendTurn(text);
  });

  els.sendStopBtn.addEventListener("click", (e) => {
    if (activeAbort) {
      e.preventDefault();
      stopGeneration();
    }
  });

  els.promptInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!activeAbort) els.chatForm.requestSubmit();
    }
  });

  els.promptInput.addEventListener("input", () => {
    els.promptInput.style.height = "auto";
    els.promptInput.style.height = Math.min(els.promptInput.scrollHeight, 144) + "px";
  });

  function openSettingsModal() {
    els.settingsModal.classList.remove("hidden");
    els.closeSettings.focus();
  }

  function closeSettingsModal() {
    els.settingsModal.classList.add("hidden");
    els.openSettings.focus();
  }

  els.openSettings.addEventListener("click", openSettingsModal);
  els.closeSettings.addEventListener("click", closeSettingsModal);
  els.settingsModal.addEventListener("click", (e) => {
    if (e.target === els.settingsModal) closeSettingsModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !els.settingsModal.classList.contains("hidden")) {
      closeSettingsModal();
    }
  });

  els.settingTheme.addEventListener("change", () => {
    settings.theme = els.settingTheme.value;
    applySettings();
    saveSettings(settings);
  });
  els.settingFontSize.addEventListener("change", () => {
    settings.fontSize = els.settingFontSize.value;
    applySettings();
    saveSettings(settings);
  });
  els.settingWebSearch.addEventListener("change", () => {
    settings.webSearch = els.settingWebSearch.checked;
    saveSettings(settings);
  });
  els.settingShowSources.addEventListener("change", () => {
    settings.showSources = els.settingShowSources.checked;
    saveSettings(settings);
    renderActiveChat();
  });

  async function init() {
    applySettings();
    chats = await dbGetAllChats();
    if (!storageAvailable) {
      els.storageNotice.classList.remove("hidden");
    }
    if (chats.length > 0) {
      activeChatId = chats[0].id;
    }
    renderSidebar();
    renderActiveChat();
    await refreshStatus();
  }

  init();
})();

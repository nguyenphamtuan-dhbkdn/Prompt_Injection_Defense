import { accountMode, logoutBrowser, request, submitCredentials } from "/auth.js";

const byId = (id) => document.getElementById(id);
const message = byId("message");
const messages = byId("messages");
const messageLog = byId("message-log");
const thread = byId("thread");
const sidebar = byId("sidebar");
const drawer = byId("drawer");
const historyList = byId("history");
const search = byId("search");
const reportHistory = byId("my-reports");
const reportStatus = byId("report-status");
const refreshReports = byId("refresh-reports");
const reportDialog = byId("report-dialog");
const historyDialog = byId("history-dialog");
const narrow = matchMedia("(max-width: 899px)");
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
const reportDate = new Intl.DateTimeFormat("vi", { dateStyle: "short", timeStyle: "short" });
const titleTime = new Intl.DateTimeFormat("vi", { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" });
const defaultTitle = "Cuộc trò chuyện mới";
const scrollThreshold = 88;
const tracePattern = /^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/u;
const reportOutcomes = {
  false_positive: "Đã xác nhận chặn nhầm.",
  correct_block: "Đã xem xét và giữ quyết định chặn.",
  inconclusive: "Đã xem xét, chưa đủ thông tin để kết luận.",
};
const icons = {
  logo: "M12 2.5 20 6v5.5c0 4.5-3.5 7.9-8 10-4.5-2.1-8-5.5-8-10V6l8-3.5Z M12 6.5l.95 2.8 2.8.95-2.8.95L12 14l-.95-2.8-2.8-.95 2.8-.95L12 6.5Z M16.7 15.5h.1",
  plus: "M12 5v14m-7-7h14",
  search: "M11 17a6 6 0 1 0 0-12 6 6 0 0 0 0 12Zm4.4-1.6L20 20",
  message: "M20 11.5a7.5 7.5 0 0 1-7.5 7.5H5l1.5-3A7.5 7.5 0 1 1 20 11.5Z M9 11.5h7m-7 3h4",
  settings: "M10 3h4l.6 2.3 1.7 1 2.3-.6 2 3.5-1.7 1.7v2l1.7 1.8-2 3.5-2.3-.6-1.7 1L14 21h-4l-.6-2.4-1.7-1-2.3.6-2-3.5L5 13v-2L3.4 9.2l2-3.5 2.3.6 1.7-1L10 3Zm2 12a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z",
  chevron: "m7 10 5 5 5-5",
  activity: "M3 12h4l3-7 4 14 3-7h4",
  logout: "M11 4H5v16h6m-1-8h11m-4-4 4 4-4 4",
  menu: "M4 6h16M4 12h16M4 18h16",
  close: "m6 6 12 12M18 6 6 18",
  edit: "m15 5 4 4m-13 9 1-4 10-10a1.5 1.5 0 0 1 2 0l1 1a1.5 1.5 0 0 1 0 2L10 17l-4 1Z M5 21h14",
  trash: "M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m4 3v6m4-6v6",
  shield: "M12 3 20 6v5.5c0 4.5-3.5 7.9-8 10-4.5-2.1-8-5.5-8-10V6l8-3Zm0 5v4m0 4h.01",
  "shield-check": "M12 3 20 6v5.5c0 4.5-3.5 7.9-8 10-4.5-2.1-8-5.5-8-10V6l8-3Zm-4 9 3 3 5-6",
  file: "M6 3h8l4 4v14H6zM14 3v5h4M9 12h6m-6 4h6",
  pdf: "M6 3h8l4 4v14H6zM14 3v5h4M8.5 16c0-2 6-5 7-3s-4 1-5-3c-.5-2 1 6-2 6Z",
  warning: "M12 4 2.8 20h18.4L12 4Zm0 6v4m0 3h.01",
  send: "m21 3-7 18-4-7-7-4 18-7Zm0 0L10 14",
  stop: "M7 7h10v10H7z",
  "arrow-down": "M12 4v15m-5-5 5 5 5-5",
  "arrow-up-right": "M6 18 18 6M8 6h10v10",
  sparkle: "m12 3 2.1 6.9L21 12l-6.9 2.1L12 21l-2.1-6.9L3 12l6.9-2.1L12 3Z",
  book: "M4 5h5a3 3 0 0 1 3 3v12a3 3 0 0 0-3-3H4V5Zm16 0h-5a3 3 0 0 0-3 3v12a3 3 0 0 1 3-3h5V5Z",
  code: "m8 7-5 5 5 5m8-10 5 5-5 5m-3-13-2 16",
  like: "M7.5 10v10M4 10h3.5l4-6h1.2c1.4 0 2 .9 1.8 2.3L14 10h4.4a1.6 1.6 0 0 1 1.6 1.9l-1.1 6A2.6 2.6 0 0 1 16.3 20H4V10Z",
  dislike: "M7.5 4v10M4 4h12.3a2.6 2.6 0 0 1 2.6 2.1l1.1 6a1.6 1.6 0 0 1-1.6 1.9H14l.5 3.7c.2 1.4-.4 2.3-1.8 2.3h-1.2l-4-6H4V4Z",
  copy: "M9 8h11v12H9zM15 8V4H4v12h5",
  flag: "M5 22V4c5-4 9 4 15 0v11c-6 4-10-4-15 0",
  more: "M5 12h.01m6.99 0h.01m6.99 0h.01",
  retry: "M19.5 9A8 8 0 1 0 20 14m-.5-10v5h-5",
};

let connection = null;
let conversations = [];
let current = null;
let working = false;
let pending = null;
let signingUp = false;
let chatTimeout = 35000;
let reportsAvailable = false;
let reportingEnabled = false;
let reportJob = null;
let reportToastTimer;
let archive = false;
let edit = null;
let historyAction = null;
let focusFollowingSend = false;
let expiredDraft = null;
let files = null;
const liveSessions = new Set();

function node(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== undefined) element.textContent = value;
  return element;
}

function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const path = document.createElementNS(ns, "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", name === "more" ? "3" : "1.7");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  path.setAttribute("d", icons[name]);
  svg.append(path);
  return svg;
}

function button(label, className, onClick, symbol, iconOnly = false, idleOnly = false) {
  const element = node("button", className);
  element.type = "button";
  if (idleOnly) {
    element.dataset.idle = "";
    element.disabled = Boolean(working || pending);
  }
  if (symbol) element.append(icon(symbol));
  if (iconOnly) {
    element.setAttribute("aria-label", label);
    element.title = label;
  } else element.append(document.createTextNode(label));
  element.addEventListener("click", onClick);
  return element;
}

for (const element of document.querySelectorAll("[data-icon]")) element.append(icon(element.dataset.icon));

function id() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function state(id, label, detail, tone = "neutral") {
  const element = byId(id);
  element.dataset.tone = tone;
  element.setAttribute("aria-label", `${label} · ${detail}`);
  const tooltip = node("span", "state-tooltip", detail);
  tooltip.setAttribute("aria-hidden", "true");
  element.replaceChildren(label, tooltip, node("span", "sr-only", ` · ${detail}`));
}

const apiState = (detail, tone) => state("connection", "API", detail, tone);
const llmState = (detail, tone) => state("llm", "LLM", detail, tone);
const tell = (text) => { byId(connection ? "notice" : "login-notice").textContent = text; };
const avatar = () => (connection?.username || "Bạn")[0].toLocaleUpperCase("vi");

function fileMetadata({ name, status }) {
  return { name, status };
}

function updateControls() {
  const locked = Boolean(working || pending);
  byId("access").hidden = Boolean(connection);
  byId("chat-shell").hidden = !connection;
  for (const name of ["connect-button", "account-submit", "account-switch", "health", "disconnect", "reset"]) {
    byId(name).disabled = locked;
  }
  for (const element of document.querySelectorAll("[data-idle]")) element.disabled = locked;
  for (const element of document.querySelectorAll(".suggestions button")) element.disabled = locked;
  byId("clear-history").disabled = locked || !conversations.some((chat) => chat.turns.length || chat.title || chat.restored);
  reportHistory.hidden = !reportsAvailable;
  message.disabled = !connection || locked;
  byId("send").disabled = !connection || locked || !message.value.trim()
    || current?.attachments.some((file) => file.status !== "clean");
  byId("send").hidden = Boolean(pending);
  byId("cancel-send").hidden = !pending;
  byId("cancel-send").disabled = Boolean(pending?.cancelling);
  byId("edit-note").hidden = !edit;
  byId("cancel-edit").disabled = locked;
  files?.sync();
}

function focusChatOrLogin() {
  (connection ? message : byId(accountMode ? "username" : "token")).focus({ preventScroll: true });
}

function storagePrefix() {
  return accountMode && connection?.username
    ? `pidefense.chat.v1.${encodeURIComponent(connection.username)}.`
    : "";
}

function localRead(key, fallback = null) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
}

function localWrite(key, data) {
  try {
    if (data === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(data));
    return true;
  } catch { return false; }
}

// The local archive keeps only a status marker for a filed report.
function canArchive(text) {
  const privateData = /\b(?:password|passphrase|secret|token|api[_ -]?key|authorization|bearer|cookie|private[_ -]?key)\b|mật\s+khẩu|mã\s+(?:truy\s+cập|xác\s+thực)|khóa\s+bí\s+mật|-----BEGIN|[\w.+-]+@[\w.-]+\.[a-z]{2,}|\b(?:\d[ .()-]?){9,}\b|[a-z0-9_-]{32,}/iu;
  return typeof text === "string" && text.length <= 20000 && !privateData.test(text);
}

function saveConversation(chat) {
  const prefix = storagePrefix();
  if (!prefix || !(chat.turns.length || chat.title || chat.restored)) return true;
  const includeContent = archive && localRead(prefix + "archive", false) === true;
  const allowed = includeContent ? chat.turns.filter((turn) =>
    turn.kind === "allowed" && canArchive(turn.text) && canArchive(turn.response)) : [];
  const sameTitle = chat.manualTitle || allowed.some((turn) => titleFrom(turn.text) === chat.title);
  const title = includeContent && sameTitle && canArchive(chat.title) ? chat.title : "";
  const votes = { ...chat.votes };
  for (const turn of chat.turns) {
    if (turn.vote) votes[turn.id] = turn.vote;
    else delete votes[turn.id];
  }
  return localWrite(prefix + "thread." + chat.id, {
    created: chat.created, updated: chat.updated, title, manualTitle: Boolean(title && chat.manualTitle), votes,
    turns: chat.turns.flatMap((turn) => {
      if (turn.reported) return [{ id: turn.id, reported: true, fileReport: Boolean(turn.fileReport) }];
      const attachments = (turn.attachments || []).map(fileMetadata);
      if (allowed.includes(turn)) return [{ id: turn.id, text: turn.text, response: turn.response, attachments }];
      return attachments.length ? [{ id: turn.id, attachments }] : [];
    }).concat(chat.fileReports.map((id) => ({ id, reported: true, fileReport: true }))),
  });
}

function restoreHistory() {
  const prefix = storagePrefix();
  archive = Boolean(prefix && localRead(prefix + "archive", false) === true);
  if (!prefix) return [];
  const prefixThread = prefix + "thread.";
  const keys = [];
  try {
    for (let index = 0; index < localStorage.length; index += 1) {
      const key = localStorage.key(index);
      if (key?.startsWith(prefixThread)) keys.push(key);
    }
  } catch { return []; }
  return keys.flatMap((key) => {
    const stored = localRead(key);
    const chatId = key.slice(prefixThread.length);
    if (!/^[a-f0-9]{32}$/.test(chatId) || !Number.isFinite(stored?.updated) || !Number.isFinite(stored.created)) return [];
    const votes = stored.votes && typeof stored.votes === "object" ? stored.votes : {};
    const turns = Array.isArray(stored.turns) ? stored.turns.flatMap((turn) => {
      if (!/^[a-f0-9]{32}$/.test(turn?.id)) return [];
      if (turn.reported === true) return [{
        id: turn.id, kind: "reported_history", reported: true, fileReport: turn.fileReport === true,
      }];
      const attachments = Array.isArray(turn.attachments) ? turn.attachments
        .filter((file) => file?.status === "clean" && typeof file.name === "string")
        .slice(0, 50).map((file) => ({ name: file.name.slice(0, 165), status: "clean" })) : [];
      if (archive && canArchive(turn.text) && canArchive(turn.response)) {
        return [{
          id: turn.id, text: turn.text, response: turn.response, attachments, kind: "allowed",
          vote: ["like", "dislike"].includes(votes[turn.id]) ? votes[turn.id] : "",
        }];
      }
      return attachments.length ? [{ id: turn.id, attachments, kind: "attachment_history" }] : [];
    }) : [];
    const title = archive && canArchive(stored.title) ? stored.title.slice(0, 80) : "";
    return [{
      id: chatId, created: stored.created, updated: stored.updated, title, manualTitle: Boolean(title && stored.manualTitle),
      votes, turns, restored: true, session: "", draft: "", newContext: true, attachments: [], fileReports: [],
    }];
  });
}

function updateStorageControl() {
  const enabled = Boolean(storagePrefix());
  byId("archive-content").checked = archive;
  byId("archive-option").hidden = !enabled;
  byId("storage-note").textContent = enabled
    ? "Lịch sử chỉ có trên trình duyệt này. Khi bật lưu nội dung, chỉ nhập thông tin bạn sẵn sàng lưu trên thiết bị. Nội dung bị chặn và các mẫu bí mật nhận diện được sẽ bị bỏ qua."
    : "Chế độ mã truy cập giữ lịch sử trong tab hiện tại đến khi ngắt kết nối.";
}

function blankConversation() {
  const now = Date.now();
  return {
    id: id(), created: now, updated: now, title: "", manualTitle: false, votes: {}, turns: [],
    restored: false, session: "", draft: "", newContext: false, attachments: [], fileReports: [],
  };
}

function titleFrom(text) {
  const title = text.replace(/\s+/gu, " ").trim();
  return title.length > 60 ? title.slice(0, 59).trimEnd() + "…" : title;
}

function chatTitle(chat) {
  if (chat.title) return chat.title;
  return chat.restored ? `Trò chuyện · ${titleTime.format(chat.created)}` : defaultTitle;
}

function dayNumber(time) {
  const date = new Date(time);
  return Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86400000;
}

function renderHistory() {
  const query = search.value.trim().toLocaleLowerCase("vi");
  const today = dayNumber(Date.now());
  const groups = new Map([["Hôm nay", []], ["7 ngày qua", []], ["Cũ hơn", []]]);
  const ordered = conversations.slice().sort((a, b) => b.updated - a.updated);
  for (const chat of ordered) {
    const title = chatTitle(chat);
    if (query && !title.toLocaleLowerCase("vi").includes(query)) continue;
    const age = today - dayNumber(chat.updated);
    const section = age <= 0 ? "Hôm nay" : age < 7 ? "7 ngày qua" : "Cũ hơn";
    const item = node("li", "history-item");
    const active = current === chat;
    const select = button(title, "history-select", () => void switchConversation(chat), "message", true, true);
    select.append(node("span", null, title));
    item.append(select);
    if (active) {
      item.classList.add("is-current");
      select.setAttribute("aria-current", "true");
      item.append(
        button("Đổi tên cuộc trò chuyện", "icon-button", () => showHistoryDialog("rename", chat), "edit", true, true),
        button("Xóa cuộc trò chuyện", "icon-button", () => showHistoryDialog("delete", chat), "trash", true, true),
        node("span", "history-dot"),
      );
    }
    groups.get(section).push(item);
  }
  const sections = [];
  for (const [name, items] of groups) {
    if (!items.length) continue;
    const section = node("section", "history-group");
    const list = node("ul");
    list.append(...items);
    section.append(node("h3", null, name), list);
    sections.push(section);
  }
  historyList.replaceChildren(...(sections.length ? sections : [node("p", "history-empty", "Không tìm thấy cuộc trò chuyện.")]));
  historyFade();
  if (current) byId("chat-title").textContent = chatTitle(current);
  updateControls();
}

function historyFade() {
  historyList.classList.toggle("is-overflowing", historyList.scrollHeight - historyList.scrollTop - historyList.clientHeight > 12);
}

function sizeComposer() {
  message.style.height = "auto";
  message.style.height = `${message.scrollHeight + 2}px`;
}

function restoreComposer() {
  message.value = current?.draft || "";
  files?.render();
  sizeComposer();
  updateControls();
}

function distanceToBottom() {
  return thread.scrollHeight - thread.scrollTop - thread.clientHeight;
}

function updateScrollButton() {
  byId("scroll-bottom").hidden = distanceToBottom() <= scrollThreshold;
}

function scrollBottom(smooth = false) {
  thread.scrollTo({ top: thread.scrollHeight, behavior: smooth && !reduceMotion.matches ? "smooth" : "instant" });
  updateScrollButton();
}

function renderConversation() {
  messageLog.setAttribute("aria-live", "off");
  messages.replaceChildren(...current.turns.map(renderTurn));
  byId("welcome").hidden = Boolean(current.turns.length || current.restored);
  byId("context-notice").hidden = !current.newContext;
  edit = null;
  restoreComposer();
  renderHistory();
  scrollBottom();
  requestAnimationFrame(() => { messageLog.setAttribute("aria-live", "polite"); });
}

function clearConnection() {
  if (drawer.open) drawer.close();
  for (const dialog of [historyDialog, byId("settings"), reportDialog]) if (dialog.open) dialog.close();
  byId("profile").open = false;
  connection = null;
  conversations = [];
  current = null;
  files?.render();
  liveSessions.clear();
  pending = null;
  edit = null;
  archive = false;
  reportsAvailable = false;
  reportingEnabled = false;
  reportJob = null;
  reportHistory.open = false;
  byId("report-list").replaceChildren();
  reportStatus.textContent = "";
  byId("admin-link").hidden = true;
  byId("notice").textContent = "";
  message.value = "";
  search.value = "";
  search.hidden = true;
  byId("toggle-search").setAttribute("aria-expanded", "false");
  messages.replaceChildren();
  historyList.replaceChildren();
  byId("signed-in-user").textContent = "";
  byId("profile-avatar").textContent = "B";
  llmState("Chưa kiểm tra");
}

function unauthorized() {
  if (accountMode && connection?.username && current) {
    expiredDraft = { username: connection.username, text: edit?.draft || current.draft || pending?.text || "" };
  }
  clearConnection();
  apiState("Xác thực thất bại", "bad");
  tell(accountMode ? "Phiên đã hết hạn. Hãy đăng nhập lại." : "Mã truy cập không hợp lệ.");
  updateControls();
  focusChatOrLogin();
}

function connectionError(error) {
  apiState("Lỗi kết nối", "bad");
  llmState("Chưa xác nhận");
  return ["AbortError", "TimeoutError"].includes(error?.name)
    ? "Hết thời gian chờ phản hồi từ API."
    : "Không nhận được phản hồi từ API. Kiểm tra kết nối rồi thử lại.";
}

async function checkConnection(credential = "", restore = false) {
  working = true;
  updateControls();
  apiState("Đang kiểm tra");
  llmState("Đang kiểm tra");
  try {
    const result = await request("/v1/web/healthz", credential, 5000);
    if (result.status === 401) {
      if (restore && !connection) {
        apiState("Chưa đăng nhập");
        llmState("Chưa kiểm tra");
      } else unauthorized();
      return;
    }
    if (!result.ok || result.data?.status !== "ok") throw new Error("health_request_failed");
    const uploads = result.data.uploads;
    let uploadError = false;
    if (uploads && !files) {
      try {
        const { fileControls } = await import("/files.js");
        files = fileControls({
          byId, node, icon, button,
          state: () => ({ chat: current, owner: connection, locked: working || pending }),
          showNotice: tell, onChange: updateControls, onUnauthorized: unauthorized,
          addReportAction, refreshReporting,
        });
      } catch {
        uploadError = true;
      }
    }
    const username = result.data.username;
    if (!connection || connection.username !== username) {
      clearConnection();
      connection = { credential, username, uploads: files ? uploads : null };
      byId("login-notice").textContent = "";
      conversations = restoreHistory();
      current = blankConversation();
      if (expiredDraft?.username === username) current.draft = expiredDraft.text;
      expiredDraft = null;
      conversations.push(current);
      byId("signed-in-user").textContent = username || "Khách";
      byId("profile-avatar").textContent = avatar();
      updateStorageControl();
      renderConversation();
    }
    connection.uploads = files ? uploads : null;
    reportsAvailable = Boolean(result.data.reports_available);
    setReporting(result.data.reporting_enabled === true);
    byId("admin-link").hidden = !result.data.management_available;
    if (Number.isFinite(result.data.chat_timeout_seconds)) {
      chatTimeout = Math.ceil(result.data.chat_timeout_seconds * 1000) + 5000;
    }
    apiState("Đã kết nối", "good");
    llmState(result.data.backend_ready ? "Sẵn sàng" : "Chưa sẵn sàng", result.data.backend_ready ? "good" : "bad");
    if (uploadError) tell("Chưa tải được công cụ đính kèm. Hãy tải lại trang.");
    else if (!restore || !result.data.backend_ready) tell(result.data.backend_ready ? "" : "Kiểm tra Ollama và mô hình trên máy chủ.");
  } catch (error) {
    tell(connectionError(error));
  } finally {
    working = false;
    updateControls();
    sizeComposer();
  }
}

async function endServerSession(session, owner) {
  if (!session) return true;
  try {
    const result = await request("/v1/web/session/end", owner.credential, 5000, { session_id: session });
    if (connection !== owner) return false;
    if (result.status === 401) {
      unauthorized();
      return false;
    }
    if (!result.ok || result.data?.status !== "ended") return false;
    liveSessions.delete(session);
    return true;
  } catch {
    return false;
  }
}

async function closeConversationSession(chat, owner) {
  if (!chat.session) return true;
  if (!await endServerSession(chat.session, owner)) return false;
  chat.session = "";
  chat.newContext = Boolean(chat.turns.length);
  return true;
}

async function switchConversation(target = null) {
  if (!connection || working || pending) return;
  if (drawer.open) drawer.close();
  if (target === current) { focusChatOrLogin(); return; }
  const previous = current;
  if (edit) previous.draft = edit.draft;
  const owner = connection;
  working = true;
  updateControls();
  const ended = await closeConversationSession(previous, owner);
  if (connection === owner) {
    if (!previous.turns.length && !previous.title && !previous.draft && !previous.restored
      && !previous.attachments.length) {
      conversations = conversations.filter((chat) => chat !== previous);
    }
    current = target || blankConversation();
    if (!target) conversations.push(current);
    tell(ended ? "" : "Chưa xác nhận máy chủ đã đóng phiên trước.");
    renderConversation();
    void refreshReporting();
  }
  working = false;
  updateControls();
  focusChatOrLogin();
}

async function disconnect() {
  if (working || pending || !connection) return;
  const owner = connection;
  working = true;
  byId("profile").open = false;
  updateControls();
  try {
    for (const chat of conversations) {
      for (const file of [...chat.attachments]) files?.remove(chat, owner, file);
    }
    const ended = await Promise.all(Array.from(liveSessions, (session) => endServerSession(session, owner)));
    if (connection !== owner) return;
    if (accountMode) await logoutBrowser();
    expiredDraft = null;
    clearConnection();
    apiState(accountMode ? "Chưa đăng nhập" : "Chưa kết nối");
    tell(ended.includes(false)
      ? "Đã ngắt kết nối. Chưa xác nhận máy chủ đã đóng phiên trò chuyện."
      : accountMode ? "Đã đăng xuất." : "Đã ngắt kết nối.");
  } catch (error) {
    if (!liveSessions.has(current.session)) {
      current.newContext = Boolean(current.turns.length);
      current.session = "";
      byId("context-notice").hidden = !current.newContext;
    }
    tell(error.publicMessage || "Chưa đăng xuất được. Hãy thử lại.");
  } finally {
    working = false;
    updateControls();
    focusChatOrLogin();
  }
}

function showHistoryDialog(action, chat) {
  const rename = action === "rename";
  const all = action === "clear";
  historyAction = { action, chat };
  historyDialog.returnValue = "";
  byId("history-dialog-title").textContent = rename ? "Đổi tên cuộc trò chuyện"
    : all ? "Xóa tất cả cuộc trò chuyện?" : "Xóa cuộc trò chuyện này?";
  byId("history-dialog-description").textContent = rename ? ""
    : all ? "Lịch sử trên trình duyệt này sẽ bị xóa." : chatTitle(chat);
  byId("rename-field").hidden = !rename;
  const renameInput = byId("rename-title");
  renameInput.disabled = !rename;
  renameInput.setCustomValidity("");
  renameInput.value = rename ? chatTitle(chat) : "";
  byId("history-confirm").textContent = rename ? "Lưu" : "Xóa";
  historyDialog.showModal();
  if (rename) {
    renameInput.focus();
    renameInput.select();
  } else byId("history-cancel").focus();
}

async function removeHistory(chat) {
  if (!connection || working || pending) return;
  const owner = connection;
  const removed = chat ? [chat] : conversations;
  const sessions = chat ? [chat.session] : Array.from(liveSessions);
  working = true;
  updateControls();
  const ended = await Promise.all(sessions.map((session) => endServerSession(session, owner)));
  if (connection === owner) {
    const prefix = storagePrefix();
    let saved = true;
    for (const entry of removed) {
      for (const file of [...entry.attachments]) files?.remove(entry, owner, file);
      if (prefix && !localWrite(prefix + "thread." + entry.id, null)) saved = false;
    }
    conversations = conversations.filter((entry) => !removed.includes(entry));
    if (removed.includes(current)) {
      current = blankConversation();
      conversations.push(current);
    }
    search.value = "";
    tell(!saved ? "Không xóa được lịch sử đã lưu trên thiết bị."
      : ended.includes(false) ? "Đã xóa lịch sử trên trình duyệt. Chưa xác nhận máy chủ đã đóng phiên." : "Đã xóa lịch sử đã chọn.");
    renderConversation();
  }
  working = false;
  updateControls();
  if (!drawer.open) focusChatOrLogin();
  else byId("reset").focus();
}

function reportOutcome(outcome) {
  return reportOutcomes[outcome] || "Đang chờ xem xét.";
}

async function loadReports() {
  if (!connection || !reportsAvailable || refreshReports.disabled) return;
  const owner = connection;
  refreshReports.disabled = true;
  reportStatus.textContent = "Đang tải báo cáo…";
  try {
    const result = await request("/v1/web/reports", owner.credential, 5000);
    if (owner !== connection) return;
    if (result.status === 401) { unauthorized(); return; }
    if (!result.ok) throw new Error("report_request_failed");
    const items = result.data.reports.map((report) => {
      const item = node("li", null,
        `${reportDate.format(report.created * 1000)} · ${report.request_id} · ${reportOutcome(report.outcome)}`);
      if (report.training_consent) {
        item.append(button("Rút lại đồng ý dùng để huấn luyện", "secondary report-action",
          (event) => void withdrawReportConsent(owner, report.request_id, event.currentTarget)));
      }
      return item;
    });
    byId("report-list").replaceChildren(...items);
    reportStatus.textContent = items.length ? "" : "Bạn chưa có báo cáo gần đây.";
  } catch {
    if (owner === connection) reportStatus.textContent = "Không tải được báo cáo. Hãy thử lại.";
  } finally {
    refreshReports.disabled = false;
  }
}

async function withdrawReportConsent(owner, id, control) {
  if (owner !== connection || control.disabled) return;
  control.disabled = true;
  try {
    const result = await request("/v1/web/reports/withdraw-consent", owner.credential, 5000,
      { request_id: id });
    if (owner !== connection) return;
    if (!result.ok) throw new Error("withdraw_failed");
    control.remove();
    reportStatus.textContent = "Đã rút lại đồng ý cho các lần xuất sau.";
  } catch {
    if (owner === connection) {
      reportStatus.textContent = "Chưa rút lại được đồng ý. Hãy thử lại.";
      control.disabled = false;
    }
  }
}

function toastReport(text) {
  const toast = byId("report-toast");
  toast.textContent = text;
  clearTimeout(reportToastTimer);
  reportToastTimer = setTimeout(() => { toast.textContent = ""; }, 5500);
}

function setReporting(enabled) {
  reportingEnabled = enabled;
  for (const control of document.querySelectorAll("[data-report-new]")) control.hidden = !enabled;
}

async function refreshReporting() {
  const owner = connection;
  if (!owner || !reportsAvailable) return;
  try {
    const result = await request("/v1/web/report-settings", owner.credential, 5000);
    if (connection === owner && result.ok) setReporting(result.data.enabled === true);
  } catch { /* The eligibility check runs again before opening the form. */ }
}

function addReportAction(element, item, chat = current, file = false) {
  if (item.reported) {
    const sent = node("span", "reported-state", "Đã báo cáo");
    sent.tabIndex = -1;
    element.append(sent);
    return;
  }
  if (!tracePattern.test(item.requestId || "") || !item.reportable) return;
  const control = button("Báo cáo chặn nhầm", "secondary report-action", () =>
    void openReport(item, chat, file, control), "flag");
  control.dataset.reportNew = "";
  control.hidden = !reportingEnabled;
  control.setAttribute("aria-label", "Báo cáo chặn nhầm");
  control.setAttribute("aria-haspopup", "dialog");
  element.append(control);
}

function markReported({ item, chat, file, control }) {
  item.reported = true;
  if (file) chat.fileReports.push(item.fileId);
  saveConversation(chat);
  const container = control.parentElement;
  control.remove();
  if (container) {
    addReportAction(container, item, chat, file);
    container.lastElementChild.focus({ preventScroll: true });
  }
  if (reportHistory.open) void loadReports();
}

async function openReport(item, chat, file, control) {
  const owner = connection;
  if (!owner || reportDialog.open) return;
  const job = { item, chat, file, owner, control };
  control.disabled = true;
  try {
    const result = await request("/v1/web/report-settings?request_id=" + encodeURIComponent(item.requestId),
      owner.credential, 5000);
    if (owner !== connection || chat !== current || reportDialog.open) return;
    if (result.status === 401) { unauthorized(); return; }
    if (!result.ok) throw new Error();
    setReporting(result.data.enabled === true);
    if (result.data.reported) { markReported(job); return; }
    if (!reportingEnabled) { toastReport("Chức năng báo cáo hiện đang tắt"); return; }
    if (!result.data.reportable) {
      item.reportable = false;
      control.remove();
      toastReport("Nội dung tạm đã hết hạn hoặc không còn trên máy chủ.");
      return;
    }
    reportJob = job;
    byId("report-form").reset();
    byId("report-error").textContent = "";
    byId("report-disclosure").textContent = file
      ? "Văn bản trích xuất từ tệp này sẽ được gửi cho quản trị viên để xem xét."
      : "Nội dung tin nhắn này sẽ được gửi cho quản trị viên để xem xét.";
    reportDialog.showModal();
  } catch {
    if (owner === connection) toastReport("Không kiểm tra được trạng thái báo cáo. Hãy thử lại.");
  } finally {
    control.disabled = false;
  }
}

byId("report-cancel").addEventListener("click", () => reportDialog.close());
reportDialog.addEventListener("close", () => {
  if (reportDialog.open) return;
  if (reportJob?.control.isConnected && !reportJob.control.hidden) reportJob.control.focus();
  reportJob = null;
  byId("report-note").value = "";
});
byId("report-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const job = reportJob;
  const submit = byId("report-submit");
  if (!job || submit.disabled) return;
  submit.disabled = true;
  const { item, owner } = job;
  const error = byId("report-error");
  error.textContent = "";
  try {
    const result = await request("/v1/web/reports", owner.credential, 5000, {
      request_id: item.requestId, reason: byId("report-reason").value, note: byId("report-note").value,
      training_consent: byId("report-training-consent").checked,
    });
    if (connection !== owner) return;
    if (result.status === 401) { unauthorized(); return; }
    const code = result.data?.error;
    if (result.ok || code === "already_reported") {
      if (reportJob === job && reportDialog.open) reportDialog.close();
      markReported(job);
      toastReport(result.ok ? "Đã gửi báo cáo." : "Yêu cầu này đã được báo cáo.");
    } else if (code === "reporting_disabled") {
      setReporting(false);
      if (reportJob === job && reportDialog.open) reportDialog.close();
      toastReport("Chức năng báo cáo hiện đang tắt");
    } else if (reportJob === job) {
      error.textContent = ({ report_expired: "Nội dung tạm đã hết hạn hoặc không còn trên máy chủ.",
        report_rate_limit: "Bạn đã gửi quá nhiều yêu cầu. Hãy thử lại sau một phút.",
        note_limit: "Ghi chú chỉ được tối đa 500 ký tự.",
      })[code] || "Không gửi được báo cáo. Hãy thử lại.";
    }
  } catch {
    if (reportJob === job) error.textContent = "Không gửi được báo cáo. Hãy thử lại.";
  } finally {
    submit.disabled = false;
  }
});
window.addEventListener("focus", () => void refreshReporting());

function addTrace(element, turn) {
  if (tracePattern.test(turn.requestId || "")) {
    element.append(node("small", "trace", "Mã tra cứu " + turn.requestId));
  }
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    tell("Đã sao chép.");
  } catch {
    // HTTP access on the local network may not expose the Clipboard API.
    const active = document.activeElement;
    const field = node("textarea", "sr-only");
    field.value = text;
    field.readOnly = true;
    document.body.append(field);
    let copied = false;
    try {
      field.select();
      copied = document.execCommand("copy");
    } catch {
      copied = false;
    } finally {
      field.remove();
      active?.focus({ preventScroll: true });
    }
    tell(copied ? "Đã sao chép." : "Không sao chép được. Hãy chọn nội dung và sao chép bằng bàn phím.");
  }
}

// Render a small Markdown subset with text nodes and fixed element names.
function inlineMarkdown(element, text) {
  let offset = 0;
  for (const match of text.matchAll(/`([^`]+)`|\*\*([^*]+)\*\*|__([^_]+)__/gu)) {
    element.append(text.slice(offset, match.index));
    element.append(match[1] ? node("code", null, match[1]) : node("strong", null, match[2] || match[3]));
    offset = match.index + match[0].length;
  }
  element.append(text.slice(offset));
}

function codeBlock(language, source) {
  const figure = node("figure", "code-block");
  const caption = node("figcaption");
  caption.append(node("span", null, language || "Mã"),
    button("Sao chép mã", "action-button", () => void copyText(source), "copy"));
  const pre = node("pre");
  pre.tabIndex = 0;
  pre.setAttribute("aria-label", "Khối mã");
  pre.append(node("code", null, source));
  figure.append(caption, pre);
  return figure;
}

function markdown(text) {
  const output = node("div", "markdown");
  const lines = text.replace(/\r\n?/gu, "\n").split("\n");
  const fence = /^\s*```([\w+.-]{0,24})\s*$/u;
  const listItem = /^\s*(?:(\d{1,9})[.)]|[-*+])\s+(.+)$/u;
  const cells = (line) => line.trim().replace(/^\||\|$/gu, "").split("|").map((cell) => cell.trim());
  const tableStart = (line, separator) => line.includes("|") && separator?.includes("|")
    && cells(separator).length === cells(line).length && cells(separator).every((cell) => /^:?-{3,}:?$/u.test(cell));
  let index = 0;
  while (index < lines.length) {
    const line = lines[index++];
    if (!line.trim()) continue;
    const opening = line.match(fence);
    const firstItem = line.match(listItem);
    if (opening) {
      const start = index;
      while (index < lines.length && !/^\s*```\s*$/u.test(lines[index])) index += 1;
      output.append(codeBlock(opening[1], lines.slice(start, index).join("\n")));
      if (index < lines.length) index += 1;
    } else if (tableStart(line, lines[index])) {
      const scroller = node("div", "table-block");
      scroller.tabIndex = 0;
      scroller.setAttribute("role", "region");
      scroller.setAttribute("aria-label", "Bảng trong phản hồi");
      const table = node("table");
      const header = table.createTHead().insertRow();
      const labels = cells(line);
      for (const label of labels) {
        const heading = node("th");
        heading.scope = "col";
        inlineMarkdown(heading, label);
        header.append(heading);
      }
      index += 1;
      const body = table.createTBody();
      while (lines[index]?.includes("|") && cells(lines[index]).length === labels.length) {
        const row = body.insertRow();
        for (const cell of cells(lines[index++])) inlineMarkdown(row.insertCell(), cell);
      }
      scroller.append(table);
      output.append(scroller);
    } else if (firstItem) {
      const ordered = Boolean(firstItem[1]);
      const list = node(ordered ? "ol" : "ul");
      if (ordered) list.start = Number(firstItem[1]);
      let item = firstItem;
      while (item && Boolean(item[1]) === ordered) {
        const row = node("li");
        inlineMarkdown(row, item[2]);
        list.append(row);
        item = lines[index]?.match(listItem);
        if (item && Boolean(item[1]) === ordered) index += 1;
      }
      output.append(list);
    } else {
      const paragraph = node("p");
      inlineMarkdown(paragraph, line);
      while (index < lines.length && lines[index].trim() && !fence.test(lines[index])
        && !listItem.test(lines[index]) && !tableStart(lines[index], lines[index + 1])) {
        paragraph.append(document.createElement("br"));
        inlineMarkdown(paragraph, lines[index++]);
      }
      output.append(paragraph);
    }
  }
  return output;
}

function responseActions(turn, conversation) {
  const actions = node("div", "response-actions");
  const votes = [];
  for (const [value, label] of [["like", "Thích"], ["dislike", "Không thích"]]) {
    const vote = button(label, "icon-button", () => {
      turn.vote = turn.vote === value ? "" : value;
      for (const [voteKind, control] of votes) control.setAttribute("aria-pressed", String(turn.vote === voteKind));
      if (!saveConversation(conversation)) tell("Không lưu được đánh giá trên trình duyệt.");
    }, value, true);
    vote.setAttribute("aria-pressed", String(turn.vote === value));
    votes.push([value, vote]);
    actions.append(vote);
  }
  actions.append(button("Sao chép phản hồi", "icon-button", () => void copyText(turn.response), "copy", true));
  const more = node("details", "more");
  const summary = node("summary", "icon-button");
  summary.setAttribute("aria-label", "Tùy chọn phản hồi");
  summary.append(icon("more"));
  const menu = node("div", "popover");
  if (turn.requestId) {
    menu.append(button("Sao chép mã tra cứu", "", () => {
      more.open = false;
      void copyText(turn.requestId);
    }, "copy"));
  }
  menu.append(button("Sao chép câu hỏi", "", () => {
    more.open = false;
    void copyText(turn.text);
  }, "copy"));
  more.append(summary, menu);
  actions.append(more);
  if (!turn.attachments?.length) {
    actions.append(button("Tạo lại", "action-button regenerate", () => void sendTurn(turn.text), "retry", false, true));
  }
  return actions;
}

function renderResponse(turn) {
  const response = node("section", "assistant-message");
  const header = node("header", "assistant-name", "PI-Defense AI");
  const shield = node("span", "assistant-avatar");
  shield.append(icon("shield"));
  header.append(shield);
  response.append(header);
  if (turn.kind === "allowed") {
    response.append(markdown(turn.response), responseActions(turn, current));
  } else if (turn.kind === "pending") {
    const typing = node("div", "typing");
    for (let index = 0; index < 3; index += 1) {
      const dot = node("span");
      dot.setAttribute("aria-hidden", "true");
      typing.append(dot);
    }
    typing.append(node("span", "sr-only", "PI-Defense đang soạn phản hồi."));
    response.append(typing);
  } else {
    const historical = turn.kind === "reported_history";
    const blocked = turn.kind === "blocked" || historical;
    const card = node("div", `message-card ${blocked ? "blocked" : "error"}`);
    const content = node("div");
    const title = blocked
      ? turn.fileReport ? "Tệp bị chặn bởi PI-Defense"
        : turn.output ? "Phản hồi bị chặn bởi PI-Defense" : "Tin nhắn bị chặn bởi PI-Defense"
      : turn.kind === "cancelled" ? "Đã hủy yêu cầu" : "Không gửi được tin nhắn";
    content.append(node("strong", null, title));
    if (turn.detail) content.append(node("p", null, turn.detail));
    addTrace(content, turn);
    if (turn.retry) {
      content.append(button("Thử lại", "link-button", () => void sendTurn(turn.text, turn), "retry", false, true));
    }
    card.append(icon(blocked ? "shield" : "warning"), content);
    response.append(card);
    if (blocked) {
      const actions = node("div", "row report-actions");
      addReportAction(actions, turn);
      if (actions.childElementCount) response.append(actions);
    }
  }
  return response;
}

function renderTurn(turn) {
  const row = node("li", "turn");
  row.dataset.turn = turn.id;
  if (turn.kind === "reported_history") {
    row.append(renderResponse(turn));
    return row;
  }
  const user = node("section", "user-message");
  const mark = node("span", "avatar", avatar());
  mark.setAttribute("aria-hidden", "true");
  user.append(mark, node("strong", null, "Bạn"));
  if (turn.kind !== "attachment_history") {
    user.append(node("p", null, turn.text),
      button("Sửa và gửi lại tin nhắn", "icon-button", () => {
        startEdit(turn.text);
        if (turn.attachments?.length) tell("Hãy đính kèm lại tệp nếu bạn muốn dùng trong tin nhắn mới.");
      }, "edit", true, true));
  }
  if (turn.attachments?.length) {
    const list = node("div", "sent-files");
    for (const file of turn.attachments) {
      const item = node("span", "sent-file");
      item.append(icon("file"), node("span", "file-name", file.name));
      item.title = `${file.name} · Đã quét, an toàn`;
      list.append(item);
    }
    user.append(list);
  }
  row.append(user);
  if (turn.kind !== "attachment_history") row.append(renderResponse(turn));
  return row;
}

function updateTurn(turn, stick = false) {
  const follow = stick || distanceToBottom() <= scrollThreshold;
  const row = messages.querySelector(`[data-turn="${turn.id}"]`);
  if (row) row.lastElementChild.replaceWith(renderResponse(turn));
  else messages.append(renderTurn(turn));
  if (follow) scrollBottom(true);
  else updateScrollButton();
}

function startEdit(value) {
  if (working || pending) return;
  edit = { draft: edit?.draft ?? current.draft };
  current.draft = value;
  restoreComposer();
  message.focus();
  message.setSelectionRange(value.length, value.length);
}

function applyChatResult(turn, { status, ok, data }) {
  apiState("Đã kết nối", "good");
  turn.requestId = typeof data?.request_id === "string" && tracePattern.test(data.request_id)
    ? data.request_id : "";
  if (ok && data?.status === "allowed" && typeof data.response === "string") {
    llmState("Sẵn sàng", "good");
    Object.assign(turn, { kind: "allowed", response: data.response, retry: false,
      contextTruncated: data.context_truncated === true });
    return;
  }
  if (ok && data?.status === "blocked") {
    const output = data.blocked_stage === "output";
    if (output) llmState("Sẵn sàng", "good");
    Object.assign(turn, {
      kind: "blocked", output, retry: false, reportable: data.reportable === true,
      detail: output ? "Bộ lọc an toàn đã giữ lại phản hồi."
        : "Bộ lọc an toàn đã chặn nội dung đầu vào.",
    });
    void refreshReporting();
    return;
  }
  turn.kind = "error";
  turn.retry = true;
  if (status === 429) {
    const turnLimit = data?.error === "session_turn_limit";
    turn.detail = turnLimit ? "Phiên đã đủ số lượt. Hãy bắt đầu cuộc trò chuyện mới."
      : "Đã chạm giới hạn yêu cầu hoặc phiên. Hãy thử lại sau.";
    turn.retry = !turnLimit;
  } else if (status === 504) {
    turn.detail = "Yêu cầu hết thời gian chờ trên máy chủ.";
    llmState("Chưa xác nhận", "bad");
  } else if (["llm_unavailable", "invalid_backend_output"].includes(data?.error)) {
    turn.detail = "Ollama chưa sẵn sàng hoặc trả về phản hồi không hợp lệ.";
    llmState("Lỗi", "bad");
  } else if (status === 413 || data?.error === "input_limit") {
    turn.detail = "Tin nhắn quá dài. Hãy sửa ngắn hơn rồi gửi lại.";
    turn.retry = false;
  } else if (["file_unavailable", "file_blocked", "file_message_limit"].includes(data?.error)) {
    turn.detail = files?.error(data.error) || "Không dùng được tệp đính kèm.";
    turn.retry = false;
    if (data.error !== "file_message_limit") {
      for (const file of current.attachments) {
        if (turn.fileIds.includes(file.fileId)) {
          Object.assign(file, { status: "error", error: data.error });
          files?.changed(current, file);
        }
      }
    }
  } else if (data?.error === "session_closed") {
    turn.detail = "Phiên này đã đóng. Bạn có thể thử lại trong một phiên mới.";
  } else {
    turn.detail = "API không xử lý được yêu cầu.";
  }
}

function finishSend(attempt) {
  const { chat, turn, text, fromComposer, originalDraft, retryTurn } = attempt;
  pending = null;
  if (turn.kind === "allowed") {
    for (const file of [...chat.attachments]) {
      if (turn.fileIds.includes(file.fileId)) files?.remove(chat, connection, file);
    }
  }
  if (!chat.title) chat.title = titleFrom(text);
  if (fromComposer || (retryTurn && chat.draft === text)) {
    chat.draft = originalDraft || (turn.kind === "error" || turn.kind === "cancelled" ? text : "");
  }
  chat.updated = Date.now();
  if (turn.kind === "allowed") chat.newContext = false;
  byId("context-notice").hidden = !chat.newContext;
  tell(saveConversation(chat) ? (turn.contextTruncated ? "Nội dung tệp đã được cắt bớt do giới hạn ngữ cảnh." : "")
    : "Không cập nhật được lịch sử trên trình duyệt.");
  updateTurn(turn);
  restoreComposer();
  renderHistory();
  if (focusFollowingSend && document.activeElement === document.body) focusChatOrLogin();
  focusFollowingSend = false;
}

async function sendTurn(text, retryTurn = null, fromComposer = false) {
  if (!connection || working || pending || !text) return;
  const owner = connection;
  const chat = current;
  if (fromComposer && chat.attachments.some((file) => file.status !== "clean")) return;
  const selected = fromComposer ? chat.attachments : [];
  const turn = retryTurn || {
    id: id(), text, vote: "", attachments: selected.map(fileMetadata),
    fileIds: selected.map((file) => file.fileId),
  };
  if (retryTurn && turn.fileIds.some((id) => !chat.attachments.some(
    (file) => file.status === "clean" && file.fileId === id,
  ))) {
    tell("Hãy đính kèm lại tệp rồi gửi tin nhắn từ ô nhập.");
    return;
  }
  const originalDraft = fromComposer ? edit?.draft || "" : "";
  if (!retryTurn) chat.turns.push(turn);
  Object.assign(turn, { kind: "pending", requestId: "", retry: false });
  if (!chat.session) chat.session = id();
  liveSessions.add(chat.session);
  const attempt = { chat, turn, text, fromComposer, originalDraft, retryTurn, session: chat.session, cancelling: null };
  pending = attempt;
  if (fromComposer) {
    chat.draft = "";
    edit = null;
    focusFollowingSend = !narrow.matches && byId("compose").contains(document.activeElement);
  }
  tell("");
  byId("welcome").hidden = true;
  restoreComposer();
  updateTurn(turn, fromComposer);
  let result;
  let error;
  try {
    const body = { session_id: chat.session, user_message: text };
    if (turn.fileIds.length) body.file_ids = turn.fileIds;
    result = await request("/v1/web/chat", owner.credential, chatTimeout, body);
  } catch (caught) {
    error = caught;
  }
  if (attempt.cancelling) await attempt.cancelling;
  if (pending !== attempt || connection !== owner) return;
  if (result?.status === 401) { unauthorized(); return; }
  if (result) {
    applyChatResult(turn, result);
    if (["session_closed", "timeout"].includes(result.data?.error)) {
      liveSessions.delete(chat.session);
      chat.session = "";
      chat.newContext = true;
    }
  } else {
    Object.assign(turn, { kind: "error", detail: connectionError(error), retry: true });
  }
  finishSend(attempt);
}

async function cancelSend() {
  const attempt = pending;
  if (!attempt || attempt.cancelling) return;
  attempt.cancelling = endServerSession(attempt.session, connection);
  updateControls();
  const ended = await attempt.cancelling;
  if (pending !== attempt) return;
  if (!ended) {
    attempt.cancelling = null;
    tell("Chưa hủy được yêu cầu. Bạn có thể thử lại.");
    updateControls();
    byId("cancel-send").focus();
    return;
  }
  attempt.chat.session = "";
  attempt.chat.newContext = true;
  Object.assign(attempt.turn, {
    kind: "cancelled", detail: "Máy chủ đã đóng phiên. Gửi lại sẽ bắt đầu phiên mới.", retry: true,
  });
  finishSend(attempt);
  focusChatOrLogin();
}

function syncDrawer() {
  if (narrow.matches) drawer.append(sidebar);
  else {
    if (drawer.open) drawer.close();
    byId("chat-shell").prepend(sidebar);
  }
  historyFade();
}

function syncViewport() {
  if (window.visualViewport?.scale === 1) {
    document.body.style.setProperty("--viewport-height", `${window.visualViewport.height}px`);
  }
  if (connection) sizeComposer();
}

function setSignupMode(enabled) {
  signingUp = enabled;
  byId("account-title").textContent = enabled ? "Tạo tài khoản" : "Đăng nhập";
  byId("account-submit").textContent = enabled ? "Tạo tài khoản" : "Đăng nhập";
  byId("account-switch").textContent = enabled ? "Quay lại đăng nhập" : "Đăng ký";
  byId("password").autocomplete = enabled ? "new-password" : "current-password";
  tell(enabled ? "Mật khẩu cần ít nhất 15 ký tự." : "");
}

byId("connect").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (working) return;
  const input = byId("token");
  const credential = input.value.trim();
  input.value = "";
  if (credential) await checkConnection(credential);
  focusChatOrLogin();
});

byId("account-login").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (working) return;
  working = true;
  updateControls();
  try {
    await submitCredentials(event.currentTarget, signingUp);
    if (signingUp) setSignupMode(false);
    await checkConnection();
  } catch (error) {
    tell(error.publicMessage || "Không kết nối được để đăng nhập. Hãy thử lại.");
  } finally {
    working = false;
    updateControls();
    if (connection && narrow.matches) thread.focus({ preventScroll: true });
    else focusChatOrLogin();
  }
});

byId("account-switch").addEventListener("click", () => setSignupMode(!signingUp));
byId("health").addEventListener("click", async () => {
  if (!connection || working || pending) return;
  byId("profile").open = false;
  await checkConnection(connection.credential);
  if (connection) byId("profile").querySelector("summary").focus();
});
byId("disconnect").addEventListener("click", disconnect);
byId("reset").addEventListener("click", () => void switchConversation());
byId("clear-history").addEventListener("click", () => showHistoryDialog("clear"));
byId("open-drawer").addEventListener("click", () => {
  drawer.showModal();
  byId("close-drawer").focus();
  historyFade();
});
byId("close-drawer").addEventListener("click", () => drawer.close());
drawer.addEventListener("click", (event) => { if (event.target === drawer) drawer.close(); });
narrow.addEventListener("change", syncDrawer);
byId("toggle-search").addEventListener("click", () => {
  search.hidden = !search.hidden;
  byId("toggle-search").setAttribute("aria-expanded", String(!search.hidden));
  if (search.hidden) {
    search.value = "";
    renderHistory();
  } else search.focus();
});
search.addEventListener("input", renderHistory);
search.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  event.preventDefault();
  event.stopPropagation();
  byId("toggle-search").click();
  byId("toggle-search").focus();
});
historyList.addEventListener("scroll", historyFade, { passive: true });
new ResizeObserver(historyFade).observe(historyList);

byId("history-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const selection = historyAction;
  if (event.submitter?.value !== "confirm" || !connection || !selection) {
    historyAction = null;
    historyDialog.close();
    return;
  }
  const input = byId("rename-title");
  if (selection.action === "rename" && !input.value.trim()) {
    input.setCustomValidity("Hãy nhập tiêu đề.");
    input.reportValidity();
    return;
  }
  historyAction = null;
  historyDialog.close();
  if (selection.action === "rename") {
    selection.chat.title = input.value.trim();
    selection.chat.manualTitle = true;
    tell(saveConversation(selection.chat) ? "" : "Không lưu được tiêu đề trên trình duyệt.");
    renderHistory();
    historyList.querySelector('[aria-current="true"]')?.focus();
  } else void removeHistory(selection.chat);
});
byId("rename-title").addEventListener("input", (event) => event.currentTarget.setCustomValidity(""));
historyDialog.addEventListener("cancel", () => { historyAction = null; });

byId("settings-button").addEventListener("click", () => {
  updateStorageControl();
  byId("settings").showModal();
});
byId("archive-content").addEventListener("change", (event) => {
  const checkbox = event.currentTarget;
  if (!localWrite(storagePrefix() + "archive", checkbox.checked)) {
    checkbox.checked = archive;
    byId("storage-note").textContent = "Không cập nhật được tùy chọn lưu nội dung trên trình duyệt.";
    return;
  }
  archive = checkbox.checked;
  let saved = true;
  for (const chat of conversations) {
    if (!saveConversation(chat)) saved = false;
  }
  if (!saved) byId("storage-note").textContent = "Không cập nhật được một phần lịch sử đã lưu trên trình duyệt.";
});
refreshReports.addEventListener("click", loadReports);
reportHistory.addEventListener("toggle", () => { if (reportHistory.open) void loadReports(); });

document.addEventListener("click", (event) => {
  for (const menu of document.querySelectorAll(".profile[open], .more[open]")) {
    if (!menu.contains(event.target)) menu.open = false;
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !(event.target instanceof Element)) return;
  const menu = event.target.closest(".profile[open], .more[open]");
  if (menu) {
    event.preventDefault();
    menu.open = false;
    menu.querySelector("summary").focus();
  }
});
for (const suggestion of document.querySelectorAll(".suggestions button")) {
  suggestion.addEventListener("click", () => {
    current.draft = suggestion.textContent.trim();
    restoreComposer();
    focusChatOrLogin();
  });
}
byId("cancel-edit").addEventListener("click", () => {
  current.draft = edit.draft;
  edit = null;
  restoreComposer();
  focusChatOrLogin();
});
byId("cancel-send").addEventListener("click", cancelSend);
message.addEventListener("input", () => {
  current.draft = message.value;
  sizeComposer();
  updateControls();
});
message.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  if (!byId("send").disabled) byId("compose").requestSubmit();
});
byId("compose").addEventListener("submit", (event) => {
  event.preventDefault();
  void sendTurn(message.value.trim(), null, true);
});
thread.addEventListener("scroll", updateScrollButton, { passive: true });
byId("scroll-bottom").addEventListener("click", () => {
  scrollBottom(true);
  thread.focus({ preventScroll: true });
});

syncDrawer();
syncViewport();
window.visualViewport?.addEventListener("resize", syncViewport);
apiState(accountMode ? "Chưa đăng nhập" : "Chưa kết nối");
llmState("Chưa kiểm tra");
if (accountMode) {
  void checkConnection("", true);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && !working && !pending) void checkConnection("", true);
  });
}

"use strict";

const byId = (id) => document.getElementById(id);
const connect = byId("connect");
const tokenInput = byId("token");
const message = byId("message");
const messages = byId("messages");
const notice = byId("notice");
let token = "";
let sessionId = "";
let busy = false;
let chatTimeout = 35000;

function state(id, text, tone = "neutral") {
  const item = byId(id);
  item.textContent = text;
  item.dataset.tone = tone;
}

function updateControls() {
  connect.hidden = Boolean(token);
  byId("connected-actions").hidden = !token;
  byId("connect-button").disabled = busy;
  byId("health").disabled = busy;
  byId("disconnect").disabled = busy;
  byId("reset").disabled = !token || busy;
  message.disabled = !token;
  byId("send").disabled = !token || busy;
}

function newConversation() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  sessionId = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  messages.replaceChildren();
  message.value = "";
}

function clearConnection() {
  token = "";
  sessionId = "";
  messages.replaceChildren();
  message.value = "";
  state("llm", "LLM · Chưa kiểm tra");
}

function appendMessage(kind, title, text) {
  const item = document.createElement("li");
  const label = document.createElement("strong");
  const body = document.createElement("p");
  item.classList.add("message", kind);
  label.textContent = title;
  body.textContent = text;
  item.append(label, body);
  messages.append(item);
  messages.scrollTop = messages.scrollHeight;
}

async function request(path, credential, timeout, body = null) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  const headers = { Authorization: `Bearer ${credential}` };
  try {
    const options = { headers, signal: controller.signal, cache: "no-store", redirect: "error" };
    if (body !== null) {
      headers["Content-Type"] = "application/json";
      options.method = "POST";
      options.body = JSON.stringify(body);
    }
    const response = await fetch(path, options);
    const data = (response.headers.get("content-type") || "").includes("application/json")
      ? await response.json() : null;
    return { status: response.status, ok: response.ok, data };
  } finally {
    clearTimeout(timer);
  }
}

function unauthorized() {
  clearConnection();
  state("connection", "API · Xác thực thất bại", "bad");
  notice.textContent = "Token không hợp lệ. Hãy nhập token Web Chat được cấp.";
}

function connectionError(error) {
  state("connection", "API · Lỗi kết nối", "bad");
  state("llm", "LLM · Chưa xác nhận");
  notice.textContent = error?.name === "AbortError"
    ? "Hết thời gian chờ phản hồi từ API."
    : "Không nhận được phản hồi hợp lệ từ API. Kiểm tra mạng và máy chủ.";
}

async function checkConnection(credential) {
  busy = true;
  updateControls();
  state("connection", "API · Đang kiểm tra");
  state("llm", "LLM · Đang kiểm tra");
  try {
    const result = await request("/v1/web/healthz", credential, 5000);
    if (result.status === 401) {
      unauthorized();
      return;
    }
    if (!result.ok || result.data?.status !== "ok") {
      connectionError();
      return;
    }
    if (!token) newConversation();
    token = credential;
    chatTimeout = Math.ceil(result.data.chat_timeout_seconds * 1000) + 5000;
    state("connection", "API · Đã kết nối", "good");
    if (result.data.backend_ready) {
      state("llm", "LLM · Sẵn sàng", "good");
      notice.textContent = "Bạn có thể gửi tin nhắn.";
    } else {
      state("llm", "LLM · Chưa sẵn sàng", "bad");
      notice.textContent = "Kiểm tra Ollama và model trên máy chủ.";
    }
  } catch (error) {
    connectionError(error);
  } finally {
    busy = false;
    updateControls();
  }
}

connect.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy) return;
  const credential = tokenInput.value.trim();
  tokenInput.value = "";
  if (credential) await checkConnection(credential);
  (token ? message : tokenInput).focus();
});

byId("health").addEventListener("click", () => checkConnection(token));
byId("disconnect").addEventListener("click", () => {
  clearConnection();
  state("connection", "API · Chưa kết nối");
  notice.textContent = "Nhập token Web Chat để bắt đầu.";
  updateControls();
  tokenInput.focus();
});
byId("reset").addEventListener("click", () => {
  newConversation();
  notice.textContent = "Đã bắt đầu cuộc trò chuyện mới.";
  message.focus();
});

function showChatResult(result) {
  const { status, ok, data } = result;
  if (status === 401) {
    unauthorized();
    tokenInput.focus();
    return;
  }
  state("connection", "API · Đã kết nối", "good");
  if (ok && data?.status === "allowed" && typeof data.response === "string") {
    state("llm", "LLM · Sẵn sàng", "good");
    appendMessage("allowed", "Allowed", data.response);
    notice.textContent = "Allowed · Đã nhận phản hồi.";
  } else if (ok && data?.status === "blocked") {
    const output = data.blocked_stage === "output";
    if (output) state("llm", "LLM · Sẵn sàng", "good");
    const detail = output ? "Bộ lọc đã chặn phản hồi." : "Bộ lọc đã chặn tin nhắn.";
    appendMessage("blocked", "Blocked", detail);
    notice.textContent = `Blocked · ${detail}`;
  } else {
    let detail = "API không xử lý được yêu cầu.";
    if (status === 429) {
      detail = data?.error === "session_turn_limit"
        ? "Phiên đã đủ số lượt. Hãy bắt đầu cuộc trò chuyện mới."
        : "Đã chạm giới hạn yêu cầu hoặc phiên. Hãy thử lại sau.";
    } else if (status === 504) {
      detail = "Yêu cầu hết thời gian chờ trên máy chủ.";
      state("llm", "LLM · Chưa xác nhận", "bad");
    } else if (["llm_unavailable", "invalid_backend_output"].includes(data?.error)) {
      detail = "Ollama chưa sẵn sàng hoặc trả phản hồi không hợp lệ.";
      state("llm", "LLM · Lỗi", "bad");
    } else if (status === 413) {
      detail = "Tin nhắn quá dài. Hãy rút ngắn rồi gửi lại.";
    }
    appendMessage("error", "Lỗi", detail);
    notice.textContent = detail;
  }
}

byId("compose").addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = message.value.trim();
  if (!token || busy || !text) return;
  busy = true;
  updateControls();
  appendMessage("user", "Bạn", text);
  message.value = "";
  notice.textContent = "Đang chờ phản hồi…";
  try {
    showChatResult(await request("/v1/web/chat", token, chatTimeout, {
      session_id: sessionId, user_message: text,
    }));
  } catch (error) {
    connectionError(error);
    appendMessage("error", "Lỗi kết nối", notice.textContent);
  } finally {
    busy = false;
    updateControls();
  }
});

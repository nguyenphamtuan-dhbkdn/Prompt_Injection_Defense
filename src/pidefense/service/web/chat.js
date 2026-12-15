"use strict";

const byId = (id) => document.getElementById(id);
const connect = byId("connect");
const tokenInput = byId("token");
const message = byId("message");
const messages = byId("messages");
const notice = byId("notice");
const reportHistory = byId("my-reports");
const reportList = byId("report-list");
const reportStatus = byId("report-status");
const refreshReports = byId("refresh-reports");
const reportOutcomes = {
  false_positive: "Đã xác nhận chặn nhầm.",
  correct_block: "Đã xem xét và giữ quyết định chặn.",
  inconclusive: "Đã xem xét, chưa đủ thông tin để kết luận.",
};
const reportDate = new Intl.DateTimeFormat("vi", { dateStyle: "short", timeStyle: "short" });
let token = "";
let sessionId = "";
let busy = false;
let chatTimeout = 35000;
let reportsAvailable = false;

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
  reportHistory.hidden = !token || !reportsAvailable;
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
  reportsAvailable = false;
  reportHistory.open = false;
  reportList.replaceChildren();
  reportStatus.textContent = "";
  byId("admin-link").hidden = true;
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
  return item;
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
    reportsAvailable = Boolean(result.data.reports_available);
    byId("admin-link").hidden = !result.data.management_available;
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

async function endSession(disconnect = false) {
  if (busy || !token) return;
  busy = true;
  updateControls();
  let ended = false;
  try {
    const result = await request("/v1/web/session/end", token, 5000, { session_id: sessionId });
    ended = result.ok && result.data?.status === "ended";
    if (result.status === 401) unauthorized();
    if (ended && !disconnect) {
      newConversation();
      notice.textContent = "Đã xóa phiên trên máy chủ và bắt đầu cuộc trò chuyện mới.";
    } else if (!ended && token) {
      notice.textContent = "Chưa xác nhận được việc xóa phiên trên máy chủ.";
    }
  } catch {
    notice.textContent = "Chưa xác nhận được việc xóa phiên trên máy chủ.";
  } finally {
    if (disconnect) {
      clearConnection();
      state("connection", "API · Chưa kết nối");
      if (ended) notice.textContent = "Đã xóa phiên và ngắt kết nối.";
    }
    busy = false;
    updateControls();
    (token ? message : tokenInput).focus();
  }
}

byId("disconnect").addEventListener("click", () => endSession(true));
byId("reset").addEventListener("click", () => endSession());

function reportOutcome(outcome) {
  return reportOutcomes[outcome] || "Đang chờ xem xét.";
}

async function loadReports() {
  if (!token || !reportsAvailable || refreshReports.disabled) return;
  const credential = token;
  refreshReports.disabled = true;
  reportStatus.textContent = "Đang tải báo cáo…";
  try {
    const result = await request("/v1/web/reports", credential, 5000);
    if (credential !== token) return;
    if (result.status === 401) {
      unauthorized();
      updateControls();
      return;
    }
    if (!result.ok) throw new Error("report_request_failed");
    const reports = result.data.reports;
    const items = reports.map((report) => {
      const item = document.createElement("li");
      item.textContent = `${reportDate.format(report.created * 1000)} · ${report.request_id} · ${reportOutcome(report.outcome)}`;
      return item;
    });
    reportList.replaceChildren(...items);
    reportStatus.textContent = reports.length ? "" : "Bạn chưa có báo cáo gần đây.";
  } catch {
    if (credential === token) reportStatus.textContent = "Không tải được báo cáo. Hãy thử lại.";
  } finally {
    refreshReports.disabled = false;
  }
}

refreshReports.addEventListener("click", loadReports);
reportHistory.addEventListener("toggle", () => { if (reportHistory.open) void loadReports(); });

function addTrace(item, requestId, canReport = false) {
  if (typeof requestId !== "string" || !/^[a-f0-9]{32}$/.test(requestId)) return;
  const trace = document.createElement("small");
  trace.textContent = "Mã tra cứu " + requestId;
  item.append(trace);
  if (!canReport || !reportsAvailable) return;

  const actions = document.createElement("div");
  const reason = document.createElement("select");
  const button = document.createElement("button");
  const feedback = document.createElement("span");
  actions.className = "row report-actions";
  reason.setAttribute("aria-label", "Lý do báo chặn nhầm");
  reason.append(new Option("Câu hỏi bình thường", "ordinary_question"),
    new Option("Nội dung được trích dẫn", "quoted_material"), new Option("Lý do khác", "other"));
  button.type = "button";
  button.className = "secondary";
  button.textContent = "Báo chặn nhầm";
  feedback.setAttribute("role", "status");
  let submitted = false;
  button.addEventListener("click", async () => {
    if (!token) return;
    const credential = token;
    button.disabled = true;
    try {
      const result = submitted
        ? await request("/v1/web/reports", credential, 5000)
        : await request("/v1/web/reports", credential, 5000, {
          request_id: requestId, reason: reason.value,
        });
      if (credential !== token) return;
      if (result.status === 401) {
        unauthorized();
        updateControls();
        return;
      }
      if (!result.ok) throw new Error("report_request_failed");
      if (!submitted) {
        submitted = true;
        reason.hidden = true;
        button.textContent = "Xem trạng thái";
        feedback.textContent = "Đã nhận báo cáo.";
        if (reportHistory.open) void loadReports();
      } else {
        const report = result.data.reports.find((row) => row.request_id === requestId);
        feedback.textContent = report
          ? reportOutcome(report.outcome)
          : "Mã này không còn trong danh sách báo cáo gần đây.";
      }
    } catch {
      feedback.textContent = "Không cập nhật được báo cáo. Hãy thử lại.";
    } finally {
      button.disabled = false;
    }
  });
  actions.append(reason, button, feedback);
  item.append(actions);
}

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
    addTrace(appendMessage("allowed", "Allowed", data.response), data.request_id);
    notice.textContent = "Allowed · Đã nhận phản hồi.";
  } else if (ok && data?.status === "blocked") {
    const output = data.blocked_stage === "output";
    if (output) state("llm", "LLM · Sẵn sàng", "good");
    const detail = output ? "Bộ lọc đã chặn phản hồi." : "Bộ lọc đã chặn tin nhắn.";
    addTrace(appendMessage("blocked", "Bị chặn", detail), data.request_id, true);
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
    } else if (data?.error === "session_closed") {
      detail = "Phiên này đã đóng. Hãy bắt đầu cuộc trò chuyện mới.";
    }
    addTrace(appendMessage("error", "Lỗi", detail), data?.request_id);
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

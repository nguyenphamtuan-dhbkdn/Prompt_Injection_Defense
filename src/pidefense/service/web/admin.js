import { accountMode, logoutBrowser, request, submitCredentials } from "/auth.js";

const byId = (id) => document.getElementById(id);
const login = byId(accountMode ? "admin-account-login" : "admin-login");
const notice = byId("admin-notice");
let credential = "";
let busy = false;

const roles = { user: "Người dùng", reviewer: "Duyệt báo cáo" };
const outcomes = {
  false_positive: "Chặn nhầm",
  correct_block: "Chặn đúng",
  inconclusive: "Chưa đủ thông tin",
};
const reasons = {
  ordinary_question: "Câu hỏi bình thường",
  quoted_material: "Nội dung trích dẫn",
  other: "Lý do khác",
};
const actions = {
  account_created: "Cấp tài khoản",
  account_revoked: "Thu hồi tài khoản",
  account_quota_changed: "Đổi giới hạn gửi",
  account_role_changed: "Đổi quyền tài khoản",
  report_reviewed: "Duyệt báo cáo",
  guard_version_requested: "Đặt phiên bản lần chạy tới",
};

function hideIssued() {
  byId("issued-token").value = "";
  byId("issued-account").hidden = true;
}

function disconnect(focus = true) {
  credential = "";
  hideIssued();
  byId("admin-content").hidden = true;
  byId("admin-only").hidden = true;
  for (const id of ["admin-metrics", "admin-reports", "admin-accounts",
    "admin-versions", "admin-audit", "version-status"]) byId(id).replaceChildren();
  login.hidden = false;
  notice.textContent = "";
  if (focus) byId(accountMode ? "admin-username" : "admin-token").focus();
}

async function api(path, body) {
  const { data, ok, status } = await request("/v1/admin/" + path, credential, 8000, body);
  if (ok) return data;
  if (status === 401 || status === 403) disconnect(false);
  const messages = {
    unauthorized: accountMode ? "Hãy đăng nhập để tiếp tục."
      : "Token không hợp lệ hoặc đã bị thu hồi.",
    forbidden: "Tài khoản này chưa được cấp quyền quản trị hoặc duyệt báo cáo.",
    not_pending: "Báo cáo đã được xử lý. Hãy làm mới danh sách.",
    invalid_action: "Dữ liệu nhập chưa hợp lệ. Hãy kiểm tra và thử lại.",
    version_not_approved: "Phiên bản này chưa đạt điều kiện kiểm thử.",
  };
  const error = new Error(messages[data?.error] || "Máy chủ không xử lý được thao tác.");
  error.publicMessage = error.message;
  error.status = status;
  throw error;
}

function row(table, values) {
  const item = document.createElement("tr");
  for (const value of values) {
    const cell = document.createElement("td");
    if (value instanceof Node) cell.append(value);
    else cell.textContent = value;
    item.append(cell);
  }
  table.append(item);
}

function empty(table, columns, text) {
  const item = table.insertRow();
  const cell = item.insertCell();
  cell.colSpan = columns;
  cell.textContent = text;
}

function button(label, handler) {
  const control = document.createElement("button");
  control.type = "button";
  control.className = "secondary";
  control.textContent = label;
  control.addEventListener("click", () => run(handler, control));
  return control;
}

function percent(value) {
  return typeof value === "number" ? (value * 100).toFixed(1) + "%" : "—";
}

function render(data) {
  login.hidden = true;
  byId("admin-content").hidden = false;
  const metrics = byId("admin-metrics");
  metrics.replaceChildren();
  for (const [key, label] of Object.entries({
    allowed: "Cho qua", blocked: "Bị chặn", errors: "Lỗi",
    rate_limited: "Vượt giới hạn", confirmed_false_positives: "Đã xác nhận chặn nhầm",
    p95_ms: "Độ trễ p95 (ms)",
  })) {
    const item = document.createElement("div");
    const title = document.createElement("dt");
    const value = document.createElement("dd");
    title.textContent = label;
    value.textContent = data.dashboard[key] ?? "—";
    item.append(title, value);
    metrics.append(item);
  }

  const reports = byId("admin-reports");
  reports.replaceChildren();
  if (!data.reports.length) empty(reports, 4, "Chưa có báo cáo.");
  for (const report of data.reports) {
    let review = outcomes[report.outcome];
    if (!review) {
      review = document.createElement("div");
      review.className = "row";
      const outcome = document.createElement("select");
      outcome.setAttribute("aria-label", "Kết quả duyệt");
      outcome.append(new Option("Chọn kết quả", ""));
      for (const [value, label] of Object.entries(outcomes)) outcome.append(new Option(label, value));
      const submit = button("Lưu", async () => {
        if (!outcome.value) return;
        await api("reports/review", { request_id: report.request_id, outcome: outcome.value });
        await refresh("Đã lưu kết quả duyệt.");
      });
      review.append(outcome, submit);
    }
    row(reports, [
      report.request_id, report.stage === "output" ? "Đầu ra" : "Đầu vào",
      reasons[report.reason] || "Khác", review,
    ]);
  }

  byId("admin-only").hidden = data.role !== "admin";
  if (data.role !== "admin") return;
  const accounts = byId("admin-accounts");
  accounts.replaceChildren();
  if (!data.dashboard.accounts.length) empty(accounts, 4, "Chưa có tài khoản.");
  for (const account of data.dashboard.accounts) {
    let role = roles[account.role];
    if (accountMode && account.password_login && !account.revoked) {
      const current = document.createElement("span");
      current.textContent = role;
      role = document.createElement("div");
      role.className = "row";
      const reviewer = account.role === "reviewer";
      role.append(current, button(reviewer ? "Gỡ quyền duyệt" : "Cấp quyền duyệt", async () => {
        await api("accounts/role", { account_id: account.id, role: reviewer ? "user" : "reviewer" });
        await refresh("Đã đổi quyền tài khoản.");
      }));
    }
    let quota = account.quota + " lượt/phút";
    if (!account.revoked) {
      quota = document.createElement("div");
      quota.className = "row";
      const limit = document.createElement("input");
      limit.type = "number";
      limit.min = "1";
      limit.max = "10000";
      limit.value = account.quota;
      limit.setAttribute("aria-label", "Lượt mỗi phút của " + account.name);
      quota.append(limit, button("Lưu giới hạn", async () => {
        if (!limit.reportValidity()) return;
        await api("accounts/quota", { account_id: account.id, quota: Number(limit.value) });
        await refresh("Đã đổi giới hạn gửi.");
      }));
    }
    const lifecycle = account.revoked ? "Đã thu hồi" : button("Thu hồi", async () => {
      if (!confirm("Thu hồi quyền truy cập của " + account.name + "?")) return;
      await api("accounts/revoke", { account_id: account.id });
      await refresh("Đã thu hồi tài khoản.");
    });
    row(accounts, [account.name, role, quota, lifecycle]);
  }

  const versions = byId("admin-versions");
  versions.replaceChildren();
  const title = (id) => data.versions.find((profile) => profile.id === id)?.label || "Cấu hình máy chủ";
  byId("version-status").textContent = "Đang chạy " + title(data.running_version)
    + (data.pending_version && data.pending_version !== data.running_version
      ? ". Lần khởi động tới dùng " + title(data.pending_version) + "." : ".");
  for (const profile of data.versions) {
    let action = "Chưa đạt điều kiện";
    if (profile.id === data.running_version && (
      !data.pending_version || data.pending_version === data.running_version
    )) action = "Đang chạy";
    else if (profile.id === data.pending_version) action = "Chờ khởi động lại";
    else if (profile.available) {
      action = button(profile.id === "checkpoint-a" ? "Về bản A" : "Chọn phiên bản", async () => {
        await api("versions/select", { version: profile.id });
        await refresh("Đã lưu. Phiên bản sẽ được áp dụng lần khởi động tới.");
      });
    }
    row(versions, [profile.label, percent(profile.recall), percent(profile.false_positive_rate), action]);
  }

  const audit = byId("admin-audit");
  audit.replaceChildren();
  if (!data.dashboard.audit.length) empty(audit, 3, "Chưa có thay đổi.");
  for (const item of data.dashboard.audit) {
    row(audit, [new Date(item.created * 1000).toLocaleString("vi-VN"), actions[item.action], item.target]);
  }
}

async function refresh(text = "") {
  render(await api("overview"));
  notice.textContent = text;
}

async function run(action, control) {
  if (busy) return;
  busy = true;
  if (control) control.disabled = true;
  try {
    await action();
  } catch (error) {
    notice.textContent = error.publicMessage || "Không kết nối được với máy chủ quản trị.";
  } finally {
    busy = false;
    if (control) control.disabled = false;
  }
}

login.addEventListener("submit", (event) => {
  event.preventDefault();
  run(async () => {
    if (accountMode) await submitCredentials(login);
    else {
      credential = byId("admin-token").value.trim();
      byId("admin-token").value = "";
    }
    try {
      await refresh(accountMode ? "Đã đăng nhập." : "Đã kết nối.");
    } catch (error) {
      disconnect();
      throw error;
    }
  }, login.querySelector("button"));
});
byId("admin-refresh").addEventListener("click", (event) => run(() => refresh(), event.currentTarget));
byId("admin-disconnect").addEventListener("click", (event) => run(async () => {
  if (accountMode) await logoutBrowser();
  disconnect();
}, event.currentTarget));
byId("hide-issued").addEventListener("click", hideIssued);
byId("create-account").addEventListener("submit", (event) => {
  event.preventDefault();
  run(async () => {
    hideIssued();
    const result = await api("accounts", {
      name: byId("account-name").value.trim(),
      role: byId("account-role").value,
      quota: Number(byId("account-quota").value),
    });
    byId("account-name").value = "";
    byId("issued-token").value = result.account.token;
    byId("issued-account").hidden = false;
    byId("issued-token").select();
    await refresh("Đã cấp tài khoản.");
  }, event.currentTarget.querySelector("button"));
});

if (accountMode) void run(async () => {
  try {
    await refresh();
  } catch (error) {
    if (error.status !== 401) throw error;
  }
}, login.querySelector("button"));

import { accountMode, logoutBrowser, request, submitCredentials } from "/auth.js";
import { byId, confirmed, empty, icon, number, percent, prettyTime, row, dayKey } from "/admin-ui.js";
import { tablePager } from "/admin-ui.js";
import { dashboard, legacyDashboard } from "/admin-charts.js";
import { logFilters, logsViewer } from "/admin-logs.js";

const login = byId(accountMode ? "admin-account-login" : "admin-login");
const notice = byId("admin-notice");
const shell = byId("admin-content");
const sidebar = byId("sidebar");
const smallScreen = matchMedia("(max-width: 899px)");
const pageNames = {
  "tong-quan": ["Tổng quan", "Theo dõi lưu lượng, quyết định của bộ lọc và tình trạng dịch vụ."],
  "truy-cap": ["Nhật ký truy cập", "Tra cứu yêu cầu HTTP và thời gian xử lý."],
  loi: ["Nhật ký lỗi", "Tra cứu lỗi, cảnh báo và dấu vết theo mã yêu cầu."],
  "nguoi-dung": ["Người dùng", "Quản lý vai trò, giới hạn gửi và quyền truy cập."],
  "bao-cao": ["Báo cáo chặn nhầm", "Xem và xử lý báo cáo từ người dùng."],
  "bo-loc": ["Phiên bản bộ lọc", "Quản lý phiên bản cho lần khởi động tiếp theo."],
  "thay-doi": ["Lịch sử thay đổi", "Xem các thao tác quản trị gần đây."],
};
let credential = "";
let busy = false;
let user = null;
let lastPage = "";
let overviewGeneration = 0;
let latestDashboard = null;
let accountIndex = 0;
let toastTimer;
let autoTimer;

for (const holder of document.querySelectorAll("[data-icon]")) holder.append(icon(holder.dataset.icon));

function notify(message) {
  if (!user) {
    byId("login-notice").textContent = message;
    return;
  }
  clearTimeout(toastTimer);
  notice.textContent = message;
  notice.hidden = !message;
  if (message) toastTimer = setTimeout(() => { notice.hidden = true; }, 5000);
}

const messages = {
  unauthorized: accountMode ? "Hãy đăng nhập để tiếp tục." : "Mã truy cập không hợp lệ hoặc đã bị thu hồi.",
  forbidden: "Tài khoản chưa được cấp quyền cần thiết.",
  not_pending: "Báo cáo đã được xử lý. Hãy làm mới danh sách.",
  invalid_action: "Dữ liệu nhập chưa hợp lệ. Hãy kiểm tra và thử lại.",
  version_not_approved: "Phiên bản này chưa đạt điều kiện kiểm thử.",
  invalid_filters: "Bộ lọc chưa hợp lệ. Kiểm tra khoảng ngày và mã yêu cầu.",
  logs_unavailable: "Không đọc được tệp nhật ký.",
  audit_unavailable: "Không ghi được lịch sử tra cứu nhật ký. Hãy thử lại.",
  cursor_expired: "Tệp nhật ký đã xoay vòng. Hãy làm mới danh sách.",
  log_rate_limit: "Có quá nhiều lượt tra cứu. Hãy chờ rồi thử lại.",
};
function fail(data, status) {
  if (status === 401 || (status === 403 && !user)) disconnect(false);
  const error = new Error(messages[data?.error] || "Máy chủ không xử lý được thao tác.");
  error.publicMessage = error.message;
  error.status = status;
  throw error;
}
async function operational(path) {
  const { data, ok, status } = await request(path, credential, 12000);
  return ok ? data : fail(data, status);
}
async function csv(path, kind) {
  const headers = credential ? { Authorization: "Bearer " + credential } : {};
  const result = await fetch(path, { headers, redirect: "error", cache: "no-store",
    credentials: "same-origin", signal: AbortSignal.timeout(20000) });
  if (!result.ok) fail(await result.json().catch(() => ({})), result.status);
  const url = URL.createObjectURL(await result.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = kind === "access" ? "nhat-ky-truy-cap.csv" : "nhat-ky-loi.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return result.headers.get("X-Log-Truncated") === "true";
}
const log = logsViewer({ api: operational, csv, getQuery, writeHash: filterHash, notify });

function readHash() {
  const [page, search = ""] = location.hash.slice(1).split("?", 2);
  return { page: Object.hasOwn(pageNames, page) ? page : "tong-quan", hash: new URLSearchParams(search) };
}
function midnights(key) { return new Date(key + "T00:00:00+07:00"); }
function periodSelection(hash) {
  const value = hash.get("ky");
  if (["today", "7", "30", "custom"].includes(value)) return value;
  return "7";
}
function getQuery() {
  const { hash } = readHash();
  const preset = periodSelection(hash);
  const day = 86_400_000;
  const now = new Date(Math.floor(Date.now() / 5000) * 5000 + 5000);
  const today = midnights(dayKey.format(now));
  const periodHash = new URLSearchParams({ ky: preset });
  let start = new Date(today.getTime() - ((preset === "30" ? 30 : preset === "today" ? 1 : 7) - 1) * day);
  let end = now;
  if (preset === "custom") {
    const from = hash.get("tu") || "";
    const to = hash.get("den") || "";
    const fromDate = midnights(from), toDate = midnights(to);
    if (/^\d{4}-\d{2}-\d{2}$/.test(from) && /^\d{4}-\d{2}-\d{2}$/.test(to)
      && fromDate <= toDate && toDate - fromDate < day * 31) {
      start = fromDate;
      end = new Date(toDate.getTime() + day);
      periodHash.set("tu", from);
      periodHash.set("den", to);
    }
  }
  const resolution = end - start <= day ? "hour" : "day";
  const range = new URLSearchParams({ start: start.toISOString(), end: end.toISOString(), resolution });
  return { range, hash, periodHash, preset };
}
function writeHash(page, filters) {
  const query = filters.toString();
  const dest = "#" + page + (query ? "?" + query : "");
  if (location.hash === dest) void route();
  else location.hash = dest;
}
function filterHash(filters) {
  writeHash(readHash().page, new URLSearchParams([...getQuery().periodHash, ...filters]));
}
function setPeriod(period, from = "", to = "") {
  const { page, hash } = readHash();
  const filters = /^(truy-cap|loi)$/.test(page) ? logFilters(page === "truy-cap" ? "access" : "error", hash)
    : new URLSearchParams();
  filters.set("ky", period);
  if (period === "custom") {
    filters.set("tu", from);
    filters.set("den", to);
  }
  writeHash(page, filters);
}
function drawHealth(text, tone, version = "") {
  const health = byId("system-health");
  health.className = "health " + tone;
  health.textContent = text;
  if (version) byId("app-version").textContent = "Phiên bản " + version;
}
async function health() {
  try {
    const data = await operational("/v1/web/healthz");
    if (!user) return;
    if (data.backend_checked && !data.backend_ready)
      drawHealth("Mô hình chưa sẵn sàng", "warn", data.app_version || data.api_version);
    else drawHealth("Hệ thống đang hoạt động", "good", data.app_version || data.api_version);
  } catch {
    if (user) drawHealth("Không kiểm tra được hệ thống", "bad");
  }
}
function drawer(open, focus = true) {
  const opened = open && smallScreen.matches;
  shell.classList.toggle("drawer-open", opened);
  byId("nav-scrim").hidden = !opened;
  byId("open-sidebar").setAttribute("aria-expanded", String(opened));
  document.querySelector(".workspace").inert = opened;
  sidebar.inert = smallScreen.matches && !opened;
  if (focus && smallScreen.matches) byId(opened ? "close-sidebar" : "open-sidebar").focus();
}
function collapse(value) {
  shell.classList.toggle("nav-collapsed", value);
  const button = byId("collapse-sidebar");
  const label = value ? "Mở rộng thanh bên" : "Thu gọn thanh bên";
  button.setAttribute("aria-label", label);
  button.title = label;
  button.setAttribute("aria-expanded", String(!value));
}
function setAuto(enabled) {
  clearInterval(autoTimer);
  byId("auto-refresh").setAttribute("aria-pressed", String(enabled));
  if (enabled) autoTimer = setInterval(() => {
    if (!document.hidden && !log.isLive()) void refreshView(true);
  }, 30000);
}
async function refreshView(quiet = false) {
  if (!user) return;
  void health();
  if (lastPage === "tong-quan") {
    if (user.role !== "admin") {
      legacyDashboard(user.dashboard);
      return;
    }
    const generation = ++overviewGeneration;
    const range = getQuery().range;
    if (!quiet) {
      latestDashboard = null;
      dashboard();
    }
    try {
      const data = await operational("/api/admin/stats/overview?" + range);
      if (generation === overviewGeneration && user) {
        latestDashboard = data;
        dashboard(data);
      }
    } catch {
      if (generation === overviewGeneration && user) dashboard(null, true);
    }
  } else if (lastPage === "truy-cap" || lastPage === "loi") {
    if (quiet) await log.refresh({ quiet: true });
    else await log.show(lastPage === "truy-cap" ? "access" : "error");
  }
}
async function route() {
  if (!user) return;
  const requested = readHash().page;
  const link = document.querySelector('[data-page="' + requested + '"]');
  const page = link.hidden ? "tong-quan" : requested;
  const moved = page !== lastPage;
  lastPage = page;
  overviewGeneration++;
  if (moved) latestDashboard = null;
  const logPage = ["truy-cap", "loi"].includes(page);
  for (const name of Object.keys(pageNames)) {
    const view = byId("view-" + name);
    if (view) view.hidden = name !== page;
  }
  byId("view-logs").hidden = !logPage;
  for (const item of document.querySelectorAll("[data-page]")) {
    if (item.dataset.page === page) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  const [title, description] = pageNames[page];
  byId("page-title").textContent = title;
  byId("page-description").textContent = description;
  byId("breadcrumb-page").textContent = title;
  const back = byId("admin-back");
  back.title = page === "tong-quan" ? "Về trang chat" : "Về tổng quan";
  back.setAttribute("aria-label", back.title);
  document.title = title + " · PI-Defense";
  const periodVisible = logPage || page === "tong-quan" && user.role === "admin";
  byId("period").hidden = !periodVisible;
  byId("auto-refresh").hidden = !periodVisible;
  if (!periodVisible) setAuto(false);
  const { preset, periodHash } = getQuery();
  byId("period").value = preset;
  byId("custom-period").hidden = !periodVisible || preset !== "custom";
  byId("date-start").value = periodHash.get("tu") || dayKey.format(new Date());
  byId("date-end").value = periodHash.get("den") || dayKey.format(new Date());
  byId("period-notice").textContent = "";
  if (!logPage) log.stop();
  drawer(false, false);
  if (moved) {
    window.scrollTo(0, 0);
    byId("page-title").focus({ preventScroll: true });
  }
  await refreshView();
}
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
  user = null;
  credential = "";
  lastPage = "";
  overviewGeneration++;
  latestDashboard = null;
  log.stop();
  setAuto(false);
  drawer(false, false);
  hideIssued();
  for (const id of ["admin-metrics", "legacy-metrics", "admin-reports", "admin-accounts",
    "admin-versions", "admin-audit", "version-status", "chart-grid", "data-note", "profile-name",
    "profile-avatar", "profile-role"]) byId(id).replaceChildren();
  shell.hidden = true;
  byId("login-shell").hidden = false;
  notice.hidden = true;
  byId("login-notice").textContent = "";
  if (focus) byId(accountMode ? "admin-username" : "admin-token").focus();
}
async function api(path, body) {
  const { data, ok, status } = await request("/v1/admin/" + path, credential, 8000, body);
  if (status === 403 && path === "overview" && user) disconnect(false);
  return ok ? data : fail(data, status);
}
function button(label, handler) {
  const control = document.createElement("button");
  control.type = "button";
  control.className = "secondary";
  control.textContent = label;
  control.addEventListener("click", () => run(handler, control));
  return control;
}
const formatPercent = (value) => typeof value === "number" ? percent.format(value) : "—";

function renderAccounts() {
  if (user?.role !== "admin") return;
  const accounts = byId("admin-accounts");
  accounts.replaceChildren();
  const query = byId("account-search").value.trim().toLocaleLowerCase("vi-VN");
  const sort = byId("account-sort").value;
  const direction = sort === "name-desc" ? -1 : 1;
  const byName = (a, b) => direction * a.name.localeCompare(b.name, "vi-VN");
  const sorts = {
    role: (a, b) => roles[a.role].localeCompare(roles[b.role], "vi-VN") || byName(a, b),
    quota: (a, b) => b.quota - a.quota || byName(a, b),
    lifecycle: (a, b) => Number(a.revoked) - Number(b.revoked) || byName(a, b),
  };
  const matches = user.dashboard.accounts.filter((account) =>
    (account.name + " " + roles[account.role]).toLocaleLowerCase("vi-VN").includes(query));
  matches.sort(sorts[sort] || byName);
  const pageSize = 15;
  const pages = Math.max(1, Math.ceil(matches.length / pageSize));
  accountIndex = Math.min(accountIndex, pages - 1);
  byId("account-page").textContent = "Trang " + number.format(accountIndex + 1) + " / " + number.format(pages);
  byId("account-prev").disabled = accountIndex === 0;
  byId("account-next").disabled = accountIndex + 1 >= pages;
  if (!matches.length) empty(accounts, 4, "Không tìm thấy tài khoản.");
  for (const account of matches.slice(accountIndex * pageSize, (accountIndex + 1) * pageSize)) {
    let role = roles[account.role];
    if (accountMode && account.password_login && !account.revoked) {
      const current = document.createElement("span");
      current.textContent = role;
      role = document.createElement("div");
      role.className = "row";
      const reviewer = account.role === "reviewer";
      role.append(current, button(reviewer ? "Gỡ quyền duyệt" : "Cấp quyền duyệt", async () => {
        if (!await confirmed((reviewer ? "Gỡ" : "Cấp") + " quyền duyệt cho " + account.name + "?")) return;
        await api("accounts/role", { account_id: account.id, role: reviewer ? "user" : "reviewer" });
        await refresh("Đã đổi quyền tài khoản.");
      }));
    }
    let quota = number.format(account.quota) + " lượt/phút";
    if (!account.revoked) {
      quota = document.createElement("div");
      quota.className = "row";
      const limit = document.createElement("input");
      limit.type = "number";
      limit.min = "1";
      limit.max = "10000";
      limit.value = account.quota;
      limit.setAttribute("aria-label", "Lượt mỗi phút của " + account.name);
      limit.required = true;
      quota.append(limit, button("Lưu giới hạn", async () => {
        if (!limit.reportValidity()) return;
        await api("accounts/quota", { account_id: account.id, quota: Number(limit.value) });
        await refresh("Đã đổi giới hạn gửi.");
      }));
    }
    const lifecycle = account.revoked ? "Đã thu hồi" : button("Thu hồi", async () => {
      if (!await confirmed("Thu hồi quyền truy cập của " + account.name + "?")) return;
      await api("accounts/revoke", { account_id: account.id });
      await refresh("Đã thu hồi tài khoản.");
    });
    row(accounts, [account.name, role, quota, lifecycle]);
  }

}
function renderReports(reports, items) {
  reports.replaceChildren();
  if (!items.length) empty(reports, 4, "Không có báo cáo khớp.");
  for (const report of items) {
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
      submit.disabled = true;
      outcome.addEventListener("change", () => { submit.disabled = !outcome.value; });
      review.append(outcome, submit);
    }
    row(reports, [
      report.request_id, report.stage === "output" ? "Đầu ra" : "Đầu vào",
      reasons[report.reason] || "Khác", review,
    ]);
  }
}
function renderVersions(versions, items) {
  const data = user;
  versions.replaceChildren();
  if (!items.length) empty(versions, 4, "Không có phiên bản khớp.");
  for (const profile of items) {
    let action = "Chưa đạt điều kiện";
    if (profile.id === data.running_version && (
      !data.pending_version || data.pending_version === data.running_version
    )) action = "Đang chạy";
    else if (profile.id === data.pending_version) action = "Chờ khởi động lại";
    else if (profile.available) {
      action = button(profile.id === "checkpoint-a" ? "Về bản A" : "Chọn phiên bản", async () => {
        if (!await confirmed("Dùng " + profile.label + " ở lần khởi động tiếp theo?")) return;
        await api("versions/select", { version: profile.id });
        await refresh("Đã lưu. Phiên bản sẽ được áp dụng lần khởi động tới.");
      });
    }
    row(versions, [profile.label, formatPercent(profile.recall), formatPercent(profile.false_positive_rate), action]);
  }
}
function renderAudit(audit, items) {
  audit.replaceChildren();
  if (!items.length) empty(audit, 3, "Không có thay đổi khớp.");
  for (const item of items) {
    row(audit, [prettyTime(item.created * 1000), actions[item.action] || item.action, item.target]);
  }
}
const newest = (a, b) => b.created - a.created;
const oldest = (a, b) => a.created - b.created;
const reportTable = tablePager("admin-reports", [
  ["Chờ duyệt trước", (a, b) => Number(Boolean(a.outcome)) - Number(Boolean(b.outcome)) || newest(a, b)],
  ["Mới nhất", newest], ["Cũ nhất", oldest],
], (r) => [r.request_id, reasons[r.reason], outcomes[r.outcome] || "Chờ duyệt"].join(" "), renderReports);
const versionTable = tablePager("admin-versions", [
  ["Tên (A–Z)", (a, b) => a.label.localeCompare(b.label, "vi-VN")],
  ["Tỷ lệ bắt tấn công cao nhất", (a, b) => (b.recall ?? -1) - (a.recall ?? -1)],
], (profile) => profile.label, renderVersions);
const auditTable = tablePager("admin-audit", [["Mới nhất", newest], ["Cũ nhất", oldest]],
  (item) => [actions[item.action], item.target].join(" "), renderAudit);

function render(data) {
  byId("login-shell").hidden = true;
  shell.hidden = false;
  const isAdmin = data.role === "admin";
  for (const node of document.querySelectorAll("[data-admin]")) node.hidden = !isAdmin;
  const name = data.username || (isAdmin ? "Quản trị" : "Duyệt báo cáo");
  byId("profile-name").textContent = name;
  byId("profile-role").textContent = isAdmin ? "Quản trị viên" : "Người duyệt";
  byId("profile-avatar").textContent = name[0].toLocaleUpperCase("vi-VN");
  legacyDashboard(data.dashboard, isAdmin);
  reportTable(data.reports);
  if (!isAdmin) return;
  renderAccounts();
  const title = (id) => data.versions.find((profile) => profile.id === id)?.label || "Cấu hình máy chủ";
  byId("version-status").textContent = "Đang chạy " + title(data.running_version)
    + (data.pending_version && data.pending_version !== data.running_version
      ? ". Lần khởi động tới dùng " + title(data.pending_version) + "." : ".");
  versionTable(data.versions);
  auditTable(data.dashboard.audit);
}
async function refresh(message = "") {
  const incoming = await api("overview");
  const initial = !user;
  user = incoming;
  render(user);
  if (initial) await route();
  if (message) notify(message);
}
async function run(action, control) {
  if (busy) return;
  busy = true;
  if (control) control.disabled = true;
  try {
    await action();
  } catch (error) {
    notify(error.publicMessage || "Không kết nối được với máy chủ quản trị.");
  } finally {
    busy = false;
    if (control) control.disabled = false;
  }
}

login.addEventListener("submit", (event) => {
  event.preventDefault();
  void run(async () => {
    if (accountMode) await submitCredentials(login);
    else {
      credential = byId("admin-token").value.trim();
      byId("admin-token").value = "";
    }
    await refresh(accountMode ? "Đã đăng nhập." : "Đã kết nối.");
  }, login.querySelector("button"));
});
byId("admin-refresh").addEventListener("click", (event) => void run(async () => {
  if (!["truy-cap", "loi"].includes(lastPage)) await refresh();
  await refreshView();
}, event.currentTarget));
byId("admin-disconnect").addEventListener("click", (event) => void run(async () => {
  if (accountMode) await logoutBrowser();
  disconnect();
}, event.currentTarget));
byId("hide-issued").addEventListener("click", hideIssued);
byId("create-account").addEventListener("submit", (event) => {
  event.preventDefault();
  void run(async () => {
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

byId("admin-back").addEventListener("click", () => {
  if (lastPage === "tong-quan") location.assign("/");
  else writeHash("tong-quan", getQuery().periodHash);
});
byId("admin-nav").addEventListener("click", (event) => {
  const link = event.target.closest("[data-page]");
  if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  writeHash(link.dataset.page, getQuery().periodHash);
});
byId("open-sidebar").addEventListener("click", () => drawer(true));
byId("close-sidebar").addEventListener("click", () => drawer(false));
byId("nav-scrim").addEventListener("click", () => drawer(false));
smallScreen.addEventListener("change", () => {
  drawer(false, false);
  if (lastPage === "tong-quan" && latestDashboard) dashboard(latestDashboard);
});
sidebar.addEventListener("keydown", (event) => {
  if (smallScreen.matches && event.key === "Escape") drawer(false);
  if (smallScreen.matches && event.key === "Tab") {
    const controls = [...sidebar.querySelectorAll("a, button")].filter((item) => item.getClientRects().length);
    const [first, last] = [controls[0], controls.at(-1)];
    if (event.shiftKey && event.target === first || !event.shiftKey && event.target === last) {
      event.preventDefault();
      (event.shiftKey ? last : first)?.focus();
    }
  }
});
try { collapse(localStorage.getItem("pidefense-admin-collapsed") === "true"); } catch { collapse(false); }
byId("collapse-sidebar").addEventListener("click", () => {
  const value = !shell.classList.contains("nav-collapsed");
  collapse(value);
  try { localStorage.setItem("pidefense-admin-collapsed", String(value)); } catch { /* Storage unavailable. */ }
});
byId("auto-refresh").addEventListener("click", (event) => {
  setAuto(event.currentTarget.getAttribute("aria-pressed") !== "true");
});
byId("print-admin").addEventListener("click", () => window.print());
byId("period").addEventListener("change", (event) => {
  const value = event.currentTarget.value;
  if (value === "custom") {
    byId("custom-period").hidden = false;
    byId("date-start").focus();
  } else setPeriod(value);
});
byId("custom-period").addEventListener("submit", (event) => {
  event.preventDefault();
  const from = byId("date-start").value, to = byId("date-end").value;
  const distance = midnights(to) - midnights(from);
  if (!(distance >= 0 && distance < 31 * 86_400_000)) {
    byId("period-notice").textContent = "Chọn khoảng ngày hợp lệ, tối đa 31 ngày.";
    return;
  }
  setPeriod("custom", from, to);
});
byId("account-search").addEventListener("input", () => { accountIndex = 0; renderAccounts(); });
byId("account-sort").addEventListener("change", () => { accountIndex = 0; renderAccounts(); });
byId("account-prev").addEventListener("click", () => { accountIndex--; renderAccounts(); });
byId("account-next").addEventListener("click", () => { accountIndex++; renderAccounts(); });
window.addEventListener("hashchange", () => { if (location.hash !== "#main-admin") void route(); });
document.querySelector(".skip").addEventListener("click", (event) => {
  event.preventDefault();
  byId("main-admin").focus();
});

if (accountMode) void run(async () => {
  try { await refresh(); }
  catch (error) { if (error.status !== 401) throw error; }
}, login.querySelector("button"));

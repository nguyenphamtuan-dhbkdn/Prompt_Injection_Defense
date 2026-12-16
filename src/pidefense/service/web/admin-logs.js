import { byId, element, empty, row, number, prettyTime } from "/admin-ui.js";

const columns = {
  access: [["time", "Thời gian"], ["status", "Trạng thái"], ["method", "Phương thức"],
    ["path", "Đường dẫn"], ["username", "Người dùng"], ["ip", "IP"],
    ["latency_ms", "Độ trễ"], ["request_id", "Mã yêu cầu"]],
  error: [["time", "Thời gian"], ["level", "Mức"], ["logger", "Trình ghi log"],
    ["message", "Thông điệp"], ["username", "Người dùng"], ["request_id", "Mã yêu cầu"]],
};
const levels = { WARNING: "Cảnh báo", ERROR: "Lỗi", CRITICAL: "Nghiêm trọng" };
const errorText = {
  internal_error: "Lỗi nội bộ khi xử lý yêu cầu.",
  operations_unavailable: "Không truy cập được kho dữ liệu vận hành.",
  layer_error: "Lỗi ở một lớp xử lý của dịch vụ.",
  llm_unavailable: "Không kết nối được mô hình trò chuyện.",
  llm_timeout: "Mô hình trò chuyện xử lý quá thời gian.",
  timeout: "Yêu cầu xử lý quá thời gian.",
  invalid_backend_output: "Phản hồi từ mô hình không hợp lệ.",
  file_scan_failed: "Quét tệp thất bại.",
  python_warning: "Cảnh báo từ trình ghi log Python.",
  python_error: "Lỗi từ trình ghi log Python.",
};
const labelLevel = (value) => Object.hasOwn(levels, value) ? levels[value] : value;
const keys = {
  access: ["status", "method", "path", "username", "ip", "request_id", "q"],
  error: ["level", "logger", "username", "request_id", "q"],
};
export const logFilters = (kind, hash) => new URLSearchParams(keys[kind].flatMap((name) => {
  const value = hash.get(name)?.trim();
  return value ? [[name, value]] : [];
}));

function display(key, value) {
  if (value == null || value === "") return "—";
  if (key === "time") return prettyTime(value);
  if (key === "level") return labelLevel(value);
  if (key === "status" && value === 0) return "Đã ngắt";
  if (key === "latency_ms") return number.format(value) + " ms";
  if (key === "response_bytes") return number.format(value) + " byte";
  if (key === "message") {
    if (Object.hasOwn(errorText, value)) return errorText[value];
    if (/^http_\d{3}$/.test(value)) return "Yêu cầu kết thúc với mã HTTP " + value.slice(5) + ".";
  }
  if (key === "path" && value === "/[khong-khop]") return "Đường dẫn không khớp";
  if (key === "method" && value === "OTHER") return "Khác";
  return String(value);
}

export function logsViewer({ api, csv, getQuery, writeHash, notify }) {
  const form = byId("log-filters");
  const notice = byId("log-notice");
  const body = byId("log-body");
  const details = byId("log-detail");
  const more = byId("log-more");
  const liveButton = byId("live-log");
  let kind = "access", cursor = "", timer = null, generation = 0, busy = false;
  let active = false;
  let criteria = "";

  function detail(item) {
    const fields = byId("detail-fields");
    fields.replaceChildren();
    const list = kind === "access" ? [...columns.access, ["response_bytes", "Kích thước phản hồi"],
      ["user_agent", "Thông tin trình duyệt"]] : [...columns.error, ["exception", "Loại ngoại lệ"]];
    for (const [key, label] of list) {
      fields.append(element("dt", label), element("dd", display(key, item[key]),
        key === "request_id" || key === "path" ? "mono" : ""));
    }
    byId("trace-content").textContent = item.stack_trace || "";
    byId("detail-trace").hidden = !item.stack_trace;
    const link = byId("detail-related");
    link.hidden = !item.request_id;
    if (item.request_id) {
      const params = new URLSearchParams(getQuery().periodHash);
      params.set("request_id", item.request_id);
      link.href = "#" + (kind === "access" ? "loi" : "truy-cap") + "?" + params.toString();
    }
    if (!details.open) details.showModal();
  }
  function render(items, append) {
    if (!append) body.replaceChildren();
    for (const item of items) {
      const tone = item.status >= 500 || ["ERROR", "CRITICAL"].includes(item.level) ? "bad"
        : item.status >= 400 || item.level === "WARNING" ? "warn" : "good";
      const values = columns[kind].map(([key]) => {
        if (key === "status" || key === "level") return element("span", display(key, item[key]), "badge " + tone);
        if (key === "request_id") return element("span", display(key, item[key]), "mono");
        return display(key, item[key]);
      });
      const open = element("button", values[0], "row-link");
      open.type = "button";
      open.setAttribute("aria-label", "Xem bản ghi lúc " + values[0]);
      values[0] = open;
      const tr = row(body, values);
      tr.className = "log-row row-" + tone;
      if (kind === "error") tr.cells[3].classList.add("compact");
      tr.addEventListener("click", () => detail(item));
    }
  }
  function summaryCard(title, items, format, state) {
    const card = element("section", "", "card");
    card.append(element("h2", title));
    if (state === "partial") card.append(element("p", "Dữ liệu trong giới hạn quét.", "chart-note"));
    if (items.length) {
      const list = element("ul");
      items.forEach((item) => list.append(element("li", format(item))));
      card.append(list);
    } else card.append(element("p", state === "unavailable" ? "Không đọc được nhật ký."
      : state === "missing" ? "Chưa có tệp nhật ký." : "Chưa có dữ liệu.", "section-note"));
    return card;
  }
  function summary(data) {
    const container = byId("log-summary");
    const { counts, slow_paths, error_paths, state } = data;
    const countLabel = (item) => item.label + " · " + number.format(item.count) + " bản ghi";
    const first = summaryCard(kind === "access" ? "Mã HTTP phổ biến" : "Bản ghi theo mức",
      counts, (item) => countLabel({ ...item, label: labelLevel(item.label) }), state);
    container.replaceChildren(first);
    if (kind === "access") container.append(
      summaryCard("Đường dẫn chậm nhất", slow_paths, (item) =>
        display("path", item.label) + " · " + number.format(item.latency_ms) + " ms TB", state),
      summaryCard("Đường dẫn nhiều lỗi nhất", error_paths, (item) =>
        countLabel({ ...item, label: display("path", item.label) }), state));
  }
  function query() {
    const { range, hash } = getQuery();
    return new URLSearchParams([...range, ...logFilters(kind, hash)]);
  }
  async function refresh({ append = false, quiet = false } = {}) {
    if (!active || busy) return;
    busy = true;
    const token = generation;
    const path = "/api/admin/logs/" + kind;
    const args = query();
    if (append && cursor) args.set("cursor", cursor);
    more.disabled = true;
    if (!quiet) notice.textContent = "Đang đọc nhật ký…";
    if (!append && !quiet) byId("log-summary").replaceChildren(element("p", "Đang tính tóm tắt…", "card skeleton chart-empty"));
    const main = api(path + "?" + args).then((data) => {
      if (!active || token !== generation) return;
      if (append && !body.querySelector(".log-row")) body.replaceChildren();
      render(data.rows, append);
      cursor = data.next_cursor || "";
      more.hidden = !cursor;
      const count = body.querySelectorAll(".log-row").length;
      if (!count) empty(body, columns[kind].length, !data.exists ? "Chưa có tệp nhật ký."
        : cursor ? "Chưa thấy bản ghi khớp trong phần đã quét." : "Không có bản ghi khớp bộ lọc.");
      notice.textContent = data.scan_limit ? "Đã đạt giới hạn quét. Tải thêm để xem phần cũ hơn."
        : number.format(count) + " bản ghi đang hiển thị";
    }).catch((error) => {
      if (!active || token !== generation) return;
      notice.textContent = error.publicMessage || "Không đọc được nhật ký.";
      if (!append && !quiet) {
        body.replaceChildren();
        empty(body, columns[kind].length, "Không tải được bản ghi.");
      }
      if (error.status === 409) {
        cursor = "";
        more.hidden = true;
      }
    });
    const brief = !append && api(path + "/summary?" + args).then((data) => {
      if (active && token === generation) summary(data);
    }).catch(() => {
      if (active && token === generation) summary({ counts: [], slow_paths: [], error_paths: [], state: "unavailable" });
    });
    await Promise.all([main, brief]);
    if (token === generation) {
      busy = false;
      more.disabled = liveButton.getAttribute("aria-pressed") === "true";
    }
  }
  function live(enabled) {
    if (timer != null) clearInterval(timer);
    timer = null;
    liveButton.setAttribute("aria-pressed", String(enabled));
    liveButton.lastElementChild.textContent = enabled ? "Tạm dừng theo dõi" : "Theo dõi trực tiếp";
    more.disabled = enabled || busy;
    if (enabled) {
      if (!document.hidden && !details.open) void refresh({ quiet: true });
      timer = setInterval(() => {
        if (!document.hidden && !details.open && !body.contains(document.activeElement)) void refresh({ quiet: true });
      }, 5000);
    }
  }
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const criteria = Object.fromEntries(new FormData(form));
    writeHash(logFilters(kind, new URLSearchParams(criteria)));
  });
  byId("clear-filters").addEventListener("click", () => writeHash(new URLSearchParams()));
  more.addEventListener("click", () => { if (cursor) void refresh({ append: true }); });
  liveButton.addEventListener("click", () => live(timer === null));
  byId("export-log").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const truncated = await csv("/api/admin/logs/" + kind + "/export?" + query(), kind);
      notify(truncated ? "Đã xuất CSV trong giới hạn tải xuống hoặc quét nhật ký." : "Đã xuất CSV.");
    } catch (error) {
      notify(error.publicMessage || "Không xuất được CSV.");
    } finally {
      button.disabled = false;
    }
  });
  byId("detail-related").addEventListener("click", () => details.close());
  byId("copy-trace").addEventListener("click", async (event) => {
    const target = event.currentTarget;
    try {
      await navigator.clipboard.writeText(byId("trace-content").textContent);
      target.textContent = "Đã sao chép";
    } catch {
      target.textContent = "Không sao chép được";
    }
  });
  details.addEventListener("close", () => { byId("copy-trace").textContent = "Sao chép"; });
  return {
    show(type) {
      const next = type + "?" + getQuery().hash.toString();
      if (active && criteria === next) return refresh();
      criteria = next;
      generation += 1;
      active = true;
      busy = false;
      kind = type;
      cursor = "";
      live(false);
      if (details.open) details.close();
      const header = element("tr");
      for (const [, label] of columns[kind]) {
        const th = element("th", label);
        th.scope = "col";
        header.append(th);
      }
      byId("log-head").replaceChildren(header);
      body.replaceChildren();
      more.hidden = true;
      const hash = getQuery().hash;
      for (const input of form.elements)
        if (input.name) input.value = keys[kind].includes(input.name) ? hash.get(input.name) || "" : "";
      for (const field of form.querySelectorAll("[data-log-filter]")) {
        field.hidden = field.dataset.logFilter !== kind;
        for (const input of field.querySelectorAll("input, select")) input.disabled = field.hidden;
      }
      return refresh();
    },
    refresh,
    isLive: () => timer !== null,
    stop() {
      generation += 1;
      active = false;
      busy = false;
      live(false);
      if (details.open) details.close();
      body.replaceChildren();
      byId("log-summary").replaceChildren();
      byId("detail-fields").replaceChildren();
      byId("trace-content").textContent = "";
    },
  };
}

import { byId, element, icon, row, svg, number, percent, dayLabel, hourLabel } from "/admin-ui.js";

const cards = [
  ["chat", "Yêu cầu qua bộ lọc", "Theo quyết định cuối của tin nhắn và tệp", "guard", "wide"],
  ["status", "Mã trạng thái HTTP", "Phản hồi theo mã trạng thái", "access"],
  ["detectors", "Lượt chặn theo bộ phát hiện", "Màu cột biểu thị nguồn ngữ cảnh", "guard", "half"],
  ["sources", "Nguồn ngữ cảnh bị chặn", "Nguồn kích hoạt quyết định chặn", "guard", "half"],
  ["users", "Người dùng có nhiều lượt chặn", "Tối đa 10 định danh đã xác thực", "guard"],
  ["latency", "Độ trễ theo thời gian", "Trung vị và phân vị 95 của yêu cầu HTTP", "access"],
  ["errors", "Lỗi theo thời gian", "Bản ghi lỗi, nghiêm trọng và cảnh báo", "error"],
];
const metrics = [
  ["requests", "Yêu cầu HTTP", "activity", "access"],
  ["blocked", "Lượt bị chặn", "shield", "guard"],
  ["block_rate", "Tỷ lệ chặn", "dashboard", "guard"],
  ["active_users", "Người dùng hoạt động", "users", "access"],
  ["errors", "Lỗi hệ thống", "alert", "error"],
  ["median_ms", "Độ trễ trung vị", "clock", "access"],
  ["p95_ms", "Độ trễ p95", "clock", "access"],
];
const sources = {
  user_message: "Tin nhắn người dùng", uploaded_file: "Tệp tải lên",
  context_document: "Tài liệu ngữ cảnh", output: "Đầu ra", unknown: "Chưa rõ",
};
const detectors = {
  unknown: "Chưa rõ", output_filter: "Bộ lọc đầu ra", length_limit: "Giới hạn độ dài",
  pdf_policy: "Chính sách PDF", anomaly: "Phát hiện bất thường", ensemble: "Mô hình kết hợp",
  classifier: "Bộ phân loại", association_rule: "Luật kết hợp", classifier_review: "Bộ xét lại",
};
const narrow = matchMedia("(max-width: 899px)");
const detectorTitle = (name) => Object.hasOwn(detectors, name) ? detectors[name] : name;
const sourceTitle = (name) => Object.hasOwn(sources, name) ? sources[name] : sources.unknown;
const color = (i) => "var(--chart-" + (i % 6) + ")";
const text = (x, y, value, anchor = "middle") => {
  const node = svg("text", { x, y, "text-anchor": anchor });
  node.textContent = value;
  return node;
};
function tooltip(node, label) {
  const tip = svg("title");
  tip.textContent = label;
  node.append(tip);
}
function svgFrame(width, height) {
  return svg("svg", { viewBox: "0 0 " + width + " " + height, class: "chart-svg", "aria-hidden": true });
}
function legend(items) {
  const list = element("ul", "", "chart-legend");
  items.forEach((label, index) => {
    const li = element("li");
    li.append(element("span", "", "swatch color-" + (index % 6)), document.createTextNode(label));
    list.append(li);
  });
  return list;
}
function alternate(title, labels, rows) {
  const table = element("table", "", "sr-only");
  table.append(element("caption", title));
  const head = table.createTHead().insertRow();
  for (const label of labels) {
    const cell = element("th", label);
    cell.scope = "col";
    head.append(cell);
  }
  const body = table.createTBody();
  rows.forEach((values) => row(body, values));
  return table;
}
function axes(frame, width, max, indexLabels, count, centered = false) {
  const left = 43, right = width - 14, top = 13, bottom = 145;
  const y = (value) => bottom - value * (bottom - top) / max;
  const x = (index) => {
    if (centered) return left + (index + .5) / count * (right - left);
    return count === 1 ? (left + right) / 2 : left + index / (count - 1) * (right - left);
  };
  for (let i = 0; i <= 4; i += 1) {
    const value = max * i / 4;
    frame.append(svg("line", { x1: left, x2: right, y1: y(value), y2: y(value), class: "gridline" }),
      text(left - 7, y(value) + 4, number.format(value), "end"));
  }
  for (const [index, label] of indexLabels) frame.append(text(x(index), bottom + 19, label));
  return { x, y, height: bottom - top };
}
function series(container, title, records, keys, labels, compact, resolution) {
  const width = compact ? 340 : 650;
  const frame = svgFrame(width, 172);
  const rawMax = Math.max(0, ...records.flatMap((item) => keys.map((key) => item[key] ?? 0)));
  const step = 10 ** Math.floor(Math.log10(rawMax || 1)) / 2;
  const max = Math.max(4, Math.ceil(rawMax / (step * 4)) * step * 4);
  const interval = Math.max(1, Math.ceil(records.length / (compact ? 3 : 6)));
  const ticks = [];
  records.forEach((item, index) => {
    if (index % interval === 0) ticks.push([index, resolution === "hour"
      ? hourLabel.format(new Date(item.time)) : dayLabel.format(new Date(item.time))]);
  });
  const { x, y } = axes(frame, width, max, ticks, records.length);
  keys.forEach((key, kind) => {
    let commands = "";
    let last = false;
    records.forEach((item, index) => {
      const value = item[key];
      if (value == null) {
        last = false;
        return;
      }
      commands += (last ? " L" : " M") + x(index) + " " + y(value);
      last = true;
    });
    frame.append(svg("path", { d: commands, stroke: color(kind), fill: "none", "stroke-width": 2.4,
      "stroke-dasharray": kind === 1 ? "6 4" : "none" }));
  });
  const gap = Math.min(22, (width - 55) / Math.max(1, records.length));
  records.forEach((item, index) => {
    const values = keys.map((key) => item[key] == null ? "—" : number.format(item[key]));
    const marker = svg("rect", { x: x(index) - gap / 2, y: 10, width: gap, height: 137, fill: "transparent" });
    const label = (resolution === "hour" ? hourLabel : dayLabel).format(new Date(item.time));
    tooltip(marker, label + " · " + labels.map((name, i) => name + " " + values[i]).join(" · "));
    if (records.length <= 31) keys.forEach((key, kind) => {
      if (item[key] != null) frame.append(svg("circle", { cx: x(index), cy: y(item[key]), r: 3,
        fill: color(kind), "pointer-events": "none" }));
    });
    frame.append(marker);
  });
  container.append(frame, legend(labels), alternate(title, ["Thời điểm", ...labels],
    records.map((item) => [
      (resolution === "hour" ? hourLabel : dayLabel).format(new Date(item.time)),
      ...keys.map((key) => item[key] == null ? "—" : number.format(item[key])),
    ])));
}
function donut(container, title, data, pie = false) {
  const frame = svgFrame(300, 145);
  const total = data.reduce((sum, item) => sum + item.count, 0);
  const radius = pie ? 34 : 49;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;
  data.forEach((item, index) => {
    const arc = item.count / total * circumference;
    const segment = svg("circle", { cx: 150, cy: 71, r: radius, fill: "none",
      stroke: color(index), "stroke-width": pie ? 68 : 24, transform: "rotate(-90 150 71)",
      "stroke-dasharray": Math.max(0, arc - (data.length === 1 ? 0 : 1)) + " " + circumference,
      "stroke-dashoffset": -offset });
    tooltip(segment, item.label + " · " + number.format(item.count));
    frame.append(segment);
    offset += arc;
  });
  if (!pie) {
    const center = text(150, 75, number.format(total));
    center.classList.add("donut-total");
    frame.append(center);
  }
  container.append(frame, legend(data.map((item) => item.label + " · " + number.format(item.count))),
    alternate(title, ["Nhóm", "Số lượt"], data.map((item) => [item.label, number.format(item.count)])));
}
function stacks(container, title, records) {
  const groups = new Map();
  for (const item of records) {
    if (!groups.has(item.detector)) groups.set(item.detector, []);
    groups.get(item.detector).push(item);
  }
  const keys = [...new Set(records.map((item) => item.source))];
  const data = [...groups].map(([name, items]) => ({
    name, total: items.reduce((sum, item) => sum + item.count, 0),
    values: keys.map((key) => items.find((item) => item.source === key)?.count ?? 0),
  })).sort((a, b) => b.total - a.total).slice(0, 8);
  const width = narrow.matches ? 350 : 530;
  const frame = svgFrame(width, 172);
  const totals = data.map((item) => item.total);
  const max = Math.max(4, Math.ceil(Math.max(...totals) / 4) * 4);
  const ticks = data.map((item, i) => [i, String(i + 1)]);
  const { x, y } = axes(frame, width, max, ticks, data.length, true);
  const barWidth = Math.min(30, (width - 110) / data.length);
  data.forEach((item, index) => {
    let base = 0;
    item.values.forEach((value, i) => {
      const node = svg("rect", { x: x(index) - barWidth / 2, y: y(base + value),
        width: barWidth, height: y(base) - y(base + value), fill: color(i) });
      tooltip(node, detectorTitle(item.name) + " · " + sourceTitle(keys[i]) + " · " + number.format(value));
      frame.append(node);
      base += value;
    });
    frame.append(text(x(index), y(item.total) - 3, number.format(item.total)));
  });
  container.append(frame, legend(keys.map(sourceTitle)));
  container.append(element("p", data.map((item, i) => (i + 1) + " · " + detectorTitle(item.name)).join("  /  "), "chart-note"));
  container.append(alternate(title, ["Bộ phát hiện", ...keys.map(sourceTitle)],
    data.map((item) => [detectorTitle(item.name), ...item.values.map((v) => number.format(v))])));
}
function leaderboard(container, data) {
  const table = element("table");
  const head = table.createTHead().insertRow();
  for (const label of ["Người dùng", "Lượt chặn"]) {
    const th = element("th", label);
    th.scope = "col";
    head.append(th);
  }
  for (const item of data) row(table.tBodies[0] || table.createTBody(), [item.label, number.format(item.count)]);
  container.append(table);
}
function stateBox(container, state, emptyMessage = "Chưa có dữ liệu trong khoảng đã chọn.") {
  const messages = {
    loading: "Đang tải dữ liệu…", unavailable: "Không đọc được nguồn dữ liệu.",
    missing: "Chưa có nhật ký cho nguồn dữ liệu này.",
  };
  container.append(element("p", messages[state] || emptyMessage,
    "chart-empty" + (state === "loading" ? " skeleton" : "")));
}
function drawCard(body, key, title, state, data) {
  if (!data || ["unavailable", "missing"].includes(state)) {
    stateBox(body, state);
    return;
  }
  const { breakdown, timeseries, period } = data;
  switch (key) {
    case "chat":
    case "latency":
    case "errors": {
      const sets = {
        chat: [["allowed", "blocked"], ["Cho qua", "Bị chặn"]],
        latency: [["median_ms", "p95_ms"], ["Trung vị (ms)", "p95 (ms)"]],
        errors: [["errors", "warnings"], ["Lỗi và nghiêm trọng", "Cảnh báo"]],
      };
      const [keys, labels] = sets[key];
      if (timeseries.some((point) => keys.some((field) => point[field] > 0)))
        series(body, title, timeseries, keys, labels, key !== "chat" || narrow.matches, period.resolution);
      else stateBox(body, "empty");
      break;
    }
    case "status":
      if (breakdown.statuses.length) donut(body, title, breakdown.statuses);
      else stateBox(body, "empty");
      break;
    case "sources":
      if (breakdown.sources.length) donut(body, title, breakdown.sources.map((item) =>
        ({ ...item, label: sourceTitle(item.label) })), true);
      else stateBox(body, "empty", "Không có lượt chặn trong khoảng đã chọn.");
      break;
    case "detectors":
      if (breakdown.detectors.length) stacks(body, title, breakdown.detectors);
      else stateBox(body, "empty", "Không có lượt chặn trong khoảng đã chọn.");
      break;
    case "users":
      if (breakdown.users.length) leaderboard(body, breakdown.users);
      else stateBox(body, "empty", "Chưa có lượt chặn gắn với người dùng.");
  }
}
function metricCards(items, values, previous = {}, states = {}, container = byId("admin-metrics")) {
  container.replaceChildren();
  for (const [key, label, symbol, stream] of items) {
    const card = element("div");
    const hint = element("span", "", "metric-icon");
    hint.append(icon(symbol));
    const value = values?.[key];
    const formatter = key === "block_rate" ? percent : number;
    const unit = key.endsWith("_ms") ? " ms" : "";
    const valueDisplay = element("dd", value == null ? "—" : formatter.format(value));
    if (value != null && unit) valueDisplay.append(element("small", unit, "metric-unit"));
    let meta = values ? "Chưa có dữ liệu so sánh" : "Đang tải…";
    let className = "metric-meta";
    if (value == null && values) meta = states[stream] === "unavailable" ? "Không đọc được nhật ký" : "Chưa có dữ liệu";
    if (states[stream] === "partial") meta = "Dữ liệu trong giới hạn quét";
    if (value != null && previous[key] != null) {
      const difference = value - previous[key];
      const trend = difference > 0 ? "↑ " : difference < 0 ? "↓ " : "";
      const delta = key === "block_rate"
        ? number.format(Math.abs(difference) * 100) + " điểm %" : number.format(Math.abs(difference)) + unit;
      meta = trend + delta + " so với kỳ trước";
      if (difference !== 0 && (stream === "access" || key === "errors")) {
        const largerIsGood = ["requests", "active_users"].includes(key);
        className += (difference > 0) === largerIsGood ? " good" : " bad";
      }
    }
    card.append(element("dt", label), valueDisplay, hint, element("p", meta, className));
    container.append(card);
  }
}
export function dashboard(data, failed = false) {
  const grid = byId("chart-grid");
  grid.replaceChildren();
  metricCards(metrics, failed ? {} : data?.summary, data?.previous, failed
    ? { access: "unavailable", error: "unavailable", guard: "unavailable" } : data?.states);
  const limited = data && Object.values(data.states).includes("partial");
  byId("data-note").textContent = failed ? "Không tải được thống kê. Hãy làm mới để thử lại."
    : limited ? "Một số chỉ số chỉ bao gồm dữ liệu trong giới hạn quét."
    : data ? "Thống kê từ nhật ký còn lưu. Lượt chặn gồm tin nhắn và tệp; độ trễ tính trên yêu cầu HTTP." : "";
  for (const [key, title, description, stream, layout = ""] of cards) {
    const card = element("article", "", "card chart-card " + layout);
    const body = element("div", "", "chart-content");
    const state = failed ? "unavailable" : data?.states?.[stream] || "loading";
    const note = state === "partial" ? description + " · Dữ liệu một phần" : description;
    card.append(element("h2", title), element("p", note, "chart-note"), body);
    try {
      drawCard(body, key, title, state, data);
    } catch {
      body.replaceChildren();
      stateBox(body, "unavailable");
    }
    grid.append(card);
  }
}
export function legacyDashboard(values, admin = false) {
  byId("legacy-stats").hidden = !admin;
  if (!admin) {
    byId("chart-grid").replaceChildren();
    byId("data-note").textContent = "Thống kê vận hành Web Chat trong 24 giờ qua.";
  }
  metricCards([
    ["allowed", "Cho qua", "chat"], ["blocked", "Bị chặn", "shield"],
    ["errors", "Lỗi", "alert"], ["rate_limited", "Vượt giới hạn", "activity"],
    ["confirmed_false_positives", "Đã xác nhận chặn nhầm", "flag"], ["p95_ms", "Độ trễ p95", "clock"],
  ], values, {}, {}, byId(admin ? "legacy-metrics" : "admin-metrics"));
}

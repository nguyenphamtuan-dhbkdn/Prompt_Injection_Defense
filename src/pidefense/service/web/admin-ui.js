export const byId = (id) => document.getElementById(id);
export const number = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });
export const percent = new Intl.NumberFormat("vi-VN", { style: "percent", maximumFractionDigits: 1 });
export const timestamp = new Intl.DateTimeFormat("vi-VN", {
  day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit",
  minute: "2-digit", second: "2-digit", timeZone: "Asia/Ho_Chi_Minh",
});
export const dayLabel = new Intl.DateTimeFormat("vi-VN", {
  day: "2-digit", month: "2-digit", timeZone: "Asia/Ho_Chi_Minh",
});
export const hourLabel = new Intl.DateTimeFormat("vi-VN", {
  day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Ho_Chi_Minh",
});
export const dayKey = new Intl.DateTimeFormat("sv-SE", {
  year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Ho_Chi_Minh",
});
export const svg = (name, attributes = {}) => {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  return node;
};
const paths = {
  shield: "M12 22s7-3 7-10V5l-7-3-7 3v7c0 7 7 10 7 10z M9 12l2 2 4-5",
  dashboard: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  list: "M8 6h13 M8 12h13 M8 18h13 M3 6h1 M3 12h1 M3 18h1",
  alert: "M12 3l10 18H2z M12 9v5 M12 17v.5",
  users: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0z M22 21v-2a4 4 0 0 0-3-4 M16 3a4 4 0 0 1 0 8",
  flag: "M5 22V4c5-4 9 4 15 0v11c-6 4-10-4-15 0",
  layers: "M12 3l9 5-9 5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z M12 6v6l4 2",
  chat: "M21 11a8 8 0 0 1-8 8H4l2-4a8 8 0 1 1 15-4z",
  exit: "M9 4H4v16h5 M8 12h13 M17 8l4 4-4 4",
  sidebar: "M3 4h18v16H3z M9 4v16",
  refresh: "M20 7v5h-5 M4 17v-5h5 M5.5 7a8 8 0 0 1 13-1L20 9 M4 15l1.5 3a8 8 0 0 0 13-1",
  arrow: "M20 12H4 M10 6l-6 6 6 6",
  close: "M5 5l14 14 M19 5L5 19",
  menu: "M3 6h18 M3 12h18 M3 18h18",
  print: "M6 8V3h12v5 M6 17H3V9h18v8h-3 M6 14h12v7H6z",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0z M15 15l6 6",
  activity: "M2 12h4l3-7 5 14 3-7h5",
  download: "M12 3v12 M7 10l5 5 5-5 M4 16v5h16v-5",
};
export function icon(name) {
  const node = svg("svg", { viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true",
    fill: "none", stroke: "currentColor", "stroke-width": 1.7,
    "stroke-linecap": "round", "stroke-linejoin": "round" });
  node.append(svg("path", { d: paths[name] }));
  return node;
}
export function element(tag, value = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
}
export function row(table, values) {
  const item = table.insertRow();
  for (const value of values) {
    const cell = item.insertCell();
    if (value instanceof Node) cell.append(value);
    else cell.textContent = value ?? "—";
  }
  return item;
}
export function empty(table, columns, text) {
  const cell = table.insertRow().insertCell();
  cell.colSpan = columns;
  cell.textContent = text;
}
export function prettyTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? timestamp.format(date) : "—";
}
export function confirmed(message) {
  const dialog = byId("confirm-dialog");
  byId("confirm-message").textContent = message;
  dialog.returnValue = "cancel";
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "confirm"), { once: true });
  });
}

export function tablePager(id, options, searchable, render) {
  const body = byId(id);
  const region = body.closest(".table-scroll");
  const search = element("input");
  search.type = "search";
  search.id = id + "-search";
  const sort = element("select");
  sort.id = id + "-sort";
  options.forEach(([label], index) => sort.add(new Option(label, index)));
  const fields = element("div", "", "row form-row");
  for (const [control, title] of [[search, "Tìm trong bảng"], [sort, "Sắp xếp"]]) {
    const field = element("div");
    const label = element("label", title);
    label.htmlFor = control.id;
    field.append(label, control);
    fields.append(field);
  }
  region.before(fields);
  const pager = element("div", "", "pagination");
  const previous = element("button", "Trang trước", "secondary");
  const next = element("button", "Trang sau", "secondary");
  previous.type = next.type = "button";
  const message = element("span");
  message.setAttribute("role", "status");
  pager.append(previous, message, next);
  region.after(pager);
  let data;
  let index = 0;
  function draw() {
    if (!data) return;
    const query = search.value.trim().toLocaleLowerCase("vi-VN");
    const filtered = data.filter((item) => searchable(item).toLocaleLowerCase("vi-VN").includes(query));
    filtered.sort(options[Number(sort.value)][1]);
    const pageSize = 15;
    const count = Math.max(1, Math.ceil(filtered.length / pageSize));
    index = Math.min(index, count - 1);
    previous.disabled = index === 0;
    next.disabled = index + 1 === count;
    pager.hidden = count === 1;
    message.textContent = "Trang " + number.format(index + 1) + " / " + number.format(count);
    render(body, filtered.slice(index * pageSize, (index + 1) * pageSize));
  }
  function reset() { index = 0; draw(); }
  search.addEventListener("input", reset);
  sort.addEventListener("change", reset);
  previous.addEventListener("click", () => { index--; draw(); });
  next.addEventListener("click", () => { index++; draw(); });
  return (items) => {
    data = items;
    draw();
  };
}

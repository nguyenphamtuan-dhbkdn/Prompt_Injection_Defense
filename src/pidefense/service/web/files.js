const labels = {
  scanning: "Đang quét…", clean: "Đã quét, an toàn", blocked: "Bị chặn", error: "Lỗi",
};
const errors = {
  file_size: "Tệp vượt quá dung lượng cho phép.",
  file_format: "Định dạng tệp chưa được hỗ trợ.",
  file_multipart: "Không đọc được yêu cầu tải tệp.",
  file_binary: "Tệp có nội dung nhị phân. Hãy chọn tệp văn bản hoặc PDF.",
  file_encoding: "Không đọc được mã hóa văn bản. Hãy lưu tệp dưới dạng UTF-8.",
  file_empty: "Tệp không có văn bản để quét.",
  file_pages: "PDF vượt quá số trang cho phép.",
  file_chars: "Tệp vượt quá giới hạn văn bản trích xuất.",
  pdf_magic: "Nội dung tệp không khớp với định dạng PDF.",
  pdf_encrypted: "Tệp PDF được mã hóa. Hãy tải lên bản không có mật khẩu.",
  pdf_no_text: "Không trích xuất được văn bản; hệ thống chưa hỗ trợ OCR.",
  pdf_invalid: "Tệp PDF bị hỏng hoặc không đọc được.",
  pdf_isolation: "Máy chủ chưa khởi động được môi trường đọc PDF.",
  pdf_worker: "Tiến trình đọc PDF dừng trước khi hoàn tất.",
  pdf_memory: "PDF vượt quá giới hạn bộ nhớ xử lý.",
  pdf_timeout: "Hết thời gian trích xuất PDF.",
  scan_timeout: "Hết thời gian quét nội dung.",
  body_timeout: "Hết thời gian tải tệp lên.",
  file_user_limit: "Bạn đã đạt giới hạn số tệp. Hãy xóa một tệp hoặc thử lại sau.",
  file_message_limit: "Tin nhắn đã đạt giới hạn số tệp đính kèm.",
  file_capacity: "Máy chủ đã đạt giới hạn số tệp. Hãy thử lại sau.",
  file_busy: "Máy chủ đang quét các tệp khác. Hãy thử lại.",
  file_rate_limit: "Bạn tải lên quá nhanh. Hãy thử lại sau.",
  file_unavailable: "Tệp đã hết hạn hoặc không còn khả dụng. Hãy tải lại hoặc xóa tệp.",
  file_blocked: "Tệp đính kèm đã bị chặn. Hãy xóa tệp và gửi lại.",
};
const pdfFlags = { pdf_javascript: "PDF chứa JavaScript", pdf_embedded_file: "PDF có tệp nhúng" };
const locations = {
  filename: "Tên tệp", metadata: "Thông tin PDF", form: "Biểu mẫu PDF",
  outline: "Dấu trang PDF", annotation: "Chú thích PDF",
};
const sizeFormat = new Intl.NumberFormat("vi", { maximumFractionDigits: 1 });
const scoreFormat = new Intl.NumberFormat("vi", { style: "percent", maximumFractionDigits: 0 });

function fileError(code) {
  return errors[code] || "Không quét được tệp. Hãy thử lại.";
}

function sizeLabel(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  const unit = bytes < 1024 ** 2 ? 1024 : 1024 ** 2;
  return `${sizeFormat.format(bytes / unit)} ${unit === 1024 ? "KB" : "MB"}`;
}

function locationLabel(place) {
  if (!place) return "";
  if (place.source === "page_boundary") return `Giữa trang ${place.page} và ${place.page + 1}`;
  if (place.page) return place.source === "annotation" ? `Chú thích trang ${place.page}` : `Trang ${place.page}`;
  return locations[place.source] || `Đoạn ${place.chunk}`;
}

function selectionError(file, options) {
  if (file.size > options.max_bytes) return "file_size";
  const ext = file.name.normalize("NFKC").split(".").at(-1).toLowerCase();
  return options.formats.includes(ext) ? "" : "file_format";
}

export function fileControls({ byId, node, icon, button, state, showNotice, onChange, onUnauthorized,
  addReportAction, refreshReporting }) {
  const picker = byId("file-picker");
  const attach = byId("attach-file");
  const list = byId("file-chips");
  const drop = byId("file-drop");
  const panel = drop.parentElement;
  let depth = 0;

  async function call(method, owner, path, body) {
    const headers = { "X-PI-Defense-Request": "web" };
    if (owner.credential) headers.Authorization = `Bearer ${owner.credential}`;
    const response = await fetch(path, {
      method, headers, body, cache: "no-store", redirect: "error", credentials: "same-origin",
      signal: AbortSignal.timeout(method === "POST" ? owner.uploads.timeout_seconds * 1000 + 5000 : 5000),
    });
    const data = (response.headers.get("content-type") || "").includes("application/json")
      ? await response.json() : null;
    return { status: response.status, data };
  }

  function release(owner, key) {
    if (/^[a-f0-9]{32}$/.test(key || "")) void call("DELETE", owner, `/api/files/${key}`).catch(() => {});
  }

  function remove(chat, owner, item, focus = false) {
    chat.attachments = chat.attachments.filter((file) => file !== item);
    release(owner, item.fileId);
    if (state().chat === chat) {
      render();
      onChange();
      if (focus) attach.focus();
    }
  }

  async function upload(chat, owner, item) {
    const localError = selectionError(item.file, owner.uploads);
    if (localError) {
      Object.assign(item, { status: "error", error: localError });
      changed(chat, item);
      return;
    }
    Object.assign(item, { status: "scanning", error: "", fileId: "" });
    changed(chat, item);
    const body = new FormData();
    body.append("file", item.file);
    try {
      const { status, data } = await call("POST", owner, "/api/files", body);
      if (!chat.attachments.includes(item) || state().owner !== owner) {
        release(owner, data?.file_id);
        return;
      }
      if (status === 401) { onUnauthorized(); return; }
      const fileId = /^[a-f0-9]{32}$/.test(data?.file_id || "") ? data.file_id : "";
      const statusLabel = ["clean", "blocked"].includes(data?.status) && fileId ? data.status : "error";
      Object.assign(item, {
        fileId, status: statusLabel, name: data?.name || item.name, error: data?.error,
        requestId: data?.request_id, reportable: data?.reportable === true,
        reason: data?.reason, score: data?.trigger_score, location: data?.location,
        warnings: Array.isArray(data?.warnings) ? data.warnings : [],
      });
      if (item.status === "blocked") {
        item.file = null;
        void refreshReporting();
      }
    } catch (error) {
      Object.assign(item, {
        status: "error",
        detail: error?.name === "TimeoutError" ? "Hết thời gian chờ tải và quét tệp." : "",
      });
    }
    changed(chat, item);
  }

  function changed(chat, item) {
    if (state().chat !== chat || !chat.attachments.includes(item)) return;
    byId("file-status").textContent = `${item.name} · ${labels[item.status]}`;
    render();
    onChange();
  }

  function take(files) {
    const { chat, owner, locked } = state();
    const options = owner?.uploads;
    if (!options || !chat || locked) return;
    let full = false;
    for (const file of files) {
      if (chat.attachments.length >= options.max_per_message) { full = true; break; }
      const name = (file.name.normalize("NFKC").split(/[\\/]/u).at(-1) || "tệp")
        .replace(/[\p{Cc}\p{Cf}]/gu, "").slice(0, 165);
      const item = { file, name, size: file.size, status: "scanning", detail: "" };
      chat.attachments.push(item);
      void upload(chat, owner, item);
    }
    if (full) showNotice(fileError("file_message_limit"));
  }

  function chip(item, chat, owner) {
    const box = node("div", `file-card file-${item.status}`);
    const row = node("div", "file-chip");
    row.append(icon(/\.pdf$/iu.test(item.name) ? "pdf" : "file"));
    const identity = node("div", "file-identity");
    const name = node("strong", "file-name", item.name);
    name.title = item.name;
    identity.append(name, node("span", "file-size", sizeLabel(item.size)));
    row.append(identity);
    const status = node("span", "file-state");
    if (item.status === "scanning") status.append(node("span", "file-spinner"));
    if (item.status === "clean") status.append(icon("shield-check"));
    if (item.status === "blocked") status.append(icon("shield"));
    status.append(document.createTextNode(labels[item.status]));
    row.append(status, button("Xóa tệp đính kèm", "icon-button file-remove",
      () => remove(chat, owner, item, true), "close", true));
    box.append(row);
    if (item.status === "blocked") {
      const detail = node("div", "file-detail");
      const title = item.reason === "suspected_injection" ? "phát hiện nội dung nghi là prompt injection"
        : pdfFlags[item.reason] || "tệp không đạt chính sách kiểm tra";
      detail.append(node("strong", null, `Tệp bị chặn bởi PI-Defense: ${title}`));
      const facts = [locationLabel(item.location)];
      if (Number.isFinite(item.score)) facts.push(`Điểm nghi ngờ ${scoreFormat.format(item.score)}`);
      if (facts.some(Boolean)) detail.append(node("p", null, facts.filter(Boolean).join(" · ")));
      detail.append(node("p", null, "Hãy kiểm tra và loại bỏ phần nội dung đáng ngờ rồi tải lại."));
      const actions = node("div", "row report-actions");
      addReportAction(actions, item, chat, true);
      if (actions.childElementCount) detail.append(actions);
      box.append(detail);
    } else if (item.status === "error") {
      const detail = node("div", "file-detail file-error-detail");
      detail.append(node("span", null, item.detail || fileError(item.error)));
      detail.append(button("Thử lại", "link-button", () => {
        attach.focus();
        item.detail = "";
        void upload(chat, owner, item);
      }, "retry"));
      box.append(detail);
    } else if (item.warnings?.length) {
      box.append(node("p", "file-detail", item.warnings.map((code) => pdfFlags[code]).filter(Boolean).join(" · ")));
    }
    return box;
  }

  function render() {
    const { chat, owner } = state();
    list.replaceChildren(...(chat?.attachments || []).map((item) => chip(item, chat, owner)));
    list.hidden = !list.childElementCount;
  }

  function sync() {
    const { owner, locked } = state();
    attach.hidden = !owner?.uploads;
    attach.disabled = !owner?.uploads || locked;
    picker.accept = owner?.uploads?.formats.map((ext) => "." + ext).join(",") || "";
    if (attach.disabled) { drop.hidden = true; depth = 0; }
    for (const action of list.querySelectorAll("button")) action.disabled = locked;
  }

  attach.addEventListener("click", () => picker.click());
  picker.addEventListener("change", () => { take(picker.files); picker.value = ""; });
  const fileDrag = (event) => event.dataTransfer?.types.includes("Files");
  panel.addEventListener("dragenter", (event) => {
    if (!fileDrag(event)) return;
    event.preventDefault();
    if (!attach.disabled) { depth += 1; drop.hidden = false; }
  });
  panel.addEventListener("dragover", (event) => {
    if (!fileDrag(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = attach.disabled ? "none" : "copy";
  });
  panel.addEventListener("dragleave", (event) => {
    if (fileDrag(event) && --depth <= 0) { depth = 0; drop.hidden = true; }
  });
  panel.addEventListener("drop", (event) => {
    if (!fileDrag(event)) return;
    event.preventDefault();
    drop.hidden = true;
    depth = 0;
    take(event.dataTransfer.files);
  });
  panel.addEventListener("paste", (event) => {
    if (attach.disabled || !event.clipboardData?.files.length) return;
    event.preventDefault();
    take(event.clipboardData.files);
  });
  return { render, sync, remove, changed, error: fileError };
}

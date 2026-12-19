import { byId, confirmed, element, empty, number, prettyTime, row } from "/admin-ui.js";

const outcomes = { false_positive: "Chặn nhầm", correct_block: "Chặn đúng", inconclusive: "Chưa đủ thông tin" };
const reasons = { ordinary_question: "Câu hỏi bình thường", quoted_material: "Nội dung trích dẫn", other: "Lý do khác" };
const stages = { input: "Đầu vào", output: "Đầu ra", file: "Tệp đính kèm" };
const detectors = { classifier: "Bộ phân loại", classifier_review: "Bộ phân loại đối soát",
  anomaly: "Phát hiện bất thường", ensemble: "Kết hợp bộ phân loại và phát hiện bất thường",
  rule: "Luật", pdf_policy: "Chính sách PDF", output_filter: "Bộ lọc đầu ra", length_limit: "Giới hạn độ dài" };
const modes = { classifier_only: "Bộ phân loại", anomaly_only: "Phát hiện bất thường", ensemble: "Kết hợp" };
const sources = { user_message: "Tin nhắn", uploaded_file: "Tệp đính kèm", context_document: "Tài liệu ngữ cảnh" };
const date = (value) => value ? prettyTime(value * 1000) : "—";
const formatted = (value) => Number.isFinite(value) ? number.format(value) : "—";

function outcomeOptions(select) {
  select.replaceChildren(new Option("Chọn kết quả", ""),
    ...Object.entries(outcomes).map(([value, label]) => new Option(label, value)));
}

function facts(id, pairs) {
  byId(id).replaceChildren(...pairs.flatMap(([label, value]) => [
    element("dt", label), element("dd", value ?? "—"),
  ]));
}

export function adminReports({ api, notify, refresh, exportReports, adminName }) {
  const list = byId("admin-reports");
  const toggle = byId("report-toggle");
  const dialog = byId("report-detail");
  const detailStatus = byId("report-detail-status");
  const reviewForm = byId("report-review-form");
  let queue = [];
  let page = 1;
  let pages = 1;
  let setting = null;
  let origin = null;
  let detail = null;
  let index = -1;
  let loading = false;
  let mutating = false;
  let listRequest = 0;
  let detailRequest = 0;
  const exportDialog = byId("report-export");
  const exportForm = byId("report-export-form");
  const exportStatus = byId("report-export-status");
  const exportButton = byId("report-export-submit");
  const exportKind = byId("export-kind");
  let exportJob = null;

  const showExportOptions = () => {
    byId("export-training-options").hidden = exportKind.value !== "training";
  };
  byId("report-export-open").addEventListener("click", () => {
    exportForm.reset();
    exportStatus.textContent = "";
    showExportOptions();
    exportDialog.showModal();
  });
  byId("report-export-close").addEventListener("click", () => exportDialog.close());
  exportDialog.addEventListener("close", () => {
    if (!exportDialog.open) exportJob?.abort();
  });
  exportKind.addEventListener("change", showExportOptions);
  exportForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (exportJob) return;
    const timestamp = (id) => {
      const day = byId(id).value;
      return day ? Date.parse(day + "T00:00:00+07:00") / 1000 : null;
    };
    const start = timestamp("export-start");
    const last = timestamp("export-end");
    if (start !== null && last !== null && start > last) {
      exportStatus.textContent = "Ngày bắt đầu phải trước hoặc bằng ngày kết thúc.";
      return;
    }
    const kind = exportKind.value;
    const job = new AbortController();
    exportJob = job;
    exportButton.disabled = true;
    exportStatus.textContent = "Đang tạo tệp xuất…";
    try {
      await exportReports({
        kind, format: kind === "training" ? byId("export-format").value : "csv",
        start, end: last === null ? null : last + 86400, stage: byId("export-stage").value,
        language: byId("export-language").value,
        recheck: kind === "training" && byId("export-recheck").checked,
      }, job.signal);
      if (exportDialog.open) exportStatus.textContent = "Đã tạo tệp ZIP. Kiểm tra mục tải xuống của trình duyệt.";
    } catch (error) {
      if (!job.signal.aborted) exportStatus.textContent = error.publicMessage || "Tải tệp thất bại.";
    } finally {
      exportJob = null;
      exportButton.disabled = false;
    }
  });

  function badge(count) {
    const item = byId("report-badge");
    item.hidden = !count;
    item.textContent = count ? String(count) : "";
    item.setAttribute("aria-label", `${count || 0} báo cáo chưa duyệt`);
  }

  function drawSetting(next) {
    setting = next;
    toggle.checked = next.enabled;
    toggle.disabled = false;
    const state = next.enabled ? "Đang bật." : "Chức năng báo cáo đang tắt.";
    byId("report-setting-meta").textContent = next.changed
      ? `${state} ${adminName(next.actor)} cập nhật lúc ${date(next.changed)}.` : state;
  }

  function choice(report) {
    if (report.outcome) return outcomes[report.outcome] || "Đã duyệt";
    const form = element("form", "", "row inline-review");
    const select = element("select");
    select.setAttribute("aria-label", "Kết quả duyệt cho " + report.request_id);
    select.required = true;
    outcomeOptions(select);
    const save = element("button", "Lưu", "secondary");
    form.append(select, save);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (save.disabled) return;
      save.disabled = true;
      try {
        await api("reports/review", { request_id: report.request_id, outcome: select.value });
        await load();
        focusRow(report.request_id);
        void refresh().catch(() => {});
        notify("Đã lưu kết quả duyệt.");
      } catch (error) {
        notify(error.publicMessage || "Không lưu được kết quả duyệt.");
      } finally {
        save.disabled = false;
      }
    });
    return form;
  }

  function drawRows() {
    list.replaceChildren();
    if (!queue.length) {
      empty(list, 6, "Chưa có báo cáo nào" + (setting.enabled ? "." : ". Chức năng báo cáo đang tắt."));
    }
    queue.forEach((report, position) => {
      const item = row(list, [report.request_id, date(report.created), stages[report.stage],
        reasons[report.reason] || "Lý do khác", report.outcome ? "Đã duyệt" : "Chưa duyệt", choice(report)]);
      item.tabIndex = 0;
      item.dataset.request = report.request_id;
      item.setAttribute("aria-label", "Mở chi tiết báo cáo " + report.request_id);
      item.setAttribute("aria-haspopup", "dialog");
      item.addEventListener("click", (event) => {
        if (!event.target.closest(".inline-review")) void open(position);
      });
      item.addEventListener("keydown", (event) => {
        if (event.target === item && ["Enter", " "].includes(event.key)) {
          event.preventDefault();
          void open(position);
        }
      });
    });
    byId("report-page-prev").disabled = page <= 1;
    byId("report-page-next").disabled = page >= pages;
    byId("report-page-status").textContent = `Trang ${page} / ${pages}`;
  }

  async function load(nextPage = page) {
    const requestId = ++listRequest;
    const query = new URLSearchParams({ page: nextPage, q: byId("report-search").value.trim(),
      state: byId("report-state").value, stage: byId("report-stage").value });
    byId("report-loading").hidden = false;
    byId("report-region").hidden = true;
    byId("report-pagination").hidden = true;
    const errorArea = byId("report-list-error");
    errorArea.textContent = "";
    try {
      const result = await api("reports?" + query);
      if (requestId !== listRequest) return false;
      queue = result.reports;
      page = result.page;
      pages = Math.max(1, Math.ceil(result.total / result.page_size));
      drawSetting(result.setting);
      badge(result.pending);
      drawRows();
      byId("report-region").hidden = false;
      byId("report-pagination").hidden = pages <= 1;
      return true;
    } catch (error) {
      if (requestId === listRequest) errorArea.textContent = error.publicMessage || "Không tải được danh sách báo cáo.";
      return false;
    } finally {
      if (requestId === listRequest) byId("report-loading").hidden = true;
    }
  }

  function focusRow(key) {
    const item = [...list.rows].find((entry) => entry.dataset.request === key);
    (item || byId("report-search")).focus({ preventScroll: true });
  }

  function drawDetail(report) {
    const decision = report.details;
    byId("report-prompt").textContent = report.prompt || "Nội dung không còn được lưu hoặc không có văn bản trích xuất.";
    byId("report-copy").disabled = !report.prompt;
    byId("report-purge").disabled = report.prompt === null && !report.note && !report.review_note;
    const factsList = [["Mã yêu cầu", report.request_id], ["Thời điểm chặn", date(report.blocked_at)],
      ["Giai đoạn", stages[report.stage]], ["Bộ phát hiện", detectors[decision.detector]],
      ["Điểm số", formatted(decision.score)], ["Ngưỡng", formatted(decision.threshold)],
      ["Chế độ", modes[decision.mode]], ["Nguồn ngữ cảnh", sources[decision.source]],
      ["Độ dài (ký tự)", formatted(decision.length)]];
    if (decision.rule) factsList.push(["Mã luật khớp", decision.rule]);
    facts("report-block-facts", factsList);
    facts("report-submission-facts", [["Lý do", reasons[report.reason]], ["Ghi chú", report.note || "—"],
      ["Thời điểm gửi", date(report.created)], ["Người báo cáo", report.reporter]]);
    facts("report-review-facts", [["Trạng thái", report.outcome ? "Đã duyệt" : "Chưa duyệt"],
      ["Kết quả", outcomes[report.outcome]], ["Người duyệt", report.reviewed_by ? adminName(report.reviewed_by) : "—"],
      ["Thời điểm duyệt", date(report.reviewed)], ["Ghi chú quản trị", report.review_note || "—"]]);
    reviewForm.hidden = Boolean(report.outcome);
    reviewForm.reset();
    byId("report-detail-content").hidden = false;
  }

  function detailNav() {
    const locked = loading || mutating;
    byId("report-detail-prev").disabled = locked || (index <= 0 && page <= 1);
    byId("report-detail-next").disabled = locked || (index >= queue.length - 1 && page >= pages);
  }

  async function open(position) {
    const selected = queue[position];
    if (!selected) return;
    index = position;
    const requestId = ++detailRequest;
    if (!dialog.open) {
      origin = { page, key: selected.request_id };
      dialog.showModal();
    }
    byId("report-detail-title").focus({ preventScroll: true });
    dialog.scrollTop = 0;
    detail = null;
    loading = true;
    detailNav();
    byId("report-detail-content").hidden = true;
    byId("report-prompt").textContent = "";
    detailStatus.textContent = "";
    byId("report-detail-loading").hidden = false;
    try {
      const report = await api("reports/" + encodeURIComponent(selected.request_id));
      if (requestId !== detailRequest || !dialog.open) return;
      detail = report;
      drawDetail(report);
    } catch (error) {
      if (requestId === detailRequest) detailStatus.textContent = error.publicMessage || "Không tải được chi tiết báo cáo.";
    } finally {
      if (requestId === detailRequest) {
        loading = false;
        byId("report-detail-loading").hidden = true;
        detailNav();
      }
    }
  }

  async function move(direction) {
    const next = index + direction;
    if (next >= 0 && next < queue.length) { await open(next); return; }
    loading = true;
    detailNav();
    if (await load(page + direction) && dialog.open) await open(direction > 0 ? 0 : queue.length - 1);
    loading = false;
    detailNav();
  }

  async function mutate(button, action) {
    if (mutating) return;
    mutating = true;
    button.disabled = true;
    detailNav();
    try {
      await action();
    } catch (error) {
      if (dialog.open) detailStatus.textContent = error.publicMessage || "Không thực hiện được thao tác.";
      else notify(error.publicMessage || "Không thực hiện được thao tác.");
    } finally {
      mutating = false;
      button.disabled = false;
      if (button.id === "report-purge" && detail) {
        button.disabled = detail.prompt === null && !detail.note && !detail.review_note;
      }
      detailNav();
    }
  }

  outcomeOptions(byId("report-outcome"));
  byId("report-filters").addEventListener("submit", (event) => { event.preventDefault(); void load(1); });
  for (const id of ["report-state", "report-stage"]) byId(id).addEventListener("change", () => void load(1));
  byId("report-page-prev").addEventListener("click", () => void load(page - 1));
  byId("report-page-next").addEventListener("click", () => void load(page + 1));
  byId("report-detail-prev").addEventListener("click", () => void move(-1));
  byId("report-detail-next").addEventListener("click", () => void move(1));
  toggle.addEventListener("change", () => {
    const enabled = toggle.checked;
    toggle.checked = setting.enabled;
    void mutate(toggle, async () => {
      if (!await confirmed(enabled ? "Bật báo cáo chặn nhầm cho người dùng?"
        : "Tắt nhận báo cáo mới và xóa nội dung đang giữ tạm?")) return;
      drawSetting(await api("reports/settings", { enabled }));
      await load();
      void refresh().catch(() => {});
      notify(enabled ? "Đã bật báo cáo chặn nhầm." : "Đã tắt nhận báo cáo mới.");
      toggle.focus();
    });
  });

  byId("report-copy").addEventListener("click", async () => {
    if (!detail?.prompt) return;
    try {
      await navigator.clipboard.writeText(detail.prompt);
      detailStatus.textContent = "Đã sao chép nội dung.";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(byId("report-prompt"));
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      detailStatus.textContent = "Đã chọn nội dung. Dùng phím tắt sao chép của thiết bị.";
    }
  });
  byId("report-purge").addEventListener("click", (event) => void mutate(event.currentTarget, async () => {
    const selected = detail;
    if (!selected || !await confirmed("Xóa nội dung và ghi chú của báo cáo này? Kết quả duyệt vẫn được giữ.")) return;
    await api("reports/purge", { request_id: selected.request_id });
    if (dialog.open && detail === selected) {
      Object.assign(selected, { prompt: null, note: null, review_note: null });
      drawDetail(selected);
      detailStatus.textContent = "Đã xóa nội dung báo cáo.";
    }
    void refresh().catch(() => {});
  }));
  reviewForm.addEventListener("submit", (event) => {
    event.preventDefault();
    void mutate(reviewForm.querySelector("button"), async () => {
      const selected = detail;
      if (!selected) return;
      await api("reports/review", { request_id: selected.request_id,
        outcome: byId("report-outcome").value, note: byId("report-admin-note").value });
      await load();
      const position = queue.findIndex((report) => report.request_id === selected.request_id);
      if (dialog.open && detail === selected) {
        if (position < 0) dialog.close();
        else { await open(position); detailStatus.textContent = "Đã lưu kết quả duyệt."; }
      }
      void refresh().catch(() => {});
    });
  });
  dialog.addEventListener("close", async () => {
    detailRequest++;
    loading = false;
    detail = null;
    byId("report-prompt").textContent = "";
    byId("report-submission-facts").replaceChildren();
    byId("report-review-facts").replaceChildren();
    reviewForm.reset();
    const target = origin;
    origin = null;
    if (target && !byId("view-bao-cao").hidden) {
      if (page !== target.page) await load(target.page);
      if (!dialog.open) focusRow(target.key);
    }
  });

  return { load, badge, reset() {
    listRequest++;
    origin = null;
    if (dialog.open) dialog.close();
    if (exportDialog.open) exportDialog.close();
    exportJob?.abort();
    badge(0);
    page = 1;
    queue = [];
    setting = null;
    toggle.disabled = true;
    toggle.checked = false;
    byId("report-filters").reset();
  } };
}

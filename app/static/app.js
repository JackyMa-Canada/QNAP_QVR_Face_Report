/* QVR Face Report dashboard */
(() => {
  "use strict";

  const I18N = {
    zh: {
      noDataTitle: "呢個篩選條件冇到訪記錄", noDataBody: "試下改日期範圍、camera 或者訪客類型。", resetFilters: "清除篩選", settings: "設定",
      report: "報告", live: "即時數據", reportPdf: "下載月報 PDF",
      unidentified: (n) => `⚠ 有 ${n.toLocaleString()} 次偵測冇穩定身份（QVR 冇提供陌生人編號），未計入到訪同人數。`,
      missingData: (r, c, d) => `⚠ 以下日子缺資料（冇收到數據，唔係零到訪）：${r}。數據涵蓋 ${c}/${d} 日。`,
      zeroRun: (a, b, n) => `⚠ ${a} 至 ${b} 連續 ${n} 日有收到數據但完全冇偵測。如果呢段時間有營業，請確認 camera 是否正常。`,
      noDataDay: "缺資料",
      frozen: " · 已鎖定（原始記錄已按保留期刪除）",
      reportLabel: (p) => `${p.slice(0, 4)} 年 ${Number(p.slice(5, 7))} 月月報`,
      reportStatus: (r) => `月報：${r.start} 至 ${r.end} · 產生於 ${r.created_at.slice(0, 16)}` +
        (partial(r) ? ` · 數據由 ${r.data_from.slice(0, 10)} 開始` : ""),
      upload: "上載 CSV", exportCsv: "匯出 CSV", exportPdf: "匯出 PDF", sync: "立即同步",
      from: "開始日期", to: "結束日期", last7: "最近 7 日", last30: "最近 30 日", all: "全部",
      camera: "Camera", allCameras: "全部 camera", visitorType: "訪客類型", allVisitors: "全部",
      registered: "已登記", unregistered: "陌生人",
      emptyTitle: "未有數據",
      emptyBody: "設定好 QVR Face API 之後會自動同步；亦可以將 QVR Face 匯出嘅 CSV 放入 NAS 嘅 inbox 資料夾，或者撳右上角「上載 CSV」。",
      kTotal: "已識別到訪", kUnique: "不重複人數", kGender: "男 / 女", kAge: "平均年齡", kPeak: "高峰時段", kUnreg: "陌生人比例",
      cGender: "男女比例", cAge: "年齡分佈", cHour: "每小時人流", cDaily: "每日到訪趨勢", cHeat: "星期 × 時段熱圖",
      cType: "已登記 vs 陌生人", cEmotion: "表情", cCamera: "各 camera 到訪",
      male: "男", female: "女", unknown: "未知", visits: "到訪次數", total: "合計",
      days: ["一", "二", "三", "四", "五", "六", "日"], dayPrefix: "星期",
      status: (s) => `數據：${s.first ? s.first.slice(0, 10) : "–"} 至 ${s.last ? s.last.slice(0, 10) : "–"} · ${s.detections.toLocaleString()} 次偵測`,
      apiOk: (t) => ` · API 上次同步 ${t}`, apiErr: " · ⚠ API 同步失敗",
      footnote: (w) => `「到訪」= 同一個人喺同一個 ${w} 分鐘時段內出現，只計一次。性別取該次到訪最常見嘅判斷，年齡取平均值。年齡同性別係 AI 估計。`,
      uploaded: (n, m) => `已匯入 ${n} 個檔案，新增 ${m} 條記錄`, uploadFail: "上載失敗：",
      synced: (r) => `同步完成：新增 ${r.rows_new} 條記錄`, syncFail: "同步失敗：", loading: "載入中…",
      hour: (h) => `${h}:00`,
    },
    en: {
      noDataTitle: "No visits match these filters", noDataBody: "Try a different date range, camera or visitor type.", resetFilters: "Clear filters", settings: "Settings",
      report: "Report", live: "Live data", reportPdf: "Download report PDF",
      unidentified: (n) => `⚠ ${n.toLocaleString()} detections have no stable identity (QVR gave no stranger number) and are not counted as visits or visitors.`,
      missingData: (r, c, d) => `⚠ No data for: ${r} (nothing arrived; not zero visits). Data covers ${c}/${d} days.`,
      zeroRun: (a, b, n) => `⚠ ${a} to ${b}: ${n} days with data but no detections at all. If open during this time, please check the camera.`,
      noDataDay: "no data",
      frozen: " · locked (raw records deleted by retention)",
      reportLabel: (p) => `${new Date(Number(p.slice(0, 4)), Number(p.slice(5, 7)) - 1, 1).toLocaleString("en", { month: "long", year: "numeric" })} report`,
      reportStatus: (r) => `Monthly report: ${r.start} to ${r.end} · created ${r.created_at.slice(0, 16)}` +
        (partial(r) ? ` · data starts ${r.data_from.slice(0, 10)}` : ""),
      upload: "Upload CSV", exportCsv: "Export CSV", exportPdf: "Export PDF", sync: "Sync now",
      from: "From", to: "To", last7: "Last 7 days", last30: "Last 30 days", all: "All",
      camera: "Camera", allCameras: "All cameras", visitorType: "Visitor type", allVisitors: "All",
      registered: "Registered", unregistered: "Unregistered",
      emptyTitle: "No data yet",
      emptyBody: "Once the QVR Face API is set up, data syncs automatically. You can also drop QVR Face CSV exports into the NAS inbox folder or click “Upload CSV”.",
      kTotal: "Identified visits", kUnique: "Unique visitors", kGender: "Male / Female", kAge: "Average age", kPeak: "Peak hour", kUnreg: "Unregistered",
      cGender: "Gender", cAge: "Age groups", cHour: "Visits by hour", cDaily: "Daily visits", cHeat: "Weekday × hour",
      cType: "Registered vs unregistered", cEmotion: "Emotion", cCamera: "Visits by camera",
      male: "Male", female: "Female", unknown: "Unknown", visits: "Visits", total: "Total",
      days: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], dayPrefix: "",
      status: (s) => `Data: ${s.first ? s.first.slice(0, 10) : "–"} to ${s.last ? s.last.slice(0, 10) : "–"} · ${s.detections.toLocaleString()} detections`,
      apiOk: (t) => ` · API last sync ${t}`, apiErr: " · ⚠ API sync failed",
      footnote: (w) => `A “visit” counts one person once per ${w}-minute slot. Gender is the most common estimate in the visit; age is the average. Age and gender are AI estimates.`,
      uploaded: (n, m) => `Imported ${n} file(s), ${m} new records`, uploadFail: "Upload failed: ",
      synced: (r) => `Sync done: ${r.rows_new} new records`, syncFail: "Sync failed: ", loading: "Loading…",
      hour: (h) => `${h}:00`,
    },
  };

  // a report whose data starts 3+ days into the month (e.g. installed mid-month)
  const partial = (r) => r.data_from && (new Date(r.data_from.slice(0, 10)) - new Date(r.start)) / 86400000 >= 3;

  const COLORS = { male: "#1f4e9c", female: "#e0607e", unknown: "#b8bfc9", accent: "#1f4e9c",
                   palette: ["#1f4e9c", "#e0607e", "#2a9d8f", "#f4a261", "#8e6cc9", "#6c757d", "#e9c46a", "#4cc9f0"] };

  const $ = (id) => document.getElementById(id);
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (_) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (_) { /* ignore */ } },
  };

  let lang = "zh";
  let cfg = { title: "QVR Face Report", visit_window: 30 };
  let status = null;
  let data = null;
  let reportList = [];
  let currentReport = null;   // metadata of the monthly report being shown, or null for live data
  const charts = {};
  const t = (k, ...a) => { const v = I18N[lang][k]; return typeof v === "function" ? v(...a) : v; };

  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.color = "#4b5563";
  Chart.defaults.plugins.legend.labels.boxWidth = 12;
  Chart.defaults.maintainAspectRatio = false;
  // No animation: each chart draws immediately when created, instead of in a shared
  // animation loop that a background tab pauses and one failing chart can stall.
  Chart.defaults.animation = false;

  function toast(msg, ms = 3500) {
    const el = $("toast"); el.textContent = msg; el.hidden = false;
    clearTimeout(toast._t); toast._t = setTimeout(() => { el.hidden = true; }, ms);
  }

  async function api(path, opts) {
    const res = await fetch(path, opts);
    if (res.status === 403) { window.location.href = "/setup"; throw new Error("setup_required"); }
    if (!res.ok) {
      let msg = res.statusText;
      try { msg = (await res.json()).detail || msg; } catch (_) { /* ignore */ }
      throw new Error(msg);
    }
    return res.json();
  }

  function query() {
    const p = new URLSearchParams();
    if (currentReport) { p.set("start", currentReport.start); p.set("end", currentReport.end); }
    else {
      if ($("f-start").value) p.set("start", $("f-start").value);
      if ($("f-end").value) p.set("end", $("f-end").value);
    }
    if ($("f-camera").value) p.append("camera", $("f-camera").value);
    if ($("f-type").value) p.set("visitor_type", $("f-type").value);
    return p.toString();
  }

  function applyLang() {
    document.documentElement.lang = lang === "zh" ? "zh-Hant" : "en";
    document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
    $("btn-lang").textContent = lang === "zh" ? "EN" : "中文";
    $("footnote").textContent = footnote();
    renderReportOptions();
    renderStatus();
    if (data) render();
  }

  function renderStatus() {
    $("report-title").textContent = currentReport ? `${cfg.title} · ${t("reportLabel", currentReport.period)}` : cfg.title;
    document.title = $("report-title").textContent;
    if (currentReport) {
      $("data-status").textContent = t("reportStatus", currentReport) + (currentReport.frozen ? t("frozen") : "");
      $("data-status").title = ""; return;
    }
    if (!status) return;
    let s = t("status", status);
    if (status.api && status.api.enabled) {
      s += status.api.error ? t("apiErr") : (status.api.last_sync ? t("apiOk", status.api.last_sync.slice(5, 16)) : "");
    }
    $("data-status").textContent = s;
    $("data-status").title = (status.api && status.api.error) || "";
  }

  function fmtPct(v) { return v == null ? "–" : `${Math.round(v)}%`; }

  function makeChart(id, config) {
    const canvas = $(id), box = canvas.parentElement;
    if (charts[id]) { try { charts[id].destroy(); } catch (_) { /* ignore */ } delete charts[id]; }
    const old = box.querySelector(".chart-error"); if (old) old.remove();
    try {
      charts[id] = new Chart(canvas, config);
    } catch (e) {  // show the problem in the card instead of a silent blank chart
      console.error("Chart", id, e);
      const div = document.createElement("div");
      div.className = "chart-error";
      div.textContent = `Chart error (${id}): ${e && e.message ? e.message : e}`;
      box.appendChild(div);
    }
  }

  function redrawCharts() {
    Object.values(charts).forEach((c) => { try { c.resize(); c.update("none"); } catch (_) { /* ignore */ } });
  }

  function gradient(values, rgb) {
    const max = Math.max(1, ...values);
    return values.map((v) => `rgba(${rgb}, ${0.25 + 0.75 * (v / max)})`);
  }

  function render() {
    const k = data.kpis;
    const empty = !currentReport && k.total_visits === 0 && status && status.detections === 0;
    $("empty").hidden = !empty;
    $("dashboard").hidden = empty;
    if (empty) return;
    const noMatch = k.total_visits === 0;   // data exists, but not for these filters
    $("nodata").hidden = !noMatch;
    $("charts").hidden = noMatch;

    $("k-total").textContent = k.total_visits.toLocaleString();
    $("k-unique").textContent = k.unique_visitors.toLocaleString();
    $("k-gender").textContent = k.male_pct == null ? "–" : `${fmtPct(k.male_pct)} / ${fmtPct(k.female_pct)}`;
    $("k-age").textContent = k.avg_age ?? "–";
    $("k-peak").textContent = k.peak_hour == null ? "–" : t("hour", k.peak_hour);
    $("k-unreg").textContent = fmtPct(k.unregistered_pct);
    const unid = k.unidentified_detections || 0;
    const cov = data.coverage;
    const notes = [];
    if (unid) notes.push(t("unidentified", unid));
    if (cov && cov.missing.length) {
      const r = dayRanges(cov.missing);
      notes.push(t("missingData", r.slice(0, 4).join(", ") + (r.length > 4 ? " …" : ""), cov.covered, cov.days));
    }
    if (cov) cov.zero_runs.forEach(([a, b, n]) => notes.push(t("zeroRun", a.slice(5), b.slice(5), n)));
    $("notice").hidden = !notes.length;
    $("notice").innerHTML = "";
    notes.forEach((n) => { const p = document.createElement("div"); p.textContent = n; $("notice").appendChild(p); });
    if (noMatch) return;

    // Gender donut
    const g = data.gender;
    const gLabels = [t("male"), t("female")], gVals = [g.Male, g.Female], gCols = [COLORS.male, COLORS.female];
    if (g.Unknown) { gLabels.push(t("unknown")); gVals.push(g.Unknown); gCols.push(COLORS.unknown); }
    makeChart("c-gender", {
      type: "doughnut",
      data: { labels: gLabels, datasets: [{ data: gVals, backgroundColor: gCols, borderWidth: 2, borderColor: "#fff" }] },
      options: { cutout: "62%", plugins: { legend: { position: "bottom" },
        tooltip: { callbacks: { label: (c) => {
          const sum = c.dataset.data.reduce((a, b) => a + b, 0) || 1;
          return ` ${c.label}: ${c.raw} (${Math.round(c.raw * 100 / sum)}%)`; } } } } },
    });

    // Age groups, stacked by gender
    const ag = data.age_groups;
    makeChart("c-age", {
      type: "bar",
      data: { labels: ag.map((a) => a.group), datasets: [
        { label: t("male"), data: ag.map((a) => a.Male), backgroundColor: COLORS.male, borderRadius: 4 },
        { label: t("female"), data: ag.map((a) => a.Female), backgroundColor: COLORS.female, borderRadius: 4 },
        ...(ag.some((a) => a.Unknown) ? [{ label: t("unknown"), data: ag.map((a) => a.Unknown), backgroundColor: COLORS.unknown, borderRadius: 4 }] : []),
      ] },
      options: { scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } } },
                 plugins: { legend: { position: "bottom" } } },
    });

    // Hourly (trim to hours with data)
    const hrs = data.hourly;
    let h0 = hrs.findIndex((v) => v > 0), h1 = 23 - [...hrs].reverse().findIndex((v) => v > 0);
    if (h0 < 0) { h0 = 8; h1 = 20; }
    const hLabels = [], hVals = [];
    for (let h = h0; h <= h1; h++) { hLabels.push(String(h)); hVals.push(hrs[h]); }
    makeChart("c-hour", {
      type: "bar",
      data: { labels: hLabels, datasets: [{ label: t("visits"), data: hVals, backgroundColor: gradient(hVals, "200, 62, 77"), borderRadius: 4 }] },
      options: { scales: { x: { grid: { display: false } }, y: { beginAtZero: true, ticks: { precision: 0 } } },
                 plugins: { legend: { display: false }, tooltip: { callbacks: { title: (c) => t("hour", c[0].label) } } } },
    });

    // Daily trend
    makeChart("c-daily", {
      type: "line",
      plugins: [noDataShade],
      data: { labels: data.daily.map((d) => d.date.slice(5)), datasets: [{
        label: t("visits"), data: data.daily.map((d) => (d.missing ? null : d.visits)), borderColor: "#6f42c1",
        backgroundColor: "rgba(111, 66, 193, .12)", fill: true, cubicInterpolationMode: "monotone", pointRadius: data.daily.length > 60 ? 0 : 3 }] },
      options: { scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 12 } }, y: { beginAtZero: true, ticks: { precision: 0 } } },
                 spanGaps: false,
                 plugins: { legend: { display: false }, noDataShade: { flags: data.daily.map((d) => !!d.missing) },
                            tooltip: { callbacks: { label: (c) => (c.raw === null ? t("noDataDay") : ` ${c.raw}`) } } } },
    });

    renderHeatmap(h0, h1);

    // Visitor type
    const vt = data.visitor_type;
    makeChart("c-type", {
      type: "doughnut",
      data: { labels: [t("registered"), t("unregistered")],
              datasets: [{ data: [vt.Registered || 0, vt.Unregistered || 0], backgroundColor: ["#2a9d8f", "#f4a261"], borderWidth: 2, borderColor: "#fff" }] },
      options: { cutout: "62%", plugins: { legend: { position: "right" } } },
    });

    // Emotion
    const em = Object.entries(data.emotion).filter(([n]) => n !== "Unknown");
    makeChart("c-emotion", {
      type: "bar",
      data: { labels: em.map(([n]) => n), datasets: [{ data: em.map(([, v]) => v), backgroundColor: COLORS.palette, borderRadius: 4 }] },
      options: { indexAxis: "y", plugins: { legend: { display: false } },
                 scales: { x: { beginAtZero: true, ticks: { precision: 0 } }, y: { grid: { display: false }, ticks: { autoSkip: false } } } },
    });

    // Cameras
    const cams = Object.entries(data.cameras);
    makeChart("c-camera", {
      type: "bar",
      data: { labels: cams.map(([n]) => n), datasets: [{ data: cams.map(([, v]) => v), backgroundColor: "#2a9d8f", borderRadius: 4 }] },
      options: { indexAxis: "y", plugins: { legend: { display: false } },
                 scales: { x: { beginAtZero: true, ticks: { precision: 0 } }, y: { grid: { display: false }, ticks: { autoSkip: false } } } },
    });
  }

  function renderHeatmap(h0, h1) {
    const heat = data.heatmap;
    const rows = heat.map((r, i) => ({ i, r })).filter(({ r }, i) => i < 5 || r.some((v) => v > 0)); // hide empty weekend
    let max = 1;
    rows.forEach(({ r }) => { for (let h = h0; h <= h1; h++) max = Math.max(max, r[h]); });
    const days = t("days");
    let html = `<table class="heat"><thead><tr><th class="row"></th>`;
    for (let h = h0; h <= h1; h++) html += `<th>${h}</th>`;
    html += `<th class="total">${t("total")}</th></tr></thead><tbody>`;
    rows.forEach(({ i, r }) => {
      html += `<tr><th class="row">${t("dayPrefix")}${days[i]}</th>`;
      let sum = 0;
      for (let h = h0; h <= h1; h++) {
        const v = r[h]; sum += v;
        const a = v ? 0.12 + 0.88 * (v / max) : 0;
        const fg = a > 0.55 ? "#fff" : "#1f2430";
        html += `<td style="background:rgba(200,62,77,${a.toFixed(2)});color:${fg}">${v || ""}</td>`;
      }
      html += `<td class="total">${sum}</td></tr>`;
    });
    html += `</tbody></table>`;
    $("heatmap").innerHTML = html;
  }

  function footnote() {
    return t("footnote", currentReport ? currentReport.visit_window : cfg.visit_window) + (cfg.version ? `  · v${cfg.version}` : "");
  }

  function dayRanges(days) {  // ['2026-11-11','2026-11-12','2026-11-14'] -> ['11-11–11-12', '11-14']
    const out = [];
    days.slice().sort().forEach((d) => {
      const last = out[out.length - 1];
      if (last && (new Date(d) - new Date(last[1])) / 86400000 === 1) last[1] = d; else out.push([d, d]);
    });
    return out.map(([a, b]) => (a === b ? a.slice(5) : `${a.slice(5)}–${b.slice(5)}`));
  }

  // grey columns behind days without data
  const noDataShade = {
    id: "noDataShade",
    beforeDatasetsDraw(chart, _args, opts) {
      const flags = opts.flags || [];
      if (!flags.some(Boolean)) return;
      const { ctx, chartArea, scales } = chart;
      const step = flags.length > 1 ? scales.x.getPixelForValue(1) - scales.x.getPixelForValue(0) : chartArea.width;
      ctx.save();
      ctx.fillStyle = "rgba(160, 168, 180, 0.18)";
      flags.forEach((f, i) => { if (f) ctx.fillRect(scales.x.getPixelForValue(i) - step / 2, chartArea.top, step, chartArea.height); });
      ctx.restore();
    },
  };

  function setCameraOptions(list) {
    const sel = $("f-camera"), cur = sel.value;
    sel.querySelectorAll("option:not(:first-child)").forEach((o) => o.remove());
    list.forEach((c) => { const o = document.createElement("option"); o.value = c; o.textContent = c; sel.appendChild(o); });
    sel.value = list.includes(cur) ? cur : "";
  }

  function renderReportOptions() {
    const sel = $("f-report"), cur = sel.value;
    sel.querySelectorAll("option:not(:first-child)").forEach((o) => o.remove());
    reportList.forEach((r) => { const o = document.createElement("option"); o.value = r.period; o.textContent = t("reportLabel", r.period); sel.appendChild(o); });
    sel.value = reportList.some((r) => r.period === cur) ? cur : "";
  }

  async function loadReports() {
    try { reportList = (await api("/api/reports")).reports; } catch (_) { reportList = []; }
    renderReportOptions();
  }

  async function refresh() {
    try {
      const period = $("f-report").value;
      document.querySelectorAll(".live-only").forEach((el) => { el.hidden = !!period; });
      if (period) {
        const p = new URLSearchParams();
        if ($("f-camera").value) p.set("camera", $("f-camera").value);
        if ($("f-type").value) p.set("visitor_type", $("f-type").value);
        const rep = await api(`/api/reports/${period}?${p}`);
        currentReport = rep;
        setCameraOptions(rep.cameras);
        data = rep.summary;
      } else {
        currentReport = null;
        if (status) setCameraOptions(status.cameras);
        data = await api(`/api/summary?${query()}`);
      }
      $("footnote").textContent = footnote();
      $("btn-pdf").textContent = t(currentReport ? "reportPdf" : "exportPdf");
      renderStatus();
      render();
    } catch (e) { toast(e.message); }
  }

  async function loadStatus() {
    status = await api("/api/status");
    if (!currentReport) setCameraOptions(status.cameras);
    $("btn-sync").hidden = !(status.api && status.api.enabled);
    renderStatus();
  }

  function setRange(days) {
    document.querySelectorAll(".chip").forEach((c) => c.classList.toggle("active", c.dataset.range === String(days)));
    if (days === "all") { $("f-start").value = ""; $("f-end").value = ""; return; }
    const end = status && status.last ? new Date(status.last.slice(0, 10) + "T00:00:00") : new Date();
    let start = new Date(end); start.setDate(end.getDate() - (Number(days) - 1));
    const first = status && status.first ? new Date(status.first.slice(0, 10) + "T00:00:00") : null;
    if (first && start < first) start = first;  // don't show empty days before the data begins
    const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    $("f-start").value = iso(start); $("f-end").value = iso(end);
  }

  function bind() {
    ["f-start", "f-end"].forEach((id) => $(id).addEventListener("change", () => {
      document.querySelectorAll(".chip").forEach((c) => c.classList.remove("active")); refresh(); }));
    ["f-camera", "f-type", "f-report"].forEach((id) => $(id).addEventListener("change", refresh));
    $("btn-reset").addEventListener("click", () => { $("f-camera").value = ""; $("f-type").value = ""; if (!$("f-report").value) setRange("all"); refresh(); });
    $("btn-settings").addEventListener("click", () => { window.location.href = "/settings"; });
    document.querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => { setRange(c.dataset.range); refresh(); }));

    $("btn-lang").addEventListener("click", () => { lang = lang === "zh" ? "en" : "zh"; store.set("qvr-lang", lang); applyLang(); });
    $("btn-pdf").addEventListener("click", () => {
      if (currentReport) {  // monthly report: management PDF made on the server
        const p = new URLSearchParams({ lang });
        if ($("f-camera").value) p.set("camera", $("f-camera").value);
        if ($("f-type").value) p.set("visitor_type", $("f-type").value);
        window.location.href = `/api/reports/${currentReport.period}/report.pdf?${p}`;
      } else {
        window.print();
      }
    });
    $("btn-csv").addEventListener("click", () => {
      if (currentReport) {  // report mode: export the stored figures, exactly what is on screen
        const p = new URLSearchParams();
        if ($("f-camera").value) p.set("camera", $("f-camera").value);
        if ($("f-type").value) p.set("visitor_type", $("f-type").value);
        window.location.href = `/api/reports/${currentReport.period}/summary.csv?${p}`;
      } else {
        window.location.href = `/api/visits.csv?${query()}`;
      }
    });
    $("btn-upload").addEventListener("click", () => $("file-input").click());
    $("file-input").addEventListener("change", async (ev) => {
      const files = [...ev.target.files]; if (!files.length) return;
      const fd = new FormData(); files.forEach((f) => fd.append("files", f));
      toast(t("loading"), 60000);
      try {
        const res = await api("/api/upload", { method: "POST", body: fd });
        const errs = res.results.filter((r) => r.error);
        const added = res.results.reduce((a, r) => a + (r.rows_new || 0), 0);
        toast(errs.length ? t("uploadFail") + errs.map((e) => `${e.file}: ${e.error}`).join("; ") : t("uploaded", files.length, added), 6000);
        await loadStatus(); await refresh();
      } catch (e) { toast(t("uploadFail") + e.message, 6000); }
      ev.target.value = "";
    });
    $("btn-sync").addEventListener("click", async () => {
      toast(t("loading"), 120000);
      try { const r = await api("/api/sync", { method: "POST" }); toast(t("synced", r), 5000); }
      catch (e) { toast(t("syncFail") + e.message, 8000); }
      await loadStatus(); await refresh();
    });

    // Charts follow the print layout, and redraw when the tab comes back to the front
    window.addEventListener("beforeprint", redrawCharts);
    window.addEventListener("afterprint", redrawCharts);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) redrawCharts(); });
  }

  async function init() {
    bind();
    try {
      cfg = await api("/api/config");
      document.title = cfg.title; $("report-title").textContent = cfg.title;
      lang = store.get("qvr-lang") || cfg.default_lang || "zh";
      if (!I18N[lang]) lang = "zh";
      await loadStatus();
      await loadReports();
      setRange(30);
      applyLang();
      await refresh();
      setInterval(async () => { try { await loadStatus(); await loadReports(); if (!currentReport) await refresh(); } catch (_) { /* ignore */ } }, 5 * 60 * 1000);
    } catch (e) { toast(e.message, 10000); }
  }

  init();
})();

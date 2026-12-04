"""Server-side PDF for a monthly report: page 1 management summary, page 2 details.

Made with ReportLab and an embedded Noto Sans TC subset, so the PDF looks the
same everywhere (no browser printing). Built only from the stored report
snapshot (and the previous month's snapshot for comparisons).
"""
from __future__ import annotations

import io
from datetime import date, datetime, timedelta
from pathlib import Path

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.doughnut import Doughnut
from reportlab.graphics.shapes import Drawing, Rect, String

import coverage as coverage_mod
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

FONT_DIR = Path(__file__).parent / "fonts"
_fonts_ready = False

INK = colors.HexColor("#1f2430")
MUTED = colors.HexColor("#6b7280")
LINE = colors.HexColor("#e3e6ea")
ACCENT = colors.HexColor("#1f4e9c")
MALE = colors.HexColor("#1f4e9c")
FEMALE = colors.HexColor("#e0607e")
RED = (200, 62, 77)
UP = colors.HexColor("#17663a")
DOWN = colors.HexColor("#9b1c1c")
TEAL = colors.HexColor("#2a9d8f")
ORANGE = colors.HexColor("#f4a261")
GREY = colors.HexColor("#b8bfc9")
NODATA = colors.HexColor("#eceef1")

T = {
    "zh": {
        "kind": "管理層月報", "month": lambda y, m: f"{y} 年 {m} 月",
        "period": "報告期間", "generated": "產生日期", "filters": "篩選",
        "allCam": "全部 camera", "allType": "全部訪客", "Registered": "已登記", "Unregistered": "陌生人",
        "summary": "摘要", "keypoints": "重點",
        "visits": "已識別到訪", "daily": "日均到訪", "unique": "不重複人數", "peak": "高峰時段",
        "gender": "男 / 女", "topAge": "主要年齡層",
        "perDay": lambda n: f"按 {n} 個有數據嘅日子計", "vsPrev": "較上月", "noPrev": "冇上月可比較",
        "noteSuppressed": "數據涵蓋不足，暫不比較",
        "coverageDays": lambda c, t, miss: f"數據涵蓋：{c}/{t} 日" + (f"（缺資料：{miss}）" if miss else "（完整）"),
        "kpSuppressed": lambda c, t, pc, pt: f"數據涵蓋不足（本月 {c}/{t} 日、上月 {pc}/{pt} 日有數據），今次唔做月比，以免將缺資料當成客流變化。",
        "kpZero": lambda a, b, n: f"⚠ {a} 至 {b} 連續 {n} 日有收到數據但完全冇偵測。如果呢段時間有營業，請確認 camera 是否正常。",
        "missingLegend": "灰色 = 缺資料（唔係零到訪）", "more": "等",
        "coverage": lambda pct, n: (f"統計範圍：已識別到訪。覆蓋 {pct}% 偵測；另有 {n:,} 次偵測冇穩定身份，未計入。"
                                    if n else "統計範圍：已識別到訪。覆蓋 100% 偵測。"),
        "partial": lambda d: f"注意：本月數據由 {d} 開始，唔係完整月份。",
        "kpMom": lambda pct, a, b: f"到訪{'增加' if pct >= 0 else '減少'} {abs(pct)}%（上月 {a:,} → 本月 {b:,}）。",
        "kpMomAvg": lambda pct, a, b: f"日均到訪{'增加' if pct >= 0 else '減少'} {abs(pct)}%（{a} → {b}）。因為有日子缺資料，按有數據嘅日子計日均再比較。",
        "kpNoPrev": "冇上月月報，暫時未能比較。",
        "kpPeak": lambda wd, h, share: f"最繁忙時段係{wd} {h}:00–{h + 1}:00，佔全月到訪 {share}%。",
        "kpDay": lambda d, wd, n: f"最多人嘅一日係 {d}（{wd}），共 {n:,} 次到訪。",
        "kpAge": lambda g, share: f"{g} 歲係最大群組，佔 {share}%。",
        "kpUnreg": lambda a, b: f"陌生人佔 {a}%" + (f"（上月 {b}%）。" if b is not None else "。"),
        "dailyChart": "每日到訪", "hourChart": "每小時到訪（全月合計）",
        "details": "詳細數據", "ageChart": "年齡分佈", "heat": "星期 × 時段（到訪次數）",
        "mix": "訪客組合", "emotion": "表情", "camera": "各 camera 到訪",
        "genderChart": "男女比例", "typeChart": "已登記 vs 陌生人",
        "male": "男", "female": "女", "unknown": "未知", "total": "合計", "item": "項目", "count": "到訪",
        "days": ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"],
        "daysShort": ["一", "二", "三", "四", "五", "六", "日"],
        "footer": lambda v: f"QVR Face Report v{v} 自動產生 · 到訪 = 同一人連續出現、中間冇離開超過 {{w}} 分鐘 · 年齡同性別為 AI 估計",
        "page": lambda n: f"第 {n} 頁",
    },
    "en": {
        "kind": "Monthly management report", "month": lambda y, m: date(y, m, 1).strftime("%B %Y"),
        "period": "Period", "generated": "Generated", "filters": "Filters",
        "allCam": "All cameras", "allType": "All visitors", "Registered": "Registered", "Unregistered": "Unregistered",
        "summary": "Summary", "keypoints": "Key points",
        "visits": "Identified visits", "daily": "Daily average", "unique": "Unique visitors", "peak": "Peak hour",
        "gender": "Male / Female", "topAge": "Largest age group",
        "perDay": lambda n: f"over {n} days with data", "vsPrev": "vs last month", "noPrev": "no previous month",
        "noteSuppressed": "too little data to compare",
        "coverageDays": lambda c, t, miss: f"Data coverage: {c}/{t} days" + (f" (no data: {miss})" if miss else " (complete)"),
        "kpSuppressed": lambda c, t, pc, pt: f"Too little data to compare months (this month {c}/{t} days, last month {pc}/{pt} days with data), so missing data is not shown as a change in visitors.",
        "kpZero": lambda a, b, n: f"⚠ {a} to {b}: {n} days with data but no detections at all. If open during this time, please check the camera.",
        "missingLegend": "grey = no data (not zero visits)", "more": "and more",
        "coverage": lambda pct, n: (f"Scope: identified visits. Covers {pct}% of detections; {n:,} detections had no stable identity and are not counted."
                                    if n else "Scope: identified visits. Covers 100% of detections."),
        "partial": lambda d: f"Note: data for this month starts on {d}; not a full month.",
        "kpMom": lambda pct, a, b: f"Visits {'up' if pct >= 0 else 'down'} {abs(pct)}% (last month {a:,} → this month {b:,}).",
        "kpMomAvg": lambda pct, a, b: f"Daily average {'up' if pct >= 0 else 'down'} {abs(pct)}% ({a} → {b}); compared per day with data because some days have no data.",
        "kpNoPrev": "No report for last month to compare with yet.",
        "kpPeak": lambda wd, h, share: f"Busiest time: {wd} {h}:00–{h + 1}:00, {share}% of the month's visits.",
        "kpDay": lambda d, wd, n: f"Busiest day: {d} ({wd}) with {n:,} visits.",
        "kpAge": lambda g, share: f"Age {g} is the largest group at {share}%.",
        "kpUnreg": lambda a, b: f"Unregistered visitors: {a}%" + (f" (last month {b}%)." if b is not None else "."),
        "dailyChart": "Visits per day", "hourChart": "Visits by hour (whole month)",
        "details": "Details", "ageChart": "Age groups", "heat": "Weekday × hour (visits)",
        "mix": "Visitor mix", "emotion": "Emotion", "camera": "Visits by camera",
        "genderChart": "Gender", "typeChart": "Registered vs unregistered",
        "male": "Male", "female": "Female", "unknown": "Unknown", "total": "Total", "item": "Item", "count": "Visits",
        "days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "daysShort": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "footer": lambda v: f"Generated by QVR Face Report v{v} · visit = same person seen with no gap over {{w}} min · age and gender are AI estimates",
        "page": lambda n: f"Page {n}",
    },
}


def _register_fonts() -> None:
    global _fonts_ready
    if not _fonts_ready:
        pdfmetrics.registerFont(TTFont("TC", str(FONT_DIR / "NotoSansTC-Subset-Regular.ttf")))
        pdfmetrics.registerFont(TTFont("TCB", str(FONT_DIR / "NotoSansTC-Subset-Bold.ttf")))
        _fonts_ready = True


def _style(size=9.5, bold=False, color=INK, leading=None, **kw) -> ParagraphStyle:
    kw.setdefault("alignment", TA_LEFT)
    return ParagraphStyle("s", fontName="TCB" if bold else "TC", fontSize=size, textColor=color,
                          leading=leading or size * 1.45, **kw)


def _esc(text) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _coverage(rep: dict) -> dict:
    """Coverage stored with the report; for reports made before v1.6, assume the days
    between the month's first and last record were covered."""
    cov = rep["summary"].get("coverage")
    if cov:
        return cov
    start, end = date.fromisoformat(rep["start"]), date.fromisoformat(rep["end"])
    lo = date.fromisoformat(rep["data_from"][:10]) if rep.get("data_from") else end + timedelta(days=1)
    hi = date.fromisoformat(rep["data_to"][:10]) if rep.get("data_to") else start - timedelta(days=1)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    missing = [d.isoformat() for d in days if not (lo <= d <= hi)]
    return {"start": rep["start"], "end": rep["end"], "days": len(days), "covered": len(days) - len(missing),
            "missing": missing, "zero_runs": []}


def _daily_avg(summary: dict, cov: dict) -> float | None:
    return round(summary["kpis"]["total_visits"] / cov["covered"], 1) if cov["covered"] else None


def _md(d: str) -> str:
    return f"{d[5:7]}/{d[8:10]}"


def _missing_text(cov: dict, tx: dict) -> str:
    parts = [(_md(a) if a == b else f"{_md(a)}–{_md(b)}") for a, b in coverage_mod.ranges(cov["missing"])]
    return "、".join(parts[:3]) + (f" {tx['more']}" if len(parts) > 3 else "") if parts else ""


def _pct_change(a: float, b: float) -> int | None:
    return round((b - a) * 100 / a) if a else None


def _bar_chart(values: list, labels: list, width: float, height: float, title: str,
               fill=None, gradient: bool = False, label_every: int = 1,
               missing: list | None = None, missing_legend: str = "") -> Drawing:
    d = Drawing(width, height)
    d.add(String(0, height - 10, title, fontName="TCB", fontSize=9, fillColor=INK))
    c = VerticalBarChart()
    c.x, c.y, c.width, c.height = 24, 16, width - 30, height - 36
    if missing and any(missing):  # grey columns behind the bars: no data that day
        step = c.width / max(1, len(values))
        for i, flag in enumerate(missing):
            if flag:
                d.add(Rect(c.x + i * step, c.y, step, c.height, fillColor=NODATA, strokeColor=None))
        d.add(Rect(width - 150, height - 10, 8, 8, fillColor=NODATA, strokeColor=GREY, strokeWidth=0.4))
        d.add(String(width - 138, height - 9, missing_legend, fontName="TC", fontSize=7, fillColor=MUTED))
    c.data = [values or [0]]
    c.categoryAxis.categoryNames = [lbl if i % label_every == 0 else "" for i, lbl in enumerate(labels)] or [""]
    c.categoryAxis.labels.fontName = "TC"
    c.categoryAxis.labels.fontSize = 6.5
    c.categoryAxis.labels.fillColor = MUTED
    c.categoryAxis.strokeColor = LINE
    c.valueAxis.labels.fontName = "TC"
    c.valueAxis.labels.fontSize = 6.5
    c.valueAxis.labels.fillColor = MUTED
    c.valueAxis.valueMin = 0
    c.valueAxis.strokeColor = LINE
    c.valueAxis.gridStrokeColor = LINE
    c.valueAxis.visibleGrid = True
    top = max(values or [0])
    c.valueAxis.valueMax = max(4, top * 1.15)
    c.valueAxis.valueStep = max(1, round(c.valueAxis.valueMax / 4))
    c.bars.strokeColor = None
    c.barSpacing = 1
    c.groupSpacing = 2
    c.bars[0].fillColor = fill or ACCENT
    if gradient and top:
        for i, v in enumerate(values):
            a = 0.25 + 0.75 * v / top
            c.bars[(0, i)].fillColor = colors.Color(RED[0] / 255, RED[1] / 255, RED[2] / 255, alpha=a)
    d.add(c)
    return d


def _age_chart(groups: list, width: float, height: float, tx: dict) -> Drawing:
    d = Drawing(width, height)
    d.add(String(0, height - 10, tx["ageChart"], fontName="TCB", fontSize=9, fillColor=INK))
    c = VerticalBarChart()
    c.x, c.y, c.width, c.height = 24, 16, width - 90, height - 36
    c.data = [[g["Male"] for g in groups], [g["Female"] for g in groups]]
    c.categoryAxis.categoryNames = [g["group"] for g in groups]
    c.categoryAxis.style = "stacked"
    for axis in (c.categoryAxis.labels, c.valueAxis.labels):
        axis.fontName, axis.fontSize, axis.fillColor = "TC", 7, MUTED
    c.valueAxis.valueMin = 0
    top = max([g["Male"] + g["Female"] for g in groups] or [0])
    c.valueAxis.valueMax = max(4, top * 1.15)
    c.valueAxis.valueStep = max(1, round(c.valueAxis.valueMax / 4))
    c.valueAxis.visibleGrid, c.valueAxis.gridStrokeColor = True, LINE
    c.bars.strokeColor = None
    c.bars[0].fillColor, c.bars[1].fillColor = MALE, FEMALE
    d.add(c)
    for i, (name, col) in enumerate(((tx["male"], MALE), (tx["female"], FEMALE))):
        y = height - 32 - i * 14
        from reportlab.graphics.shapes import Rect
        d.add(Rect(width - 58, y, 8, 8, fillColor=col, strokeColor=None))
        d.add(String(width - 46, y + 1, name, fontName="TC", fontSize=8, fillColor=INK))
    return d


def _donut(title: str, items: list, width: float, height: float) -> Drawing:
    """items: [(label, value, colour)] -> doughnut with a legend showing count and %."""
    d = Drawing(width, height)
    d.add(String(0, height - 10, title, fontName="TCB", fontSize=9, fillColor=INK))
    items = [it for it in items if it[1]] or [("–", 0, GREY)]
    total = sum(v for _, v, _ in items)
    size = min(height - 24, width * 0.45)
    dn = Doughnut()
    dn.x, dn.y, dn.width, dn.height = 4, (height - 14 - size) / 2, size, size
    dn.data = [v for _, v, _ in items] if total else [1]
    dn.labels = None
    dn.innerRadiusFraction = 0.58
    dn.slices.strokeColor = colors.white
    dn.slices.strokeWidth = 1.5
    for i, (_, _, col) in enumerate(items):
        dn.slices[i].fillColor = col
    d.add(dn)
    d.add(String(4 + size / 2, dn.y + size / 2 - 5, f"{total:,}" if total else "–", fontName="TCB", fontSize=12,
                 fillColor=INK, textAnchor="middle"))
    lx = 4 + size + 14
    for i, (label, v, col) in enumerate(items):
        y = dn.y + size / 2 + 14 - i * 16
        d.add(Rect(lx, y, 8, 8, fillColor=col, strokeColor=None))
        pct = f"{round(v * 100 / total)}%" if total else ""
        d.add(String(lx + 12, y + 1, f"{label}  {v:,}  ({pct})" if total else label, fontName="TC", fontSize=8.5,
                     fillColor=INK))
    return d


def _kpi_table(tiles: list, width: float) -> Table:
    cells = []
    for label, value, note, note_color in tiles:
        cells.append([Paragraph(_esc(label), _style(8.5, color=MUTED)),
                      Paragraph(_esc(value), _style(19, bold=True, leading=24)),
                      Paragraph(_esc(note) if note else "&nbsp;", _style(7.5, color=note_color or MUTED))])
    rows = [cells[i:i + 3] for i in range(0, len(cells), 3)]
    col_w = (width - 2 * 6) / 3
    data = [[Table([[c[0]], [c[1]], [c[2]]], colWidths=[col_w - 16]) for c in row] for row in rows]
    t = Table(data, colWidths=[col_w] * 3, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0, colors.white),
        ("INNERGRID", (0, 0), (-1, -1), 6, colors.white),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f5f7fa")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return t


def _simple_table(header: list, rows: list, widths: list, num_cols: tuple = (1,)) -> Table:
    from reportlab.lib.enums import TA_RIGHT
    data = [[Paragraph(_esc(h), _style(8, bold=True, color=MUTED, alignment=TA_RIGHT) if i in num_cols
                       else _style(8, bold=True, color=MUTED)) for i, h in enumerate(header)]]
    data += [[Paragraph(_esc(c), _style(8.5, alignment=TA_RIGHT) if i in num_cols else _style(8.5))
              for i, c in enumerate(r)] for r in rows]
    t = Table(data, colWidths=widths, hAlign="LEFT", repeatRows=1)  # header repeats on every page
    t.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, LINE), ("LINEBELOW", (0, 1), (-1, -1), 0.3, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
    ] + [("ALIGN", (c, 0), (c, -1), "RIGHT") for c in num_cols]))
    return t


def _heat_table(heat: list, tx: dict, width: float) -> Table:
    hours = [h for h in range(24) if any(row[h] for row in heat)]
    if not hours:
        hours = list(range(8, 20))
    h0, h1 = min(hours), max(hours)
    cols = list(range(h0, h1 + 1))
    rows_idx = [i for i in range(7) if i < 5 or any(heat[i])]
    top = max([heat[i][h] for i in rows_idx for h in cols] or [1]) or 1
    data = [[""] + [str(h) for h in cols] + [tx["total"]]]
    for i in rows_idx:
        data.append([tx["daysShort"][i]] + [str(heat[i][h]) if heat[i][h] else "" for h in cols] + [str(sum(heat[i]))])
    first_w, total_w = 30, 30
    cell_w = (width - first_w - total_w) / len(cols)
    t = Table(data, colWidths=[first_w] + [cell_w] * len(cols) + [total_w], rowHeights=14, hAlign="LEFT", repeatRows=1)
    style = [("FONTNAME", (0, 0), (-1, -1), "TC"), ("FONTSIZE", (0, 0), (-1, -1), 7),
             ("TEXTCOLOR", (0, 0), (-1, 0), MUTED), ("TEXTCOLOR", (0, 0), (0, -1), MUTED),
             ("FONTNAME", (-1, 0), (-1, -1), "TCB"), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 0),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]
    for r, i in enumerate(rows_idx, start=1):
        for c, h in enumerate(cols, start=1):
            v = heat[i][h]
            if v:
                a = 0.12 + 0.88 * v / top
                style.append(("BACKGROUND", (c, r), (c, r), colors.Color(RED[0] / 255, RED[1] / 255, RED[2] / 255, alpha=a)))
                if a > 0.55:
                    style.append(("TEXTCOLOR", (c, r), (c, r), colors.white))
    t.setStyle(TableStyle(style))
    return t


def build(rep: dict, prev: dict | None, title: str, lang: str, camera: str | None,
          visitor_type: str | None, version: str) -> bytes:
    _register_fonts()
    tx = T.get(lang, T["zh"])
    s = rep["summary"]
    k = s["kpis"]
    y, m = int(rep["period"][:4]), int(rep["period"][5:7])
    total = k["total_visits"]
    buf = io.BytesIO()
    width = A4[0] - 32 * mm
    footer = tx["footer"](version).replace("{w}", str(rep.get("visit_window", 30)))

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFont("TC", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(16 * mm, 10 * mm, footer)
        canvas.drawRightString(A4[0] - 16 * mm, 10 * mm, tx["page"](doc.page))
        canvas.setStrokeColor(ACCENT)
        canvas.setLineWidth(3)
        canvas.line(16 * mm, A4[1] - 10 * mm, A4[0] - 16 * mm, A4[1] - 10 * mm)
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
                            topMargin=15 * mm, bottomMargin=16 * mm,
                            title=f"{title} {tx['month'](y, m)}", author="QVR Face Report")
    story = []

    # ---- header
    story.append(Paragraph(_esc(title), _style(9.5, color=MUTED)))
    story.append(Paragraph(f"{_esc(tx['month'](y, m))} · {_esc(tx['kind'])}", _style(20, bold=True, leading=27)))
    filt = f"{camera or tx['allCam']} · {tx.get(visitor_type, tx['allType']) if visitor_type else tx['allType']}"
    story.append(Paragraph(
        f"{tx['period']}：{rep['start']} – {rep['end']}　{tx['generated']}：{datetime.now():%Y-%m-%d}　{tx['filters']}：{_esc(filt)}"
        if lang == "zh" else
        f"{tx['period']}: {rep['start']} – {rep['end']}   {tx['generated']}: {datetime.now():%Y-%m-%d}   {tx['filters']}: {_esc(filt)}",
        _style(8, color=MUTED)))
    identified = k.get("detections", 0)
    unid = k.get("unidentified_detections", 0)
    id_cov = round(identified * 100 / (identified + unid)) if (identified + unid) else 100
    cov = _coverage(rep)
    story.append(Spacer(1, 4))
    story.append(Paragraph(_esc(tx["coverage"](id_cov, unid)), _style(8, color=MUTED)))
    story.append(Paragraph(_esc(tx["coverageDays"](cov["covered"], cov["days"], _missing_text(cov, tx))),
                           _style(8, color=DOWN if cov["missing"] else MUTED)))
    story.append(Spacer(1, 8))

    # ---- KPIs and month comparison (only on days that actually have data)
    avg = _daily_avg(s, cov)
    pk = prev["summary"]["kpis"] if prev else None
    note, note_col = tx["noPrev"], None
    comparison = None
    if prev:
        pcov = _coverage(prev)
        pavg = _daily_avg(prev["summary"], pcov)
        ch = None
        if cov["covered"] < cov["days"] * 0.5 or pcov["covered"] < pcov["days"] * 0.5:
            comparison = tx["kpSuppressed"](cov["covered"], cov["days"], pcov["covered"], pcov["days"])
            note = tx["noteSuppressed"]
        elif not cov["missing"] and not pcov["missing"]:
            ch = _pct_change(pk["total_visits"], total)
            if ch is not None:
                comparison = tx["kpMom"](ch, pk["total_visits"], total)
        else:
            ch = _pct_change(pavg or 0, avg or 0)
            if ch is not None:
                comparison = tx["kpMomAvg"](ch, pavg, avg)
        if ch is not None:
            note = f"{'▲' if ch >= 0 else '▼'} {abs(ch)}% {tx['vsPrev']}"
            note_col = UP if ch >= 0 else DOWN
    ag = s["age_groups"]
    ag_tot = [(g["group"], g["Male"] + g["Female"] + g["Unknown"]) for g in ag]
    top_age = max(ag_tot, key=lambda x: x[1]) if total else ("–", 0)
    tiles = [
        (tx["visits"], f"{total:,}", note, note_col),
        (tx["daily"], "–" if avg is None else f"{avg}", tx["perDay"](cov["covered"]) if cov["covered"] else "", None),
        (tx["unique"], f"{k['unique_visitors']:,}", "", None),
        (tx["peak"], "–" if k["peak_hour"] is None else f"{k['peak_hour']}:00", "", None),
        (tx["gender"], "–" if k["male_pct"] is None else f"{round(k['male_pct'])}% / {round(k['female_pct'])}%", "", None),
        (tx["topAge"], top_age[0] if top_age[1] else "–",
         f"{round(top_age[1] * 100 / total)}%" if total and top_age[1] else "", None),
    ]
    story.append(_kpi_table(tiles, width))
    story.append(Spacer(1, 10))

    # ---- key points
    points = [comparison or tx["kpNoPrev"]]
    heat = s["heatmap"]
    if total:
        wd, hr = max(((i, h) for i in range(7) for h in range(24)), key=lambda x: heat[x[0]][x[1]])
        if heat[wd][hr]:
            points.append(tx["kpPeak"](tx["days"][wd], hr, round(heat[wd][hr] * 100 / total)))
        busiest = max(s["daily"], key=lambda d: d["visits"]) if s["daily"] else None
        if busiest and busiest["visits"]:
            bd = date.fromisoformat(busiest["date"])
            points.append(tx["kpDay"](bd.strftime("%m/%d"), tx["days"][bd.weekday()], busiest["visits"]))
        if top_age[1]:
            points.append(tx["kpAge"](top_age[0], round(top_age[1] * 100 / total)))
        if not visitor_type and k.get("unregistered_pct") is not None:
            points.append(tx["kpUnreg"](round(k["unregistered_pct"]),
                                        round(pk["unregistered_pct"]) if pk and pk.get("unregistered_pct") is not None else None))
    for a, b, n in cov.get("zero_runs", []):
        points.append(tx["kpZero"](_md(a), _md(b), n))
    story.append(Paragraph(_esc(tx["keypoints"]), _style(11, bold=True)))
    for p in points:
        story.append(Paragraph(f"• {_esc(p)}", _style(9.5, leftIndent=8)))
    story.append(Spacer(1, 10))

    # ---- charts
    daily = s["daily"]
    labels = [d["date"][8:] for d in daily]
    missing_set = set(cov["missing"])
    story.append(_bar_chart([0 if d["date"] in missing_set else d["visits"] for d in daily], labels, width, 150,
                            tx["dailyChart"], fill=colors.HexColor("#6f42c1"), label_every=max(1, len(daily) // 16),
                            missing=[d["date"] in missing_set for d in daily], missing_legend=tx["missingLegend"]))
    hrs = [h for h in range(24) if s["hourly"][h]] or list(range(8, 20))
    hvals = [s["hourly"][h] for h in range(min(hrs), max(hrs) + 1)]
    story.append(_bar_chart(hvals, [str(h) for h in range(min(hrs), max(hrs) + 1)], width, 150,
                            tx["hourChart"], gradient=True))

    # ---- page 2
    story.append(PageBreak())
    story.append(Paragraph(_esc(tx["details"]), _style(14, bold=True, leading=20)))
    story.append(Spacer(1, 6))
    story.append(_age_chart(ag, width, 150, tx))
    story.append(Spacer(1, 6))
    half = (width - 10) / 2
    g = s["gender"]
    vt = s["visitor_type"]
    gender_items = [(tx["male"], g.get("Male", 0), MALE), (tx["female"], g.get("Female", 0), FEMALE),
                    (tx["unknown"], g.get("Unknown", 0), GREY)]
    type_items = [(tx["Registered"], vt.get("Registered", 0), TEAL), (tx["Unregistered"], vt.get("Unregistered", 0), ORANGE)]
    donuts = Table([[_donut(tx["genderChart"], gender_items, half, 120), _donut(tx["typeChart"], type_items, half, 120)]],
                   colWidths=[half + 5, half + 5], hAlign="LEFT")
    donuts.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story.append(donuts)
    story.append(Spacer(1, 8))
    story.append(KeepTogether([Paragraph(_esc(tx["heat"]), _style(9, bold=True)), Spacer(1, 3),
                               _heat_table(heat, tx, width)]))
    story.append(Spacer(1, 10))
    emo_rows = [[e, f"{n:,}"] for e, n in s["emotion"].items() if e != "Unknown"] or [["–", "0"]]
    cam_rows = [[c, f"{n:,}"] for c, n in s["cameras"].items()] or [["–", "0"]]
    emo_table = _simple_table([tx["emotion"], tx["count"]], emo_rows, [half * 0.7, half * 0.3])
    if len(cam_rows) <= 12:
        side = Table([[emo_table, _simple_table([tx["camera"], tx["count"]], cam_rows, [half * 0.7, half * 0.3])]],
                     colWidths=[half + 5, half + 5], hAlign="LEFT")
        side.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(side)
    else:  # many cameras: emotion first, then cameras in two columns (header repeats on new pages)
        story.append(emo_table)
        story.append(Spacer(1, 10))
        mid = (len(cam_rows) + 1) // 2
        left, right = cam_rows[:mid], cam_rows[mid:] + [["", ""]] * (mid - len(cam_rows[mid:]))
        rows = [lr + rr for lr, rr in zip(left, right)]
        story.append(_simple_table([tx["camera"], tx["count"], tx["camera"], tx["count"]], rows,
                                   [half * 0.72, half * 0.28 - 5, half * 0.72, half * 0.28 - 5], num_cols=(1, 3)))

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()

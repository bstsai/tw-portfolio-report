#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
台股投資組合 HTML 報告生成器 (generate_report.py)
支援：
1. 細分持股族群分類與權重／損益分組統計
2. 統一的品牌 Logo 與 SVG Icon 系統（取代混亂 Emoji，提升跨平台一致性）
3. 清晰資訊層級：KPI 卡片、族群分組總覽、可搜尋／可排序／可依族群篩選的明細表、重點提醒
4. 響應式排版、深色／淺色模式切換與列印優化
"""

import html
import os
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional

# 細分持股族群定義（可依實際標的或自訂 group 欄位覆蓋）
DEFAULT_SECTOR_MAP: Dict[str, str] = {
    "3081": "光通訊與矽光子",
    "6683": "半導體測試與介面",
    "6416": "網通與資安設備",
    "6919": "生技與新藥研發",
    "3529": "矽智財 (IP)",
    "2382": "AI 伺服器與雲端代工",
    "3231": "AI 伺服器與雲端代工",
    "2454": "IC 設計與晶片",
    "2379": "IC 設計與晶片",
    "8299": "記憶體與儲存控制",
    "0050": "市值型台股 ETF",
    "006208": "市值型台股 ETF",
}

SECTOR_ORDER: List[str] = [
    "半導體測試與介面",
    "IC 設計與晶片",
    "矽智財 (IP)",
    "記憶體與儲存控制",
    "光通訊與矽光子",
    "AI 伺服器與雲端代工",
    "網通與資安設備",
    "生技與新藥研發",
    "市值型台股 ETF",
    "其他持股",
]

# 統一 SVG Icon 庫（單一尺寸、線條粗細一致，避免 Emoji 跨系統渲染差異）
ICONS: Dict[str, str] = {
    "brand": (
        '<svg class="icon icon-brand" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/></svg>'
    ),
    "summary": (
        '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/>'
        '<rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/></svg>'
    ),
    "sectors": (
        '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M21.21 15.89A10 10 0 1 1 8 2.83"/><path d="M22 12A10 10 0 0 0 12 2v10z"/></svg>'
    ),
    "table": (
        '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M3 3h18v18H3z"/><path d="M3 9h18"/><path d="M3 15h18"/><path d="M9 3v18"/><path d="M15 3v18"/></svg>'
    ),
    "notes": (
        '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/>'
        '<line x1="16" y1="17" x2="8" y2="17"/></svg>'
    ),
    "search": (
        '<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>'
    ),
    "theme": (
        '<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>'
    ),
    "print": (
        '<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<polyline points="6 9 6 2 18 2 18 9"/>'
        '<path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/>'
        '<rect x="6" y="14" width="12" height="8"/></svg>'
    ),
    "sort": (
        '<svg class="icon icon-sort" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="m7 15 5 5 5-5"/><path d="m7 9 5-5 5 5"/></svg>'
    ),
    "clock": (
        '<svg class="icon icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>'
    ),
}


def _parse_number(val: Any) -> Optional[float]:
    """將含逗號、正負號或百分比的字串轉為 float，無法解析則回傳 None。"""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = str(val).replace(",", "").replace("%", "").replace("+", "").strip()
    if not cleaned or cleaned in ("-", "—", "N/A"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def classify_holding_sector(
    code: str = "",
    name: str = "",
    explicit_sector: Optional[str] = None,
    sector_map: Optional[Dict[str, str]] = None,
) -> str:
    """依指定族群、代號對照表或名稱關鍵字細分持股族群。"""
    if explicit_sector and str(explicit_sector).strip():
        return str(explicit_sector).strip()

    merged_map = dict(DEFAULT_SECTOR_MAP)
    if sector_map:
        merged_map.update(sector_map)

    clean_code = str(code).strip().upper()
    if clean_code in merged_map:
        return merged_map[clean_code]

    text = f"{clean_code} {name}".lower()
    keyword_rules = [
        ("市值型台股 ETF", ["0050", "006208", "00692", "00850", "etf"]),
        ("高股息／主題 ETF", ["0056", "00878", "00919", "00929", "高股息"]),
        ("光通訊與矽光子", ["矽光子", "光通訊", "cpo", "光收發", "聯亞", "波若威", "上詮", "光聖"]),
        ("半導體測試與介面", ["探針卡", "測試", "千測", "雍智", "旺矽", "精測", "穎崴"]),
        ("矽智財 (IP)", ["矽智財", "ip", "力旺", "創意", "世芯", "m31"]),
        ("IC 設計與晶片", ["ic設計", "晶片", "聯發科", "瑞昱", "聯詠", "祥碩", "信驊"]),
        ("記憶體與儲存控制", ["記憶體", "ssd", "dram", "nand", "群聯", "南亞科", "威剛", "十銓"]),
        ("AI 伺服器與雲端代工", ["伺服器", "ai", "廣達", "緯創", "緯穎", "技嘉", "英業達", "鴻海"]),
        ("網通與資安設備", ["網通", "資安", "防火牆", "交換器", "瑞祺電", "智邦", "啟碁", "中磊"]),
        ("生技與新藥研發", ["生技", "新藥", "藥", "醫", "康霈", "藥華藥", "保瑞"]),
        ("金融與高息股", ["金控", "銀行", "證券", "玉山", "富邦", "國泰", "中信", "永豐"]),
    ]
    for sector_name, keywords in keyword_rules:
        if any(kw in text for kw in keywords):
            return sector_name

    return "其他持股"


def _build_sector_summary(
    holdings: List[Dict[str, Any]],
    sector_map: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """彙總各細分族群的持倉檔數、市值、成本、損益與投組權重。"""
    buckets: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {"count": 0, "market_val": 0.0, "cost_val": 0.0, "pnl_val": 0.0, "symbols": []}
    )
    total_market_val = 0.0

    for item in holdings:
        code = str(item.get("代號", item.get("code", ""))).strip()
        name = str(item.get("名稱", item.get("name", ""))).strip()
        explicit = item.get("族群", item.get("sector"))
        sector = classify_holding_sector(code=code, name=name, explicit_sector=explicit, sector_map=sector_map)

        mv = _parse_number(item.get("市值", item.get("market_value"))) or 0.0
        cv = _parse_number(item.get("成本", item.get("cost_value"))) or 0.0
        pnl = _parse_number(item.get("損益", item.get("pnl")))
        if pnl is None and (mv > 0 or cv > 0):
            pnl = mv - cv
        pnl_val = pnl or 0.0

        buckets[sector]["count"] += 1
        buckets[sector]["market_val"] += mv
        buckets[sector]["cost_val"] += cv
        buckets[sector]["pnl_val"] += pnl_val
        label = f"{code} {name}".strip()
        if label:
            buckets[sector]["symbols"].append(label)
        total_market_val += mv

    ordered_keys: List[str] = []
    for s in SECTOR_ORDER:
        if s in buckets and s not in ordered_keys:
            ordered_keys.append(s)
    for s in buckets:
        if s not in ordered_keys:
            ordered_keys.append(s)

    summary_list: List[Dict[str, Any]] = []
    for s in ordered_keys:
        data = buckets[s]
        mv = data["market_val"]
        pnl_val = data["pnl_val"]
        weight = (mv / total_market_val * 100.0) if total_market_val > 0 else 0.0
        roi = (pnl_val / data["cost_val"] * 100.0) if data["cost_val"] > 0 else None
        summary_list.append(
            {
                "sector": s,
                "count": data["count"],
                "market_val": mv,
                "pnl_val": pnl_val,
                "roi": roi,
                "weight": weight,
                "symbols": data["symbols"],
            }
        )

    summary_list.sort(key=lambda x: (x["weight"], x["count"]), reverse=True)
    return summary_list


def generate_html_report(
    title: str = "台股投資組合分析報告",
    subtitle: str = "細分持股族群配置、損益表現與即時檢索明細",
    summary_metrics: Optional[List[Dict[str, Any]]] = None,
    holdings: Optional[List[Dict[str, Any]]] = None,
    notes: Optional[List[str]] = None,
    sector_map: Optional[Dict[str, str]] = None,
    output_path: str = "portfolio_report.html",
) -> str:
    """
    生成優化後的單頁式台股投資組合 HTML 報告。

    Args:
        title: 報告主標題
        subtitle: 報告副標題
        summary_metrics: 頂部 KPI 卡片列表，例如 [{"label": "投組總市值", "value": "NT$ 2,450,000", "delta": "+4.8%", "tone": "up"}]
        holdings: 持股明細字典列表，建議包含「代號」「名稱」「股數」「均價」「現價」「市值」「損益」「報酬率」「訊號」，可選填「族群」
        notes: 觀察重點與操作備忘列表
        sector_map: 自訂股票代號 -> 細分族群對照表
        output_path: 輸出 HTML 檔名或路徑

    Returns:
        生成的 HTML 檔案絕對路徑
    """
    if summary_metrics is None:
        summary_metrics = [
            {"label": "投組總市值", "value": "NT$ 2,485,000", "delta": "+3.42%", "tone": "up"},
            {"label": "未實現損益", "value": "+NT$ 312,600", "delta": "+14.39%", "tone": "up"},
            {"label": "持有標的數", "value": "8 檔", "delta": "涵蓋 7 個細分族群", "tone": "neutral"},
            {"label": "最大單一族群", "value": "AI 伺服器與雲端代工", "delta": "權重 28.4%", "tone": "warn"},
        ]

    if holdings is None:
        holdings = [
            {
                "代號": "3081",
                "名稱": "聯亞",
                "股數": "1,000",
                "均價": "315.0",
                "現價": "368.0",
                "市值": "368,000",
                "損益": "+53,000",
                "報酬率": "+16.83%",
                "訊號": "站上均線",
            },
            {
                "代號": "6683",
                "名稱": "雍智科技",
                "股數": "1,000",
                "均價": "288.0",
                "現價": "312.0",
                "市值": "312,000",
                "損益": "+24,000",
                "報酬率": "+8.33%",
                "訊號": "量縮整理",
            },
            {
                "代號": "6416",
                "名稱": "瑞祺電通",
                "股數": "2,000",
                "均價": "132.0",
                "現價": "127.5",
                "市值": "255,000",
                "損益": "-9,000",
                "報酬率": "-3.41%",
                "訊號": "觀察支撐",
            },
            {
                "代號": "3529",
                "名稱": "力旺",
                "股數": "100",
                "均價": "2,450.0",
                "現價": "2,780.0",
                "市值": "278,000",
                "損益": "+33,000",
                "報酬率": "+13.47%",
                "訊號": "多頭排列",
            },
            {
                "代號": "2382",
                "名稱": "廣達",
                "股數": "1,500",
                "均價": "264.0",
                "現價": "295.0",
                "市值": "442,500",
                "損益": "+46,500",
                "報酬率": "+11.74%",
                "訊號": "法人買超",
            },
            {
                "代號": "3231",
                "名稱": "緯創",
                "股數": "2,000",
                "均價": "114.0",
                "現價": "132.0",
                "市值": "264,000",
                "損益": "+36,000",
                "報酬率": "+15.79%",
                "訊號": "突破區間",
            },
            {
                "代號": "6919",
                "名稱": "康霈",
                "股數": "500",
                "均價": "590.0",
                "現價": "564.0",
                "市值": "282,000",
                "損益": "-13,000",
                "報酬率": "-4.41%",
                "訊號": "區間震盪",
            },
            {
                "代號": "006208",
                "名稱": "富邦台50",
                "股數": "2,000",
                "均價": "108.5",
                "現價": "126.75",
                "市值": "253,500",
                "損益": "+36,500",
                "報酬率": "+16.82%",
                "訊號": "核心配置",
            },
        ]

    if notes is None:
        notes = [
            "細分族群已依標的屬性拆分為矽光子／光通訊、半導體測試、矽智財、AI 伺服器、網通資安、生技與市值型 ETF，避免將不同驅動邏輯的科技股混為一談。",
            "建議定期檢視單一細分族群權重是否超過警戒線（如 30%），並在均線乖離擴大或法人籌碼轉弱時分批調整。",
            "所有介面圖示皆採用統一尺寸的 SVG 線條圖示，確保在桌機、行動裝置與列印模式下維持一致的視覺清晰度。",
        ]

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 1. 整理持股並補齊細分族群欄位
    enriched_holdings: List[Dict[str, Any]] = []
    for item in holdings:
        row = dict(item)
        code = str(row.get("代號", row.get("code", ""))).strip()
        name = str(row.get("名稱", row.get("name", ""))).strip()
        explicit = row.get("族群", row.get("sector"))
        sector = classify_holding_sector(code=code, name=name, explicit_sector=explicit, sector_map=sector_map)
        row["族群"] = sector
        enriched_holdings.append(row)

    sector_summary = _build_sector_summary(enriched_holdings, sector_map=sector_map)

    # 2. 產生頂部 KPI 卡片 HTML
    kpi_cards_html = ""
    for m in summary_metrics:
        label = html.escape(str(m.get("label", "")))
        value = html.escape(str(m.get("value", "")))
        delta = html.escape(str(m.get("delta", "")))
        tone = str(m.get("tone", "neutral")).lower()
        tone_class = f"tone-{tone}" if tone in ("up", "down", "warn", "neutral") else "tone-neutral"
        delta_html = f'<span class="kpi-delta {tone_class}">{delta}</span>' if delta else ""
        kpi_cards_html += f"""
        <article class="kpi-card">
            <div class="kpi-top">
                <span class="kpi-label">{label}</span>
                {delta_html}
            </div>
            <div class="kpi-value">{value}</div>
        </article>
        """

    # 3. 產生細分族群總覽卡片與篩選按鈕
    sector_cards_html = ""
    sector_filter_options_html = '<option value="">全部細分族群</option>\n'
    for s_info in sector_summary:
        s_name = s_info["sector"]
        escaped_s = html.escape(s_name)
        weight = s_info["weight"]
        pnl_val = s_info["pnl_val"]
        roi = s_info["roi"]
        count = s_info["count"]
        symbols_str = html.escape("、".join(s_info["symbols"])) if s_info["symbols"] else "—"

        pnl_sign = "+" if pnl_val > 0 else ""
        pnl_text = f"{pnl_sign}{pnl_val:,.0f}" if pnl_val != 0 else "0"
        roi_text = f" ({pnl_sign}{roi:.2f}%)" if roi is not None else ""
        pnl_tone = "pos" if pnl_val > 0 else ("neg" if pnl_val < 0 else "flat")

        sector_filter_options_html += f'<option value="{escaped_s}">{escaped_s} ({count})</option>\n'
        sector_cards_html += f"""
        <div class="sector-card" onclick="selectSectorFilter('{escaped_s}')" title="點擊以此族群篩選明細">
            <div class="sector-card-head">
                <span class="sector-name">{escaped_s}</span>
                <span class="sector-count">{count} 檔</span>
            </div>
            <div class="sector-weight-row">
                <span class="sector-weight-val">權重 {weight:.1f}%</span>
                <span class="sector-pnl pnl-{pnl_tone}">損益 {pnl_text}{roi_text}</span>
            </div>
            <div class="progress-track">
                <div class="progress-fill" style="width: {min(weight, 100):.1f}%;"></div>
            </div>
            <div class="sector-symbols">{symbols_str}</div>
        </div>
        """

    # 4. 產生持股明細表（族群緊鄰名稱，方便快速對照）
    preferred_order = ["代號", "名稱", "族群", "股數", "均價", "現價", "市值", "損益", "報酬率", "訊號"]
    all_keys: List[str] = []
    for k in preferred_order:
        if any(k in r for r in enriched_holdings):
            all_keys.append(k)
    for r in enriched_holdings:
        for k in r.keys():
            if k not in all_keys and k not in ("code", "name", "sector", "market_value", "cost_value", "pnl"):
                all_keys.append(k)

    th_cells = "".join(
        f'<th onclick="sortTable({idx})" data-col="{idx}">'
        f'<span class="th-inner">{html.escape(str(col))}{ICONS["sort"]}</span></th>'
        for idx, col in enumerate(all_keys)
    )

    tbody_rows = ""
    for row in enriched_holdings:
        sector_val = html.escape(str(row.get("族群", "其他持股")))
        td_cells = ""
        for col in all_keys:
            raw_val = str(row.get(col, ""))
            esc_val = html.escape(raw_val)
            num_val = _parse_number(raw_val)

            if col == "族群":
                cell_inner = f'<span class="tag-sector">{esc_val}</span>'
            elif col in ("損益", "報酬率") and num_val is not None:
                if num_val > 0:
                    cell_inner = f'<span class="num-pos">{esc_val}</span>'
                elif num_val < 0:
                    cell_inner = f'<span class="num-neg">{esc_val}</span>'
                else:
                    cell_inner = f'<span class="num-flat">{esc_val}</span>'
            elif col == "訊號":
                cell_inner = f'<span class="tag-signal">{esc_val}</span>'
            elif col in ("股數", "均價", "現價", "市值", "損益", "報酬率"):
                cell_inner = f'<span class="num-col">{esc_val}</span>'
            else:
                cell_inner = esc_val

            td_cells += f"<td>{cell_inner}</td>"

        tbody_rows += f'<tr data-sector="{sector_val}">{td_cells}</tr>\n'

    # 5. 產生觀察重點清單
    notes_items_html = "".join(f"<li>{html.escape(str(n))}</li>" for n in notes)

    # 6. 組合完整 HTML
    full_html = f"""<!DOCTYPE html>
<html lang="zh-Hant" data-theme="light">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{html.escape(title)}</title>
    <style>
        :root {{
            --bg-canvas: #f4f6f9;
            --bg-surface: #ffffff;
            --bg-subtle: #eef2f6;
            --bg-hover: #f8fafc;
            --text-primary: #111827;
            --text-secondary: #4b5563;
            --text-muted: #6b7280;
            --border-color: #e5e7eb;
            --brand-primary: #1d4ed8;
            --brand-soft: #eff6ff;
            --up-color: #dc2626;
            --up-bg: #fef2f2;
            --down-color: #059669;
            --down-bg: #ecfdf5;
            --warn-color: #b45309;
            --warn-bg: #fffbeb;
            --shadow-card: 0 1px 2px rgba(15, 23, 42, 0.05), 0 4px 12px rgba(15, 23, 42, 0.03);
            --radius-sm: 8px;
            --radius-md: 12px;
            --radius-lg: 16px;
        }}

        [data-theme="dark"] {{
            --bg-canvas: #0b1120;
            --bg-surface: #111827;
            --bg-subtle: #1e293b;
            --bg-hover: #172033;
            --text-primary: #f9fafb;
            --text-secondary: #cbd5e1;
            --text-muted: #94a3b8;
            --border-color: #1f2937;
            --brand-primary: #60a5fa;
            --brand-soft: rgba(96, 165, 250, 0.14);
            --up-color: #f87171;
            --up-bg: rgba(248, 113, 113, 0.15);
            --down-color: #34d399;
            --down-bg: rgba(52, 211, 153, 0.15);
            --warn-color: #fbbf24;
            --warn-bg: rgba(251, 191, 36, 0.15);
            --shadow-card: 0 2px 8px rgba(0, 0, 0, 0.35);
        }}

        *, *::before, *::after {{
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }}

        html {{
            scroll-behavior: smooth;
        }}

        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans TC", "PingFang TC", "Microsoft JhengHei", sans-serif;
            background-color: var(--bg-canvas);
            color: var(--text-primary);
            line-height: 1.6;
            -webkit-font-smoothing: antialiased;
            transition: background-color 0.2s ease, color 0.2s ease;
        }}

        /* 統一 SVG 圖示尺寸與對齊 */
        .icon {{
            width: 20px;
            height: 20px;
            flex-shrink: 0;
            display: inline-block;
            vertical-align: middle;
        }}

        .icon-brand {{
            width: 22px;
            height: 22px;
            color: var(--brand-primary);
        }}

        .icon-sm {{
            width: 16px;
            height: 16px;
            flex-shrink: 0;
            display: inline-block;
            vertical-align: middle;
        }}

        .icon-sort {{
            width: 14px;
            height: 14px;
            opacity: 0.55;
            flex-shrink: 0;
        }}

        /* 頂部導覽列 */
        .topbar {{
            position: sticky;
            top: 0;
            z-index: 50;
            background: var(--bg-surface);
            border-bottom: 1px solid var(--border-color);
            backdrop-filter: blur(10px);
        }}

        .topbar-inner {{
            max-width: 1280px;
            margin: 0 auto;
            padding: 0.75rem 1.5rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 1rem;
            flex-wrap: wrap;
        }}

        .brand-mark {{
            display: inline-flex;
            align-items: center;
            gap: 0.6rem;
            font-weight: 700;
            font-size: 1rem;
            color: var(--text-primary);
            text-decoration: none;
        }}

        .brand-logo-box {{
            width: 34px;
            height: 34px;
            border-radius: var(--radius-sm);
            background: var(--brand-soft);
            border: 1px solid var(--border-color);
            display: inline-flex;
            align-items: center;
            justify-content: center;
        }}

        .nav-group {{
            display: flex;
            align-items: center;
            gap: 1.25rem;
            flex-wrap: wrap;
        }}

        .nav-item {{
            color: var(--text-secondary);
            text-decoration: none;
            font-size: 0.9rem;
            font-weight: 500;
            padding: 0.25rem 0;
            border-bottom: 2px solid transparent;
            transition: color 0.15s ease, border-color 0.15s ease;
        }}

        .nav-item:hover {{
            color: var(--brand-primary);
            border-bottom-color: var(--brand-primary);
        }}

        .toolbar-actions {{
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }}

        .action-btn {{
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            background: var(--bg-subtle);
            color: var(--text-primary);
            border: 1px solid var(--border-color);
            border-radius: var(--radius-sm);
            padding: 0.42rem 0.8rem;
            font-size: 0.85rem;
            font-weight: 500;
            cursor: pointer;
            transition: border-color 0.15s ease, background-color 0.15s ease;
        }}

        .action-btn:hover {{
            border-color: var(--brand-primary);
            background: var(--brand-soft);
        }}

        /* 主內容容器 */
        .page-container {{
            max-width: 1280px;
            margin: 0 auto;
            padding: 2rem 1.5rem 3.5rem;
        }}

        /* 報告標題區 */
        .page-header {{
            display: flex;
            justify-content: space-between;
            align-items: flex-end;
            gap: 1rem;
            flex-wrap: wrap;
            margin-bottom: 1.75rem;
        }}

        .page-title {{
            font-size: 1.75rem;
            font-weight: 700;
            letter-spacing: -0.02em;
            line-height: 1.25;
        }}

        .page-subtitle {{
            color: var(--text-secondary);
            font-size: 0.95rem;
            margin-top: 0.3rem;
        }}

        .timestamp-pill {{
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            background: var(--bg-surface);
            border: 1px solid var(--border-color);
            color: var(--text-secondary);
            font-size: 0.82rem;
            padding: 0.4rem 0.85rem;
            border-radius: 999px;
            box-shadow: var(--shadow-card);
        }}

        /* 區塊卡片 */
        .panel {{
            background: var(--bg-surface);
            border: 1px solid var(--border-color);
            border-radius: var(--radius-lg);
            padding: 1.5rem;
            margin-bottom: 1.5rem;
            box-shadow: var(--shadow-card);
        }}

        .panel-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 1rem;
            flex-wrap: wrap;
            margin-bottom: 1.15rem;
        }}

        .panel-title {{
            display: inline-flex;
            align-items: center;
            gap: 0.55rem;
            font-size: 1.15rem;
            font-weight: 600;
            color: var(--text-primary);
        }}

        /* KPI 總覽網格 */
        .kpi-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
            gap: 1rem;
            margin-bottom: 1.5rem;
        }}

        .kpi-card {{
            background: var(--bg-surface);
            border: 1px solid var(--border-color);
            border-radius: var(--radius-md);
            padding: 1.2rem 1.35rem;
            box-shadow: var(--shadow-card);
        }}

        .kpi-top {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 0.5rem;
            margin-bottom: 0.5rem;
        }}

        .kpi-label {{
            font-size: 0.85rem;
            font-weight: 500;
            color: var(--text-secondary);
        }}

        .kpi-value {{
            font-size: 1.55rem;
            font-weight: 700;
            letter-spacing: -0.01em;
            font-variant-numeric: tabular-nums;
        }}

        .kpi-delta {{
            font-size: 0.75rem;
            font-weight: 600;
            padding: 0.15rem 0.55rem;
            border-radius: 999px;
            white-space: nowrap;
        }}

        .tone-up {{ background: var(--up-bg); color: var(--up-color); }}
        .tone-down {{ background: var(--down-bg); color: var(--down-color); }}
        .tone-warn {{ background: var(--warn-bg); color: var(--warn-color); }}
        .tone-neutral {{ background: var(--bg-subtle); color: var(--text-secondary); }}

        /* 細分持股族群網格 */
        .sector-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(255px, 1fr));
            gap: 1rem;
        }}

        .sector-card {{
            border: 1px solid var(--border-color);
            border-radius: var(--radius-md);
            padding: 1rem 1.1rem;
            background: var(--bg-canvas);
            cursor: pointer;
            transition: border-color 0.15s ease, transform 0.15s ease, background-color 0.15s ease;
        }}

        .sector-card:hover {{
            border-color: var(--brand-primary);
            background: var(--bg-hover);
            transform: translateY(-1px);
        }}

        .sector-card-head {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 0.5rem;
            margin-bottom: 0.45rem;
        }}

        .sector-name {{
            font-weight: 600;
            font-size: 0.98rem;
            color: var(--text-primary);
        }}

        .sector-count {{
            font-size: 0.75rem;
            font-weight: 600;
            color: var(--text-secondary);
            background: var(--bg-surface);
            border: 1px solid var(--border-color);
            padding: 0.1rem 0.5rem;
            border-radius: 999px;
        }}

        .sector-weight-row {{
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            gap: 0.5rem;
            font-size: 0.84rem;
            margin-bottom: 0.55rem;
            font-variant-numeric: tabular-nums;
        }}

        .sector-weight-val {{
            font-weight: 600;
            color: var(--brand-primary);
        }}

        .sector-pnl.pnl-pos {{ color: var(--up-color); font-weight: 600; }}
        .sector-pnl.pnl-neg {{ color: var(--down-color); font-weight: 600; }}
        .sector-pnl.pnl-flat {{ color: var(--text-muted); }}

        .progress-track {{
            width: 100%;
            height: 6px;
            background: var(--border-color);
            border-radius: 999px;
            overflow: hidden;
            margin-bottom: 0.65rem;
        }}

        .progress-fill {{
            height: 100%;
            background: var(--brand-primary);
            border-radius: 999px;
        }}

        .sector-symbols {{
            font-size: 0.8rem;
            color: var(--text-muted);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        /* 篩選與搜尋工具列 */
        .filter-controls {{
            display: flex;
            align-items: center;
            gap: 0.65rem;
            flex-wrap: wrap;
        }}

        .search-box {{
            position: relative;
            display: inline-flex;
            align-items: center;
        }}

        .search-box .icon-sm {{
            position: absolute;
            left: 0.7rem;
            color: var(--text-muted);
            pointer-events: none;
        }}

        .search-input, .select-filter {{
            height: 36px;
            border: 1px solid var(--border-color);
            border-radius: var(--radius-sm);
            background: var(--bg-subtle);
            color: var(--text-primary);
            font-size: 0.88rem;
            outline: none;
            transition: border-color 0.15s ease;
        }}

        .search-input {{
            padding: 0 0.75rem 0 2.1rem;
            min-width: 210px;
        }}

        .select-filter {{
            padding: 0 0.75rem;
            cursor: pointer;
        }}

        .search-input:focus, .select-filter:focus {{
            border-color: var(--brand-primary);
        }}

        .result-counter {{
            font-size: 0.84rem;
            color: var(--text-muted);
            font-variant-numeric: tabular-nums;
        }}

        /* 持股明細表格 */
        .table-wrap {{
            width: 100%;
            overflow-x: auto;
            border: 1px solid var(--border-color);
            border-radius: var(--radius-md);
        }}

        table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 0.9rem;
        }}

        thead th {{
            position: sticky;
            top: 0;
            background: var(--bg-subtle);
            color: var(--text-secondary);
            font-weight: 600;
            padding: 0.75rem 0.9rem;
            border-bottom: 1px solid var(--border-color);
            text-align: left;
            cursor: pointer;
            user-select: none;
            white-space: nowrap;
        }}

        thead th:hover {{
            color: var(--brand-primary);
        }}

        .th-inner {{
            display: inline-flex;
            align-items: center;
            gap: 0.3rem;
        }}

        tbody td {{
            padding: 0.75rem 0.9rem;
            border-bottom: 1px solid var(--border-color);
            vertical-align: middle;
            white-space: nowrap;
        }}

        tbody tr:last-child td {{
            border-bottom: none;
        }}

        tbody tr:hover {{
            background: var(--bg-hover);
        }}

        .num-col {{
            font-variant-numeric: tabular-nums;
        }}

        .num-pos {{
            color: var(--up-color);
            font-weight: 600;
            font-variant-numeric: tabular-nums;
        }}

        .num-neg {{
            color: var(--down-color);
            font-weight: 600;
            font-variant-numeric: tabular-nums;
        }}

        .num-flat {{
            color: var(--text-muted);
            font-variant-numeric: tabular-nums;
        }}

        .tag-sector {{
            display: inline-block;
            background: var(--brand-soft);
            color: var(--brand-primary);
            font-size: 0.78rem;
            font-weight: 600;
            padding: 0.18rem 0.55rem;
            border-radius: 6px;
        }}

        .tag-signal {{
            display: inline-block;
            background: var(--bg-subtle);
            color: var(--text-secondary);
            border: 1px solid var(--border-color);
            font-size: 0.78rem;
            font-weight: 500;
            padding: 0.15rem 0.5rem;
            border-radius: 999px;
        }}

        /* 觀察重點清單 */
        .notes-list {{
            padding-left: 1.25rem;
            color: var(--text-secondary);
            font-size: 0.92rem;
        }}

        .notes-list li + li {{
            margin-top: 0.5rem;
        }}

        /* 頁尾 */
        .page-footer {{
            text-align: center;
            color: var(--text-muted);
            font-size: 0.82rem;
            margin-top: 2rem;
        }}

        /* 響應式與列印樣式 */
        @media (max-width: 640px) {{
            .page-container {{
                padding: 1.25rem 1rem 2.5rem;
            }}
            .page-title {{
                font-size: 1.45rem;
            }}
            .search-input {{
                min-width: 100%;
            }}
            .filter-controls {{
                width: 100%;
            }}
        }}

        @media print {{
            .topbar, .filter-controls {{
                display: none !important;
            }}
            body {{
                background: #ffffff !important;
                color: #111827 !important;
            }}
            .panel, .kpi-card, .sector-card {{
                box-shadow: none !important;
                break-inside: avoid;
            }}
        }}
    </style>
</head>
<body>
    <header class="topbar">
        <div class="topbar-inner">
            <a href="#top" class="brand-mark">
                <span class="brand-logo-box">{ICONS["brand"]}</span>
                <span>TW Portfolio Report</span>
            </a>
            <nav class="nav-group" aria-label="報告章節導覽">
                <a href="#overview" class="nav-item">總覽指標</a>
                <a href="#sectors" class="nav-item">細分族群</a>
                <a href="#holdings" class="nav-item">持股明細</a>
                <a href="#notes" class="nav-item">重點備忘</a>
            </nav>
            <div class="toolbar-actions">
                <button type="button" class="action-btn" onclick="toggleTheme()" id="themeBtn">
                    {ICONS["theme"]}<span>深色模式</span>
                </button>
                <button type="button" class="action-btn" onclick="window.print()">
                    {ICONS["print"]}<span>列印報告</span>
                </button>
            </div>
        </div>
    </header>

    <main id="top" class="page-container">
        <div class="page-header">
            <div>
                <h1 class="page-title">{html.escape(title)}</h1>
                <p class="page-subtitle">{html.escape(subtitle)}</p>
            </div>
            <div class="timestamp-pill">
                {ICONS["clock"]}<span>更新時間：{generated_at}</span>
            </div>
        </div>

        <section id="overview" class="kpi-grid" aria-label="核心指標總覽">
            {kpi_cards_html}
        </section>

        <section id="sectors" class="panel">
            <div class="panel-header">
                <h2 class="panel-title">{ICONS["sectors"]}<span>細分持股族群配置</span></h2>
                <button type="button" class="action-btn" onclick="selectSectorFilter('')">顯示全部族群</button>
            </div>
            <div class="sector-grid">
                {sector_cards_html}
            </div>
        </section>

        <section id="holdings" class="panel">
            <div class="panel-header">
                <h2 class="panel-title">{ICONS["table"]}<span>持股明細表</span></h2>
                <div class="filter-controls">
                    <div class="search-box">
                        {ICONS["search"]}
                        <input type="text" id="keywordInput" class="search-input"
                               oninput="applyHoldingsFilter()" placeholder="搜尋代號、名稱或訊號...">
                    </div>
                    <select id="sectorSelect" class="select-filter" onchange="applyHoldingsFilter()" aria-label="依細分族群篩選">
                        {sector_filter_options_html}
                    </select>
                    <span id="holdingsCount" class="result-counter">共 {len(enriched_holdings)} 檔</span>
                </div>
            </div>
            <div class="table-wrap">
                <table id="holdingsTable">
                    <thead>
                        <tr>{th_cells}</tr>
                    </thead>
                    <tbody>
                        {tbody_rows}
                    </tbody>
                </table>
            </div>
        </section>

        <section id="notes" class="panel">
            <div class="panel-header">
                <h2 class="panel-title">{ICONS["notes"]}<span>觀察重點與備忘</span></h2>
            </div>
            <ul class="notes-list">
                {notes_items_html}
            </ul>
        </section>

        <footer class="page-footer">
            Generated by generate_report.py &bull; Unified UI &amp; Granular Sector Breakdown
        </footer>
    </main>

    <script>
        function toggleTheme() {{
            const root = document.documentElement;
            const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
            root.setAttribute("data-theme", next);
            localStorage.setItem("tw-portfolio-theme", next);
        }}

        (function initTheme() {{
            const saved = localStorage.getItem("tw-portfolio-theme");
            if (saved === "dark" || saved === "light") {{
                document.documentElement.setAttribute("data-theme", saved);
            }}
        }})();

        function selectSectorFilter(sectorName) {{
            const selectEl = document.getElementById("sectorSelect");
            if (selectEl) {{
                selectEl.value = sectorName;
            }}
            applyHoldingsFilter();
            const tableSec = document.getElementById("holdings");
            if (tableSec) {{
                tableSec.scrollIntoView({{ behavior: "smooth", block: "start" }});
            }}
        }}

        function applyHoldingsFilter() {{
            const kwEl = document.getElementById("keywordInput");
            const secEl = document.getElementById("sectorSelect");
            const table = document.getElementById("holdingsTable");
            if (!table) return;

            const kw = (kwEl ? kwEl.value : "").trim().toLowerCase();
            const targetSector = secEl ? secEl.value : "";
            const rows = table.tBodies[0].rows;
            let visible = 0;

            for (let i = 0; i < rows.length; i++) {{
                const row = rows[i];
                const rowSector = row.getAttribute("data-sector") || "";
                const rowText = (row.textContent || "").toLowerCase();
                const matchSector = !targetSector || rowSector === targetSector;
                const matchKw = !kw || rowText.indexOf(kw) > -1;

                if (matchSector && matchKw) {{
                    row.style.display = "";
                    visible++;
                }} else {{
                    row.style.display = "none";
                }}
            }}

            const counter = document.getElementById("holdingsCount");
            if (counter) {{
                counter.textContent = `顯示 ${{visible}} / ${{rows.length}} 檔`;
            }}
        }}

        const sortState = {{}};
        function sortTable(colIndex) {{
            const table = document.getElementById("holdingsTable");
            if (!table) return;
            const tbody = table.tBodies[0];
            const rows = Array.from(tbody.rows);
            const asc = !sortState[colIndex];
            sortState[colIndex] = asc;

            rows.sort((a, b) => {{
                const aText = (a.cells[colIndex]?.textContent || "").trim();
                const bText = (b.cells[colIndex]?.textContent || "").trim();
                const aNum = parseFloat(aText.replace(/[^0-9.-]+/g, ""));
                const bNum = parseFloat(bText.replace(/[^0-9.-]+/g, ""));

                if (!Number.isNaN(aNum) && !Number.isNaN(bNum)) {{
                    return asc ? aNum - bNum : bNum - aNum;
                }}
                return asc
                    ? aText.localeCompare(bText, "zh-Hant")
                    : bText.localeCompare(aText, "zh-Hant");
            }});

            rows.forEach((r) => tbody.appendChild(r));
        }}
    </script>
</body>
</html>
"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(full_html)

    return os.path.abspath(output_path)


if __name__ == "__main__":
    generated = generate_html_report(output_path="portfolio_report.html")
    print(f"已產生報告：{generated}")

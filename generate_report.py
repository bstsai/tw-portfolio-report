from datetime import datetime, date
from zoneinfo import ZoneInfo
import pandas as pd
import yfinance as yf

TZ_TW = ZoneInfo("Asia/Taipei")

# 依投資比重由高至低排列（1～14 名）
PORTFOLIO = [
    {"rank": 1, "name": "聯亞", "ticker": "3081.TWO", "note": "矽光需求強勁、大幅擴產；觀察 2027 產能進度與折舊對高毛利影響。"},
    {"rank": 2, "name": "瑞祺電通", "ticker": "6416.TW", "note": "法說釋出 BB 值 1.36 與 5 年長約利多；留意零組件漲價轉嫁進度。"},
    {"rank": 3, "name": "雍智科技", "ticker": "6683.TWO", "note": "前三季獲利提前創年度新高，短線震盪放大，嚴守月線與獲利紀律。"},
    {"rank": 4, "name": "台積電", "ticker": "2330.TW", "note": "營收創高、12/10 除息 7 元（12/9 最後買進日），均線多頭穩健。"},
    {"rank": 5, "name": "安碁資訊", "ticker": "6690.TWO", "note": "Q4 資安專案驗收傳統旺季，年底營收認列動能明確。"},
    {"rank": 6, "name": "旺矽", "ticker": "6223.TWO", "note": "明年營收與毛利展望強勁，但外資目標價分歧，留意整數關卡支撐。"},
    {"rank": 7, "name": "台達電", "ticker": "2308.TW", "note": "Q4 營收與 EPS 拚今年高峰，聚焦高功率電源、液冷與 800V HVDC。"},
    {"rank": 8, "name": "宏觀", "ticker": "6568.TWO", "note": "光通訊與車用 ASIC 穩健，股價處於近五年評價區間上緣整理。"},
    {"rank": 9, "name": "久元", "ticker": "6261.TWO", "note": "今明兩年資本支出逾 10 億元擴產，留意高支出對股利配發率影響。"},
    {"rank": 10, "name": "緯創", "ticker": "3231.TW", "note": "AI 伺服器組裝主力，近期籌碼觀望，觀察季線防守與法人動向。"},
    {"rank": 11, "name": "力旺", "ticker": "3529.TWO", "note": "加速多廠 2 奈米與安全 IP 驗證，技術面觀察 2,100 元底部支撐。"},
    {"rank": 12, "name": "緯穎", "ticker": "6669.TW", "note": "高波動伺服器標的，出現長黑或失守月線時須嚴控減碼風險。"},
    {"rank": 13, "name": "台光電", "ticker": "2383.TW", "note": "高階 CCL 與次世代網通材料業績能見度高，沿短期均線偏多追蹤。"},
    {"rank": 14, "name": "瑞昱", "ticker": "2379.TW", "note": "網通晶片年底庫存調整期，觀察 720～730 元區間築底與轉強訊號。"},
]

# 國際重大總經大事行事曆（已換算為台灣時間 CST）
# 每月初或需要時可在此更新當月/次月重要經濟數據公布時程
MACRO_EVENTS = [
    {
        "date": "2026-12-04",
        "time_tw": "21:30 CST（美東 08:30 EST）",
        "title": "美國 11 月非農就業報告（NFP）與失業率",
        "impact": "高",
        "note": "市場高度聚焦新增非農就業人數、失業率與平均時薪，直接牽動美債殖利率、美元及費半／台股科技股開盤走勢。",
    },
    {
        "date": "2026-12-10",
        "time_tw": "03:00 CST（美東 12/09 14:00 EST）",
        "title": "美國聯準會（FOMC）利率決議與最新點陣圖",
        "impact": "高",
        "note": "留意基準利率決策、2027 年降息路徑點陣圖與鮑爾記者會談話，將主導年底前全球資金風險偏好。",
    },
    {
        "date": "2026-12-10",
        "time_tw": "21:30 CST（美東 08:30 EST）",
        "title": "美國 11 月消費者物價指數（CPI）",
        "impact": "高",
        "note": "檢視核心 CPI 與服務通膨黏著度，若高於預期恐引發科技股短線評價修正。",
    },
    {
        "date": "2026-12-18",
        "time_tw": "21:30 CST（美東 08:30 EST）",
        "title": "美國 11 月個人消費支出物價指數（PCE）",
        "impact": "中高",
        "note": "聯準會最重視的核心通膨指標，影響明年初利率政策預期。",
    },
    {
        "date": "2027-01-08",
        "time_tw": "21:30 CST（美東 08:30 EST）",
        "title": "美國 12 月非農就業報告（NFP）",
        "impact": "高",
        "note": "2027 年首份關鍵美國就業數據，決定開年第一季科技股與權值股資金動能。",
    },
]


def get_upcoming_macro_events(today_tw: date, days_ahead: int = 14) -> list[dict]:
    """篩選今天起算未來 days_ahead 天內的重大總經事件，並計算倒數天數"""
    upcoming = []
    for ev in MACRO_EVENTS:
        ev_date = date.fromisoformat(ev["date"])
        diff_days = (ev_date - today_tw).days
        if -1 <= diff_days <= days_ahead:
            if diff_days < 0:
                countdown = "昨日公布（留意盤後消化）"
                urgency = "past"
            elif diff_days == 0:
                countdown = "🔥 今晚公布"
                urgency = "today"
            elif diff_days == 1:
                countdown = "⚡ 明天公布"
                urgency = "tomorrow"
            else:
                countdown = f"{diff_days} 天後"
                urgency = "normal"

            upcoming.append({
                **ev,
                "diff_days": diff_days,
                "countdown": countdown,
                "urgency": urgency,
            })

    upcoming.sort(key=lambda x: x["diff_days"])
    return upcoming


def fetch_stock_metrics(ticker: str) -> dict:
    """抓取近 5 個月日線並計算 5MA / 20MA / 60MA 與當日漲跌"""
    df = yf.download(ticker, period="5mo", interval="1d", auto_adjust=True, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df = df.dropna(subset=["Close"])
    if len(df) < 2:
        raise ValueError(f"無法取得足夠行情資料：{ticker}")

    close = df["Close"]
    latest_price = float(close.iloc[-1])
    prev_price = float(close.iloc[-2])
    change = latest_price - prev_price
    change_pct = (change / prev_price) * 100 if prev_price else 0.0
    trade_date = df.index[-1].strftime("%Y-%m-%d")

    ma5 = float(close.rolling(5).mean().iloc[-1]) if len(close) >= 5 else None
    ma20 = float(close.rolling(20).mean().iloc[-1]) if len(close) >= 20 else None
    ma60 = float(close.rolling(60).mean().iloc[-1]) if len(close) >= 60 else None

    ma_pills = []
    for label, ma_val in [("5MA", ma5), ("20MA", ma20), ("60MA", ma60)]:
        if ma_val is not None:
            above = latest_price >= ma_val
            cls = "ma-up" if above else "ma-down"
            status = "站上" if above else "跌破"
            ma_pills.append(f'<span class="ma-pill {cls}">{status}{label} ({ma_val:,.1f})</span>')

    # 隔日操作建議判斷邏輯
    if change_pct <= -5.0 or (ma20 is not None and latest_price < ma20 and change_pct < -2.0):
        action_label = "警戒減碼"
        action_type = "trim"
        badge_class = "badge-trim"
        advice = "短線跌幅較重或失守月線，隔日開盤若反彈無力，建議評估減碼控管波動。"
    elif ma20 is not None and latest_price >= ma20 and change_pct >= 0:
        action_label = "偏多續抱"
        action_type = "buy"
        badge_class = "badge-buy"
        advice = "站穩 20MA 且走勢抗跌，沿短期均線偏多續抱，留意追高乖離。"
    else:
        action_label = "區間觀察"
        action_type = "watch"
        badge_class = "badge-watch"
        advice = "處於均線整理或震盪消化階段，觀察量縮止穩與關鍵支撐防守。"

    return {
        "trade_date": trade_date,
        "price": latest_price,
        "change": change,
        "change_pct": change_pct,
        "ma5": ma5,
        "ma20": ma20,
        "ma60": ma60,
        "ma_pills_html": "".join(ma_pills) if ma_pills else '<span class="ma-pill">資料不足</span>',
        "action_label": action_label,
        "action_type": action_type,
        "badge_class": badge_class,
        "advice": advice,
    }


def fmt_price(val: float | None) -> str:
    return f"{val:,.2f}" if val is not None else "-"


def build_macro_html(events: list[dict]) -> str:
    if not events:
        return """
        <section class="macro-section calm">
          <div class="macro-head">
            <span class="macro-title">🌐 國際重大總經大事提醒</span>
            <span class="macro-sub">未來 14 天內無表列高衝擊事件</span>
          </div>
        </section>
        """

    cards = []
    for ev in events:
        urgent_cls = "urgent" if ev["urgency"] in ("today", "tomorrow") else ""
        cards.append(f"""
        <div class="macro-card {urgent_cls}">
          <div class="macro-card-top">
            <span class="macro-countdown">{ev['countdown']}</span>
            <span class="macro-impact">衝擊度：{ev['impact']}</span>
          </div>
          <div class="macro-name">{ev['title']}</div>
          <div class="macro-time">📅 {ev['date']}｜{ev['time_tw']}</div>
          <div class="macro-note">{ev['note']}</div>
        </div>
        """)

    return f"""
    <section class="macro-section">
      <div class="macro-head">
        <span class="macro-title">🌐 國際重大總經大事提醒</span>
        <span class="macro-sub">已換算台灣時間（CST），數據公布前後請留意夜盤與隔日開盤波動</span>
      </div>
      <div class="macro-grid">
        {''.join(cards)}
      </div>
    </section>
    """


def build_html(rows: list[dict], macro_events: list[dict], generated_at: str, latest_market_date: str) -> str:
    up_count = sum(1 for r in rows if r["change"] > 0)
    down_count = sum(1 for r in rows if r["change"] < 0)
    flat_count = len(rows) - up_count - down_count
    alert_stocks = [r["name"] for r in rows if r["action_type"] == "trim"]
    alert_text = "、".join(alert_stocks) if alert_stocks else "無高風險警戒個股"

    macro_html = build_macro_html(macro_events)

    # 手機版卡片清單 HTML
    mobile_cards_html = []
    # 桌面版表格列 HTML
    desktop_rows_html = []

    for r in rows:
        is_up = r["change"] > 0
        is_down = r["change"] < 0
        arrow = "▲" if is_up else ("▼" if is_down else "▬")
        price_cls = "price-up" if is_up else ("price-down" if is_down else "price-flat")
        top_cls = "rank top" if r["rank"] <= 5 else "rank"

        # 1. 手機專屬單手閱讀卡片
        mobile_cards_html.append(f"""
        <article class="stock-card" data-filter="{r['action_type']}">
          <div class="sc-header">
            <div class="sc-title-group">
              <span class="{top_cls}">{r['rank']}</span>
              <div>
                <span class="sc-name">{r['name']}</span>
                <span class="sc-code">{r['ticker']}</span>
              </div>
            </div>
            <div class="sc-price-group {price_cls}">
              <div class="sc-price">{fmt_price(r['price'])}</div>
              <div class="sc-chg">{arrow} {abs(r['change']):.2f} ({r['change_pct']:+.2f}%)</div>
            </div>
          </div>

          <div class="sc-ma-row">
            {r['ma_pills_html']}
          </div>

          <div class="sc-action-box">
            <span class="badge {r['badge_class']}">{r['action_label']}</span>
            <p class="sc-advice">{r['advice']}</p>
            <p class="sc-note">💡 {r['note']}</p>
          </div>
        </article>
        """)

        # 2. 電腦寬螢幕表格列
        desktop_rows_html.append(f"""
        <tr data-filter="{r['action_type']}">
          <td><span class="{top_cls}">{r['rank']}</span></td>
          <td>
            <div class="stock-name">{r['name']}</div>
            <div class="stock-code">{r['ticker']}</div>
          </td>
          <td class="{price_cls}">
            {fmt_price(r['price'])}<br>
            {arrow} {abs(r['change']):.2f} ({r['change_pct']:+.2f}%)
          </td>
          <td>
            <div class="sc-ma-row">{r['ma_pills_html']}</div>
          </td>
          <td>
            <span class="badge {r['badge_class']}">{r['action_label']}</span>
            <div class="advice-text">{r['advice']}</div>
            <div class="note-text">💡 {r['note']}</div>
          </td>
        </tr>
        """)

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<title>每日持股均線與總經提醒（{latest_market_date}）</title>
<style>
  :root {{
    --bg: #f1f5f9;
    --card: #ffffff;
    --primary: #0f172a;
    --accent: #2563eb;
    --up: #dc2626;      /* 台股紅漲 */
    --up-bg: #fef2f2;
    --down: #16a34a;    /* 台股綠跌 */
    --down-bg: #f0fdf4;
    --warn: #d97706;
    --warn-bg: #fffbeb;
    --border: #e2e8f0;
    --text: #1e293b;
    --muted: #64748b;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "Microsoft JhengHei", sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
    padding: 14px 12px 36px;
    font-size: 15px;
  }}
  .container {{ max-width: 1160px; margin: 0 auto; }}

  /* 頂部標頭 */
  header {{
    background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
    color: #fff;
    padding: 20px 18px;
    border-radius: 14px;
    margin-bottom: 14px;
    box-shadow: 0 4px 12px rgba(15, 23, 42, 0.14);
  }}
  header h1 {{ font-size: 1.28rem; font-weight: 700; margin-bottom: 8px; letter-spacing: 0.3px; }}
  header .meta {{ font-size: 0.82rem; color: #dbeafe; display: flex; flex-wrap: wrap; gap: 6px 14px; }}

  /* 摘要數據列（手機 2 欄並排、電腦 3 欄） */
  .summary-grid {{
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 10px;
    margin-bottom: 14px;
  }}
  .stat-card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 14px;
    box-shadow: 0 1px 2px rgba(0,0,0,0.03);
  }}
  .stat-card.full-mobile {{ grid-column: span 2; }}
  .stat-card .k {{ font-size: 0.78rem; color: var(--muted); font-weight: 600; }}
  .stat-card .v {{ font-size: 1.15rem; font-weight: 700; color: var(--primary); margin-top: 3px; }}

  /* 國際重大總經提醒區塊 */
  .macro-section {{
    background: #fffbeb;
    border: 1px solid #fcd34d;
    border-left: 5px solid #d97706;
    border-radius: 12px;
    padding: 14px;
    margin-bottom: 16px;
  }}
  .macro-section.calm {{
    background: var(--card);
    border-color: var(--border);
    border-left-color: #64748b;
  }}
  .macro-head {{ margin-bottom: 10px; }}
  .macro-title {{ display: block; font-weight: 700; font-size: 1.02rem; color: #92400e; }}
  .macro-section.calm .macro-title {{ color: var(--primary); }}
  .macro-sub {{ display: block; font-size: 0.8rem; color: #78350f; margin-top: 2px; }}
  .macro-section.calm .macro-sub {{ color: var(--muted); }}
  .macro-grid {{
    display: grid;
    grid-template-columns: 1fr;
    gap: 10px;
  }}
  .macro-card {{
    background: #ffffff;
    border: 1px solid #fde68a;
    border-radius: 10px;
    padding: 12px;
  }}
  .macro-card.urgent {{
    border-color: #fca5a5;
    background: #fef2f2;
  }}
  .macro-card-top {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 6px;
  }}
  .macro-countdown {{
    background: #d97706;
    color: #fff;
    font-size: 0.76rem;
    font-weight: 700;
    padding: 2px 9px;
    border-radius: 999px;
  }}
  .macro-card.urgent .macro-countdown {{ background: #dc2626; }}
  .macro-impact {{ font-size: 0.76rem; font-weight: 700; color: #b91c1c; }}
  .macro-name {{ font-weight: 700; font-size: 0.96rem; color: var(--primary); margin-bottom: 3px; }}
  .macro-time {{ font-size: 0.8rem; color: #475569; font-weight: 600; margin-bottom: 5px; }}
  .macro-note {{ font-size: 0.83rem; color: #334155; }}

  /* 快速篩選列（適合手機大拇指點擊） */
  .filter-bar {{
    display: flex;
    gap: 8px;
    overflow-x: auto;
    padding-bottom: 6px;
    margin-bottom: 12px;
    scrollbar-width: none;
  }}
  .filter-bar::-webkit-scrollbar {{ display: none; }}
  .filter-btn {{
    border: 1px solid var(--border);
    background: var(--card);
    color: var(--text);
    padding: 7px 14px;
    border-radius: 999px;
    font-size: 0.84rem;
    font-weight: 600;
    white-space: nowrap;
    cursor: pointer;
  }}
  .filter-btn.active {{
    background: var(--primary);
    color: #fff;
    border-color: var(--primary);
  }}

  /* 通用元件：排名、漲跌色、均線膠囊、建議標籤 */
  .rank {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 26px; height: 26px; border-radius: 50%;
    background: #e2e8f0; color: var(--primary);
    font-weight: 700; font-size: 0.82rem; flex-shrink: 0;
  }}
  .rank.top {{ background: #1d4ed8; color: #fff; }}
  .price-up {{ color: var(--up); font-weight: 700; }}
  .price-down {{ color: var(--down); font-weight: 700; }}
  .price-flat {{ color: var(--muted); font-weight: 700; }}

  .sc-ma-row {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0; }}
  .ma-pill {{
    font-size: 0.76rem; font-weight: 600;
    padding: 3px 8px; border-radius: 6px;
    background: #f1f5f9; color: #475569;
  }}
  .ma-pill.ma-up {{ background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }}
  .ma-pill.ma-down {{ background: #f0fdf4; color: #15803d; border: 1px solid #bbf7d0; }}

  .badge {{
    display: inline-block; padding: 3px 9px; border-radius: 6px;
    font-size: 0.78rem; font-weight: 700; margin-bottom: 6px;
  }}
  .badge-buy {{ background: var(--up-bg); color: var(--up); border: 1px solid #fecaca; }}
  .badge-trim {{ background: var(--down-bg); color: var(--down); border: 1px solid #bbf7d0; }}
  .badge-watch {{ background: var(--warn-bg); color: var(--warn); border: 1px solid #fde68a; }}

  /* 手機版卡片清單（預設顯示） */
  .mobile-list {{ display: flex; flex-direction: column; gap: 12px; }}
  .stock-card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 14px 15px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.04);
  }}
  .sc-header {{
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
  }}
  .sc-title-group {{ display: flex; align-items: center; gap: 10px; }}
  .sc-name {{ display: block; font-size: 1.06rem; font-weight: 700; color: var(--primary); }}
  .sc-code {{ display: block; font-size: 0.78rem; color: var(--muted); }}
  .sc-price-group {{ text-align: right; }}
  .sc-price {{ font-size: 1.12rem; line-height: 1.2; }}
  .sc-chg {{ font-size: 0.82rem; margin-top: 2px; }}
  .sc-action-box {{
    background: #f8fafc;
    border-radius: 10px;
    padding: 10px 12px;
    border: 1px solid #edf2f7;
  }}
  .sc-advice {{ font-size: 0.88rem; color: var(--text); margin-bottom: 5px; }}
  .sc-note {{ font-size: 0.8rem; color: var(--muted); }}

  /* 桌面版表格（手機隱藏，螢幕 >= 860px 顯示） */
  .desktop-table-wrap {{ display: none; }}

  footer {{
    margin-top: 20px; text-align: center;
    font-size: 0.78rem; color: var(--muted); padding: 0 8px;
  }}

  @media (min-width: 860px) {{
    body {{ padding: 24px 20px; }}
    header {{ padding: 26px 30px; }}
    header h1 {{ font-size: 1.55rem; }}
    .summary-grid {{ grid-template-columns: repeat(3, 1fr); gap: 14px; }}
    .stat-card.full-mobile {{ grid-column: auto; }}
    .macro-grid {{ grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); }}
    .mobile-list {{ display: none; }}
    .desktop-table-wrap {{
      display: block;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow-x: auto;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ padding: 14px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
    th {{ background: #f8fafc; color: var(--primary); font-weight: 700; white-space: nowrap; }}
    tr:hover {{ background: #f8fafc; }}
    .stock-name {{ font-weight: 700; font-size: 0.98rem; color: var(--primary); }}
    .stock-code {{ font-size: 0.8rem; color: var(--muted); }}
    .sc-ma-row {{ margin: 0; }}
    .advice-text {{ font-size: 0.88rem; margin-bottom: 4px; }}
    .note-text {{ font-size: 0.8rem; color: var(--muted); }}
  }}
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>📊 每日持股追蹤與隔日操作建議</h1>
    <div class="meta">
      <span>📅 交易日：{latest_market_date}</span>
      <span>🕒 更新：{generated_at}（CST）</span>
      <span>💼 持股：{len(rows)} 檔（依比重排序）</span>
    </div>
  </header>

  <div class="summary-grid">
    <div class="stat-card">
      <div class="k">持股漲跌分布</div>
      <div class="v"><span style="color:var(--up)">{up_count} 漲</span> / <span style="color:var(--down)">{down_count} 跌</span></div>
    </div>
    <div class="stat-card">
      <div class="k">追蹤均線週期</div>
      <div class="v">5MA / 20MA / 60MA</div>
    </div>
    <div class="stat-card full-mobile">
      <div class="k">隔日警戒減碼名單</div>
      <div class="v" style="font-size:1rem;color:var(--warn)">{alert_text}</div>
    </div>
  </div>

  {macro_html}

  <div class="filter-bar" role="tablist" aria-label="持股操作篩選">
    <button class="filter-btn active" onclick="filterStocks('all', this)">全部 ({len(rows)})</button>
    <button class="filter-btn" onclick="filterStocks('trim', this)">⚠️ 警戒減碼 ({sum(1 for r in rows if r['action_type']=='trim')})</button>
    <button class="filter-btn" onclick="filterStocks('buy', this)">🔥 偏多續抱 ({sum(1 for r in rows if r['action_type']=='buy')})</button>
    <button class="filter-btn" onclick="filterStocks('watch', this)">👀 區間觀察 ({sum(1 for r in rows if r['action_type']=='watch')})</button>
  </div>

  <!-- 手機直向單手閱讀卡片區 -->
  <section class="mobile-list" id="mobileList">
    {''.join(mobile_cards_html)}
  </section>

  <!-- 電腦寬螢幕表格區 -->
  <section class="desktop-table-wrap">
    <table>
      <thead>
        <tr>
          <th style="width:60px;">比重</th>
          <th style="width:120px;">股名/代號</th>
          <th style="width:125px;">收盤/漲跌</th>
          <th style="width:270px;">均線站上/跌破狀態</th>
          <th>隔日操作建議與重點</th>
        </tr>
      </thead>
      <tbody id="desktopTableBody">
        {''.join(desktop_rows_html)}
      </tbody>
    </table>
  </section>

  <footer>
    免責聲明：本頁面由自動化腳本抓取公開行情產出，僅供個人投資追蹤與研究參考，不構成任何買賣建議。
  </footer>
</div>

<script>
  function filterStocks(type, btn) {{
    document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');

    document.querySelectorAll('[data-filter]').forEach(el => {{
      if (type === 'all' || el.getAttribute('data-filter') === type) {{
        el.style.display = '';
      }} else {{
        el.style.display = 'none';
      }}
    }});
  }}
</script>
</body>
</html>
"""


def main() -> None:
    now_tw = datetime.now(TZ_TW)
    generated_at = now_tw.strftime("%Y-%m-%d %H:%M:%S")

    results = []
    for item in PORTFOLIO:
        metrics = fetch_stock_metrics(item["ticker"])
        results.append({**item, **metrics})

    latest_market_date = results[0]["trade_date"] if results else now_tw.strftime("%Y-%m-%d")
    upcoming_events = get_upcoming_macro_events(now_tw.date(), days_ahead=14)
    html = build_html(
        results,
        macro_events=upcoming_events,
        generated_at=generated_at,
        latest_market_date=latest_market_date,
    )

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Generated mobile-friendly index.html for market date {latest_market_date}")


if __name__ == "__main__":
    main()

from datetime import datetime, date
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
import pandas as pd
import yfinance as yf

TZ_TW = ZoneInfo("Asia/Taipei")
NEWS_CACHE_FILE = "news_cache.json"

# 依投資比重由高至低排列（1～14 名）
PORTFOLIO = [
    {"rank": 1, "name": "聯亞", "ticker": "3081.TWO", "query": "聯亞 3081 法說 OR 矽光 OR 營收", "note": "矽光擴產題材，觀察 2027 產能進度與折舊對高毛利影響。"},
    {"rank": 2, "name": "瑞祺電通", "ticker": "6416.TW", "query": "瑞祺電通 6416 法說 OR 資安 OR 訂單", "note": "法說釋出 BB 值與長約利多，留意零組件漲價轉嫁進度。"},
    {"rank": 3, "name": "雍智科技", "ticker": "6683.TWO", "query": "雍智科技 6683 法說 OR 測試 OR 營收", "note": "獲利創高後短線震盪放大，嚴守月線支撐與獲利紀律。"},
    {"rank": 4, "name": "台積電", "ticker": "2330.TW", "query": "台積電 2330 法說 OR 除息 OR 營收", "note": "基本面與權值核心，留意除息時程與均線多頭排列。"},
    {"rank": 5, "name": "安碁資訊", "ticker": "6690.TWO", "query": "安碁資訊 6690 法說 OR 資安 OR 營收", "note": "Q4 資安專案驗收旺季，觀察年底營收認列動能。"},
    {"rank": 6, "name": "旺矽", "ticker": "6223.TWO", "query": "旺矽 6223 法說 OR 探針卡 OR 營收", "note": "明年成長預期強勁但高價股震盪大，留意整數關卡與月線。"},
    {"rank": 7, "name": "台達電", "ticker": "2308.TW", "query": "台達電 2308 法說 OR AI 電源 OR 液冷", "note": "AI 電源與散熱中線偏多，觀察 Q4 旺季與關卡支撐。"},
    {"rank": 8, "name": "宏觀", "ticker": "6568.TWO", "query": "宏觀 6568 法說 OR 光通訊 OR 營收", "note": "光通訊與車用 ASIC 穩健，處於區間震盪整理格局。"},
    {"rank": 9, "name": "久元", "ticker": "6261.TWO", "query": "久元 6261 法說 OR 設備 OR 營收", "note": "半導體設備擴產中，留意資本支出對股利配發率影響。"},
    {"rank": 10, "name": "緯創", "ticker": "3231.TW", "query": "緯創 3231 法說 OR AI 伺服器 OR 營收", "note": "AI 伺服器組裝主力，觀察季線防守與法人籌碼流向。"},
    {"rank": 11, "name": "力旺", "ticker": "3529.TWO", "query": "力旺 3529 法說 OR 2奈米 OR 營收", "note": "先進製程與矽智財驗證推進，觀察波段底部支撐與量能。"},
    {"rank": 12, "name": "緯穎", "ticker": "6669.TW", "query": "緯穎 6669 法說 OR 伺服器 OR 營收", "note": "高波動伺服器標的，留意長黑或失守月線時的減碼風險。"},
    {"rank": 13, "name": "台光電", "ticker": "2383.TW", "query": "台光電 2383 法說 OR CCL OR 營收", "note": "高階 CCL 與次世代網通材料焦點，沿短期均線偏多追蹤。"},
    {"rank": 14, "name": "瑞昱", "ticker": "2379.TW", "query": "瑞昱 2379 法說 OR 網通 OR 營收", "note": "網通晶片年底庫存調整期，觀察區間築底與轉強訊號。"},
]

# 國際重大總經大事行事曆（已換算為台灣時間 CST）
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
]


def load_news_cache() -> dict:
    if os.path.exists(NEWS_CACHE_FILE):
        try:
            with open(NEWS_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def save_news_cache(cache: dict) -> None:
    with open(NEWS_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


def clean_title(raw_title: str) -> str:
    title = re.sub(r"\s*-\s*[^-]+$", "", (raw_title or "").strip())
    return title.strip()


def fetch_google_news_rss(query: str, max_items: int = 3) -> list[dict]:
    encoded_q = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded_q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; PortfolioBot/1.0)",
            "Accept-Language": "zh-TW,zh;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    items = []
    for item in root.findall(".//item"):
        title_el = item.find("title")
        link_el = item.find("link")
        pub_el = item.find("pubDate")
        source_el = item.find("source")

        title = clean_title(title_el.text if title_el is not None and title_el.text else "")
        link = (link_el.text or "").strip() if link_el is not None else ""
        source = (source_el.text or "").strip() if source_el is not None else ""
        pub_raw = (pub_el.text or "").strip() if pub_el is not None else ""

        pub_short = pub_raw
        if pub_raw:
            try:
                from email.utils import parsedate_to_datetime
                dt_tw = parsedate_to_datetime(pub_raw).astimezone(TZ_TW)
                pub_short = dt_tw.strftime("%m/%d %H:%M")
            except Exception:
                pub_short = pub_raw[:16]

        if title:
            items.append({
                "title": title,
                "link": link,
                "source": source,
                "pub_date": pub_short,
            })
        if len(items) >= max_items:
            break

    return items


def get_stock_news(item: dict, cache: dict, now_str: str) -> list[dict]:
    ticker = item["ticker"]
    query = item.get("query") or f"{item['name']} 法說 OR 營收"
    try:
        fresh = fetch_google_news_rss(query=query, max_items=3)
        if fresh:
            cache[ticker] = {
                "updated_at": now_str,
                "items": fresh,
            }
            return fresh
    except Exception as exc:
        print(f"[WARN] 抓取 {item['name']} ({ticker}) 新聞失敗：{exc}")

    cached_entry = cache.get(ticker, {})
    return cached_entry.get("items", [])


def get_upcoming_macro_events(today_tw: date, days_ahead: int = 14) -> list[dict]:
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


def is_limit_up(latest_price: float, prev_price: float, change_pct: float) -> bool:
    """台股一般漲停約 +10%（考量四捨五入與 tick 跳動，以 >= 9.6% 作為漲停判定門檻）"""
    if prev_price <= 0:
        return False
    return change_pct >= 9.6


def fetch_stock_metrics(ticker: str) -> dict:
    """抓取近 1.5 年日線並計算 5MA / 20MA / 60MA / 240MA（年線）與當日交叉均線訊號"""
    df = yf.download(ticker, period="18mo", interval="1d", auto_adjust=True, progress=False)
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
    limit_up = is_limit_up(latest_price, prev_price, change_pct)
    trade_date = df.index[-1].strftime("%Y-%m-%d")

    ma_specs = [
        ("5MA", 5),
        ("20MA", 20),
        ("60MA", 60),
        ("年線", 240),
    ]

    ma_pills = []
    cross_events = []  # 記錄「當天剛站上或跌破」的均線

    for label, win in ma_specs:
        if len(close) >= win:
            series_ma = close.rolling(win).mean()
            curr_ma = float(series_ma.iloc[-1])
            prev_ma = float(series_ma.iloc[-2]) if pd.notna(series_ma.iloc[-2]) else None
            above_now = latest_price >= curr_ma

            crossed_up = (prev_ma is not None) and (prev_price < prev_ma) and (latest_price >= curr_ma)
            crossed_down = (prev_ma is not None) and (prev_price >= prev_ma) and (latest_price < curr_ma)

            if crossed_up:
                cross_events.append(f"剛站上{label}")
                pill_cls = "ma-pill ma-cross-up"
                status_text = f"⚡剛站上{label} ({curr_ma:,.1f})"
            elif crossed_down:
                cross_events.append(f"剛跌破{label}")
                pill_cls = "ma-pill ma-cross-down"
                status_text = f"⚡剛跌破{label} ({curr_ma:,.1f})"
            else:
                # 其他均線僅稍微標示
                pill_cls = "ma-pill ma-subtle-up" if above_now else "ma-pill ma-subtle-down"
                dir_word = "上" if above_now else "下"
                status_text = f"{label}{dir_word} ({curr_ma:,.1f})"

            ma_pills.append(f'<span class="{pill_cls}">{status_text}</span>')
        else:
            ma_pills.append(f'<span class="ma-pill ma-na">{label} 不足{win}日</span>')

    ma20 = float(close.rolling(20).mean().iloc[-1]) if len(close) >= 20 else None
    has_cross_down = any("跌破" in c for c in cross_events)
    has_cross_up = any("站上" in c for c in cross_events)

    # 隔日操作建議判斷邏輯
    if limit_up:
        action_label = "漲停強勢"
        action_type = "buy"
        badge_class = "badge-buy"
        advice = "攻上漲停顯示買盤強勁，隔日留意開盤追價風險與量能是否續航。"
    elif change_pct <= -5.0 or has_cross_down or (ma20 is not None and latest_price < ma20 and change_pct < -2.0):
        action_label = "警戒減碼"
        action_type = "trim"
        badge_class = "badge-trim"
        advice = "短線跌幅較重或出現跌破均線訊號，隔日開盤若反彈無力，建議評估減碼控管波動。"
    elif has_cross_up or (ma20 is not None and latest_price >= ma20 and change_pct >= 0):
        action_label = "偏多續抱"
        action_type = "buy"
        badge_class = "badge-buy"
        advice = "均線結構偏多或出現站上均線訊號，沿短期均線續抱並留意追高乖離。"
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
        "is_limit_up": limit_up,
        "cross_events": cross_events,
        "ma_pills_html": "".join(ma_pills),
        "action_label": action_label,
        "action_type": action_type,
        "badge_class": badge_class,
        "advice": advice,
    }


def fmt_price(val: float | None) -> str:
    return f"{val:,.2f}" if val is not None else "-"


def build_news_list_html(news_items: list[dict], fallback_note: str) -> str:
    if not news_items:
        return f'<div class="news-empty">重點摘要：{fallback_note}</div>'

    lis = []
    for n in news_items:
        meta_parts = [p for p in [n.get("source"), n.get("pub_date")] if p]
        meta_str = f' <span class="news-meta">({" · ".join(meta_parts)})</span>' if meta_parts else ""
        link = n.get("link") or ""
        if link:
            title_html = f'<a href="{link}" target="_blank" rel="noopener noreferrer">{n["title"]}</a>'
        else:
            title_html = n["title"]
        lis.append(f'<li>{title_html}{meta_str}</li>')

    return f'<ul class="news-list">{"".join(lis)}</ul>'


def build_macro_html(events: list[dict]) -> str:
    """可收折的國際重大總經大事提醒區塊"""
    if not events:
        body_inner = '<div class="macro-empty">未來 14 天內無表列高衝擊事件</div>'
        badge_text = "0 筆提醒"
        open_attr = ""
    else:
        cards = []
        urgent_cnt = 0
        for ev in events:
            is_urgent = ev["urgency"] in ("today", "tomorrow")
            if is_urgent:
                urgent_cnt += 1
            urgent_cls = "urgent" if is_urgent else ""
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
        body_inner = f'<div class="macro-grid">{"".join(cards)}</div>'
        badge_text = f"{len(events)} 筆（{urgent_cnt} 筆近期）" if urgent_cnt else f"{len(events)} 筆"
        open_attr = " open"

    return f"""
    <details class="macro-details"{open_attr}>
      <summary class="macro-summary">
        <div class="summary-left">
          <span class="macro-title">🌐 國際重大總經大事提醒</span>
          <span class="macro-sub">已換算台灣時間（CST），點此可展開或收合</span>
        </div>
        <span class="summary-pill">{badge_text}</span>
      </summary>
      <div class="macro-body">
        {body_inner}
      </div>
    </details>
    """


def build_html(rows: list[dict], macro_events: list[dict], generated_at: str, latest_market_date: str) -> str:
    up_count = sum(1 for r in rows if r["change"] > 0)
    down_count = sum(1 for r in rows if r["change"] < 0)
    limit_up_stocks = [r["name"] for r in rows if r["is_limit_up"]]
    alert_stocks = [r["name"] for r in rows if r["action_type"] == "trim"]
    alert_text = "、".join(alert_stocks) if alert_stocks else "無高風險警戒個股"
    if limit_up_stocks:
        alert_text = f"漲停：{'、'.join(limit_up_stocks)}｜警戒：{alert_text}"

    macro_html = build_macro_html(macro_events)

    mobile_cards_html = []
    desktop_rows_html = []

    for r in rows:
        is_up = r["change"] > 0
        is_down = r["change"] < 0
        arrow = "▲" if is_up else ("▼" if is_down else "▬")

        if r["is_limit_up"]:
            price_cls = "price-limit-up"
            limit_tag = '<span class="limit-up-badge">漲停</span>'
        else:
            price_cls = "price-up" if is_up else ("price-down" if is_down else "price-flat")
            limit_tag = ""

        top_cls = "rank top" if r["rank"] <= 5 else "rank"
        news_html = build_news_list_html(r.get("news", []), r.get("note", ""))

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
              <div class="sc-price">{fmt_price(r['price'])}{limit_tag}</div>
              <div class="sc-chg">{arrow} {abs(r['change']):.2f} ({r['change_pct']:+.2f}%)</div>
            </div>
          </div>

          <div class="sc-ma-row">
            {r['ma_pills_html']}
          </div>

          <div class="sc-action-box">
            <span class="badge {r['badge_class']}">{r['action_label']}</span>
            <p class="sc-advice">{r['advice']}</p>
            <details class="news-details">
              <summary class="news-summary">📰 個股新聞 / 法說動態（點此展開/收合）</summary>
              <div class="news-content">
                {news_html}
              </div>
            </details>
          </div>
        </article>
        """)

        desktop_rows_html.append(f"""
        <tr data-filter="{r['action_type']}">
          <td><span class="{top_cls}">{r['rank']}</span></td>
          <td>
            <div class="stock-name">{r['name']}</div>
            <div class="stock-code">{r['ticker']}</div>
          </td>
          <td class="{price_cls}">
            {fmt_price(r['price'])}{limit_tag}<br>
            {arrow} {abs(r['change']):.2f} ({r['change_pct']:+.2f}%)
          </td>
          <td>
            <div class="sc-ma-row">{r['ma_pills_html']}</div>
          </td>
          <td>
            <span class="badge {r['badge_class']}">{r['action_label']}</span>
            <div class="advice-text">{r['advice']}</div>
            <details class="news-details">
              <summary class="news-summary">📰 個股新聞 / 法說動態（點此展開/收合）</summary>
              <div class="news-content">
                {news_html}
              </div>
            </details>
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
<title>每日持股均線、新聞與總經提醒（{latest_market_date}）</title>
<style>
  :root {{
    --bg: #f1f5f9;
    --card: #ffffff;
    --primary: #0f172a;
    --accent: #2563eb;
    --up: #dc2626;
    --up-bg: #fef2f2;
    --limit-up-bg: #dc2626;
    --down: #16a34a;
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
  .container {{ max-width: 1200px; margin: 0 auto; }}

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
  .stat-card .v {{ font-size: 1.12rem; font-weight: 700; color: var(--primary); margin-top: 3px; }}

  /* 可收折的國際總經區塊 */
  .macro-details {{
    background: #fffbeb;
    border: 1px solid #fcd34d;
    border-left: 5px solid #d97706;
    border-radius: 12px;
    margin-bottom: 16px;
    overflow: hidden;
  }}
  .macro-summary {{
    list-style: none;
    cursor: pointer;
    padding: 13px 15px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
  }}
  .macro-summary::-webkit-details-marker {{ display: none; }}
  .macro-title {{ display: block; font-weight: 700; font-size: 1rem; color: #92400e; }}
  .macro-sub {{ display: block; font-size: 0.78rem; color: #78350f; margin-top: 2px; }}
  .summary-pill {{
    background: #fef3c7;
    color: #92400e;
    border: 1px solid #f59e0b;
    font-size: 0.76rem;
    font-weight: 700;
    padding: 3px 9px;
    border-radius: 999px;
    white-space: nowrap;
  }}
  .macro-body {{ padding: 0 14px 14px; }}
  .macro-empty {{ font-size: 0.85rem; color: var(--muted); }}
  .macro-grid {{ display: grid; grid-template-columns: 1fr; gap: 10px; }}
  .macro-card {{ background: #ffffff; border: 1px solid #fde68a; border-radius: 10px; padding: 12px; }}
  .macro-card.urgent {{ border-color: #fca5a5; background: #fef2f2; }}
  .macro-card-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }}
  .macro-countdown {{ background: #d97706; color: #fff; font-size: 0.76rem; font-weight: 700; padding: 2px 9px; border-radius: 999px; }}
  .macro-card.urgent .macro-countdown {{ background: #dc2626; }}
  .macro-impact {{ font-size: 0.76rem; font-weight: 700; color: #b91c1c; }}
  .macro-name {{ font-weight: 700; font-size: 0.96rem; color: var(--primary); margin-bottom: 3px; }}
  .macro-time {{ font-size: 0.8rem; color: #475569; font-weight: 600; margin-bottom: 5px; }}
  .macro-note {{ font-size: 0.83rem; color: #334155; }}

  /* 篩選列 */
  .filter-bar {{
    display: flex; gap: 8px; overflow-x: auto; padding-bottom: 6px; margin-bottom: 12px; scrollbar-width: none;
  }}
  .filter-bar::-webkit-scrollbar {{ display: none; }}
  .filter-btn {{
    border: 1px solid var(--border); background: var(--card); color: var(--text);
    padding: 7px 14px; border-radius: 999px; font-size: 0.84rem; font-weight: 600; white-space: nowrap; cursor: pointer;
  }}
  .filter-btn.active {{ background: var(--primary); color: #fff; border-color: var(--primary); }}

  /* 排名與漲跌樣式 */
  .rank {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 26px; height: 26px; border-radius: 50%;
    background: #e2e8f0; color: var(--primary); font-weight: 700; font-size: 0.82rem; flex-shrink: 0;
  }}
  .rank.top {{ background: #1d4ed8; color: #fff; }}
  .price-up {{ color: var(--up); font-weight: 700; }}
  .price-down {{ color: var(--down); font-weight: 700; }}
  .price-flat {{ color: var(--muted); font-weight: 700; }}

  /* 漲停紅底醒目樣式 */
  .price-limit-up {{
    background-color: var(--limit-up-bg);
    color: #ffffff !important;
    padding: 6px 8px;
    border-radius: 8px;
    font-weight: 800;
    display: inline-block;
  }}
  .limit-up-badge {{
    display: inline-block;
    margin-left: 5px;
    padding: 1px 6px;
    font-size: 0.72rem;
    font-weight: 800;
    background: #ffffff;
    color: var(--limit-up-bg);
    border-radius: 4px;
    vertical-align: middle;
  }}

  /* 均線膠囊：當天剛站上/跌破特別醒目，其他均線稍微標示 */
  .sc-ma-row {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0; }}
  .ma-pill {{
    font-size: 0.75rem;
    padding: 2px 7px;
    border-radius: 6px;
    line-height: 1.4;
  }}
  .ma-subtle-up {{
    background: #fff5f5;
    color: #991b1b;
    border: 1px solid #fee2e2;
    font-weight: 500;
  }}
  .ma-subtle-down {{
    background: #f6fef9;
    color: #166534;
    border: 1px solid #dcfce7;
    font-weight: 500;
  }}
  .ma-cross-up {{
    background: #dc2626;
    color: #ffffff;
    border: 2px solid #991b1b;
    font-weight: 800;
    box-shadow: 0 2px 6px rgba(220, 38, 38, 0.28);
  }}
  .ma-cross-down {{
    background: #15803d;
    color: #ffffff;
    border: 2px solid #14532d;
    font-weight: 800;
    box-shadow: 0 2px 6px rgba(21, 128, 61, 0.28);
  }}
  .ma-na {{
    background: #f1f5f9;
    color: var(--muted);
    font-weight: 400;
  }}

  .badge {{
    display: inline-block; padding: 3px 9px; border-radius: 6px;
    font-size: 0.78rem; font-weight: 700; margin-bottom: 6px;
  }}
  .badge-buy {{ background: var(--up-bg); color: var(--up); border: 1px solid #fecaca; }}
  .badge-trim {{ background: var(--down-bg); color: var(--down); border: 1px solid #bbf7d0; }}
  .badge-watch {{ background: var(--warn-bg); color: var(--warn); border: 1px solid #fde68a; }}

  /* 個股新聞可收折區塊 */
  .news-details {{
    margin-top: 8px;
    padding-top: 8px;
    border-top: 1px dashed #cbd5e1;
  }}
  .news-summary {{
    cursor: pointer;
    font-size: 0.8rem;
    font-weight: 700;
    color: #1e3a8a;
    user-select: none;
  }}
  .news-content {{
    margin-top: 6px;
  }}
  .news-list {{
    padding-left: 18px; font-size: 0.83rem; color: #1e293b;
  }}
  .news-list li {{ margin-bottom: 4px; }}
  .news-list a {{ color: #1d4ed8; text-decoration: none; font-weight: 600; }}
  .news-list a:hover {{ text-decoration: underline; }}
  .news-meta {{ font-size: 0.75rem; color: var(--muted); font-weight: 400; }}
  .news-empty {{ font-size: 0.82rem; color: var(--muted); }}

  .mobile-list {{ display: flex; flex-direction: column; gap: 12px; }}
  .stock-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 14px 15px; box-shadow: 0 1px 3px rgba(0,0,0,0.04);
  }}
  .sc-header {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
  .sc-title-group {{ display: flex; align-items: center; gap: 10px; }}
  .sc-name {{ display: block; font-size: 1.06rem; font-weight: 700; color: var(--primary); }}
  .sc-code {{ display: block; font-size: 0.78rem; color: var(--muted); }}
  .sc-price-group {{ text-align: right; }}
  .sc-price {{ font-size: 1.12rem; line-height: 1.25; }}
  .sc-chg {{ font-size: 0.82rem; margin-top: 2px; }}
  .sc-action-box {{ background: #f8fafc; border-radius: 10px; padding: 10px 12px; border: 1px solid #edf2f7; }}
  .sc-advice {{ font-size: 0.88rem; color: var(--text); margin-bottom: 4px; }}

  .desktop-table-wrap {{ display: none; }}
  footer {{ margin-top: 20px; text-align: center; font-size: 0.78rem; color: var(--muted); padding: 0 8px; }}

  @media (min-width: 860px) {{
    body {{ padding: 24px 20px; }}
    header {{ padding: 26px 30px; }}
    header h1 {{ font-size: 1.55rem; }}
    .summary-grid {{ grid-template-columns: repeat(3, 1fr); gap: 14px; }}
    .stat-card.full-mobile {{ grid-column: auto; }}
    .macro-grid {{ grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); }}
    .mobile-list {{ display: none; }}
    .desktop-table-wrap {{
      display: block; background: var(--card); border: 1px solid var(--border);
      border-radius: 12px; overflow-x: auto;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ padding: 14px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
    th {{ background: #f8fafc; color: var(--primary); font-weight: 700; white-space: nowrap; }}
    tr:hover {{ background: #f8fafc; }}
    .stock-name {{ font-weight: 700; font-size: 0.98rem; color: var(--primary); }}
    .stock-code {{ font-size: 0.8rem; color: var(--muted); }}
    .sc-ma-row {{ margin: 0; }}
    .advice-text {{ font-size: 0.88rem; margin-bottom: 4px; }}
  }}
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>📊 每日持股追蹤、新聞動態與隔日建議</h1>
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
      <div class="v">5MA / 20MA / 60MA / 年線</div>
    </div>
    <div class="stat-card full-mobile">
      <div class="k">重點提醒 / 警戒名單</div>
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

  <section class="mobile-list" id="mobileList">
    {''.join(mobile_cards_html)}
  </section>

  <section class="desktop-table-wrap">
    <table>
      <thead>
        <tr>
          <th style="width:60px;">比重</th>
          <th style="width:120px;">股名/代號</th>
          <th style="width:135px;">收盤/漲跌</th>
          <th style="width:270px;">均線狀態與當日突破/跌破</th>
          <th>隔日操作建議、新聞與法說動態</th>
        </tr>
      </thead>
      <tbody id="desktopTableBody">
        {''.join(desktop_rows_html)}
      </tbody>
    </table>
  </section>

  <footer>
    免責聲明：本頁面由自動化腳本抓取公開行情與新聞 RSS 產出，僅供個人投資追蹤與研究參考，不構成任何買賣建議。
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
    news_cache = load_news_cache()

    results = []
    for item in PORTFOLIO:
        metrics = fetch_stock_metrics(item["ticker"])
        news_items = get_stock_news(item, cache=news_cache, now_str=generated_at)
        results.append({**item, **metrics, "news": news_items})
        time.sleep(0.25)

    save_news_cache(news_cache)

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

    print(f"Generated index.html for market date {latest_market_date}")


if __name__ == "__main__":
    main()

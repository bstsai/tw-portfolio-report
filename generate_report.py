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

# 依投資比重由高至低排列（1～15 名，對應最新持股清單）
PORTFOLIO = [
    {"rank": 1, "name": "聯亞", "ticker": "3081.TWO", "query": "聯亞 3081 法說 OR 矽光 OR 營收", "note": "矽光擴產題材，觀察 2027 產能進度與折舊對高毛利影響。"},
    {"rank": 2, "name": "瑞祺電通", "ticker": "6416.TW", "query": "瑞祺電通 6416 法說 OR 資安 OR 訂單", "note": "法說釋出 BB 值與長約利多，留意零組件漲價轉嫁進度。"},
    {"rank": 3, "name": "雍智科技", "ticker": "6683.TWO", "query": "雍智科技 6683 法說 OR 測試 OR 營收", "note": "獲利創高後短線震盪放大，嚴守月線支撐與獲利紀律。"},
    {"rank": 4, "name": "台積電", "ticker": "2330.TW", "query": "台積電 2330 法說 OR 除息 OR 營收", "note": "基本面與權值核心，留意除息時程與均線多頭排列。"},
    {"rank": 5, "name": "台達電", "ticker": "2308.TW", "query": "台達電 2308 法說 OR AI 電源 OR 液冷", "note": "AI 電源與散熱中線偏多，觀察 Q4 旺季與關卡支撐。"},
    {"rank": 6, "name": "旺矽", "ticker": "6223.TWO", "query": "旺矽 6223 法說 OR 探針卡 OR 營收", "note": "明年成長預期強勁但高價股震盪大，留意整數關卡與月線。"},
    {"rank": 7, "name": "力旺", "ticker": "3529.TWO", "query": "力旺 3529 法說 OR 2奈米 OR 營收", "note": "先進製程與矽智財驗證推進，觀察波段底部支撐與量能。"},
    {"rank": 8, "name": "台光電", "ticker": "2383.TW", "query": "台光電 2383 法說 OR CCL OR 營收", "note": "高階 CCL 與次世代網通材料焦點，沿短期均線偏多追蹤。"},
    {"rank": 9, "name": "宏觀", "ticker": "6568.TWO", "query": "宏觀 6568 法說 OR 光通訊 OR 營收", "note": "光通訊與車用 ASIC 穩健，處於區間震盪整理格局。"},
    {"rank": 10, "name": "久元", "ticker": "6261.TWO", "query": "久元 6261 法說 OR 設備 OR 營收", "note": "半導體設備擴產中，留意資本支出對股利配發率影響。"},
    {"rank": 11, "name": "緯創", "ticker": "3231.TW", "query": "緯創 3231 法說 OR AI 伺服器 OR 營收", "note": "AI 伺服器組裝主力，觀察季線防守與法人籌碼流向。"},
    {"rank": 12, "name": "緯穎", "ticker": "6669.TW", "query": "緯穎 6669 法說 OR 伺服器 OR 營收", "note": "高波動伺服器標的，留意長黑或失守月線時的減碼風險。"},
    {"rank": 13, "name": "安碁資訊", "ticker": "6690.TWO", "query": "安碁資訊 6690 法說 OR 資安 OR 營收", "note": "Q4 資安專案驗收旺季，觀察年底營收認列動能。"},
    {"rank": 14, "name": "瑞昱", "ticker": "2379.TW", "query": "瑞昱 2379 法說 OR 網通 OR 營收", "note": "網通晶片年底庫存調整期，觀察區間築底與轉強訊號。"},
    {"rank": 15, "name": "穎崴", "ticker": "6515.TW", "query": "穎崴 6515 法說 OR 測試座 OR 營收", "note": "高階 AI 晶片測試座題材，觀察高價股均線支撐與量能變化。"},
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


def fetch_institutional_flows(trade_date_str: str) -> dict[str, dict]:
    """
    抓取指定交易日（若當日尚未公布或休市則自動往前嘗試最近 5 天）的上市/上櫃三大法人買賣超（張）
    """
    base_dt = datetime.strptime(trade_date_str, "%Y-%m-%d").date()

    for offset in range(6):
        target_dt = date.fromordinal(base_dt.toordinal() - offset)
        if target_dt.weekday() >= 5:
            continue

        ymd_twse = target_dt.strftime("%Y%m%d")
        roc_year = target_dt.year - 1911
        ymd_tpex = f"{roc_year}/{target_dt.strftime('%m/%d')}"
        flows: dict[str, dict] = {}

        # 1. 上市 TWSE T86
        try:
            twse_url = f"https://www.twse.com.tw/rwd/zh/fund/T86?date={ymd_twse}&selectType=ALLBUT0999&response=json"
            req = urllib.request.Request(twse_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if data.get("stat") == "OK" and data.get("data"):
                for row in data["data"]:
                    code = str(row[0]).strip()
                    if len(code) != 4:
                        continue
                    def parse_lots(val_str: str) -> int:
                        s = str(val_str).replace(",", "").strip()
                        return int(round(float(s) / 1000.0)) if s and s != "--" else 0
                    f_net = parse_lots(row[4])
                    t_net = parse_lots(row[10])
                    d_net = parse_lots(row[11])
                    tot = parse_lots(row[-1])
                    flows[code] = {
                        "foreign": f_net,
                        "trust": t_net,
                        "dealer": d_net,
                        "total": tot,
                        "date": target_dt.strftime("%Y-%m-%d"),
                    }
        except Exception as exc:
            print(f"[WARN] TWSE T86 ({ymd_twse}) 抓取失敗：{exc}")

        # 2. 上櫃 TPEx 三大法人買賣明細
        try:
            tpex_url = (
                "https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php"
                f"?l=zh-tw&o=json&se=EW&t=D&d={ymd_tpex}&s=0,asc"
            )
            req = urllib.request.Request(tpex_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            tables = data.get("tables", [])
            rows_tpex = tables[0].get("data", []) if tables else data.get("aaData", [])
            for row in rows_tpex:
                code = str(row[0]).strip()
                if len(code) != 4:
                    continue
                def parse_lots_tpex(val_str: str) -> int:
                    s = str(val_str).replace(",", "").strip()
                    return int(round(float(s) / 1000.0)) if s and s != "--" else 0
                f_net = parse_lots_tpex(row[4]) if len(row) > 4 else 0
                t_net = parse_lots_tpex(row[13]) if len(row) > 13 else 0
                d_net = parse_lots_tpex(row[22]) if len(row) > 22 else 0
                tot = parse_lots_tpex(row[-1]) if len(row) > 0 else (f_net + t_net + d_net)
                flows[code] = {
                    "foreign": f_net,
                    "trust": t_net,
                    "dealer": d_net,
                    "total": tot,
                    "date": target_dt.strftime("%Y-%m-%d"),
                }
        except Exception as exc:
            print(f"[WARN] TPEx ({ymd_tpex}) 抓取失敗：{exc}")

        if len(flows) > 100:
            print(f"[INFO] 成功取得 {target_dt.strftime('%Y-%m-%d')} 三大法人買賣超共 {len(flows)} 檔")
            return flows

    return {}


def format_inst_summary(flow: dict | None) -> tuple[str, str]:
    """回傳 (法人 HTML 膠囊字串, 供隔日建議使用的文字描述)"""
    if not flow:
        return (
            '<span class="inst-pill inst-na">法人籌碼：盤後更新中</span>',
            "三大法人買賣超尚未更新，操作以均線與量價結構為主。",
        )

    f_net = flow["foreign"]
    t_net = flow["trust"]
    tot = flow["total"]

    def chip_tag(label: str, val: int) -> str:
        if val > 0:
            return f'<span class="inst-pill inst-buy">{label} +{val:,}張</span>'
        if val < 0:
            return f'<span class="inst-pill inst-sell">{label} {val:,}張</span>'
        return f'<span class="inst-pill inst-flat">{label} 0張</span>'

    pills_html = (
        chip_tag("外資", f_net)
        + chip_tag("投信", t_net)
        + chip_tag("三大法人", tot)
    )

    if f_net > 0 and t_net > 0:
        flow_comment = f"外資(+{f_net:,}張)與投信(+{t_net:,}張)同步買超，籌碼偏多支撐。"
    elif f_net < 0 and t_net < 0:
        flow_comment = f"外資({f_net:,}張)與投信({t_net:,}張)同步調節，留意上檔賣壓。"
    elif t_net > 0 and f_net <= 0:
        flow_comment = f"投信逆勢買超(+{t_net:,}張)護盤，但外資調節({f_net:,}張)，觀察土洋對作後方向。"
    elif f_net > 0 and t_net <= 0:
        flow_comment = f"外資偏多買超(+{f_net:,}張)，投信小幅調整({t_net:,}張)，籌碼相對穩定。"
    elif tot > 0:
        flow_comment = f"三大法人合計買超 +{tot:,} 張，短線籌碼偏正面。"
    elif tot < 0:
        flow_comment = f"三大法人合計賣超 {tot:,} 張，留意追高風險。"
    else:
        flow_comment = "三大法人進出持平，觀察隔日量能表態。"

    return pills_html, flow_comment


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


def is_limit_up(prev_price: float, change_pct: float) -> bool:
    if prev_price <= 0:
        return False
    return change_pct >= 9.6


def fetch_stock_metrics(ticker: str, inst_flow: dict | None) -> dict:
    """抓取近 1.5 年日線並計算 5MA / 20MA / 60MA / 240MA、均線紅綠字與整合法人動向的隔日建議"""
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
    limit_up = is_limit_up(prev_price, change_pct)
    trade_date = df.index[-1].strftime("%Y-%m-%d")

    ma_specs = [
        ("5MA", 5),
        ("20MA", 20),
        ("60MA", 60),
        ("240MA", 240),
    ]

    ma_pills = []
    cross_events = []

    for label, win in ma_specs:
        if len(close) >= win:
            series_ma = close.rolling(win).mean()
            curr_ma = float(series_ma.iloc[-1])
            prev_ma = float(series_ma.iloc[-2]) if pd.notna(series_ma.iloc[-2]) else None
            above_now = latest_price >= curr_ma

            crossed_up = (prev_ma is not None) and (prev_price < prev_ma) and (latest_price >= curr_ma)
            crossed_down = (prev_ma is not None) and (prev_price >= prev_ma) and (latest_price < curr_ma)

            # 均線狀態保留紅字（站上/剛站上）與綠字（跌破/剛跌破），底色維持中性淺色
            if crossed_up:
                cross_events.append(f"剛站上{label}")
                pill_cls = "ma-pill ma-cross-up"
                status_text = f"⚡剛站上{label} ({curr_ma:,.1f})"
            elif crossed_down:
                cross_events.append(f"剛跌破{label}")
                pill_cls = "ma-pill ma-cross-down"
                status_text = f"⚡剛跌破{label} ({curr_ma:,.1f})"
            else:
                pill_cls = "ma-pill ma-txt-up" if above_now else "ma-pill ma-txt-down"
                dir_word = "上" if above_now else "下"
                status_text = f"{label}{dir_word} ({curr_ma:,.1f})"

            ma_pills.append(f'<span class="{pill_cls}">{status_text}</span>')
        else:
            ma_pills.append(f'<span class="ma-pill ma-na">{label} 不足{win}日</span>')

    ma20 = float(close.rolling(20).mean().iloc[-1]) if len(close) >= 20 else None
    has_cross_down = any("跌破" in c for c in cross_events)
    has_cross_up = any("站上" in c for c in cross_events)

    inst_pills_html, flow_comment = format_inst_summary(inst_flow)
    inst_total = inst_flow["total"] if inst_flow else 0

    if limit_up:
        action_label = "漲停強勢"
        action_type = "buy"
        badge_class = "badge-buy"
        tech_advice = "攻上漲停買盤強勁，隔日留意開盤鎖單與量能續航。"
    elif change_pct <= -5.0 or has_cross_down or (ma20 is not None and latest_price < ma20 and change_pct < -2.0):
        action_label = "警戒減碼"
        action_type = "trim"
        badge_class = "badge-trim"
        tech_advice = "短線跌幅較重或失守關鍵均線，隔日反彈無力建議減碼控管風險。"
    elif has_cross_up or (ma20 is not None and latest_price >= ma20 and (change_pct >= 0 or inst_total > 0)):
        action_label = "偏多續抱"
        action_type = "buy"
        badge_class = "badge-buy"
        tech_advice = "站穩月線或出現突破訊號，沿短期均線偏多續抱、不盲目追高。"
    else:
        action_label = "區間觀察"
        action_type = "watch"
        badge_class = "badge-watch"
        tech_advice = "處於均線整理消化階段，觀察量縮止穩與關鍵支撐防守。"

    combined_advice = f"{tech_advice} {flow_comment}"

    return {
        "trade_date": trade_date,
        "price": latest_price,
        "change": change,
        "change_pct": change_pct,
        "is_limit_up": limit_up,
        "cross_events": cross_events,
        "ma_pills_html": "".join(ma_pills),
        "inst_pills_html": inst_pills_html,
        "action_label": action_label,
        "action_type": action_type,
        "badge_class": badge_class,
        "advice": combined_advice,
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
        open_attr = ""

    return f"""
    <details class="macro-details"{open_attr}>
      <summary class="macro-summary">
        <div class="summary-left">
          <span class="macro-title">🌐 國際重大總經大事提醒</span>
          <span class="macro-sub">台灣時間（CST），點此展開/收合</span>
        </div>
        <div class="summary-right">
          <span class="summary-pill">{badge_text}</span>
          <span class="chevron">▾</span>
        </div>
      </summary>
      <div class="macro-body">
        {body_inner}
      </div>
    </details>
    """


def build_html(
    rows: list[dict],
    macro_events: list[dict],
    generated_at: str,
    latest_market_date: str,
    inst_date: str,
) -> str:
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
        chg_cls = "price-up" if is_up else ("price-down" if is_down else "price-flat")

        # 僅「漲停的股價數字本身」用紅底
        if r["is_limit_up"]:
            price_num_html = f'<span class="limit-up-price">{fmt_price(r["price"])}</span>'
        else:
            price_num_html = f'<span class="{chg_cls}">{fmt_price(r["price"])}</span>'

        top_cls = "rank top" if r["rank"] <= 5 else "rank"
        news_html = build_news_list_html(r.get("news", []), r.get("note", ""))

        mobile_cards_html.append(f"""
        <article class="stock-card" data-filter="{r['action_type']}">
          <div class="sc-header">
            <div class="sc-title-group">
              <span class="{top_cls}">{r['rank']}</span>
              <div class="sc-title-text">
                <span class="sc-name">{r['name']}</span>
                <span class="sc-code">{r['ticker']}</span>
              </div>
            </div>
            <div class="sc-price-group">
              <div class="sc-price">{price_num_html}</div>
              <div class="sc-chg {chg_cls}">{arrow} {abs(r['change']):.2f} ({r['change_pct']:+.2f}%)</div>
            </div>
          </div>

          <div class="sc-section-label">均線狀態</div>
          <div class="sc-ma-row">
            {r['ma_pills_html']}
          </div>

          <div class="sc-action-box">
            <div class="action-head">
              <span class="badge {r['badge_class']}">{r['action_label']}</span>
              <div class="inst-row">{r['inst_pills_html']}</div>
            </div>
            <p class="sc-advice">{r['advice']}</p>
            <details class="news-details">
              <summary class="news-summary">
                <span>📰 個股新聞 / 法說動態</span>
                <span class="chevron-sm">▾</span>
              </summary>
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
          <td>
            <div class="td-price">{price_num_html}</div>
            <div class="td-chg {chg_cls}">{arrow} {abs(r['change']):.2f} ({r['change_pct']:+.2f}%)</div>
          </td>
          <td>
            <div class="sc-ma-row">{r['ma_pills_html']}</div>
          </td>
          <td>
            <div class="action-head">
              <span class="badge {r['badge_class']}">{r['action_label']}</span>
              <div class="inst-row">{r['inst_pills_html']}</div>
            </div>
            <div class="advice-text">{r['advice']}</div>
            <details class="news-details">
              <summary class="news-summary">
                <span>📰 個股新聞 / 法說動態</span>
                <span class="chevron-sm">▾</span>
              </summary>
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
<title>每日持股追蹤、法人籌碼與總經提醒（{latest_market_date}）</title>
<style>
  :root {{
    --bg: #f1f5f9;
    --card: #ffffff;
    --primary: #0f172a;
    --accent: #2563eb;
    --up: #dc2626;
    --up-bg: #fef2f2;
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
    padding: 12px 12px 44px;
    font-size: 15px;
  }}
  .container {{ max-width: 1200px; margin: 0 auto; }}

  header {{
    background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
    color: #fff;
    padding: 16px 16px;
    border-radius: 14px;
    margin-bottom: 10px;
    box-shadow: 0 4px 12px rgba(15, 23, 42, 0.12);
  }}
  header h1 {{ font-size: 1.12rem; font-weight: 700; margin-bottom: 6px; letter-spacing: 0.2px; }}
  header .meta {{ font-size: 0.76rem; color: #dbeafe; display: flex; flex-wrap: wrap; gap: 4px 12px; }}

  .summary-grid {{
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 9px;
    margin-bottom: 12px;
  }}
  .stat-card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 10px 12px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
  }}
  .stat-card.full-mobile {{ grid-column: span 2; }}
  .stat-card .k {{ font-size: 0.73rem; color: var(--muted); font-weight: 600; }}
  .stat-card .v {{ font-size: 0.96rem; font-weight: 700; color: var(--primary); margin-top: 2px; line-height: 1.35; }}

  /* 可收折的國際總經區塊 */
  .macro-details {{
    background: #fffbeb;
    border: 1px solid #fcd34d;
    border-left: 4px solid #d97706;
    border-radius: 12px;
    margin-bottom: 12px;
    overflow: hidden;
  }}
  .macro-summary {{
    list-style: none;
    cursor: pointer;
    padding: 11px 14px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
  }}
  .macro-summary::-webkit-details-marker {{ display: none; }}
  .summary-right {{ display: flex; align-items: center; gap: 8px; }}
  .chevron {{ font-size: 0.9rem; color: #92400e; transition: transform 0.2s ease; }}
  details[open] > .macro-summary .chevron {{ transform: rotate(180deg); }}
  .macro-title {{ display: block; font-weight: 700; font-size: 0.95rem; color: #92400e; }}
  .macro-sub {{ display: block; font-size: 0.74rem; color: #78350f; margin-top: 1px; }}
  .summary-pill {{
    background: #fef3c7;
    color: #92400e;
    border: 1px solid #f59e0b;
    font-size: 0.73rem;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 999px;
    white-space: nowrap;
  }}
  .macro-body {{ padding: 0 12px 12px; }}
  .macro-empty {{ font-size: 0.84rem; color: var(--muted); }}
  .macro-grid {{ display: grid; grid-template-columns: 1fr; gap: 8px; }}
  .macro-card {{ background: #ffffff; border: 1px solid #fde68a; border-radius: 10px; padding: 10px 12px; }}
  .macro-card.urgent {{ border-color: #fca5a5; background: #fef2f2; }}
  .macro-card-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; }}
  .macro-countdown {{ background: #d97706; color: #fff; font-size: 0.72rem; font-weight: 700; padding: 2px 8px; border-radius: 999px; }}
  .macro-card.urgent .macro-countdown {{ background: #dc2626; }}
  .macro-impact {{ font-size: 0.72rem; font-weight: 700; color: #b91c1c; }}
  .macro-name {{ font-weight: 700; font-size: 0.92rem; color: var(--primary); margin-bottom: 2px; }}
  .macro-time {{ font-size: 0.76rem; color: #475569; font-weight: 600; margin-bottom: 4px; }}
  .macro-note {{ font-size: 0.8rem; color: #334155; }}

  /* 快速篩選列 */
  .filter-bar {{
    display: flex; gap: 7px; overflow-x: auto; padding-bottom: 6px; margin-bottom: 10px; scrollbar-width: none;
  }}
  .filter-bar::-webkit-scrollbar {{ display: none; }}
  .filter-btn {{
    border: 1px solid var(--border); background: var(--card); color: var(--text);
    padding: 6px 13px; border-radius: 999px; font-size: 0.8rem; font-weight: 600; white-space: nowrap; cursor: pointer;
    transition: all 0.15s ease;
  }}
  .filter-btn.active {{ background: var(--primary); color: #fff; border-color: var(--primary); box-shadow: 0 2px 6px rgba(15,23,42,0.14); }}

  /* 排名與股價樣式 */
  .rank {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 25px; height: 25px; border-radius: 50%;
    background: #e2e8f0; color: var(--primary); font-weight: 700; font-size: 0.8rem; flex-shrink: 0;
  }}
  .rank.top {{ background: #1d4ed8; color: #fff; }}
  .price-up {{ color: var(--up); font-weight: 700; }}
  .price-down {{ color: var(--down); font-weight: 700; }}
  .price-flat {{ color: var(--muted); font-weight: 700; }}

  /* 僅漲停的股價數字用紅底 */
  .limit-up-price {{
    display: inline-block;
    background-color: #dc2626;
    color: #ffffff;
    font-weight: 800;
    padding: 1px 7px;
    border-radius: 6px;
    letter-spacing: 0.2px;
  }}

  /* 均線膠囊：保留紅字 / 綠字，維持中性淺色底 */
  .sc-section-label {{
    font-size: 0.7rem;
    font-weight: 700;
    color: var(--muted);
    letter-spacing: 0.4px;
    margin-top: 8px;
  }}
  .sc-ma-row {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 5px; margin: 4px 0 9px; }}
  .ma-pill {{
    font-size: 0.73rem;
    padding: 3px 7px;
    border-radius: 6px;
    line-height: 1.35;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .ma-txt-up {{
    color: #dc2626;
    font-weight: 600;
  }}
  .ma-txt-down {{
    color: #16a34a;
    font-weight: 600;
  }}
  .ma-cross-up {{
    background: #fff5f5;
    color: #b91c1c;
    border: 1.5px solid #fca5a5;
    font-weight: 800;
  }}
  .ma-cross-down {{
    background: #f0fdf4;
    color: #15803d;
    border: 1.5px solid #86efac;
    font-weight: 800;
  }}
  .ma-na {{
    background: #f8fafc;
    color: #94a3b8;
    border: 1px dashed #e2e8f0;
  }}

  /* 建議標籤與三大法人籌碼膠囊 */
  .action-head {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 5px;
    margin-bottom: 6px;
  }}
  .badge {{
    display: inline-block; padding: 2px 8px; border-radius: 6px;
    font-size: 0.75rem; font-weight: 700;
  }}
  .badge-buy {{ background: var(--up-bg); color: var(--up); border: 1px solid #fecaca; }}
  .badge-trim {{ background: var(--down-bg); color: var(--down); border: 1px solid #bbf7d0; }}
  .badge-watch {{ background: var(--warn-bg); color: var(--warn); border: 1px solid #fde68a; }}

  .inst-row {{ display: flex; flex-wrap: wrap; gap: 4px; }}
  .inst-pill {{
    font-size: 0.71rem;
    font-weight: 600;
    padding: 2px 6px;
    border-radius: 5px;
  }}
  .inst-buy {{ background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }}
  .inst-sell {{ background: #f0fdf4; color: #15803d; border: 1px solid #bbf7d0; }}
  .inst-flat {{ background: #f1f5f9; color: #475569; }}
  .inst-na {{ background: #f1f5f9; color: var(--muted); font-weight: 500; }}

  /* 個股新聞可收折區塊 */
  .news-details {{
    margin-top: 8px;
    padding-top: 7px;
    border-top: 1px dashed #cbd5e1;
  }}
  .news-summary {{
    list-style: none;
    cursor: pointer;
    font-size: 0.77rem;
    font-weight: 700;
    color: #1e3a8a;
    display: flex;
    justify-content: space-between;
    align-items: center;
    user-select: none;
  }}
  .news-summary::-webkit-details-marker {{ display: none; }}
  .chevron-sm {{ font-size: 0.82rem; transition: transform 0.2s ease; }}
  details[open] > .news-summary .chevron-sm {{ transform: rotate(180deg); }}
  .news-content {{ margin-top: 6px; }}
  .news-list {{ padding-left: 16px; font-size: 0.8rem; color: #1e293b; }}
  .news-list li {{ margin-bottom: 4px; }}
  .news-list a {{ color: #1d4ed8; text-decoration: none; font-weight: 600; }}
  .news-list a:hover {{ text-decoration: underline; }}
  .news-meta {{ font-size: 0.72rem; color: var(--muted); font-weight: 400; }}
  .news-empty {{ font-size: 0.79rem; color: var(--muted); }}

  /* 手機版卡片清單 */
  .mobile-list {{ display: flex; flex-direction: column; gap: 10px; }}
  .stock-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 12px 14px; box-shadow: 0 2px 5px rgba(15, 23, 42, 0.04);
  }}
  .sc-header {{
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
    padding-bottom: 8px; border-bottom: 1px solid #f1f5f9;
  }}
  .sc-title-group {{ display: flex; align-items: center; gap: 9px; min-width: 0; }}
  .sc-title-text {{ min-width: 0; }}
  .sc-name {{ display: block; font-size: 1.03rem; font-weight: 700; color: var(--primary); line-height: 1.25; }}
  .sc-code {{ display: block; font-size: 0.74rem; color: var(--muted); margin-top: 1px; }}
  .sc-price-group {{ text-align: right; flex-shrink: 0; }}
  .sc-price {{ font-size: 1.08rem; line-height: 1.25; }}
  .sc-chg {{ font-size: 0.79rem; margin-top: 2px; }}
  .sc-action-box {{ background: #f8fafc; border-radius: 10px; padding: 9px 11px; border: 1px solid #e2e8f0; }}
  .sc-advice {{ font-size: 0.84rem; color: var(--text); line-height: 1.48; }}

  .desktop-table-wrap {{ display: none; }}
  footer {{ margin-top: 20px; text-align: center; font-size: 0.75rem; color: var(--muted); padding: 0 8px; }}

  @media (min-width: 860px) {{
    body {{ padding: 24px 20px; }}
    header {{ padding: 24px 28px; }}
    header h1 {{ font-size: 1.48rem; }}
    .summary-grid {{ grid-template-columns: repeat(3, 1fr); gap: 14px; }}
    .stat-card.full-mobile {{ grid-column: auto; }}
    .macro-grid {{ grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); }}
    .mobile-list {{ display: none; }}
    .desktop-table-wrap {{
      display: block; background: var(--card); border: 1px solid var(--border);
      border-radius: 14px; overflow-x: auto; box-shadow: 0 2px 8px rgba(15,23,42,0.04);
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
    th, td {{ padding: 13px 14px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
    th {{ background: #f8fafc; color: var(--primary); font-weight: 700; white-space: nowrap; }}
    tr:hover {{ background: #f8fafc; }}
    .stock-name {{ font-weight: 700; font-size: 0.97rem; color: var(--primary); }}
    .stock-code {{ font-size: 0.78rem; color: var(--muted); }}
    .td-price {{ font-size: 0.98rem; }}
    .td-chg {{ font-size: 0.81rem; margin-top: 2px; }}
    .sc-ma-row {{ grid-template-columns: repeat(2, minmax(115px, 1fr)); margin: 0; }}
    .advice-text {{ font-size: 0.87rem; }}
  }}
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>📊 每日持股追蹤、法人籌碼與隔日建議</h1>
    <div class="meta">
      <span>📅 行情日：{latest_market_date}</span>
      <span>🏦 法人籌碼日：{inst_date}</span>
      <span>🕒 更新：{generated_at}（CST）</span>
    </div>
  </header>

  <div class="summary-grid">
    <div class="stat-card">
      <div class="k">持股漲跌分布（共 {len(rows)} 檔）</div>
      <div class="v"><span style="color:var(--up)">{up_count} 漲</span> / <span style="color:var(--down)">{down_count} 跌</span></div>
    </div>
    <div class="stat-card">
      <div class="k">追蹤均線週期</div>
      <div class="v" style="font-size:0.86rem;">5/20/60/240MA</div>
    </div>
    <div class="stat-card full-mobile">
      <div class="k">重點提醒 / 警戒名單</div>
      <div class="v" style="font-size:0.96rem;color:var(--warn)">{alert_text}</div>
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
    {"".join(mobile_cards_html)}
  </section>

  <section class="desktop-table-wrap">
    <table>
      <thead>
        <tr>
          <th style="width:56px;">比重</th>
          <th style="width:116px;">股名/代號</th>
          <th style="width:128px;">收盤/漲跌</th>
          <th style="width:270px;">均線狀態（5/20/60/240MA）</th>
          <th>隔日操作建議、法人動向與新聞動態</th>
        </tr>
      </thead>
      <tbody id="desktopTableBody">
        {"".join(desktop_rows_html)}
      </tbody>
    </table>
  </section>

  <footer>
    免責聲明：本頁面由自動化腳本抓取公開行情、證交所／櫃買中心法人籌碼與新聞 RSS 產出，僅供個人投資追蹤參考，不構成買賣建議。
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

    first_df = yf.download(PORTFOLIO[0]["ticker"], period="5d", interval="1d", auto_adjust=True, progress=False)
    if isinstance(first_df.columns, pd.MultiIndex):
        first_df.columns = first_df.columns.get_level_values(0)
    latest_market_date = first_df.dropna(subset=["Close"]).index[-1].strftime("%Y-%m-%d")

    inst_flows = fetch_institutional_flows(latest_market_date)
    inst_date = next(iter(inst_flows.values()))["date"] if inst_flows else "尚未更新"

    results = []
    for item in PORTFOLIO:
        stock_code = item["ticker"].split(".")[0]
        flow = inst_flows.get(stock_code)
        metrics = fetch_stock_metrics(item["ticker"], inst_flow=flow)
        news_items = get_stock_news(item, cache=news_cache, now_str=generated_at)
        results.append({**item, **metrics, "news": news_items})
        time.sleep(0.2)

    save_news_cache(news_cache)

    upcoming_events = get_upcoming_macro_events(now_tw.date(), days_ahead=14)
    html = build_html(
        results,
        macro_events=upcoming_events,
        generated_at=generated_at,
        latest_market_date=latest_market_date,
        inst_date=inst_date,
    )

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Generated index.html for market date {latest_market_date} (inst date: {inst_date})")


if __name__ == "__main__":
    main()

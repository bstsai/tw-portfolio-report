"""
持股日報產生器（TW Portfolio Daily）

流程：抓行情（yfinance，落後時以證交所／櫃買官方資料補齊）→ 三大法人 → 月營收（公開資訊觀測站為主）
→ 個股與財經新聞（Google News RSS）→ 計算均線、量能、操作建議 → 輸出單一檔案 index.html。

執行：  TZ=Asia/Taipei python generate_report.py
輸出：  index.html、news_cache.json（新聞快取）、revenue_history.json（月營收歷史）
維護：  持股清單見 PORTFOLIO，總經事件見 MACRO_EVENTS；細節請看 README.md。
"""
from datetime import datetime, date, timedelta
from html import escape
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
import pandas as pd
import yfinance as yf

TZ_TW = ZoneInfo("Asia/Taipei")

# 品牌 Logo：K 線 + 均線，頁首內嵌與 favicon 共用同一設計
LOGO_SVG_INLINE = '<svg class="brand-logo" aria-hidden="true" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="logo-bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1e3a8a"/><stop offset="1" stop-color="#0b1220"/></linearGradient></defs><rect width="64" height="64" rx="15" fill="url(#logo-bg)"/><g stroke-linecap="round"><line x1="18" y1="27" x2="18" y2="49" stroke="#94a3b8" stroke-width="2.5"/><rect x="13.5" y="32" width="9" height="12" rx="2.5" fill="#94a3b8"/><line x1="32" y1="21" x2="32" y2="45" stroke="#e2e8f0" stroke-width="2.5"/><rect x="27.5" y="25" width="9" height="15" rx="2.5" fill="#e2e8f0"/><line x1="46" y1="11" x2="46" y2="40" stroke="#f87171" stroke-width="2.5"/><rect x="41.5" y="15" width="9" height="19" rx="2.5" fill="#ef4444"/></g><path d="M9 52 C 22 50, 34 44, 55 24" fill="none" stroke="#fbbf24" stroke-width="3" stroke-linecap="round"/><circle cx="55" cy="24" r="3.6" fill="#fbbf24"/></svg>'
LOGO_DATA_URI = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='bg' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0' stop-color='%231e3a8a'/%3E%3Cstop offset='1' stop-color='%230b1220'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect width='64' height='64' rx='15' fill='url(%23bg)'/%3E%3Cg stroke-linecap='round'%3E%3Cline x1='18' y1='27' x2='18' y2='49' stroke='%2394a3b8' stroke-width='2.5'/%3E%3Crect x='13.5' y='32' width='9' height='12' rx='2.5' fill='%2394a3b8'/%3E%3Cline x1='32' y1='21' x2='32' y2='45' stroke='%23e2e8f0' stroke-width='2.5'/%3E%3Crect x='27.5' y='25' width='9' height='15' rx='2.5' fill='%23e2e8f0'/%3E%3Cline x1='46' y1='11' x2='46' y2='40' stroke='%23f87171' stroke-width='2.5'/%3E%3Crect x='41.5' y='15' width='9' height='19' rx='2.5' fill='%23ef4444'/%3E%3C/g%3E%3Cpath d='M9 52 C 22 50, 34 44, 55 24' fill='none' stroke='%23fbbf24' stroke-width='3' stroke-linecap='round'/%3E%3Ccircle cx='55' cy='24' r='3.6' fill='%23fbbf24'/%3E%3C/svg%3E"
NEWS_CACHE_FILE = "news_cache.json"
REVENUE_HISTORY_FILE = "revenue_history.json"

# 依投資比重由高至低排列（1～15 名）
PORTFOLIO = [
    {
        "rank": 1,
        "name": "聯亞",
        "ticker": "3081.TWO",
        "sector": "光通訊／矽光子",
        "sub_sector": "雷射磊晶",
        "query": "聯亞 3081 法說 OR 矽光 OR 營收",
        "fundamental_stage": "strong",
        "fundamental_summary": "矽光擴產與 AI 光通訊長線成長題材明確，留意 2027 新產能開出與折舊對高毛利節奏。",
        "note": "矽光擴產題材，觀察 2027 產能進度與折舊對高毛利影響。",
    },
    {
        "rank": 2,
        "name": "瑞祺電通",
        "ticker": "6416.TW",
        "sector": "網通／資安",
        "sub_sector": "網通設備",
        "query": "瑞祺電通 6416 法說 OR 資安 OR 訂單",
        "fundamental_stage": "strong",
        "fundamental_summary": "網通與資安訂單能見度佳、BB 值與長約支撐基本面，觀察零組件成本轉嫁與毛利率表現。",
        "note": "法說釋出 BB 值與長約利多，留意零組件漲價轉嫁進度。",
    },
    {
        "rank": 3,
        "name": "雍智科技",
        "ticker": "6683.TWO",
        "sector": "半導體測試",
        "sub_sector": "測試載板",
        "query": "雍智科技 6683 法說 OR 測試 OR 營收",
        "fundamental_stage": "strong",
        "fundamental_summary": "IC 測試介面與高階晶片驗證需求穩健、獲利基本面佳，短線漲多後留意評價與波動。",
        "note": "獲利創高後短線震盪放大，嚴守月線支撐與獲利紀律。",
    },
    {
        "rank": 4,
        "name": "台積電",
        "ticker": "2330.TW",
        "sector": "晶圓代工／IP",
        "sub_sector": "晶圓代工",
        "query": "台積電 2330 法說 OR 除息 OR 營收",
        "fundamental_stage": "strong",
        "fundamental_summary": "先進製程與 CoWoS 產能領先地位穩固，基本面與現金流俱佳，為核心配置指標。",
        "note": "基本面與權值核心，留意除息時程與均線多頭排列。",
    },
    {
        "rank": 5,
        "name": "台達電",
        "ticker": "2308.TW",
        "sector": "AI 伺服器供應鏈",
        "sub_sector": "電源／散熱",
        "query": "台達電 2308 法說 OR AI 電源 OR 液冷",
        "fundamental_stage": "strong",
        "fundamental_summary": "AI 伺服器電源與液冷散熱需求延續，營運基本面具中長線支撐。",
        "note": "AI 電源與散熱中線偏多，觀察 Q4 旺季與關卡支撐。",
    },
    {
        "rank": 6,
        "name": "旺矽",
        "ticker": "6223.TWO",
        "sector": "半導體測試",
        "sub_sector": "探針卡",
        "query": "旺矽 6223 法說 OR 探針卡 OR 營收",
        "fundamental_stage": "strong",
        "fundamental_summary": "探針卡與高階測試需求受惠 AI 晶片趨勢，中長線成長動能明確但高價股震盪大。",
        "note": "明年成長預期強勁但高價股震盪大，留意整數關卡與月線。",
    },
    {
        "rank": 7,
        "name": "力旺",
        "ticker": "3529.TWO",
        "sector": "晶圓代工／IP",
        "sub_sector": "矽智財 IP",
        "query": "力旺 3529 法說 OR 2奈米 OR 營收",
        "fundamental_stage": "neutral",
        "fundamental_summary": "矽智財權利金商業模式穩健，先進製程授權與量產進度待逐步發酵。",
        "note": "先進製程與矽智財驗證推進，觀察波段底部支撐與量能。",
    },
    {
        "rank": 8,
        "name": "台光電",
        "ticker": "2383.TW",
        "sector": "AI 伺服器供應鏈",
        "sub_sector": "CCL 基板材料",
        "query": "台光電 2383 法說 OR CCL OR 營收",
        "fundamental_stage": "strong",
        "fundamental_summary": "高階銅箔基板（CCL）受惠 AI 伺服器與高速交換器升級，基本面動能強。",
        "note": "高階 CCL 與次世代網通材料焦點，沿短期均線偏多追蹤。",
    },
    {
        "rank": 9,
        "name": "宏觀",
        "ticker": "6568.TWO",
        "sector": "光通訊／矽光子",
        "sub_sector": "光通訊 IC",
        "query": "宏觀 6568 法說 OR 光通訊 OR 營收",
        "fundamental_stage": "neutral",
        "fundamental_summary": "射頻與光通訊晶片基本面穩健，但營收爆發力與產業景氣處於溫和調整。",
        "note": "光通訊與車用 ASIC 穩健，處於區間震盪整理格局。",
    },
    {
        "rank": 10,
        "name": "久元",
        "ticker": "6261.TWO",
        "sector": "半導體測試",
        "sub_sector": "測試分選設備",
        "query": "久元 6261 法說 OR 設備 OR 營收",
        "fundamental_stage": "neutral",
        "fundamental_summary": "半導體挑揀機設備與代工業務具備一定防禦性，留意擴產資本支出與配息節奏。",
        "note": "半導體設備擴產中，留意資本支出對股利配發率影響。",
    },
    {
        "rank": 11,
        "name": "緯創",
        "ticker": "3231.TW",
        "sector": "AI 伺服器供應鏈",
        "sub_sector": "伺服器組裝",
        "query": "緯創 3231 法說 OR AI 伺服器 OR 營收",
        "fundamental_stage": "strong",
        "fundamental_summary": "AI 伺服器整機與基板出貨動能延續，基本面趨勢正向但毛利結構仍須追蹤。",
        "note": "AI 伺服器組裝主力，觀察季線防守與法人籌碼流向。",
    },
    {
        "rank": 12,
        "name": "緯穎",
        "ticker": "6669.TW",
        "sector": "AI 伺服器供應鏈",
        "sub_sector": "雲端伺服器 ODM",
        "query": "緯穎 6669 法說 OR 伺服器 OR 營收",
        "fundamental_stage": "strong",
        "fundamental_summary": "雲端 CSP 資料中心伺服器基本面仍具支撐，但高單價標的短線波動度高。",
        "note": "高波動伺服器標的，留意長黑或失守月線時的減碼風險。",
    },
    {
        "rank": 13,
        "name": "安碁資訊",
        "ticker": "6690.TWO",
        "sector": "網通／資安",
        "sub_sector": "資安服務",
        "query": "安碁資訊 6690 法說 OR 資安 OR 營收",
        "fundamental_stage": "strong",
        "fundamental_summary": "企業與政府資安委外需求穩定，年底專案認列為傳統旺季，基本面具支撐。",
        "note": "Q4 資安專案驗收旺季，觀察年底營收認列動能。",
    },
    {
        "rank": 14,
        "name": "瑞昱",
        "ticker": "2379.TW",
        "sector": "網通／資安",
        "sub_sector": "網通 IC 設計",
        "query": "瑞昱 2379 法說 OR 網通 OR 營收",
        "fundamental_stage": "cautious",
        "fundamental_summary": "網通與消費性晶片處於庫存去化與產品交替期，基本面復甦斜率尚待確認。",
        "note": "網通晶片年底庫存調整期，觀察區間築底與轉強訊號。",
    },
    {
        "rank": 15,
        "name": "穎崴",
        "ticker": "6515.TW",
        "sector": "半導體測試",
        "sub_sector": "測試座",
        "query": "穎崴 6515 法說 OR 測試座 OR 營收",
        "fundamental_stage": "strong",
        "fundamental_summary": "高階 AI／HPC 晶片測試座受惠先進封裝測試需求，基本面題材佳但股價波動大。",
        "note": "高階 AI 晶片測試座題材，觀察高價股均線支撐與量能變化。",
    },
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


_LAST_NEWS_CALL = [0.0]


def fetch_google_news_rss(query: str, max_items: int = 3) -> list[dict]:
    """Google News RSS；呼叫間隔至少 1.2 秒，遇到 429 退避重試（共 3 次）。"""
    for attempt in range(3):
        wait = 1.2 - (time.time() - _LAST_NEWS_CALL[0])
        if wait > 0:
            time.sleep(wait)
        _LAST_NEWS_CALL[0] = time.time()
        try:
            return _fetch_google_news_rss_once(query, max_items)
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                time.sleep(6 * (attempt + 1))
                continue
            raise
    return []


def _fetch_google_news_rss_once(query: str, max_items: int = 3) -> list[dict]:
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
        ts = None
        if pub_raw:
            try:
                from email.utils import parsedate_to_datetime
                dt_tw = parsedate_to_datetime(pub_raw).astimezone(TZ_TW)
                pub_short = dt_tw.strftime("%m/%d %H:%M")
                ts = dt_tw.timestamp()
            except Exception:
                pub_short = pub_raw[:16]

        if title:
            items.append({
                "title": title,
                "link": link,
                "source": source,
                "pub_date": pub_short,
                "ts": ts,
            })
        if len(items) >= max_items:
            break

    return items


MARKET_NEWS_QUERIES = [
    ("tw", "台股 收盤 when:1d"),
    ("tw", "台股 外資 when:1d"),
    ("tw", "加權指數 台積電 when:1d"),
    ("us", "美股 收盤 道瓊 那斯達克 when:1d"),
    ("us", "美股四大指數 標普 費半 when:1d"),
    ("us", "Fed 聯準會 降息 美債 when:1d"),
    ("us", "輝達 蘋果 特斯拉 美股 when:1d"),
]
TRUSTED_NEWS_SOURCES = ("經濟日報", "工商時報", "鉅亨", "Anue", "中央社", "聯合新聞網", "自由財經", "財訊", "科技新報",
                        "Yahoo", "MoneyDJ", "CMoney", "路透", "Reuters", "CNBC", "彭博", "Bloomberg", "華爾街日報", "天下", "商周")
US_KEYWORDS = ("美股", "道瓊", "那斯達克", "標普", "費半", "費城半導體", "Fed", "聯準會", "華爾街", "輝達", "美債")
FILLER_NEWS_WORDS = ("個股概覽", "股價走勢", "股價查詢", "即時行情", "歷史股價", "同學會", "爆料", "股價與走勢", "財報狗", "基本資料", "個股資料")
TITLE_FIXES = (("國價油價", "國際油價"),)


def fix_title(t: str) -> str:
    for a, b in TITLE_FIXES:
        t = t.replace(a, b)
    return t


SKIP_NEWS_WORDS = ("開箱", "評測", "優惠", "抽獎", "徵才", "訃", "彩券", "星座", "解答", "懶人包", "疑問", "怎麼買", "開戶")


def _bigrams(t: str) -> set[str]:
    t = re.sub(r"[\s\W_]+", "", t)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _same_story(a: set[str], b: set[str], na: set[str] | None = None, nb: set[str] | None = None) -> bool:
    if not a or not b:
        return False
    if na and nb and na & nb:  # 共同的大數字（如指數點數、跌點）視為同一事件
        return True
    return len(a & b) / len(a | b) >= 0.22


def _title_numbers(t: str) -> set[str]:
    return {x.replace(",", "") for x in re.findall(r"\d[\d,]{2,}(?:\.\d+)?", t)}


def _strip_source_suffix(title: str, source: str) -> str:
    t = title
    if source:
        t = re.sub(rf"\s*[-|｜–—]\s*{re.escape(source)}\s*$", "", t)
    t = re.sub(r"\s*[|｜]\s*[^|｜]{1,12}$", "", t)
    t = re.sub(r"[-–—]\s*[^\-–—\s]{2,12}$", "", t) if re.search(r"[-–—][^\-–—\s]{2,12}$", t) and source and source[:2] in t[-14:] else t
    return t.strip()


def _classify_market(title: str, query_market: str) -> str:
    us_hit = any(k in title for k in US_KEYWORDS)
    tw_hit = any(k in title for k in ("台股", "加權", "櫃買", "外資", "三大法人", "台積電"))
    if "美股" in title or "道瓊" in title or "那斯達克" in title or "標普" in title:
        return "us"
    if tw_hit and not us_hit:
        return "tw"
    if tw_hit and title.find("台股") >= 0:
        return "tw"
    return "us" if (query_market == "us" or us_hit) else "tw"

def fetch_market_news(cache: dict, now_str: str, limit: int = 5) -> list[dict]:
    """
    抓取近 24 小時台、美股財經新聞，挑出最重大的 3~5 則。
    「重大」的近似：多家媒體同時報導的事件（標題相似度高）、來源可信、越新越優先；
    台股、美股至少各保留一則（有的話）。失敗時退回快取。
    """
    now_ts = time.time()
    pool: list[dict] = []
    try:
        for market, q in MARKET_NEWS_QUERIES:
            for n in fetch_google_news_rss(q, max_items=12):
                if any(w in n["title"] for w in SKIP_NEWS_WORDS + FILLER_NEWS_WORDS):
                    continue
                if n.get("ts") and now_ts - n["ts"] > 36 * 3600:
                    continue
                n = dict(n)
                n["title"] = fix_title(_strip_source_suffix(n["title"], n.get("source", "")))
                n["market"] = _classify_market(n["title"], market)
                pool.append(n)
    except Exception as exc:
        print(f"[WARN] 抓取財經要聞失敗：{exc}")
    if not pool:
        return cache.get("_market_news", {}).get("items", [])

    # 分群：相似標題視為同一事件，群組大小 = 報導量
    grams = [_bigrams(n["title"]) for n in pool]
    nums = [_title_numbers(n["title"]) for n in pool]
    clusters: list[list[int]] = []
    for i, g in enumerate(grams):
        for c in clusters:
            if _same_story(g, grams[c[0]], nums[i], nums[c[0]]):
                c.append(i)
                break
        else:
            clusters.append([i])

    def score(idx: int, size: int) -> float:
        n = pool[idx]
        sc = 2.0 * (size - 1)
        if any(k in n.get("source", "") for k in TRUSTED_NEWS_SOURCES):
            sc += 1.5
        if n.get("ts"):
            hours = max(0.0, (now_ts - n["ts"]) / 3600)
            sc += 2.0 if hours < 6 else (1.0 if hours < 12 else 0.0)
        return sc

    ranked = []
    for c in clusters:
        best = max(c, key=lambda i: score(i, len(c)))
        ranked.append((score(best, len(c)), best))
    ranked.sort(reverse=True)

    picked: list[dict] = []
    def take(market: str | None, quota: int) -> None:
        for _, i in ranked:
            if len(picked) >= limit or quota <= 0:
                return
            n = pool[i]
            if n in picked or (market and n["market"] != market):
                continue
            picked.append(n)
            quota -= 1
    take("tw", 2)   # 先保證台股、美股各至少兩則（若有）
    take("us", 2)
    take(None, limit - len(picked))
    picked.sort(key=lambda n: -(n.get("ts") or 0))
    if picked:
        cache["_market_news"] = {"updated_at": now_str, "items": picked}
    return picked


NEWS_MAX_AGE_DAYS = 7


EVENT_KEYS = ("營收", "法說", "除息", "除權", "股利", "漲停", "跌停", "目標價", "財報", "獲利", "庫藏股", "外資", "投信", "擴產", "訂單")


def _event_key(title: str) -> str | None:
    for k in EVENT_KEYS:
        if k in title:
            return k
    return None


def filter_fresh_unique_news(items: list[dict], max_items: int = 3, max_age_days: int = NEWS_MAX_AGE_DAYS) -> list[dict]:
    """個股新聞：7 天內、最新在前；同一事件只留一則（同事件類型且 3 天內，或標題相似），寧缺勿濫、不湊滿。"""
    now_ts = time.time()
    cand = [n for n in items if not (n.get("ts") and now_ts - n["ts"] > max_age_days * 86400)]
    cand.sort(key=lambda n: -(n.get("ts") or 0))
    out: list[dict] = []
    seen: list[tuple[set[str], set[str], str | None, float]] = []
    for n in cand:
        title = fix_title(_strip_source_suffix(n.get("title", ""), n.get("source", "")))
        if any(w in title for w in FILLER_NEWS_WORDS + SKIP_NEWS_WORDS):
            continue
        g = _bigrams(title)
        if not g:
            continue
        nums = _title_numbers(title)
        key = _event_key(title)
        ts = n.get("ts") or 0
        dup = False
        for og, on, ok, ots in seen:
            jac = len(g & og) / len(g | og)
            if jac >= 0.3 or (nums & on and jac >= 0.15):
                dup = True
            elif key and key == ok and abs(ts - ots) <= 3 * 86400:
                dup = True
            if dup:
                break
        if dup:
            continue
        seen.append((g, nums, key, ts))
        out.append({**n, "title": title})
        if len(out) >= max_items:
            break
    return out


def get_stock_news(item: dict, cache: dict, now_str: str) -> list[dict]:
    ticker = item["ticker"]
    query = item.get("query") or f"{item['name']} 法說 OR 營收"
    if "when:" not in query:
        query += f" when:{NEWS_MAX_AGE_DAYS}d"
    try:
        fresh = filter_fresh_unique_news(fetch_google_news_rss(query=query, max_items=10))
        if fresh:
            cache[ticker] = {
                "updated_at": now_str,
                "items": fresh,
            }
            return fresh
    except Exception as exc:
        print(f"[WARN] 抓取 {item['name']} ({ticker}) 新聞失敗：{exc}")

    cached_entry = cache.get(ticker, {})
    return filter_fresh_unique_news(cached_entry.get("items", []))


def fetch_institutional_flows(trade_date_str: str) -> dict[str, dict]:
    """
    抓取三大法人買賣超（張）。上市（TWSE T86）與上櫃（TPEx）公布時間不同（上櫃通常較早），
    為了讓所有持股的籌碼資料在同一天、避免「有些更新有些沒更新」，
    只採用「上市、上櫃都已公布」的最近一個交易日；往前找最多 5 天。
    若找不到兩邊都齊全的日期，退而求其次使用最新的單邊資料，並在日誌標示缺漏。
    """
    base_dt = datetime.strptime(trade_date_str, "%Y-%m-%d").date()
    best_partial: dict[str, dict] = {}
    best_partial_day = ""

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
            data = _fetch_official_json(twse_url)
            if data.get("stat") == "OK" and data.get("data"):
                for row in data["data"]:
                    code = str(row[0]).strip()
                    if not (4 <= len(code) <= 6):
                        continue
                    def parse_lots(val_str: str) -> int:
                        s = str(val_str).replace(",", "").strip()
                        return int(round(float(s) / 1000.0)) if s and s != "--" else 0
                    t_net = parse_lots(row[10])
                    d_net = parse_lots(row[11])
                    tot = parse_lots(row[-1])
                    f_net = tot - t_net - d_net  # 外資及陸資（含外資自營商），與投信、自營商加總 = 合計
                    flows[code] = {
                        "foreign": f_net,
                        "trust": t_net,
                        "dealer": d_net,
                        "total": tot,
                        "date": target_dt.strftime("%Y-%m-%d"),
                        "market": "TWSE",
                    }
        except Exception as exc:
            print(f"[WARN] TWSE T86 ({ymd_twse}) 抓取失敗：{exc}")

        # 2. 上櫃 TPEx 三大法人買賣明細
        try:
            tpex_url = (
                "https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php"
                f"?l=zh-tw&o=json&se=EW&t=D&d={ymd_tpex}&s=0,asc"
            )
            data = _fetch_official_json(tpex_url)
            tables = data.get("tables", [])
            rows_tpex = tables[0].get("data", []) if tables else data.get("aaData", [])
            for row in rows_tpex:
                code = str(row[0]).strip()
                if not (4 <= len(code) <= 6):
                    continue
                def parse_lots_tpex(val_str: str) -> int:
                    s = str(val_str).replace(",", "").strip()
                    return int(round(float(s) / 1000.0)) if s and s != "--" else 0
                t_net = parse_lots_tpex(row[13]) if len(row) > 13 else 0
                d_net = parse_lots_tpex(row[22]) if len(row) > 22 else 0
                tot = parse_lots_tpex(row[-1]) if len(row) > 0 else 0
                f_net = tot - t_net - d_net  # 外資及陸資（含外資自營商），與投信、自營商加總 = 合計
                flows[code] = {
                    "foreign": f_net,
                    "trust": t_net,
                    "dealer": d_net,
                    "total": tot,
                    "date": target_dt.strftime("%Y-%m-%d"),
                    "market": "TPEx",
                }
        except Exception as exc:
            print(f"[WARN] TPEx ({ymd_tpex}) 抓取失敗：{exc}")

        twse_cnt = sum(1 for v in flows.values() if v.get("market") == "TWSE")
        tpex_cnt = sum(1 for v in flows.values() if v.get("market") == "TPEx")
        day = target_dt.strftime("%Y-%m-%d")
        if twse_cnt > 100 and tpex_cnt > 100:
            if best_partial:
                print(f"[INFO] {best_partial_day} 上市／上櫃法人資料尚未齊全，暫以 {day} 為準（所有持股同一天）")
            print(f"[INFO] 取得 {day} 三大法人買賣超：上市 {twse_cnt} 檔、上櫃 {tpex_cnt} 檔")
            return flows
        if (twse_cnt > 100 or tpex_cnt > 100) and not best_partial:
            best_partial, best_partial_day = flows, day
            print(f"[INFO] {day} 法人資料只有單邊：上市 {twse_cnt} 檔、上櫃 {tpex_cnt} 檔，繼續往前找兩邊齊全的日期")

    if best_partial:
        print(f"[WARN] 找不到上市、上櫃都齊全的日期，退而使用 {best_partial_day} 單邊資料")
        return best_partial
    return {}


def format_inst_summary(flow: dict | None) -> tuple[str, str]:
    """回傳 (法人 HTML 膠囊字串, 純籌碼面文字說明)"""
    if not flow:
        return (
            '<span class="inst-pill inst-na">法人籌碼：盤後更新中</span>',
            "法人籌碼尚未更新，暫以均線與基本面節奏評估。",
        )

    f_net = flow["foreign"]
    t_net = flow["trust"]
    tot = flow["total"]
    d_net = flow.get("dealer", 0)

    def chip_tag(label: str, val: int) -> str:
        if val > 0:
            return f'<span class="inst-pill inst-buy">{label} +{val:,}張</span>'
        if val < 0:
            return f'<span class="inst-pill inst-sell">{label} {val:,}張</span>'
        return f'<span class="inst-pill inst-flat">{label} 0張</span>'

    pills_html = (
        chip_tag("外資", f_net)
        + chip_tag("投信", t_net)
        + chip_tag("自營", d_net)
        + chip_tag("合計", tot)
    )

    parts = [("外資", f_net), ("投信", t_net), ("自營", d_net)]
    pos = [(k, v) for k, v in parts if v > 0]
    neg = [(k, v) for k, v in parts if v < 0]
    big = max(parts, key=lambda kv: abs(kv[1]))
    desc = "、".join(f"{k} {v:+,}" for k, v in parts)
    if tot == 0 and not pos and not neg:
        flow_text = "三大法人進出持平，觀察隔日量能與換手。"
    elif pos and not neg:
        flow_text = f"{'、'.join(k for k, _ in pos)}買超，三方無人賣超，合計 {tot:+,} 張（{desc}）。"
    elif neg and not pos:
        flow_text = f"{'、'.join(k for k, _ in neg)}賣超，三方無人買超，合計 {tot:+,} 張（{desc}）。"
    else:
        side = "買超" if tot > 0 else "賣超" if tot < 0 else "互抵"
        flow_text = f"三方分歧：{desc} 張，合計{side} {tot:+,} 張，最大力道來自{big[0]}（{big[1]:+,}）。"

    return pills_html, flow_text


# ---------------- 月營收（證交所／櫃買中心 OpenAPI，資料來源為公開資訊觀測站） ----------------
REVENUE_SOURCES = [
    ("上市", "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"),
    ("上櫃", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"),
]


def _pick_field(row: dict, *keywords: str, exclude: tuple[str, ...] = ()) -> str | None:
    """依關鍵字比對欄位名稱（兩個 API 的欄位名稱略有差異，避免寫死）。"""
    for k in row.keys():
        if all(kw in k for kw in keywords) and not any(ex in k for ex in exclude):
            return k
    return None


def _num_or_none(val) -> float | None:
    s = str(val).replace(",", "").strip()
    if not s or s in ("-", "--", "N/A"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _strip_tags(x: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&nbsp;", " ", x)).strip()


def fetch_mops_revenue(roc_year: int, month: int) -> dict[str, dict]:
    """
    公開資訊觀測站「彙總報表－每月營運概況」靜態頁（上市 sii／上櫃 otc，國內公司）。
    欄位：代號、名稱、當月營收、上月營收、去年當月營收、上月比較增減%、去年同月增減%、當月累計、去年累計、累計增減%。
    年月增減以「當月／上月／去年當月」自行重算並與頁面數字交叉核對，對不上的列丟棄。
    """
    out: dict[str, dict] = {}
    ym = f"{roc_year}{month:02d}"
    for market in ("sii", "otc"):
        html = None
        for host in ("mopsov.twse.com.tw", "mops.twse.com.tw"):
            for suffix in ("_0", ""):
                url = f"https://{host}/nas/t21/{market}/t21sc03_{roc_year}_{month}{suffix}.html"
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=25) as resp:
                        raw = resp.read()
                    for enc in ("big5hkscs", "cp950", "utf-8"):
                        try:
                            html = raw.decode(enc)
                            break
                        except UnicodeDecodeError:
                            continue
                    if html and "當月營收" in html:
                        break
                    html = None
                except Exception:
                    html = None
            if html:
                break
        if not html:
            print(f"[WARN] MOPS {market} {roc_year}年{month}月營收頁面無法取得（可能尚未公布或被擋）")
            continue
        cnt = 0
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S | re.I):
            cells = [_strip_tags(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)]
            if len(cells) < 7 or not re.fullmatch(r"\d{4,6}[A-Z]?", cells[0]):
                continue
            rev, prev, last_year = _num_or_none(cells[2]), _num_or_none(cells[3]), _num_or_none(cells[4])
            if rev is None:
                continue
            mom = round((rev / prev - 1) * 100, 2) if prev else None
            yoy = round((rev / last_year - 1) * 100, 2) if last_year else None
            page_mom, page_yoy = _num_or_none(cells[5]), _num_or_none(cells[6])
            if (mom is not None and page_mom is not None and abs(mom - page_mom) > 0.5) or \
               (yoy is not None and page_yoy is not None and abs(yoy - page_yoy) > 0.5):
                continue  # 欄位位置對不上，寧可不用
            cum_yoy = _num_or_none(cells[9]) if len(cells) > 9 else None
            out[cells[0]] = {"ym": ym, "rev": rev, "mom": page_mom if page_mom is not None else mom,
                             "yoy": page_yoy if page_yoy is not None else yoy, "cum_yoy": cum_yoy, "src": "MOPS"}
            cnt += 1
        print(f"[INFO] MOPS {market} {ym} 月營收：{cnt} 家")
    return out


def fetch_monthly_revenue() -> dict[str, dict]:
    """先用公開資訊觀測站（較即時），再以 OpenAPI 補齊；同一家公司取月份較新的。"""
    merged: dict[str, dict] = {}
    now = datetime.now(TZ_TW)
    y, m = now.year, now.month
    for _ in range(2):  # 上個月、再上個月
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        for code, info in fetch_mops_revenue(y - 1911, m).items():
            if code not in merged or info["ym"] > merged[code]["ym"]:
                merged[code] = info
        if merged:
            break
    for code, info in _fetch_openapi_revenue().items():
        old = merged.get(code)
        if old is None or re.sub(r"\D", "", info.get("ym", "")) > re.sub(r"\D", "", old["ym"]):
            merged[code] = info
    return merged


def _fetch_openapi_revenue() -> dict[str, dict]:
    """
    回傳 {公司代號: {"ym": "11411", "rev": 當月營收(仟元), "mom": 月增%, "yoy": 年增%, "cum_yoy": 累計年增%}}。
    抓取失敗時回傳空 dict，呼叫端會退回用新聞標題擷取。
    """
    out: dict[str, dict] = {}
    for market, url in REVENUE_SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                rows = json.loads(resp.read().decode("utf-8-sig"))
            if not isinstance(rows, list) or not rows:
                print(f"[WARN] {market}月營收 API 回傳格式非預期：{str(rows)[:200]}")
                continue
            sample = rows[0]
            f_code = _pick_field(sample, "公司代號") or _pick_field(sample, "代號")
            f_ym = _pick_field(sample, "資料年月") or _pick_field(sample, "年月")
            f_rev = _pick_field(sample, "當月營收", exclude=("累計",))
            f_mom = _pick_field(sample, "上月", "增減")
            f_yoy = _pick_field(sample, "去年同月", "增減")
            f_cum = _pick_field(sample, "累計", "增減")
            if not (f_code and f_rev):
                print(f"[WARN] {market}月營收欄位無法辨識：{list(sample.keys())}")
                continue
            cnt = 0
            for row in rows:
                code = str(row.get(f_code, "")).strip()
                rev = _num_or_none(row.get(f_rev))
                if not code or rev is None:
                    continue
                out[code] = {
                    "ym": str(row.get(f_ym, "")).strip() if f_ym else "",
                    "rev": rev,
                    "mom": _num_or_none(row.get(f_mom)) if f_mom else None,
                    "yoy": _num_or_none(row.get(f_yoy)) if f_yoy else None,
                    "cum_yoy": _num_or_none(row.get(f_cum)) if f_cum else None,
                }
                cnt += 1
            print(f"[INFO] OpenAPI {market}月營收：{cnt} 家（欄位：{f_rev} / {f_mom} / {f_yoy}）")
        except Exception as exc:
            print(f"[WARN] {market}月營收抓取失敗：{exc}")
    return out


def _ym_month(ym: str) -> int | None:
    """'11411'（民國年+月）或 '202611' → 11"""
    digits = re.sub(r"\D", "", ym or "")
    if len(digits) >= 4:
        try:
            m = int(digits[-2:])
            return m if 1 <= m <= 12 else None
        except ValueError:
            return None
    return None


def load_revenue_history() -> dict:
    if os.path.exists(REVENUE_HISTORY_FILE):
        try:
            with open(REVENUE_HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def update_revenue_history(history: dict, code: str, rev_info: dict) -> int | None:
    """
    記錄每月營收，回傳「創近 N 個月新高」的 N（需累積至少 6 個月才判斷），否則 None。
    """
    ym = rev_info.get("ym")
    if not ym:
        return None
    months = history.setdefault(code, {})
    months[ym] = rev_info["rev"]
    # 只保留最近 60 個月
    for old in sorted(months)[:-60]:
        months.pop(old, None)
    others = [v for k, v in months.items() if k != ym]
    if len(others) >= 5 and rev_info["rev"] > max(others):
        return len(others) + 1
    return None


def save_revenue_history(history: dict) -> None:
    with open(REVENUE_HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=1, sort_keys=True)


REVENUE_HIGH_PATTERN = re.compile(r"營收[^｜]{0,24}?(?:創|改寫|締造|寫下|再創|登上|刷新)[^｜]{0,8}?(歷史|歷年|史上|單月)?(同期)?(?:新高|紀錄|高點)")
REVENUE_HIGH_PATTERN2 = re.compile(r"營收[^｜]{0,6}?(歷史|歷年|史上|單月)?(同期)?新高")
REVENUE_HIGH_PATTERN3 = re.compile(r"營收[^｜]{0,24}?創高")


NEWS_REV_MONTH = re.compile(r"(?<!\d)(1[0-2]|[1-9])\s*月(?:份)?(?:合併)?營收")
NEWS_REV_AMT = re.compile(r"營收[^0-9｜]{0,8}?(\d+(?:,\d{3})*(?:\.\d+)?)\s*(億|百萬|萬)")
_REV_LEAD = r"(?:達|高達|為|逾|約|成長|增加|增長|大增|躍升|攀升|升)?\s*([+\-]?\d+(?:\.\d+)?)\s*[%％]"
NEWS_REV_YOY = re.compile(r"(?:年增(?:率)?|年成長|較去年同期(?:成長|增加|增長)?|YoY|yoy|年比)\s*" + _REV_LEAD)
NEWS_REV_MOM = re.compile(r"(?:月增(?:率)?|月成長|較上月(?:成長|增加|增長)?|MoM|mom|月比)\s*" + _REV_LEAD)


def parse_news_revenue(news_items: list[dict]) -> dict | None:
    """從新聞標題擷取最新一個月的營收（金額、年增、月增），供官方彙總表尚未更新時參考。"""
    best = None
    for n in news_items:
        t = n.get("title", "")
        mm = NEWS_REV_MONTH.search(t)
        if not mm:
            continue
        info = {"month": int(mm.group(1)), "amount": None, "yoy": None, "mom": None, "title": t,
                "link": n.get("link", ""), "source": n.get("source", "")}
        am = NEWS_REV_AMT.search(t)
        if am:
            info["amount"] = f"{am.group(1)} {am.group(2)}"
        ym = NEWS_REV_YOY.search(t)
        if ym:
            info["yoy"] = float(ym.group(1))
        mo = NEWS_REV_MOM.search(t)
        if mo:
            info["mom"] = float(mo.group(1))
        if info["amount"] is None and info["yoy"] is None:
            continue
        if best is None or sum(v is not None for v in (info["amount"], info["yoy"], info["mom"])) > sum(
            v is not None for v in (best["amount"], best["yoy"], best["mom"])
        ):
            best = info
    return best


def news_amount_to_thousand(amount: str | None) -> float | None:
    """'2.73 億' → 273000（仟元）"""
    if not amount:
        return None
    m = re.match(r"([\d,\.]+)\s*(億|百萬|萬)", amount)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return v * {"億": 100_000, "百萬": 1_000, "萬": 10}[m.group(2)]


def detect_revenue_high_ex(news_items: list[dict], months) -> tuple[str, dict] | None:
    """
    從新聞標題判斷營收是否創新高。months 為允許的月份（int、集合或 None）；
    標題需提到其中一個月份，避免拿舊新聞誤判。回傳 ('歷史新高'／'同期新高'／'新高', 該則新聞) 或 None。
    """
    if isinstance(months, int):
        months = {months}
    best = None
    rank = {"歷史新高": 3, "同期新高": 2, "新高": 1}
    for n in news_items:
        t = n.get("title", "")
        if months and not any(re.search(rf"(?<!\d){m}月", t) for m in months):
            continue
        if "次高" in t:  # 「歷史次高」不是新高，且標題常同時提到多家公司，寧可略過
            continue
        m = REVENUE_HIGH_PATTERN.search(t) or REVENUE_HIGH_PATTERN2.search(t)
        if m:
            if m.group(2):
                continue  # 「同期新高」只是與去年同月相比，不代表營收創高，不標示
            elif m.group(1) in ("歷史", "歷年", "史上"):
                label = "歷史新高"
            else:
                label = "新高"
        elif REVENUE_HIGH_PATTERN3.search(t):
            label = "新高"
        else:
            continue
        if best is None or rank[label] > rank[best[0]]:
            best = (label, n)
    return best


def detect_revenue_high_from_news(news_items: list[dict], months) -> str | None:
    res = detect_revenue_high_ex(news_items, months)
    return res[0] if res else None


def get_revenue_news(item: dict, months: set, cache: dict, now_str: str) -> list[dict]:
    """專門搜尋「個股 N月營收」的財經新聞（營收公布後各家媒體會以標題報導金額、年增、是否創高）。"""
    key = item["ticker"] + "_rev"
    name = item["name"]
    found: list[dict] = []
    try:
        for m in sorted(months, reverse=True):
            for n in fetch_google_news_rss(f"{name} {m}月營收", max_items=8):
                t = n["title"]
                if name[:2] in t and "營收" in t and not any(x["title"] == t for x in found):
                    found.append(n)
            if found:  # 最新月份已有結果就不再查舊月份，減少請求量
                break
        if found:
            cache[key] = {"updated_at": now_str, "items": found}
            return found
    except Exception as exc:
        print(f"[WARN] 抓取 {name} 營收新聞失敗：{exc}")
    return cache.get(key, {}).get("items", [])


def fmt_revenue_amount(rev_thousand: float) -> str:
    """仟元 → 億／萬"""
    yi = rev_thousand / 100_000
    if yi >= 1:
        return f"{yi:,.2f} 億"
    return f"{rev_thousand / 10:,.0f} 萬"


def fmt_news_amount(amount: str | None) -> str:
    """新聞標題抓到的營收金額，轉成與官方資料相同的格式（億、小數 2 位）。"""
    v = news_amount_to_thousand(amount)
    return fmt_revenue_amount(v) if v else (amount or "")


def _rev_pill(label: str, val: float | None) -> str:
    if val is None:
        return ""
    cls = "rv-up" if val > 0 else ("rv-down" if val < 0 else "rv-flat")
    return f'<span class="rv-pill {cls}">{label} {val:+.1f}%</span>'


def build_revenue_html(r: dict, compact: bool = False) -> str:
    """
    營收列：官方月營收（月份、金額、年增、月增、累計年增）；
    若新聞已公布更新月份的營收，另加一列標示「新聞」。創新高標記放在對應月份那列。
    """
    rv = r.get("revenue")
    news_rv = r.get("revenue_news")
    high = r.get("revenue_high")
    high_month = r.get("revenue_high_month")
    rows = []

    def high_badge(month: int | None) -> str:
        if high and (high_month is None or high_month == month):
            return f'<span class="rv-high" title="營收{escape(high)}">★ 新高</span>'
        return ""

    if news_rv:
        m = news_rv["month"]
        amt = f'<b class="rv-amt">{escape(fmt_news_amount(news_rv["amount"]))}</b>' if news_rv.get("amount") else ""
        badge = high_badge(m)
        rows.append(
            f'<div class="rev-row is-news{" is-high" if badge else ""}" title="{escape(news_rv.get("title", ""))}">'
            f'<span class="rv-label">{ico("revenue")} {m}月營收</span>{amt}'
            f'{_rev_pill("年增", news_rv.get("yoy"))}{_rev_pill("月增", news_rv.get("mom"))}{badge}'
            f'<span class="rv-src">新聞</span></div>'
        )
    if rv:
        month = _ym_month(rv.get("ym", ""))
        month_txt = f"{month}月營收" if month else "最新月營收"
        badge = high_badge(month)
        cum_html = ""
        if not compact and rv.get("cum_yoy") is not None:
            cum_html = f'<span class="rv-cum">累計年增 {rv["cum_yoy"]:+.1f}%</span>'
        rows.append(
            f'<div class="rev-row{" is-high" if badge else ""}{" is-older" if news_rv else ""}">'
            f'<span class="rv-label">{ico("revenue")} {month_txt}</span>'
            f'<b class="rv-amt">{fmt_revenue_amount(rv["rev"])}</b>'
            f'{_rev_pill("年增", rv.get("yoy"))}{_rev_pill("月增", rv.get("mom"))}{badge}{cum_html}'
            f'</div>'
        )
    if not rows and high:
        rows.append(f'<div class="rev-row is-high"><span class="rv-label">{ico("revenue")} 月營收</span>{high_badge(None)}</div>')
    return f'<div class="rev-stack">{"".join(rows)}</div>' if rows else ""


def _macro_event_dt(ev: dict) -> datetime:
    """事件的台灣時間（time_tw 開頭的 HH:MM；解析失敗當作當天 21:30）。"""
    m = re.match(r"\s*(\d{1,2}):(\d{2})", ev.get("time_tw", ""))
    hh, mm = (int(m.group(1)), int(m.group(2))) if m else (21, 30)
    return datetime.combine(date.fromisoformat(ev["date"]), datetime.min.time(), tzinfo=TZ_TW).replace(hour=hh, minute=mm)


def get_upcoming_macro_events(now_tw, days_ahead: int = 14) -> list[dict]:
    """依「實際時間」標示：已公布的不再寫今晚／明天。now_tw 為台灣時間 datetime（也接受 date）。"""
    if not isinstance(now_tw, datetime):
        now_tw = datetime.combine(now_tw, datetime.min.time(), tzinfo=TZ_TW).replace(hour=0, minute=1)
    today = now_tw.date()
    upcoming = []
    for ev in MACRO_EVENTS:
        ev_dt = _macro_event_dt(ev)
        diff_days = (ev_dt.date() - today).days
        if not (-1 <= diff_days <= days_ahead):
            continue
        if ev_dt <= now_tw:
            urgency = "past"
            if diff_days == 0:
                countdown = f"已公布（{'今天凌晨' if ev_dt.hour < 6 else '今天'} {ev_dt:%H:%M}）"
            else:
                countdown = f"已公布（昨天 {ev_dt:%H:%M}）"
        elif diff_days == 0:
            urgency = "today"
            countdown = "🔥 今晚公布" if ev_dt.hour >= 18 else f"🔥 今天 {ev_dt:%H:%M} 公布"
        elif diff_days == 1:
            urgency = "tomorrow"
            countdown = "⚡ 明天公布"
        else:
            urgency = "normal"
            countdown = f"{diff_days} 天後"
        upcoming.append({**ev, "diff_days": diff_days, "countdown": countdown,
                         "urgency": urgency, "_dt": ev_dt})
    upcoming.sort(key=lambda x: x["_dt"])
    return upcoming


SVG_ICONS = {
    "radar": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 3v9l6 4"/><circle cx="12" cy="12" r="2"/></svg>',
    "calendar": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>',
    "revenue": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/></svg>',
    "globe": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>',
    "layers": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>',
    "news": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2Zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"/><path d="M18 14h-8"/><path d="M15 18h-5"/><path d="M10 6h8v4h-8V6Z"/></svg>',
    "tech": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/></svg>',
    "flow": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="10" width="18" height="11" rx="2"/><path d="M7 10V7a5 5 0 0 1 10 0v3"/></svg>',
    "fund": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18Z"/><path d="M6 12H4a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2"/><path d="M18 9h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2"/></svg>',
    "target": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/></svg>',
    "volume": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20V10"/><path d="M18 20V4"/><path d="M6 20v-4"/></svg>',
    "flame": '<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"/></svg>',
}


def ico(name: str) -> str:
    return SVG_ICONS.get(name, "")


EVENT_KEYWORDS = [
    ("法說會", "法說會"),
    ("法說", "法說會"),
    ("除息", "除息時程"),
    ("除權", "除權時程"),
    ("股東會", "股東會"),
    ("董事會", "董事會"),
    ("展覽", "產業展會"),
    ("COMPUTEX", "COMPUTEX"),
    ("SEMICON", "SEMICON"),
    ("GTC", "GTC 活動"),
    ("新廠", "擴產進度"),
    ("擴產", "擴產動態"),
    ("量產", "量產時程"),
    ("掛牌", "掛牌／上市櫃"),
]

REVENUE_PATTERNS = [
    r"(?:月增|MoM)\s*[+\-]?\d+(?:\.\d+)?%",
    r"(?:年增|YoY)\s*[+\-]?\d+(?:\.\d+)?%",
    r"(?:單月|月)?營收\s*(?:創下|改寫|衝上|達|為)?\s*\d+(?:,\d{3})*(?:\.\d+)?\s*(?:億元|百萬元|萬元)",
    r"歷年(?:同期)?(?:新高|次高)",
    r"單月(?:新高|次高)",
    r"年減\s*\d+(?:\.\d+)?%",
    r"月減\s*\d+(?:\.\d+)?%",
]


POST_EVENT_RE = re.compile(r"法說(?:會)?(?:後|上|中|釋出|透露|指出|表示|說明|揭露)|說明會(?:後|上)|股東會(?:後|上)|已(?:除息|除權|舉行|召開|登場|落幕|完成)|昨(?:日|天)|前天")


def _title_event_past(t: str, ts: float | None = None) -> bool:
    """已過期的事件不列：標題含已過去的日期、事後用語（法說會後／法說會上…），
    或消息發布超過 5 天且沒有未來日期。有明確未來日期則保留。"""
    today = datetime.now(TZ_TW).date()
    dates = []
    for m_, d_ in re.findall(r"(\d{1,2})[/月](\d{1,2})", t):
        try:
            dates.append(date(today.year, int(m_), int(d_)))
        except ValueError:
            pass
    if any(d >= today for d in dates):
        return False
    if dates:
        return True
    if POST_EVENT_RE.search(t):
        return True
    if ts and time.time() - ts > 5 * 86400:
        return True
    return False


def extract_stock_catalysts(item: dict, news_items: list[dict]) -> dict:
    titles = [n.get("title", "") for n in news_items if n.get("title")]
    ts_of = {n.get("title", ""): n.get("ts") for n in news_items}
    combined = " ｜ ".join(titles)

    upcoming_events = []
    events_from_news = False
    used_titles: set[str] = set()
    for kw, label in EVENT_KEYWORDS:
        for t in titles:
            if kw in t and t not in used_titles and not _title_event_past(t, ts_of.get(t)):
                used_titles.add(t)
                short_t = t if len(t) <= 34 else t[:32] + "…"
                upcoming_events.append(f"{label}：{short_t}")
                events_from_news = True
                break
        if len(upcoming_events) >= 2:
            break

    if not upcoming_events:
        fallback_ev_map = {
            "聯亞": "追蹤焦點：矽光擴產與 2027 產能節奏",
            "瑞祺電通": "追蹤焦點：法說長約與 BB 值驗證",
            "雍智科技": "追蹤焦點：高階測試介面驗證進度",
            "台積電": "追蹤焦點：先進製程／CoWoS 與除息節奏",
            "台達電": "追蹤焦點：AI 電源與液冷出貨旺季",
            "旺矽": "追蹤焦點：探針卡產能與高階測試需求",
            "力旺": "追蹤焦點：先進製程矽智財授權進度",
            "台光電": "追蹤焦點：高階 CCL 規格升級與交貨",
            "宏觀": "追蹤焦點：光通訊與車用 ASIC 接單",
            "久元": "追蹤焦點：挑揀設備擴產與股利政策",
            "緯創": "追蹤焦點：AI 伺服器整機出貨與毛利",
            "緯穎": "追蹤焦點：CSP 資料中心拉貨節奏",
            "安碁資訊": "追蹤焦點：Q4 資安專案認列高峰",
            "瑞昱": "追蹤焦點：網通庫存去化與新平台導入",
            "穎崴": "追蹤焦點：AI／HPC 測試座拉貨動能",
        }
        upcoming_events.append(fallback_ev_map.get(item["name"], "追蹤焦點：法說與營運動態"))

    rev_hits = []
    for pat in REVENUE_PATTERNS:
        m = re.search(pat, combined)
        if m:
            snippet = m.group(0).strip()
            if snippet not in rev_hits:
                rev_hits.append(snippet)
        if len(rev_hits) >= 2:
            break

    if rev_hits:
        revenue_status = "／".join(rev_hits)
        revenue_tone = (
            "pos"
            if any(k in revenue_status for k in ["增", "新高", "次高", "旺季", "高峰"])
            and "年減" not in revenue_status
            and "月減" not in revenue_status
            else "neu"
        )
    else:
        revenue_status = "最新月營收尚未揭露／待公告"
        revenue_tone = "muted"

    return {
        "upcoming_events": upcoming_events,
        "events_from_news": events_from_news,
        "revenue_status": revenue_status,
        "revenue_tone": revenue_tone,
    }


def is_limit_up(prev_price: float, change_pct: float) -> bool:
    if prev_price <= 0:
        return False
    return change_pct >= 9.6


def is_limit_down(prev_price: float, change_pct: float) -> bool:
    if prev_price <= 0:
        return False
    return change_pct <= -9.6


def fmt_ma_num(val: float) -> str:
    return f"{val:,.1f}"


def _normalize_yfinance_df(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna(subset=["Close"])
    if df.empty:
        return pd.DataFrame()
    # 將 index 轉為台北時區日期，避免 UTC 跨日導致日期少一天或延遲
    idx = pd.to_datetime(df.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert(TZ_TW).tz_localize(None)
    df = df.copy()
    df.index = idx
    df = df[~df.index.duplicated(keep="last")].sort_index()
    # 排除尚未收盤且成交量為 0 的未完成當日列
    if "Volume" in df.columns and len(df) >= 2:
        now_tw = datetime.now(TZ_TW)
        last_dt = df.index[-1]
        is_today_tw = (last_dt.year == now_tw.year and last_dt.month == now_tw.month and last_dt.day == now_tw.day)
        last_vol = float(pd.to_numeric(df["Volume"].iloc[-1], errors="coerce") or 0.0)
        if is_today_tw and last_vol <= 0 and now_tw.hour < 14:
            df = df.iloc[:-1]
    return df


OFFICIAL_API_DELAY_SEC = 2.5  # 證交所／櫃買對頻繁請求會暫時封鎖 IP，每次呼叫間隔數秒


def _to_float(val) -> float:
    s = str(val).replace(",", "").strip()
    if not s or s in ("--", "---", "X"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _parse_roc_date(raw) -> date | None:
    parts = str(raw).strip().replace("*", "").split("/")
    if len(parts) != 3:
        return None
    try:
        return date(int(parts[0]) + 1911, int(parts[1]), int(parts[2]))
    except ValueError:
        return None


def _ohlc_is_sane(o: float, h: float, l: float, c: float) -> bool:
    return c > 0 and h > 0 and l > 0 and l <= h and l <= c <= h and (o <= 0 or l <= o <= h)


def _fetch_official_json(url: str, attempts: int = 3, timeout: int = 25) -> dict:
    """官方 API 偶爾逾時（如 TPEx 三大法人），逾時／連線錯誤時重試，間隔遞增。"""
    last_exc: Exception | None = None
    for i in range(attempts):
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_exc = exc
            if i < attempts - 1:
                print(f"[WARN] 官方 API 第 {i + 1} 次失敗（{exc}），{3 * (i + 1)} 秒後重試")
                time.sleep(3 * (i + 1))
        finally:
            time.sleep(OFFICIAL_API_DELAY_SEC)
    raise last_exc  # type: ignore[misc]


def _fetch_twse_tpex_recent_close(ticker: str, days: int = 8) -> pd.DataFrame:
    """
    當 yfinance 延遲或漏抓最新交易日時，直接向 TWSE / TPEx 補齊最近日線。
    回傳價格為「未還原」收盤價，Volume 單位為「股」，與 download_latest_daily_df 的 yfinance 設定一致。
    """
    code = ticker.split(".")[0]
    is_otc = ticker.upper().endswith(".TWO")
    now_tw = datetime.now(TZ_TW).date()
    records: list[dict] = []

    # 兩個 API 皆以「月」為單位回傳，只需查詢涵蓋區間內的月份
    months: list[date] = []
    for offset in range(days + 1):
        d = date.fromordinal(now_tw.toordinal() - offset)
        first = d.replace(day=1)
        if first not in months:
            months.append(first)

    for m in months:
        try:
            if not is_otc:
                url = (
                    "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY"
                    f"?date={m.strftime('%Y%m%d')}&stockNo={code}&response=json"
                )
                payload = _fetch_official_json(url)
                if payload.get("stat") != "OK":
                    continue
                # 欄位：日期, 成交股數, 成交金額, 開盤價, 最高價, 最低價, 收盤價, 漲跌價差, 成交筆數
                for r in payload.get("data") or []:
                    dt_obj = _parse_roc_date(r[0])
                    if dt_obj is None or (now_tw - dt_obj).days > days:
                        continue
                    o, h, l, c = (_to_float(r[i]) for i in (3, 4, 5, 6))
                    if not _ohlc_is_sane(o, h, l, c):
                        continue
                    records.append({
                        "Date": pd.Timestamp(dt_obj),
                        "Open": o if o > 0 else c,
                        "High": h,
                        "Low": l,
                        "Close": c,
                        "Volume": _to_float(r[1]),  # 成交「股數」，本身就是股，不需再乘 1000
                    })
            else:
                url = (
                    "https://www.tpex.org.tw/web/stock/aftertrading/daily_trading_info/st43_result.php"
                    f"?l=zh-tw&d={m.year - 1911}/{m.strftime('%m')}&stkno={code}"
                )
                payload = _fetch_official_json(url)
                rows = payload.get("aaData")
                if rows is None:
                    tables = payload.get("tables") or []
                    rows = tables[0].get("data", []) if tables else []
                # 預期欄位：日期, 成交仟股, 成交仟元, 開盤, 最高, 最低, 收盤, 漲跌, 筆數
                # 為防格式差異，依序嘗試候選欄位組合，取 OHLC 合理者
                candidates = [(3, 4, 5, 6), (4, 5, 6, 2)]
                for r in rows:
                    dt_obj = _parse_roc_date(r[0])
                    if dt_obj is None or (now_tw - dt_obj).days > days:
                        continue
                    picked = None
                    for oi, hi, li, ci in candidates:
                        if len(r) <= max(oi, hi, li, ci):
                            continue
                        o, h, l, c = (_to_float(r[i]) for i in (oi, hi, li, ci))
                        if _ohlc_is_sane(o, h, l, c):
                            picked = (o, h, l, c)
                            break
                    if picked is None:
                        print(f"[WARN] TPEx {code} {dt_obj} 欄位格式無法辨識，略過：{r}")
                        continue
                    o, h, l, c = picked
                    records.append({
                        "Date": pd.Timestamp(dt_obj),
                        "Open": o if o > 0 else c,
                        "High": h,
                        "Low": l,
                        "Close": c,
                        "Volume": _to_float(r[1]) * 1000.0,  # 成交「仟股」→ 股
                    })
        except Exception as exc:
            print(f"[WARN] 官方日線 {ticker} ({m.strftime('%Y-%m')}) 抓取失敗：{exc}")
            continue

    if not records:
        return pd.DataFrame()
    return pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()


def expected_latest_trade_date() -> date:
    """最近一個應有收盤資料的平日（14:30 前視為今日尚未收盤）。國定假日無法判斷，最多多查一次官方 API。"""
    now_tw = datetime.now(TZ_TW)
    d = now_tw.date()
    if d.weekday() < 5 and (now_tw.hour, now_tw.minute) < (14, 30):
        d = date.fromordinal(d.toordinal() - 1)
    while d.weekday() >= 5:
        d = date.fromordinal(d.toordinal() - 1)
    return d


def download_latest_daily_df(ticker: str) -> pd.DataFrame:
    """
    抓取最新日線資料；若 yfinance 落後最新交易日，自動以 TWSE/TPEx 盤後資料補齊對齊。
    使用 auto_adjust=False（未還原收盤價），與官方 API 的收盤價一致，避免除權息日前後混用造成均線失真。
    """
    df = pd.DataFrame()
    try:
        raw = yf.download(ticker, period="18mo", interval="1d", auto_adjust=False, progress=False)
        df = _normalize_yfinance_df(raw)
    except Exception as exc:
        print(f"[WARN] yfinance 抓取 {ticker} 失敗：{exc}")

    # 補充抓取最近數日（例如 1mo）以防 18mo 快取落後
    try:
        raw_recent = yf.download(ticker, period="1mo", interval="1d", auto_adjust=False, progress=False)
        df_recent = _normalize_yfinance_df(raw_recent)
        if not df_recent.empty:
            if df.empty:
                df = df_recent
            else:
                df = pd.concat([df, df_recent])
                df = df[~df.index.duplicated(keep="last")].sort_index()
    except Exception:
        pass

    # 盤中（週一至週五 13:45 前）yfinance 會回傳「今天尚未收盤」的即時 K 棒，
    # 若直接採用會把盤中價當成收盤價，所以先剔除，改以前一個交易日為準
    now_tw = datetime.now(TZ_TW)
    if not df.empty and now_tw.weekday() < 5 and (now_tw.hour, now_tw.minute) < (13, 45):
        if df.index[-1].date() == now_tw.date():
            df = df.iloc[:-1]

    # 若仍可能落後最新台股交易日，直接抓證交所／櫃買中心最新日線補齊
    # 只有在 yfinance 確實落後「最近一個應有資料的交易日」時才查官方 API，減少請求次數
    latest_in_df = df.index[-1].date() if not df.empty else None
    if latest_in_df is None or latest_in_df < expected_latest_trade_date():
        official_recent = _fetch_twse_tpex_recent_close(ticker, days=7)
        if not official_recent.empty:
            if df.empty:
                df = official_recent
            else:
                for dt_idx, row_vals in official_recent.iterrows():
                    if dt_idx not in df.index:
                        df.loc[dt_idx, ["Open", "High", "Low", "Close", "Volume"]] = row_vals[["Open", "High", "Low", "Close", "Volume"]]
                df = df[~df.index.duplicated(keep="last")].sort_index()

    return df


def inst_brief(flow: dict) -> str:
    """理由用短句：只點名最大力道與合計，分項數字留在展開層。"""
    f, t, d, tot = flow["foreign"], flow["trust"], flow.get("dealer", 0), flow["total"]
    parts = [("外資", f), ("投信", t), ("自營", d)]
    bn, bv = max(parts, key=lambda kv: abs(kv[1]))
    if not any(v for _, v in parts):
        return "三大法人持平"
    side = "買超" if tot > 0 else "賣超" if tot < 0 else "互抵"
    pos = sum(1 for _, v in parts if v > 0); neg = sum(1 for _, v in parts if v < 0)
    div = "，三方分歧" if pos and neg else ""
    return f"法人合計{side}，最大力道為{bn}{div}"


def build_advice(action_type: str, price: float, prev_price: float, change_pct: float, ma: dict,
                 high20: float, low20: float, flow: dict | None, vol_ratio: float,
                 limit_up: bool, limit_down: bool, cross_events: list[str]) -> tuple[str, str, list]:
    """
    每張卡只留「一句真正不同的理由」＋「觸發條件」。這裡產生候選事實 (類別, 文字)，
    之後由 diversify_advice 依全部持股的使用次數挑選，避免整頁同一套話術。
    """
    ma5, ma20, ma60 = ma.get(5), ma.get(20), ma.get(60)
    n = fmt_ma_num
    facts: list[tuple[str, str]] = []
    if limit_up:
        facts.append(("limit", f"漲停 {price:,.2f}（{change_pct:+.1f}%）"))
    elif limit_down:
        facts.append(("limit", f"跌停 {price:,.2f}（{change_pct:+.1f}%）"))
    for ev in cross_events[:1]:
        facts.append(("cross", f"今日{ev}"))
    if flow:
        facts.append(("inst", inst_brief(flow)))
    if ma20:
        d20 = (price / ma20 - 1) * 100
        if d20 >= 8:
            facts.append(("d20", f"高於月線 {d20:.1f}%，短線乖離偏大"))
        elif d20 <= -8:
            facts.append(("d20", f"低於月線 {abs(d20):.1f}%，超跌待止穩"))
        elif d20 >= 0:
            facts.append(("d20", f"站在月線上方 {d20:.1f}%"))
        else:
            facts.append(("d20", f"月線下方 {abs(d20):.1f}%"))
    if ma60 and ma20 and price >= ma20 and price < ma60:
        facts.append(("ma60", f"仍在季線下 {abs(price / ma60 - 1) * 100:.1f}%"))
    if ma5 and ma20 and ma60:
        if ma5 > ma20 > ma60:
            facts.append(("align", "5／20／60 日線多頭排列"))
        elif ma5 < ma20 < ma60:
            facts.append(("align", "5／20／60 日線空頭排列"))
    if high20 and price:
        gap_h = (price / high20 - 1) * 100
        if gap_h >= -1:
            facts.append(("hi20", "貼近 20 日高點"))
        elif gap_h <= -10:
            facts.append(("hi20", f"距 20 日高 {abs(gap_h):.1f}%"))
    if vol_ratio >= 1.5:
        facts.append(("vol", f"量比 {vol_ratio:.1f}x（≥1.5x 為放量）"))
    elif 0 < vol_ratio <= 0.6:
        facts.append(("vol", f"量縮至 {vol_ratio:.1f}x"))
    reason = "，".join(t for _, t in facts[:2]) + "。" if facts else "資料不足，暫無明確訊號。"

    if not ma20:
        return reason, "均線資料不足，暫不設觸發價。", facts

    def lv(label: str, val: float) -> str:
        d = (val / price - 1) * 100
        far = "，超過單日漲跌幅 10%，屬長線條件、非隔日觸發" if abs(d) > 10 else ""
        return f"{label} {n(val)}（{d:+.1f}%{far}）"

    tot = flow["total"] if flow else 0
    buying = bool(flow) and tot > 0
    if action_type == "buy":
        if limit_up:
            trig = f"隔日不開低且量能不萎縮可續抱；跌回前收 {prev_price:,.2f}（{(prev_price / price - 1) * 100:+.1f}%）以下先減碼"
        elif price >= high20 * 0.98:
            trig = f"放量突破 {lv('20 日高', high20)} 可續加碼；收盤跌破 {lv('月線', ma20)} 轉保守"
        elif price >= ma20:
            trig = f"回測 {lv('月線', ma20)} 不破可分批加碼；收盤跌破則減碼"
        else:
            trig = f"收盤站回 {lv('月線', ma20)} 才恢復偏多；跌破 {lv('20 日低', low20)} 減碼"
    elif action_type == "trim":
        if price >= ma20:
            trig = f"守住 {lv('月線', ma20)} 暫停減碼；收盤跌破則續減"
        else:
            above = [(lab, v) for lab, v in (("5 日線", ma5), ("月線", ma20)) if v and v > price]
            lab, ref = min(above, key=lambda x: x[1]) if above else ("月線", ma20)
            cond = "量縮" if buying else "量縮或法人續賣"
            trig = f"反彈至 {lv(lab, ref)} 附近{cond} → 逢高減碼"
            if ref < ma20:
                trig += f"；帶量收復 {lv('月線', ma20)} 才停止減碼"
            else:
                trig += "；帶量站穩該價位才停止減碼"
    else:  # watch
        if price >= ma20 and ma60 and price < ma60:
            c = "且法人續買" if buying else "且法人轉買"
            trig = f"站回 {lv('季線', ma60)} {c} → 轉偏多；跌破 {lv('月線', ma20)} → 減碼"
        elif price >= ma20:
            c = "法人續買" if buying else "法人轉買"
            trig = f"{c}且守住 {lv('月線', ma20)} → 轉偏多；收盤跌破則減碼"
        else:
            trig = f"站回 {lv('月線', ma20)} → 轉偏多；跌破 {lv('20 日低', low20)} → 減碼"
    return reason, trig, facts


def diversify_advice(rows: list[dict]) -> None:
    """跨持股挑選理由：當日事件（漲跌停、均線穿越）一定保留，其餘優先選用整頁還沒用過的類別，讓每張卡有不同資訊。"""
    used: dict[str, int] = {}
    order = ["limit", "cross", "inst", "d20", "ma60", "align", "hi20", "vol"]
    for r in rows:
        facts = r.get("advice_facts") or []
        if not facts:
            continue
        must = [f for f in facts if f[0] in ("limit", "cross")][:1]
        rest = [f for f in facts if f not in must]
        rest.sort(key=lambda f: (used.get(f[0], 0), order.index(f[0]) if f[0] in order else 99))
        pick = (must + rest)[:2]
        for c, _ in pick:
            used[c] = used.get(c, 0) + 1
        r["advice_reason"] = "，".join(t for _, t in pick) + "。"
        r["strategy_text"] = r["advice_reason"]


def fetch_stock_metrics(item: dict, inst_flow: dict | None, preloaded_df: pd.DataFrame | None = None) -> dict:
    """
    抓取最新交易日線並計算 5MA / 20MA / 60MA / 240MA、成交量暴增警示，
    並將「技術面 / 籌碼面 / 基本面 / 隔日策略」拆分為結構化欄位以利清晰排版。
    """
    ticker = item["ticker"]
    df = preloaded_df if (preloaded_df is not None and not preloaded_df.empty) else download_latest_daily_df(ticker)

    if df is None or len(df) < 2:
        raise ValueError(f"無法取得足夠行情資料：{ticker}")

    close = df["Close"]
    latest_price = float(close.iloc[-1])
    prev_price = float(close.iloc[-2])
    change = latest_price - prev_price
    change_pct = (change / prev_price) * 100 if prev_price else 0.0
    limit_up = is_limit_up(prev_price, change_pct)
    limit_down = is_limit_down(prev_price, change_pct)
    trade_date = df.index[-1].strftime("%Y-%m-%d")

    # 成交量暴增警示計算（近 20 日均量比）
    vol_surge = False
    vol_elevated = False
    vol_ratio = 0.0
    vol_badge_html = ""
    vol_note_txt = ""
    if "Volume" in df.columns and len(df) >= 2:
        vol_series = df["Volume"].fillna(0)
        latest_vol = float(vol_series.iloc[-1])
        prior_20 = vol_series.iloc[-21:-1] if len(vol_series) >= 21 else vol_series.iloc[:-1]
        avg_vol_20 = float(prior_20.mean()) if len(prior_20) > 0 else 0.0
        if avg_vol_20 > 0 and latest_vol > 0:
            vol_ratio = latest_vol / avg_vol_20
            latest_lots = int(round(latest_vol / 1000.0))
            avg_lots = int(round(avg_vol_20 / 1000.0))
            if vol_ratio >= 2.0:
                vol_surge = True
                vol_badge_html = f'<span class="vol-surge-badge">{ico("flame")} 爆量 {vol_ratio:.1f}x</span>'
                vol_note_txt = f"成交量暴增至 {latest_lots:,} 張（20日均量 {avg_lots:,} 張，{vol_ratio:.1f} 倍）"
            elif vol_ratio >= 1.5:
                vol_elevated = True
                vol_badge_html = f'<span class="vol-up-badge">{ico("volume")} 放量 {vol_ratio:.1f}x</span>'
                vol_note_txt = f"成交量放大至 {latest_lots:,} 張（20日均量 {avg_lots:,} 張，{vol_ratio:.1f} 倍）"
            else:
                vol_note_txt = f"成交量 {latest_lots:,} 張（20日均量 {avg_lots:,} 張，{vol_ratio:.1f}x）"

    ma_specs = [
        ("5MA", 5),
        ("20MA", 20),
        ("60MA", 60),
        ("240MA", 240),
    ]

    ma_pills = []
    ma_compact = []
    cross_events = []
    ma_vals: dict[int, float] = {}

    for label, win in ma_specs:
        if len(close) >= win:
            series_ma = close.rolling(win).mean()
            curr_ma = float(series_ma.iloc[-1])
            prev_ma = float(series_ma.iloc[-2]) if pd.notna(series_ma.iloc[-2]) else None
            above_now = latest_price >= curr_ma
            ma_vals[win] = curr_ma
            dist_pct = (latest_price / curr_ma - 1) * 100 if curr_ma else 0.0

            crossed_up = (prev_ma is not None) and (prev_price < prev_ma) and (latest_price >= curr_ma)
            crossed_down = (prev_ma is not None) and (prev_price >= prev_ma) and (latest_price < curr_ma)

            ma_num_str = fmt_ma_num(curr_ma)
            if crossed_up:
                cross_events.append(f"剛站上{label}")
                pill_cls = "ma-pill ma-cross-up"
                tag_txt = f"⚡站上{label}"
            elif crossed_down:
                cross_events.append(f"剛跌破{label}")
                pill_cls = "ma-pill ma-cross-down"
                tag_txt = f"⚡跌破{label}"
            else:
                pill_cls = "ma-pill ma-txt-up" if above_now else "ma-pill ma-txt-down"
                dir_word = "上" if above_now else "下"
                tag_txt = f"{label}{dir_word}"

            short = label.replace("MA", "")
            arrow_c = "▲" if above_now else "▼"
            cls_c = "chip-up" if above_now else "chip-down"
            bolt = "⚡" if (crossed_up or crossed_down) else ""
            cross_cls = " cross" if bolt else ""
            hint = "今日剛站上" if crossed_up else ("今日剛跌破" if crossed_down else ("站上" if above_now else "低於"))
            ma_compact.append(
                f'<span class="ma-chip {cls_c}{cross_cls}" title="{hint}{label} {ma_num_str}（股價距均線 {dist_pct:+.1f}%）">'
                f'{bolt}{short}日{arrow_c}<span class="ma-px">{ma_num_str}</span><span class="ma-d">{dist_pct:+.1f}%</span></span>')
            ma_pills.append(
                f'<span class="{pill_cls}">'
                f'<span class="ma-tag">{tag_txt}</span>'
                f'<span class="ma-val">{ma_num_str}<span class="ma-d">{dist_pct:+.1f}%</span></span>'
                f'</span>'
            )
        else:
            ma_pills.append(f'<span class="ma-pill ma-na">{label} 不足{win}日</span>')
            ma_compact.append(f'<span class="ma-chip chip-na">{label.replace("MA", "")}日—</span>')

    ma20 = float(close.rolling(20).mean().iloc[-1]) if len(close) >= 20 else None
    ma60 = float(close.rolling(60).mean().iloc[-1]) if len(close) >= 60 else None
    above_ma20 = ma20 is not None and latest_price >= ma20
    below_ma60 = ma60 is not None and latest_price < ma60
    has_cross_down = any("跌破" in c for c in cross_events)
    has_cross_up = any("站上" in c for c in cross_events)

    inst_pills_html, flow_text = format_inst_summary(inst_flow)
    inst_total = inst_flow["total"] if inst_flow else 0
    f_net = inst_flow["foreign"] if inst_flow else 0
    t_net = inst_flow["trust"] if inst_flow else 0

    f_stage = item.get("fundamental_stage", "neutral")
    fund_text = item.get("fundamental_summary", item.get("note", ""))

    # 綜合「技術面 + 籌碼面 + 基本面」判定隔日加減碼方向並拆出獨立描述
    strong_fund = (f_stage == "strong")
    weak_fund = (f_stage == "cautious")
    weak_flow = (inst_total < 0 and not (t_net > 0 and strong_fund))

    vol_suffix = f"；{vol_note_txt}。" if vol_note_txt else ""

    if limit_up and not weak_flow:
        action_label = "漲停續強"
        action_type = "buy"
        badge_class = "badge-buy"
        tech_text = f"收漲停買盤強勁（{change_pct:+.2f}%），短線動能強勢{vol_suffix}"
        strategy_text = "隔日留意開盤鎖單與量能，基本面與籌碼共振可順勢續抱、嚴設移動停利。"
    elif (change_pct <= -5.0 or has_cross_down) and (weak_flow or weak_fund or change_pct <= -7.0):
        action_label = "建議減碼"
        action_type = "trim"
        badge_class = "badge-trim"
        tech_text = f"單日回檔 {change_pct:+.2f}%{'並出現均線跌破' if has_cross_down else ''}，短線動能轉弱{vol_suffix}"
        if strong_fund and not weak_flow:
            strategy_text = "建議先適度減碼降比重，待均線止穩與法人轉買後再分批接回。"
        else:
            strategy_text = "隔日反彈若量縮或法人續賣，建議逢反彈減碼控管回檔風險。"
    elif (has_cross_up or above_ma20) and strong_fund and inst_total >= 0 and not below_ma60:
        action_label = "偏多加碼／續抱"
        action_type = "buy"
        badge_class = "badge-buy"
        base_t = "出現向上突破均線訊號，轉強格局明確" if has_cross_up else "站穩月線之上，均線結構偏多支撐"
        tech_text = f"{base_t}{vol_suffix}"
        strategy_text = "兼具基本面與均線支撐，隔日拉回不破支撐可分批加碼或續抱。"
    elif (has_cross_up or above_ma20) and strong_fund:
        # 均線與基本面偏多，但法人合計賣超或仍在季線之下：訊號不一致，不建議加碼
        reasons = []
        if inst_total < 0:
            reasons.append(f"三大法人合計賣超 {inst_total:,} 張")
        if below_ma60:
            reasons.append("股價仍在季線（60MA）之下")
        if not above_ma20 and not reasons:
            reasons.append("尚未站回月線")
        reason_txt = "、".join(reasons) if reasons else "訊號尚未一致"
        action_label = "續抱觀察"
        action_type = "watch"
        badge_class = "badge-watch"
        pos_txt = "站上月線" if above_ma20 else "短線站上均線"
        tech_text = f"{pos_txt}但{reason_txt}，多空訊號分歧{vol_suffix}"
        watch_for = []
        if inst_total < 0:
            watch_for.append("法人是否轉買")
        if below_ma60:
            watch_for.append("能否站回季線")
        if not above_ma20:
            watch_for.append("能否站穩月線")
        strategy_text = f"基本面仍佳但{reason_txt}，暫不加碼；續抱並觀察{'、'.join(watch_for) or '訊號是否轉為一致'}。"
    else:
        action_label = "區間觀察"
        action_type = "watch"
        badge_class = "badge-watch"
        tech_text = f"當日變動 {change_pct:+.2f}%，處於均線整理或訊號分歧階段{vol_suffix}"
        strategy_text = "隔日先看量能與法人態度是否轉向一致，再決定加減碼。"

    # 近 20 日走勢（收盤）與 20MA，供卡片小圖使用
    spark = [round(float(x), 2) for x in close.iloc[-20:].tolist()]
    spark_ma = None
    if len(close) >= 39:
        spark_ma = [round(float(x), 2) for x in close.rolling(20).mean().iloc[-20:].tolist()]
    high20 = float(close.iloc[-20:].max())
    low20 = float(close.iloc[-20:].min())
    spark_pct = (spark[-1] / spark[0] - 1) * 100 if len(spark) >= 2 and spark[0] else 0.0
    try:
        spark_d0, spark_d1 = close.index[-min(20, len(close))].strftime("%m/%d"), close.index[-1].strftime("%m/%d")
    except Exception:
        spark_d0 = spark_d1 = ""

    advice_reason, advice_trigger, advice_facts = build_advice(
        action_type=action_type, price=latest_price, prev_price=prev_price, change_pct=change_pct,
        ma=ma_vals, high20=high20, low20=low20, flow=inst_flow, vol_ratio=vol_ratio,
        limit_up=limit_up, limit_down=limit_down, cross_events=cross_events,
    )
    strategy_text = advice_reason

    return {
        "spark": spark, "spark_ma": spark_ma, "spark_pct": spark_pct, "spark_d0": spark_d0, "spark_d1": spark_d1,
        "ma20_val": ma_vals.get(20),
        "advice_reason": advice_reason, "advice_trigger": advice_trigger, "advice_facts": advice_facts,
        "trade_date": trade_date,
        "price": latest_price,
        "change": change,
        "change_pct": change_pct,
        "is_limit_up": limit_up,
        "is_limit_down": limit_down,
        "vol_surge": vol_surge,
        "vol_elevated": vol_elevated,
        "vol_ratio": vol_ratio,
        "vol_badge_html": vol_badge_html,
        "cross_events": cross_events,
        "ma_pills_html": "".join(ma_pills),
        "inst_pills_html": inst_pills_html,
        "action_label": action_label,
        "action_type": action_type,
        "badge_class": badge_class,
        "tech_text": tech_text,
        "flow_text": flow_text,
        "fund_text": fund_text,
        "strategy_text": strategy_text,
        "inst_total": inst_total,
        "inst_f": f_net,
        "inst_t": t_net,
        "inst_d": inst_flow["dealer"] if inst_flow else 0,
        "has_inst": inst_flow is not None,
        "above_ma20": above_ma20,
        "below_ma20": ma20 is not None and latest_price < ma20,
        "above_ma60": ma60 is not None and latest_price >= ma60,
        "ma_compact_html": "".join(ma_compact),
        "ma_face_html": "".join(ma_compact[:2]),
        "ma_more_html": "".join(ma_compact[2:]),
        "cross_events": cross_events,
        "vol_note": vol_note_txt,
    }


def fmt_price(val: float | None) -> str:
    return f"{val:,.2f}" if val is not None else "-"


def build_news_list_html(news_items: list[dict], fallback_note: str) -> str:
    if not news_items:
        return f'<div class="news-empty">重點摘要：{fallback_note}</div>'

    lis = []
    for n in news_items:
        # 新聞標題／來源／連結皆來自外部 RSS，一律跳脫以免破版或被注入 script
        meta_parts = [escape(str(p)) for p in [n.get("source"), n.get("pub_date")] if p]
        ts = n.get("ts")
        age_d = int((time.time() - ts) // 86400) if ts else 0
        if age_d >= 3:
            meta_parts.append(f"{age_d} 天前舊聞")
        meta_str = f' <span class="news-meta{" news-old" if age_d >= 3 else ""}">({" · ".join(meta_parts)})</span>' if meta_parts else ""
        link = str(n.get("link") or "").strip()
        title_esc = escape(str(n.get("title", "")))
        if link.startswith(("https://", "http://")):
            title_html = f'<a href="{escape(link, quote=True)}" target="_blank" rel="noopener noreferrer">{title_esc}</a>'
        else:
            title_html = title_esc
        lis.append(f'<li>{title_html}{meta_str}</li>')

    return f'<ul class="news-list">{"".join(lis)}</ul>'


def _macro_card(ev: dict) -> str:
    urgent = " urgent" if ev["urgency"] in ("today", "tomorrow") else ""
    return f"""
            <div class="macro-card{urgent}">
              <div class="macro-card-top">
                <span class="macro-countdown">{ev['countdown']}</span>
                <span class="macro-impact">衝擊度：{ev['impact']}</span>
              </div>
              <div class="macro-name">{ev['title']}</div>
              <div class="macro-time">{ev['date']}｜{ev['time_tw']}</div>
              <div class="macro-note">{ev['note']}</div>
            </div>"""


def build_market_news_html(items: list[dict]) -> str:
    """財經要聞：3~5 則台、美股重大新聞，單欄清單，標題最多兩行。"""
    if not items:
        return ""
    lis = []
    for idx, n in enumerate(items[:5]):
        mk = n.get("market", "tw")
        tag = '<span class="news-tag us">美股</span>' if mk == "us" else '<span class="news-tag tw">台股</span>'
        title = escape(n.get("title", ""))
        link = n.get("link", "")
        t_html = (f'<a href="{escape(link)}" target="_blank" rel="noopener noreferrer">{title}</a>'
                  if link.startswith(("http://", "https://")) else title)
        meta = "・".join(x for x in (escape(n.get("source", "")), escape(n.get("pub_date", ""))) if x)
        extra = ""
        lis.append(f'<li{extra}>{tag}<div class="news-body"><div class="news-t">{t_html}</div>'
                   f'<div class="news-meta">{meta}</div></div></li>')
    return f"""
    <section class="news-panel" aria-labelledby="newsH">
      <div class="news-head"><h2 class="news-title" id="newsH">財經要聞</h2></div>
      <ol class="news-list" id="newsList">{"".join(lis)}</ol>
    </section>
    """


def build_macro_html(events: list[dict]) -> str:
    """總經行事曆：預設收折；有明天的事件時，在標題列直接列出，展開後該事件以紅框標示。"""
    ico = ('<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
           'stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M2 12h20"/>'
           '<path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>')
    tomorrow = [e for e in events if e["urgency"] == "tomorrow"]
    if not events:
        body_inner = '<div class="macro-empty">未來 14 天內無表列高衝擊事件</div>'
    else:
        cards = []
        for ev in events:
            urgent = " urgent" if ev["urgency"] in ("today", "tomorrow") else ""
            cards.append(f"""
            <div class="macro-card{urgent}">
              <div class="macro-card-top">
                <span class="macro-countdown">{ev['countdown']}</span>
                <span class="macro-impact">衝擊度：{ev['impact']}</span>
              </div>
              <div class="macro-name">{ev['title']}</div>
              <div class="macro-time">{ev['date']}｜{ev['time_tw']}</div>
              <div class="macro-note">{ev['note']}</div>
            </div>""")
        body_inner = f'<div class="macro-grid">{"".join(cards)}</div>'
    badge_text = f"{len(events)} 筆" if events else "0 筆"
    tm_line = ""
    if tomorrow:
        names = "、".join(e["title"] for e in tomorrow[:2]) + (f" 等 {len(tomorrow)} 項" if len(tomorrow) > 2 else "")
        tm_line = (f'<div class="macro-tm"><span class="macro-tm-tag">明天</span>'
                   f'<span class="macro-tm-text">{names}</span></div>')
    return f"""
    <details class="macro-details{' has-tomorrow' if tomorrow else ''}">
      <summary class="macro-summary">
        <div class="summary-left">
          <span class="macro-title">{ico} 總經行事曆</span>
          <span class="macro-sub">未來 14 天重要數據・台灣時間</span>
          {tm_line}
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


def build_sector_summary(rows: list[dict]) -> tuple[list[dict], str]:
    """依「大族群 → 細分族群」兩層彙總，點大族群或細分族群都可篩選。"""
    groups: dict[str, dict] = {}
    for r in rows:
        par = r.get("sector", "其他")
        sub = r.get("sub_sector") or par
        g = groups.setdefault(par, {"sector": par, "count": 0, "up": 0, "down": 0, "subs": {}})
        sg = g["subs"].setdefault(sub, {"name": sub, "stocks": [], "up": 0, "down": 0})
        g["count"] += 1
        sg["stocks"].append(r)
        if r["change"] > 0:
            g["up"] += 1
            sg["up"] += 1
        elif r["change"] < 0:
            g["down"] += 1
            sg["down"] += 1

    group_list = sorted(groups.values(), key=lambda x: -x["count"])
    total_cnt = len(rows)

    blocks = []
    for g in group_list:
        pct = round(g["count"] / total_cnt * 100) if total_cnt else 0
        par_esc = escape(g["sector"])
        sub_html = []
        for sg in g["subs"].values():
            names = []
            for r in sg["stocks"]:
                cls = "u" if r["change"] > 0 else ("d" if r["change"] < 0 else "f")
                names.append(f'<b class="{cls}">{escape(r["name"])} {r["change_pct"]:+.1f}%</b>')
            sub_esc = escape(sg["name"])
            sub_html.append(
                f'<button type="button" class="sub-chip" data-filter="s:{sub_esc}" '
                f'onclick="filterBySector(\'s:{sub_esc}\', this)">'
                f'<span class="sub-name">{sub_esc}</span><span class="sub-stocks">{"".join(names)}</span></button>'
            )
        blocks.append(f"""
        <div class="sector-group">
          <button type="button" class="group-head" data-filter="p:{par_esc}" onclick="filterBySector('p:{par_esc}', this)">
            <span class="group-name">{par_esc}</span>
            <span class="group-meta">{g['count']} 檔・{pct}%<span class="ssc-ud"><b class="u">{g['up']}漲</b>/<b class="d">{g['down']}跌</b></span></span>
            <span class="group-bar"><span style="width:{pct}%;"></span></span>
          </button>
          <div class="sub-list">{"".join(sub_html)}</div>
        </div>
        """)

    return group_list, "".join(blocks)


def _hl_link(r: dict, cls: str = "", suffix: str = "") -> str:
    return (f'<button type="button" class="hl-name {cls}" onclick="jumpToStock(\'{r["ticker"]}\')" '
            f'title="跳到 {r["name"]}">{r["name"]}{suffix}</button>')


def _alert_score(r: dict) -> int:
    ev = " ".join(r.get("cross_events") or [])
    if r.get("is_limit_down"): return 100
    if r["is_limit_up"]: return 95
    if "跌破" in ev and ("20" in ev or "月" in ev): return 90
    if "跌破" in ev: return 75
    if r["action_type"] == "trim": return 60
    if r.get("vol_surge"): return 55
    if r.get("revenue_high"): return 40
    if "站上" in ev: return 35
    return 0


MA_ZH = {"5MA": "5 日線", "10MA": "10 日線", "20MA": "月線", "60MA": "季線", "240MA": "年線"}


def _cross_zh(ev: str) -> str:
    for k, v in MA_ZH.items():
        ev = ev.replace(k, v)
    return ev


def build_alert_banner_html(rows: list[dict]) -> str:
    """今日重點：依操作建議分三組（偏多加碼／區間觀察／建議減碼），所有持股各出現一次，組內依當日漲跌幅由高到低。"""
    groups = [("buy", "偏多加碼"), ("watch", "區間觀察"), ("trim", "建議減碼")]
    out = []
    for key, title in groups:
        rs = sorted([r for r in rows if r["action_type"] == key], key=lambda r: -r["change_pct"])
        items = "".join(
            f'<button type="button" class="hl-chip" onclick="jumpToStock(\'{r["ticker"]}\')" aria-label="{escape(r["name"])}，跳到該檔">'
            f'<span class="hl-cn">{escape(r["name"])}</span><span class="hl-cc">{r["ticker"].split(".")[0]}</span>'
            f'<span class="hl-pc {"up" if r["change_pct"] > 0 else ("down" if r["change_pct"] < 0 else "flat")}">{r["change_pct"]:+.2f}%</span></button>'
            for r in rs)
        out.append(f'<div class="hl-grp hl-grp-{key}"><div class="hl-gh"><span class="hl-gt">{title}</span><span class="hl-gn">{len(rs)} 檔</span></div>'
                   f'<div class="hl-gl">{items}</div></div>')
    return f'<div class="hl-groups">{"".join(out)}</div>'


def _signed(val: int, unit: str = "") -> str:
    cls = "up" if val > 0 else ("down" if val < 0 else "flat")
    return f'<b class="{cls}">{val:+,}{unit}</b>' if val else f'<b class="flat">0{unit}</b>'


def build_ma_kv(r: dict) -> str:
    """均線一行版：5／20／60／240 日四個 chip，▲站上▼跌破，⚡代表今日剛穿越。"""
    return r.get("ma_compact_html", "")


def _plain(v: int) -> str:
    return f"{v:+,}" if v else "0"


def build_inst_kv(r: dict) -> str:
    if not r.get("has_inst"):
        prev = r.get("inst_prev")
        if prev:
            d = prev["date"][5:].replace("-", "/")
            return (f'<span class="inst-old">外資 {_plain(prev["foreign"])}・投信 {_plain(prev["trust"])}・自營 {_plain(prev.get("dealer", 0))}・合計 {_plain(prev["total"])} 張</span>'
                    f' <span class="inst-date">（{d}，今日待更新）</span>')
        return '<span class="muted">盤後更新中</span>'
    return (f'<span class="ik">外資 {_signed(r["inst_f"])}</span><span class="sep">・</span>'
            f'<span class="ik">投信 {_signed(r["inst_t"])}</span><span class="sep">・</span>'
            f'<span class="ik">自營 {_signed(r.get("inst_d", 0))}</span><span class="sep">・</span>'
            f'<span class="ik ik-total" title="外資＋投信＋自營商">合計 {_signed(r["inst_total"])} <span class="muted">張</span></span>'
            + (f' <span class="inst-date">（{r["inst_date"][5:].replace("-", "/")} 資料）</span>' if r.get("inst_stale") else ""))


def build_inst_face(r: dict) -> str:
    """卡片首層只放法人合計；外資／投信／自營分項放在展開層。"""
    if not r.get("has_inst"):
        return build_inst_kv(r)
    stale = f' <span class="inst-date">（{r["inst_date"][5:].replace("-", "/")} 資料）</span>' if r.get("inst_stale") else ""
    return f'<span class="ik ik-total">合計 {_signed(r["inst_total"])} <span class="muted">張</span></span>{stale}'


def _src_tag(news_rv: dict) -> str:
    link = news_rv.get("link", "")
    label = escape(news_rv.get("source") or "新聞")
    if link.startswith(("http://", "https://")):
        return (f'<a class="rv-src" href="{escape(link)}" target="_blank" rel="noopener noreferrer" '
                f'title="{escape(news_rv.get("title", ""))}">{label}</a>')
    return f'<span class="rv-src">{label}</span>'


def build_revenue_kv(r: dict, mode: str = "main", show_amt: bool = True) -> str:
    """營收一行版：優先顯示最新月份（新聞較新時用新聞），較舊的官方月份以小字附註。"""
    rv, news_rv = r.get("revenue"), r.get("revenue_news")
    high, high_month = r.get("revenue_high"), r.get("revenue_high_month")

    def pct(label, v):
        if v is None:
            return ""
        cls = "up" if v > 0 else ("down" if v < 0 else "flat")
        return f'<span class="sep">・</span><span class="pc">{label} <b class="{cls}">{v:+.1f}%</b></span>'

    def badge(month):
        if high and (high_month is None or high_month == month):
            hn = r.get("revenue_high_news") or {}
            tip = escape(f'營收{high}｜{hn.get("source", "")}：{hn.get("title", "")}'.rstrip("：｜ ")) if hn else f"營收{escape(high)}（依歷史營收資料判斷）"
            link = hn.get("link", "")
            if link.startswith(("http://", "https://")):
                return (f' <a class="rv-high" href="{escape(link)}" target="_blank" rel="noopener noreferrer" '
                        f'title="{tip}">★ 新高</a>')
            return f' <span class="rv-high" title="{tip}">★ 新高</span>'
        return ""

    parts = []
    if news_rv and mode == "main":
        m = news_rv["month"]
        amt = f' <b>{escape(fmt_news_amount(news_rv["amount"]))}</b>' if (news_rv.get("amount") and show_amt) else ""
        yoy_txt = pct("年增", news_rv.get("yoy")) or '<span class="sep">・</span>年增 <span class="muted">待官方公布</span>'
        mom_txt = pct("月增", news_rv.get("mom"))
        if mom_txt and news_rv.get("mom_est"):
            mom_txt += '<span class="muted">（推算）</span>'
        parts.append(f'<span class="rv-main">{m}月{amt}{yoy_txt}{mom_txt}'
                     f'<span class="rv-tail">{badge(m)} {_src_tag(news_rv)}</span></span>')
    if rv and (mode == "official" or not news_rv):
        m = _ym_month(rv.get("ym", ""))
        line = (f'{m or ""}月{(" <b>" + fmt_revenue_amount(rv["rev"]) + "</b>") if show_amt else ""}'
                f'{pct("年增", rv.get("yoy"))}{pct("月增", rv.get("mom"))}{badge(m)}')
        parts.append(f'<span class="rv-main">{line}</span>')
    if not parts and high and mode == "main":
        parts.append(f'<span class="rv-main">{badge(None)}</span>')
    return "".join(parts)


def build_dimension_parts(r: dict) -> dict[str, str]:
    """
    拆成三段：catalyst（只在有實際新聞事件或營收數字時顯示）、dims（技術／籌碼／基本面）、strategy（隔日操作）。
    沒有實際資訊的預設文字（如「最新月營收尚未揭露」「追蹤焦點：…」）不再顯示，避免雜訊。
    """
    boxes = []
    if r.get("events_from_news") and r.get("upcoming_events"):
        ev_chips = "".join(f'<span class="ev-chip">{escape(str(ev))}</span>' for ev in r["upcoming_events"])
        boxes.append(f"""
      <div class="cat-box cat-event">
        <span class="cat-title">{ico("calendar")} 即將事件／焦點</span>
        <div class="cat-body">{ev_chips}</div>
      </div>""")
    rev_tone = r.get("revenue_tone", "muted")
    if rev_tone != "muted" and not r.get("revenue") and not r.get("revenue_news"):
        rev_status = escape(str(r.get("revenue_status", "")))
        boxes.append(f"""
      <div class="cat-box cat-rev cat-rev-{rev_tone}">
        <span class="cat-title">{ico("revenue")} 營收動態</span>
        <span class="cat-rev-val">{rev_status}</span>
      </div>""")
    catalyst_html = f'<div class="catalyst-strip cols-{len(boxes)}">{"".join(boxes)}</div>' if boxes else ""

    dim_items = []
    if r.get("vol_note"):
        dim_items.append(f'''
      <div class="dim-item dim-tech">
        <span class="dim-label">{ico("tech")} 量能</span>
        <span class="dim-val">{escape(r["vol_note"])}（放量≥1.5x、爆量≥2x）</span>
      </div>''')
    if r.get("fund_text"):
        dim_items.append(f'''
      <div class="dim-item dim-fund">
        <span class="dim-label">{ico("fund")} 基本面</span>
        <span class="dim-val">{r['fund_text']}</span>
      </div>''')
    dims_html = f'<div class="dim-grid">{"".join(dim_items)}</div>' if dim_items else ""

    strategy_html = f"""
    <div class="strategy-callout strategy-{r['action_type']}">
      <span class="st-label">{ico("target")} 隔日操作</span>
      <span class="st-val">{r['strategy_text']}</span>
    </div>"""
    return {"catalyst": catalyst_html, "dims": dims_html, "strategy": strategy_html}


WEEKDAY_ZH = "一二三四五六日"


def _md_wd(d: date) -> str:
    return f"{d.month:02d}/{d.day:02d}（{WEEKDAY_ZH[d.weekday()]}）"


def next_trade_day(d: date) -> date:
    """下一個交易日（只跳過週末；國定假日休市未納入）。"""
    n = d + timedelta(days=1)
    while n.weekday() >= 5:
        n += timedelta(days=1)
    return n


def build_spark_svg(r: dict) -> str:
    """近 20 日收盤走勢小圖（紅漲綠跌，虛線為 20MA）。"""
    sp = r.get("spark") or []
    if len(sp) < 3:
        return ""
    w, h, pad = 96, 26, 2.5
    ma = r.get("spark_ma") or []
    vals = sp + [v for v in ma if v == v]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    def xy(i: int, v: float, n: int) -> str:
        return f"{pad + (w - 2 * pad) * i / (n - 1):.1f},{h - pad - (h - 2 * pad) * (v - lo) / span:.1f}"
    pts = " ".join(xy(i, v, len(sp)) for i, v in enumerate(sp))
    ma_line = ""
    if len(ma) == len(sp) and all(v == v for v in ma):
        ma_line = f'<polyline class="sp-ma" points="{" ".join(xy(i, v, len(ma)) for i, v in enumerate(ma))}"/>'
    cls = "sp-up" if sp[-1] >= sp[0] else "sp-down"
    lx, ly = xy(len(sp) - 1, sp[-1], len(sp)).split(",")
    pct = r.get("spark_pct", 0.0)
    return (f'<svg class="spark {cls}" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
            f'aria-label="近20日收盤走勢，區間漲跌 {pct:+.1f}%">{ma_line}<polyline class="sp-line" points="{pts}"/>'
            f'<circle class="sp-dot" cx="{lx}" cy="{ly}" r="2.2"/></svg>')


def build_dist_panel(rows: list[dict]) -> str:
    """今日漲跌幅分布：由漲到跌的橫條圖（紅漲綠跌）。兩欄各自附刻度（兩欄比例尺相同），點列可跳到該檔。"""
    if not rows:
        return ""
    srt = sorted(rows, key=lambda r: -r["change_pct"])
    mx = float(max(3, math.ceil(max(abs(r["change_pct"]) for r in srt))))

    def li(r: dict) -> str:
        pct = r["change_pct"]
        wpct = min(50.0, abs(pct) / mx * 50.0)
        side = "up" if pct > 0 else ("down" if pct < 0 else "flat")
        bar = (f'<span class="dist-bar {side}" style="width:{wpct:.1f}%"></span>' if pct else "")
        return (f'<li><button type="button" class="dist-row" onclick="jumpToStock(\'{r["ticker"]}\')" '
                f'aria-label="{escape(r["name"])} {pct:+.2f}%，跳到該檔">'
                f'<span class="dist-name">{escape(r["name"])}</span>'
                f'<span class="dist-track" aria-hidden="true">{bar}</span>'
                f'<span class="dist-val {side}">{pct:+.2f}%</span></button></li>')

    axis = (f'<div class="dist-axis" aria-hidden="true"><span></span><span class="dist-ticks">'
            f'<i>-{mx:.0f}%</i><i>0</i><i>+{mx:.0f}%</i></span><span></span></div>')
    half = (len(srt) + 1) // 2
    cols = "".join(f'<div class="dist-col">{axis}<ul class="dist-list">{"".join(li(r) for r in part)}</ul></div>'
                   for part in (srt[:half], srt[half:]) if part)
    top, bot = srt[0], srt[-1]
    preview = f'最強 {escape(top["name"])} {top["change_pct"]:+.2f}%・最弱 {escape(bot["name"])} {bot["change_pct"]:+.2f}%'
    return (f'<details class="dist-panel"><summary class="dist-sum"><h2 class="dist-h">今日漲跌幅分布</h2>'
            f'<span class="dist-hint"><span class="dh-open">紅漲綠跌・兩欄刻度相同（±{mx:.0f}%）・點列跳到該檔</span><span class="dh-prev">{preview}</span></span>'
            f'<span class="chevron-sm" aria-hidden="true">▾</span></summary><div class="dist-cols">{cols}</div></details>')


def build_html(
    rows: list[dict],
    macro_events: list[dict],
    generated_at: str,
    latest_market_date: str,
    inst_date: str,
    market_news: list[dict] | None = None,
) -> str:
    up_count = sum(1 for r in rows if r["change"] > 0)
    down_count = sum(1 for r in rows if r["change"] < 0)
    flat_count = len(rows) - up_count - down_count

    alert_banner_html = build_alert_banner_html(rows)
    macro_html = build_macro_html(macro_events)
    news_panel_html = build_market_news_html(market_news or [])
    dist_panel_html = build_dist_panel(rows)

    _srt = sorted(rows, key=lambda r: -r["change_pct"])
    _parts = []
    if _srt:
        _t = _srt[0]
        _lab = "最強" if _t["change_pct"] > 0 else "跌最少"
        _parts.append(f'{_lab} {escape(_t["name"])} {_t["change_pct"]:+.2f}%')
        _dn = sum(1 for r in rows if r["change_pct"] <= -9)
        _upn = sum(1 for r in rows if r["change_pct"] >= 9)
        if _dn:
            _parts.append(f"跌幅 9% 以上共 {_dn} 檔")
        if _upn:
            _parts.append(f"漲幅 9% 以上共 {_upn} 檔")
    extreme_line = "，".join(_parts)

    mobile_cards_html = []

    for r in rows:
        is_up = r["change"] > 0
        is_down = r["change"] < 0
        arrow = "▲" if is_up else ("▼" if is_down else "▬")
        chg_cls = "price-up" if is_up else ("price-down" if is_down else "price-flat")

        if r["is_limit_up"]:
            price_num_html = f'<span class="limit-up-price">{fmt_price(r["price"])}</span>'
        elif r.get("is_limit_down"):
            price_num_html = f'<span class="limit-down-price">{fmt_price(r["price"])}</span>'
        else:
            price_num_html = f'<span class="{chg_cls}">{fmt_price(r["price"])}</span>'

        top_cls = "rank top" if r["rank"] <= 5 else "rank"
        news_html = build_news_list_html(r.get("news", []), r.get("note", ""))
        n_news = len(r.get("news", []))
        sec = r.get("sector", "其他")
        sub = r.get("sub_sector") or sec
        sec_tag = f'<span class="sector-tag" title="{escape(sec)}">{escape(sub)}</span>'
        parts = build_dimension_parts(r)
        rv_yoy = (r.get("revenue_news") or {}).get("yoy")
        if rv_yoy is None:
            rv_yoy = (r.get("revenue") or {}).get("yoy")
        dist20 = None
        m_ = re.search(r'ma-chip[^>]*>(?:⚡)?20日.*?ma-d">([+\-][\d.]+)%', r.get("ma_compact_html", ""))
        if m_:
            dist20 = float(m_.group(1))
        common_attrs = (
            f'data-action="{r["action_type"]}" data-sector="{escape(sec)}" data-sub="{escape(sub)}" '
            f'data-vol-surge="{1 if r.get("vol_surge") else 0}" data-ticker="{r["ticker"]}" '
            f'data-rank="{r["rank"]}" data-name="{escape(r["name"])}" data-code="{r["ticker"].split(".")[0]}" '
            f'data-pct="{r["change_pct"]:.2f}" data-vol="{r.get("vol_ratio", 0):.2f}" '
            f'data-inst="{r["inst_total"] if r.get("has_inst") else -999999}" '
            f'data-yoy="{rv_yoy if rv_yoy is not None else -999}" '
            f'data-dist20="{dist20 if dist20 is not None else -999}"'
        )
        news_block = f"""
            <div class="news-block">
              <div class="sub-label"><svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2Zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"/><path d="M18 14h-8"/><path d="M15 18h-5"/><path d="M10 6h8v4h-8V6Z"/></svg> 個股新聞 / 法說動態</div>
              {news_html}
            </div>"""

        # 手機版：摘要（股價、建議、法人、均線方向、隔日操作）常駐；細節收進「展開分析」
        rev_kv = build_revenue_kv(r, show_amt=False)
        off_kv = build_revenue_kv(r, "official") if r.get("revenue_news") else ""
        off_block = f'<div class="sub-label">官方營收</div><div class="off-rev">{off_kv}</div>' if off_kv else ""
        advice_html = (f'<p class="advice"><span class="adv-main">{escape(r["advice_reason"])}</span>'
                       f'<span class="adv-trig"><b class="tg">條件：</b>{escape(r["advice_trigger"])}</span></p>')
        amt_kv = build_revenue_kv(r, show_amt=True)
        amt_row = ""
        _rv = r.get("revenue_news") or r.get("revenue")
        if _rv:
            _m = _rv.get("month") if r.get("revenue_news") else _ym_month(_rv.get("ym", ""))
            _a = fmt_news_amount(_rv.get("amount")) if r.get("revenue_news") else fmt_revenue_amount(_rv["rev"])
            if _a:
                amt_row = f'<dt>營收金額</dt><dd>{_m or ""}月 <b>{escape(_a)}</b></dd>'
        spark_svg = build_spark_svg(r)
        sp_dates = f'{r.get("spark_d0", "")}–{r.get("spark_d1", "")}' if r.get("spark_d0") else "近 20 日"
        spark_row = (f'<dt>走勢</dt><dd class="sp-row">{spark_svg}<span class="sp-meta"><span class="sp-pct {"up" if r["spark_pct"] > 0 else ("down" if r["spark_pct"] < 0 else "flat")}">'
                     f'{sp_dates} {r["spark_pct"]:+.1f}%</span>'
                     f'</span></dd>') if spark_svg else ""
        line_inst = (f'法人 {_signed(r["inst_total"])}' if r.get("has_inst") else '法人 <span class="muted">待更新</span>')
        line_d20 = (f'<span class="sl-i">距月線 <b class="{"up" if dist20 > 0 else ("down" if dist20 < 0 else "flat")}">{dist20:+.1f}%</b>{(" (" + fmt_ma_num(r["ma20_val"]) + ")") if r.get("ma20_val") else ""}</span>'
                    if dist20 is not None else "")
        line_yoy = (f'<span class="sl-i">營收年增 <b class="{"up" if rv_yoy > 0 else ("down" if rv_yoy < 0 else "flat")}">{rv_yoy:+.1f}%</b></span>'
                    if rv_yoy is not None else "")
        line_deal = (f'<span class="sl-i">自營 {_signed(r.get("inst_d", 0))}</span>' if r.get("has_inst") else "")
        trig_short = escape(r["advice_trigger"])
        line_inst2 = (f'<span class="sl-i">法人 {_signed(r["inst_total"])}</span>' if r.get("has_inst") else '<span class="sl-i">法人 <span class="muted">待更新</span></span>')
        compact_line = (f'<div class="sc-line"><span class="sl-trig" title="{trig_short}">{trig_short}</span>{line_inst2}{line_d20}{line_yoy}'
                        f'<button type="button" class="c-toggle" aria-expanded="false">看建議 ▾</button></div>')
        rev_row = f'<dt>營收</dt><dd class="rv">{rev_kv}</dd>' if rev_kv else ""
        high_cls = " has-high" if r.get("revenue_high") else ""
        mobile_cards_html.append(f"""
        <article class="stock-card act-{r['action_type']}{high_cls}" {common_attrs}>
          <div class="sc-header">
            <div class="sc-title-group">
              <div class="sc-title-text">
                <div class="sc-name-row">
                  <h3 class="sc-name">{r['name']}</h3>
                </div>
                <div class="sc-sub">{r['ticker'].split('.')[0]}・{escape(sub)}</div>
              </div>
            </div>
            <div class="sc-price-group">
              <div class="sc-price">{price_num_html}</div>
              <div class="sc-chg {chg_cls}">{arrow} {abs(r['change']):.2f}（{r['change_pct']:+.2f}%）</div>
            </div>
          </div>
          <div class="sig-row">
            <span class="badge {r['badge_class']}">{r['action_label']}</span>
            {r.get('vol_badge_html', '')}
          </div>
          {compact_line}
          <dl class="kv">
            <dt>法人</dt><dd>{build_inst_face(r)}</dd>
            <dt>均線</dt><dd class="ma-chip-row">{r.get("ma_face_html", "")}</dd>
            {rev_row}
          </dl>
          {advice_html}
          <details class="more-details">
            <summary class="more-summary">
              <span>詳細分析{'・新聞 ' + str(n_news) + ' 則' if n_news else ''}</span>
              <span class="chevron-sm">▾</span>
            </summary>
            <div class="more-body">
              <dl class="kv kv-more">
                <dt>法人分項</dt><dd>{build_inst_kv(r)}</dd>
                <dt>長期均線</dt><dd class="ma-chip-row">{r.get("ma_more_html", "")}</dd>
                {spark_row}
                {amt_row}
              </dl>
              {parts['catalyst']}
              {parts['dims']}
              {off_block}
              {news_block}
            </div>
          </details>
        </article>
        """)

    flat_span = f' <span class="price-flat">{flat_count} 平</span>' if flat_count > 0 else ""

    trim_count = sum(1 for r in rows if r["action_type"] == "trim")
    below20_count = sum(1 for r in rows if r.get("below_ma20"))
    above20_count = sum(1 for r in rows if r.get("above_ma20"))
    above60_count = sum(1 for r in rows if r.get("above_ma60"))
    surge_count = sum(1 for r in rows if r.get("vol_surge"))
    vol_count = sum(1 for r in rows if r.get("vol_surge") or r.get("vol_elevated"))

    # 資料新鮮度：行情或法人資料落後應有的最近交易日時，頁首顯示提醒
    stale_msgs = []
    expected = expected_latest_trade_date().strftime("%Y-%m-%d")
    if latest_market_date < expected:
        stale_msgs.append(f"行情資料停在 {latest_market_date}，最近交易日應為 {expected}（若為休市日可忽略）")
    if inst_date == "尚未更新":
        stale_msgs.append("三大法人資料尚未取得")
    elif inst_date < latest_market_date:
        stale_msgs.append(f"收盤價已更新至 {latest_market_date}；三大法人資料目前為 {inst_date}，公布後會自動更新")
    stale_html = (
        '<div class="stale-banner">⚠️ ' + "；".join(stale_msgs) + "</div>" if stale_msgs else ""
    )
    generated_iso = generated_at.replace(" ", "T") + "+08:00"

    # 頁首結論句與日期說明（行情日／法人日／要聞時間窗／隔日操作對象）
    md = datetime.strptime(latest_market_date, "%Y-%m-%d").date()
    nxt = next_trade_day(md)
    buy_count = sum(1 for r in rows if r["action_type"] == "buy")
    if rows:
        ratio = up_count / len(rows)
        tone = "偏強" if ratio >= 2 / 3 else ("偏弱" if ratio <= 1 / 3 else "漲跌互見")
        best = max(rows, key=lambda r: r["change_pct"])
        worst = min(rows, key=lambda r: r["change_pct"])
        lead = f"領漲 {best['name']} {best['change_pct']:+.1f}%" if best["change_pct"] > 0 else ""
        lag = f"領跌 {worst['name']} {worst['change_pct']:+.1f}%" if worst["change_pct"] < 0 else ""
        lead_lag = "、".join(x for x in (lead, lag) if x)
        verdict = (f"{_md_wd(md)}收盤，持股{tone}：{up_count} 漲 {down_count} 跌"
                   f"{f'、{flat_count} 平' if flat_count else ''}；建議減碼 {trim_count} 檔、偏多 {buy_count} 檔"
                   f"{('；' + lead_lag) if lead_lag else ''}。")
    else:
        verdict = "目前沒有可顯示的持股資料。"
    inst_chip = (f"法人 {_md_wd(datetime.strptime(inst_date, '%Y-%m-%d').date())}"
                 if inst_date != "尚未更新" else "法人 尚未更新")

    def _fbtn(key: str, label: str, cnt: int, dot: str = "", empty_tip: str = "", active: bool = False) -> str:
        dis = (cnt == 0 and key != "all")
        attrs = ' hidden' if dis else ""
        dot_html = f'<span class="fdot {dot}" aria-hidden="true"></span>' if dot else ""
        why = ""
        return (f'<button type="button" class="filter-btn{" active" if active else ""}{" is-empty" if dis else ""}" '
                f'data-fkey="{key}" aria-pressed="{"true" if active else "false"}"{attrs} '
                f"onclick=\"filterByAction('{key}', this)\">{dot_html}{label} {cnt}{why}</button>")

    filter_btns_html = "".join([
        _fbtn("all", "全部", len(rows), active=True),
        _fbtn("trim", "減碼", trim_count, "dot-trim", "今日無建議減碼個股"),
        _fbtn("buy", "偏多", buy_count, "dot-buy", "今日無偏多個股"),
        _fbtn("watch", "觀察", sum(1 for r in rows if r["action_type"] == "watch"), "dot-watch", "今日無觀察個股"),
        _fbtn("vol_surge", "爆量", sum(1 for r in rows if r.get("vol_surge")), "dot-vol", "今日無爆量個股（成交量≥2倍20日均量）"),
    ])

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<title>持股日報｜{latest_market_date}</title>
<link rel="icon" type="image/svg+xml" href="{LOGO_DATA_URI}">
<link rel="apple-touch-icon" href="{LOGO_DATA_URI}">
<meta name="theme-color" content="#0f172a">
<meta name="color-scheme" content="light dark">
<script>
  (function () {{
    var t = null;
    try {{ t = localStorage.getItem("theme"); }} catch (e) {{}}
    if (t !== "dark" && t !== "light") {{
      t = (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) ? "dark" : "light";
    }}
    document.documentElement.setAttribute("data-theme", t);
  }})();
</script>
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
    --warn: #b45309;
    --warn-bg: #fffbeb;
    --border: #e2e8f0;
    --text: #1e293b;
    --muted: #64748b;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang TC", "Noto Sans TC", "Segoe UI", "Microsoft JhengHei", sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
    padding: 12px 12px 44px;
    font-size: 15px;
  }}
  .container {{ max-width: 1340px; margin: 0 auto; }}

  header {{
    background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
    color: #fff;
    padding: 16px 18px;
    border-radius: 14px;
    margin-bottom: 10px;
    box-shadow: 0 4px 12px rgba(15, 23, 42, 0.12);
  }}
  header h1 {{ font-size: 1.15rem; font-weight: 700; margin-bottom: 6px; letter-spacing: 0.2px; }}
  header .meta {{ font-size: 0.78rem; color: #dbeafe; display: flex; flex-wrap: wrap; gap: 4px 14px; }}

  .summary-grid {{
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
    margin-bottom: 10px;
  }}
  .stat-card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 10px 13px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
  }}
  .stat-card.full-mobile {{
    grid-column: 1 / -1;
    background: #ffffff;
    border-color: #cbd5e1;
  }}
  .stat-card .k {{ font-size: 0.73rem; color: var(--muted); font-weight: 700; margin-bottom: 4px; }}
  .stat-card .v {{ font-size: 0.96rem; font-weight: 700; color: var(--primary); line-height: 1.35; }}

  /* 重點提醒與警戒名單：高對比語意分色膠囊 */
  .hl-list {{
    display: flex;
    flex-direction: column;
    gap: 6px;
  }}
  .hl-row {{
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
  }}
  .hl-tag {{
    font-size: 0.72rem;
    font-weight: 800;
    padding: 2px 8px;
    border-radius: 6px;
    white-space: nowrap;
  }}
  .hl-tag-up {{ background: #dc2626; color: #ffffff; }}
  .hl-tag-trim {{ background: #d97706; color: #ffffff; }}
  .hl-tag-buy {{ background: #1d4ed8; color: #ffffff; }}
  .hl-tag-safe {{ background: #e2e8f0; color: #334155; }}
  .hl-stocks {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 5px;
  }}
  .hl-stock {{
    font-family: inherit;
    font-size: 0.8rem;
    font-weight: 700;
    padding: 1px 8px;
    border-radius: 6px;
    cursor: pointer;
    line-height: 1.5;
  }}
  .hl-stock:hover {{ text-decoration: underline; }}
  .hl-up {{ background: #fef2f2; color: #b91c1c; border: 1px solid #fca5a5; }}
  .hl-trim {{ background: #fffbeb; color: #92400e; border: 1px solid #fcd34d; }}
  .hl-buy {{ background: #eff6ff; color: #1e40af; border: 1px solid #bfdbfe; }}
  .hl-muted {{ font-size: 0.82rem; font-weight: 600; color: #334155; }}
  .hl-more {{ font-size: 0.75rem; color: var(--muted); font-weight: 600; }}

  /* 族群分布統計卡片區 */
  .sector-panel {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 11px 13px;
    margin-bottom: 11px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
  }}
  .sector-panel-head {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 8px;
    gap: 8px;
  }}
  .sector-panel-title {{
    font-size: 0.8rem;
    font-weight: 700;
    color: var(--primary);
  }}
  .sector-panel-hint {{
    font-size: 0.72rem;
    color: var(--muted);
  }}
  .sector-grid {{
    display: grid;
    grid-template-columns: 1fr;
    gap: 6px;
  }}
  .sector-group {{ border: 1px solid #e2e8f0; border-radius: 10px; background: #f8fafc; padding: 7px 8px; }}
  .group-head {{
    width: 100%; display: grid; grid-template-columns: 1fr auto; align-items: baseline; gap: 2px 8px;
    background: none; border: 1px solid transparent; border-radius: 7px; padding: 3px 4px;
    font-family: inherit; text-align: left; cursor: pointer;
  }}
  .group-head:hover, .group-head.active {{ background: #eff6ff; border-color: #93c5fd; }}
  .group-name {{ font-size: 0.86rem; font-weight: 800; color: var(--primary); }}
  .group-meta {{ font-size: 0.72rem; color: var(--muted); font-weight: 600; display: inline-flex; gap: 6px; font-variant-numeric: tabular-nums; }}
  .group-bar {{ grid-column: 1 / -1; height: 3px; background: #e2e8f0; border-radius: 999px; overflow: hidden; }}
  .group-bar span {{ display: block; height: 100%; background: #3b82f6; }}
  .sub-list {{ display: flex; flex-wrap: wrap; gap: 4px; margin-top: 5px; }}
  .sub-chip {{
    display: inline-flex; align-items: baseline; gap: 6px; max-width: 100%;
    background: #ffffff; border: 1px solid #e2e8f0; border-radius: 7px; padding: 4px 8px;
    font-family: inherit; text-align: left; cursor: pointer;
  }}
  .sub-chip:hover, .sub-chip.active {{ border-color: #2563eb; background: #eff6ff; }}
  .sub-name {{ flex-shrink: 0; font-size: 0.74rem; font-weight: 700; color: #1e40af; }}
  .sub-stocks {{ display: flex; flex-wrap: wrap; gap: 2px 10px; font-size: 0.74rem; font-variant-numeric: tabular-nums; }}
  .sub-stocks b {{ font-weight: 600; }}
  .sub-stocks b.u {{ color: var(--up); }}
  .sub-stocks b.d {{ color: var(--down); }}
  .sub-stocks b.f {{ color: var(--muted); }}
  .parent-sector {{ font-size: 0.7rem; color: var(--muted); margin-top: 3px; }}
  .stat-card .v small {{ font-size: 0.72rem; font-weight: 600; color: var(--muted); }}
  .sector-stat-chip {{
    text-align: left;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 8px 10px;
    cursor: pointer;
    transition: all 0.15s ease;
    font-family: inherit;
  }}
  .sector-stat-chip:hover {{
    border-color: #93c5fd;
    background: #eff6ff;
  }}
  .sector-stat-chip.active {{
    background: #eff6ff;
    border: 1.5px solid #2563eb;
    box-shadow: 0 2px 6px rgba(37, 99, 235, 0.12);
  }}
  .ssc-top {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 0 6px;
    margin-bottom: 4px;
  }}
  .ssc-name {{
    font-size: 0.8rem;
    font-weight: 700;
    color: var(--primary);
  }}
  .ssc-count {{
    font-size: 0.8rem;
    font-weight: 800;
    color: #1d4ed8;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }}
  .ssc-count small {{
    font-size: 0.7rem;
    font-weight: 600;
    color: var(--muted);
  }}
  .ssc-bar {{
    height: 4px;
    background: #e2e8f0;
    border-radius: 999px;
    overflow: hidden;
    margin-bottom: 5px;
  }}
  .ssc-bar span {{
    display: block;
    height: 100%;
    background: linear-gradient(90deg, #2563eb, #3b82f6);
    border-radius: 999px;
  }}
  .ssc-sub {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 4px;
    font-size: 0.7rem;
    color: var(--muted);
  }}
  .ssc-sub span:first-child {{
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .ssc-ud {{
    white-space: nowrap;
    flex-shrink: 0;
    font-variant-numeric: tabular-nums;
  }}
  .ssc-ud .u {{ color: var(--up); font-weight: 700; }}
  .ssc-ud .d {{ color: var(--down); font-weight: 700; }}

  /* 族群標籤 */
  .sector-tag {{
    display: inline-block;
    font-size: 0.69rem;
    font-weight: 600;
    color: #1e40af;
    background: #eff6ff;
    border: 1px solid #bfdbfe;
    padding: 1px 6px;
    border-radius: 5px;
    white-space: nowrap;
    vertical-align: middle;
  }}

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
    display: flex; gap: 7px; overflow-x: auto; padding: 8px 0; margin-bottom: 6px; scrollbar-width: none;
    position: sticky; top: 0; z-index: 20; background: var(--bg);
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

  .limit-down-price {{
    display: inline-block;
    background-color: #16a34a;
    color: #ffffff;
    font-weight: 800;
    padding: 1px 7px;
    border-radius: 6px;
    letter-spacing: 0.2px;
  }}
  .tag-down {{ background: #dcfce7; color: #166534; border: 1px solid #86efac; }}

  /* 均線膠囊 */
  .sc-section-label {{
    font-size: 0.7rem;
    font-weight: 700;
    color: var(--muted);
    letter-spacing: 0.4px;
    margin-top: 8px;
  }}
  .sc-ma-row {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px;
    margin: 5px 0 10px;
  }}
  .ma-pill {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    font-size: 0.74rem;
    padding: 5px 8px;
    border-radius: 7px;
    line-height: 1.25;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    font-variant-numeric: tabular-nums;
    min-width: 0;
  }}
  .ma-tag {{
    white-space: nowrap;
    flex-shrink: 0;
  }}
  .ma-val {{
    font-weight: 700;
    white-space: nowrap;
    text-align: right;
  }}
  .ma-txt-up {{ color: #dc2626; font-weight: 600; }}
  .ma-txt-down {{ color: #16a34a; font-weight: 600; }}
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
    margin-bottom: 8px;
  }}
  .badge {{
    display: inline-block; padding: 2px 8px; border-radius: 6px;
    font-size: 0.75rem; font-weight: 700;
  }}
  /* 建議標籤使用獨立色系：紅／綠只代表價格與籌碼方向 */
  .badge-buy {{ background: #1d4ed8; color: #ffffff; border: 1px solid #1d4ed8; }}
  .badge-trim {{ background: #d97706; color: #ffffff; border: 1px solid #d97706; }}
  .badge-watch {{ background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; }}

  .inst-row {{ display: flex; flex-wrap: wrap; gap: 4px; }}
  .inst-pill {{
    font-size: 0.71rem;
    font-weight: 600;
    padding: 2px 6px;
    border-radius: 5px;
    font-variant-numeric: tabular-nums;
  }}
  .inst-buy {{ background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }}
  .inst-sell {{ background: #f0fdf4; color: #15803d; border: 1px solid #bbf7d0; }}
  .inst-flat {{ background: #f1f5f9; color: #475569; }}
  .inst-na {{ background: #f1f5f9; color: var(--muted); font-weight: 500; }}

  /* 三維度分離排版（技術面 / 籌碼面 / 基本面 + 隔日操作） */
  .dim-grid {{
    display: flex;
    flex-direction: column;
    gap: 5px;
    margin-bottom: 7px;
  }}
  .dim-item {{
    display: flex;
    align-items: flex-start;
    gap: 7px;
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-left-width: 3px;
    border-radius: 7px;
    padding: 5px 8px;
    font-size: 0.81rem;
    line-height: 1.45;
  }}
  .dim-tech {{ border-left-color: #ef4444; }}
  .dim-flow {{ border-left-color: #3b82f6; }}
  .dim-fund {{ border-left-color: #8b5cf6; }}

  .dim-label {{
    flex-shrink: 0;
    font-size: 0.71rem;
    font-weight: 700;
    padding: 1px 6px;
    border-radius: 4px;
    margin-top: 1px;
    white-space: nowrap;
  }}
  .dim-tech .dim-label {{ background: #fef2f2; color: #b91c1c; }}
  .dim-flow .dim-label {{ background: #eff6ff; color: #1d4ed8; }}
  .dim-fund .dim-label {{ background: #f5f3ff; color: #6d28d9; }}

  .dim-val {{
    color: #1e293b;
    flex: 1;
    min-width: 0;
  }}

  .strategy-callout {{
    display: flex;
    align-items: flex-start;
    gap: 7px;
    border-radius: 7px;
    padding: 6px 9px;
    font-size: 0.82rem;
    font-weight: 600;
    line-height: 1.45;
  }}
  .strategy-buy {{ background: #eff6ff; border: 1px solid #bfdbfe; color: #1e3a8a; }}
  .strategy-trim {{ background: #fffbeb; border: 1px solid #fcd34d; color: #92400e; }}
  .strategy-watch {{ background: #f8fafc; border: 1px solid #e2e8f0; color: #334155; }}

  .st-label {{
    flex-shrink: 0;
    font-size: 0.71rem;
    font-weight: 800;
    padding: 1px 6px;
    border-radius: 4px;
    margin-top: 1px;
    white-space: nowrap;
    background: rgba(255, 255, 255, 0.85);
  }}
  .st-val {{ flex: 1; min-width: 0; }}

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
    padding: 14px; box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04);
  }}
  @media (max-width: 380px) {{
    .sc-ma-row {{ grid-template-columns: 1fr; }}
  }}
  .sc-header {{
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
    padding-bottom: 8px; border-bottom: 1px solid #f1f5f9;
  }}
  .sc-title-group {{ display: flex; align-items: center; gap: 9px; min-width: 0; }}
  .sc-title-text {{ min-width: 0; }}
  .sc-name-row {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
  .sc-name {{ font-size: 1.03rem; font-weight: 700; color: var(--primary); line-height: 1.25; }}
  .sc-code {{ display: block; font-size: 0.74rem; color: var(--muted); margin-top: 2px; }}
  .sc-price-group {{ text-align: right; flex-shrink: 0; }}
  .sc-price {{ font-size: 1.08rem; line-height: 1.25; font-variant-numeric: tabular-nums; }}
  .sc-chg {{ font-size: 0.79rem; margin-top: 2px; font-variant-numeric: tabular-nums; }}
  .sc-action-box {{ background: #f8fafc; border-radius: 10px; padding: 9px 10px; border: 1px solid #e2e8f0; }}

  .desktop-table-wrap {{ display: none; }}
  footer {{ margin-top: 20px; text-align: center; font-size: 0.75rem; color: var(--muted); padding: 0 8px; }}

  @media (min-width: 900px) {{
    body {{ padding: 22px 20px 48px; }}
    header {{ padding: 22px 26px; }}
    header h1 {{ font-size: 1.45rem; }}
    .summary-grid {{
      grid-template-columns: 170px 170px 190px 1fr;
      gap: 14px;
    }}
    .stat-card.full-mobile {{ grid-column: auto; }}
    .sector-grid {{ grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; align-items: stretch; }}
    .macro-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }}
    .desktop-table-wrap {{
      display: block; background: var(--card); border: 1px solid var(--border);
      border-radius: 14px; overflow-x: auto; box-shadow: 0 2px 8px rgba(15,23,42,0.04);
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.89rem; }}
    th, td {{ padding: 15px 16px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
    th {{ background: #f8fafc; color: var(--primary); font-weight: 700; white-space: nowrap; }}
    tbody tr {{ transition: background-color 0.15s ease; }}
    tbody tr:hover {{ background: #f8fafc; }}
    tbody tr + tr td {{ border-top: 1px solid #e2e8f0; }}
    .col-rank {{ width: 58px; text-align: center; }}
    .col-rank .rank {{ margin-top: 2px; }}
    .col-stock {{ width: 146px; }}
    .col-price {{ width: 132px; font-variant-numeric: tabular-nums; }}
    .col-ma {{ width: 190px; }}
    .desktop-ma-list {{ display: flex; flex-direction: column; gap: 4px; }}
    .desktop-ma-list .ma-pill {{ font-size: 0.74rem; padding: 3px 8px; }}
    .col-advice .dim-grid {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }}
    .col-advice .dim-item {{ flex-direction: column; gap: 3px; }}
    .col-advice .dim-label {{ align-self: flex-start; }}
    .parent-sector {{ display: block; }}
    .stock-name {{ font-weight: 700; font-size: 0.98rem; color: var(--primary); margin-bottom: 1px; }}
    .stock-code {{ font-size: 0.76rem; color: var(--muted); margin-bottom: 6px; }}
    .td-price {{ font-size: 1.02rem; }}
    .td-chg {{ font-size: 0.81rem; margin-top: 3px; }}
    .desktop-ma-grid {{
      grid-template-columns: repeat(2, minmax(156px, 1fr));
      gap: 8px;
      margin: 0;
    }}
    .desktop-ma-grid .ma-pill {{
      font-size: 0.75rem;
      padding: 6px 9px;
    }}
    .dim-item {{ font-size: 0.83rem; padding: 5px 9px; }}
    .strategy-callout {{ font-size: 0.84rem; padding: 6px 10px; }}
  }}

  .ui-ico {{
    width: 15px;
    height: 15px;
    display: inline-block;
    vertical-align: -2.5px;
    flex-shrink: 0;
  }}
  header .ui-ico {{
    width: 20px;
    height: 20px;
    vertical-align: -3px;
    margin-right: 4px;
  }}
  .dim-label .ui-ico, .st-label .ui-ico, .cat-title .ui-ico {{
    width: 13px;
    height: 13px;
    vertical-align: -2px;
    margin-right: 2px;
  }}

  .catalyst-strip {{
    display: grid;
    grid-template-columns: 1fr;
    gap: 6px;
    margin-bottom: 7px;
  }}
  @media (min-width: 680px) {{
    .catalyst-strip {{
      grid-template-columns: 1.35fr 1fr;
      gap: 8px;
    }}
  }}
  .cat-box {{
    display: flex;
    flex-direction: column;
    gap: 4px;
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 6px 9px;
  }}
  .cat-event {{
    border-left: 3px solid #0284c7;
    background: #f0f9ff;
  }}
  .cat-title {{
    font-size: 0.71rem;
    font-weight: 800;
    color: #0369a1;
    letter-spacing: 0.2px;
  }}
  .cat-body {{
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }}
  .ev-chip {{
    font-size: 0.74rem;
    font-weight: 600;
    color: #0f172a;
    background: #ffffff;
    border: 1px solid #bae6fd;
    padding: 2px 7px;
    border-radius: 6px;
    line-height: 1.35;
  }}
  .cat-rev {{
    border-left: 3px solid #64748b;
    background: #f8fafc;
  }}
  .cat-rev-pos {{
    border-left-color: #dc2626;
    background: #fef2f2;
  }}
  .cat-rev-pos .cat-title {{
    color: #b91c1c;
  }}
  .cat-rev-neu .cat-title {{
    color: #b45309;
  }}
  .cat-rev-val {{
    font-size: 0.78rem;
    font-weight: 700;
    color: #1e293b;
    line-height: 1.35;
  }}

  .hl-tag-vol {{ background: #ea580c; color: #ffffff; }}
  .hl-vol {{ background: #fff7ed; color: #c2410c; border: 1px solid #fdba74; }}
  .vol-surge-badge {{
    display: inline-flex;
    align-items: center;
    gap: 3px;
    background: linear-gradient(135deg, #ea580c, #dc2626);
    color: #ffffff;
    font-size: 0.72rem;
    font-weight: 800;
    padding: 2px 8px;
    border-radius: 6px;
    box-shadow: 0 1px 4px rgba(234, 88, 12, 0.25);
    white-space: nowrap;
  }}
  .vol-up-badge {{
    display: inline-flex;
    align-items: center;
    gap: 3px;
    background: #fff7ed;
    color: #c2410c;
    border: 1px solid #fdba74;
    font-size: 0.72rem;
    font-weight: 700;
    padding: 2px 7px;
    border-radius: 6px;
    white-space: nowrap;
  }}
  .kpi-sub {{ font-size: 0.7rem; color: var(--muted); margin-top: 2px; }}
  .kpi-warn {{ color: #b45309; }}
  .rel-time {{ margin-left: 4px; opacity: 0.85; }}
  .stale-banner {{
    background: #fffbeb; border: 1px solid #fcd34d; color: #92400e;
    border-radius: 10px; padding: 8px 12px; font-size: 0.82rem; font-weight: 600; margin-bottom: 10px;
  }}
  @media (max-width: 420px) {{
    .stat-card {{ padding: 8px 10px; }}
    .stat-card .v {{ font-size: 0.9rem; }}
  }}

  /* 手機卡片：精簡均線標籤與展開區 */
  .stock-card .action-head {{ margin: 9px 0 7px; }}
  .ma-chip-row {{ display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 8px; }}
  .ma-chip {{
    font-size: 0.72rem; font-weight: 700; padding: 1px 7px; border-radius: 999px;
    border: 1px solid #e2e8f0; background: #f8fafc; font-variant-numeric: tabular-nums;
  }}
  .ma-chip.chip-up {{ color: #b91c1c; }}
  .ma-chip.chip-down {{ color: #15803d; }}
  .ma-chip.chip-na {{ color: #94a3b8; border-style: dashed; }}
  .ma-chip.cross.chip-up {{ background: #fef2f2; border-color: #fca5a5; }}
  .ma-chip.cross.chip-down {{ background: #f0fdf4; border-color: #86efac; }}
  .more-details {{ margin-top: 8px; border-top: 1px dashed #cbd5e1; padding-top: 7px; }}
  .more-summary {{
    list-style: none; cursor: pointer; display: flex; justify-content: space-between; align-items: center;
    font-size: 0.78rem; font-weight: 700; color: #1e3a8a; user-select: none;
  }}
  .more-summary::-webkit-details-marker {{ display: none; }}
  details[open] > .more-summary .chevron-sm {{ transform: rotate(180deg); }}
  /* 詳細分析：按鈕質感（hover／鍵盤焦點／按下時有回饋） */
  .more-summary {{ border-radius: 8px; margin: 0 -6px; padding: 5px 6px; transition: background-color .15s, box-shadow .15s, color .15s; }}
  @media (hover: hover) {{
    .more-summary {{ cursor: pointer; }}
    .more-summary:hover {{ background: #e8f0fe; box-shadow: inset 0 0 0 1px #bfd3fb; color: #1d4ed8; }}
    .more-summary:hover .chevron-sm {{ transform: translateY(1px); }}
    details[open] > .more-summary:hover .chevron-sm {{ transform: rotate(180deg) translateY(1px); }}
  }}
  .more-summary:active {{ background: #d6e4fd; }}
  .more-summary:focus-visible {{ outline: 2px solid #3b82f6; outline-offset: 1px; }}
  html[data-theme="dark"] .more-summary:hover {{ background: rgba(96,165,250,0.14); box-shadow: inset 0 0 0 1px rgba(96,165,250,0.4); color: #bfdbfe; }}
  html[data-theme="dark"] .more-summary:active {{ background: rgba(96,165,250,0.24); }}
  .more-body {{ margin-top: 8px; }}
  .sub-label {{ font-size: 0.7rem; font-weight: 700; color: var(--muted); margin: 6px 0 4px; }}
  .news-block .news-list {{ margin-top: 2px; }}
  .catalyst-strip.cols-1 {{ grid-template-columns: 1fr; }}
  .col-advice .strategy-callout {{ margin-bottom: 7px; }}
  .stock-card.flash, tr.flash {{ animation: flash 1.6s ease; }}
  @keyframes flash {{ 0%, 40% {{ box-shadow: 0 0 0 3px #60a5fa; background-color: #eff6ff; }} 100% {{ box-shadow: none; }} }}

  /* ---- 品牌頁首 ---- */
  header {{ padding: 14px 16px; }}
  .brand {{ display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }}
  .brand-logo {{ width: 44px; height: 44px; flex-shrink: 0; border-radius: 11px; box-shadow: 0 0 0 1px rgba(255,255,255,0.14), 0 6px 16px rgba(0,0,0,0.35); }}
  header h1 {{ font-size: 1.22rem; font-weight: 800; letter-spacing: 0.5px; margin: 0; line-height: 1.2; }}
  .brand-en {{ font-size: 0.68rem; font-weight: 600; letter-spacing: 1.6px; text-transform: uppercase; color: #93c5fd; margin-left: 6px; vertical-align: 2px; }}
  .brand-sub {{ font-size: 0.76rem; color: #bfdbfe; margin-top: 2px; }}
  header .meta {{ gap: 6px; }}
  .meta-chip {{
    background: rgba(255,255,255,0.1); border: 1px solid rgba(255,255,255,0.16); color: #e0e7ff;
    padding: 2px 9px; border-radius: 999px; font-size: 0.74rem; font-variant-numeric: tabular-nums; white-space: nowrap;
  }}
  @media (min-width: 900px) {{
    header {{ display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 18px 24px; }}
    .brand {{ margin-bottom: 0; }}
    .brand-logo {{ width: 52px; height: 52px; border-radius: 13px; }}
    header h1 {{ font-size: 1.5rem; }}
    header .meta {{ justify-content: flex-end; }}
  }}
  .stock-card, tbody tr {{ scroll-margin-top: 60px; }}
  .foot-brand {{ display: flex; align-items: center; justify-content: center; gap: 6px; font-weight: 700; color: #334155; margin-bottom: 4px; }}
  .foot-brand .brand-logo {{ width: 20px; height: 20px; border-radius: 5px; box-shadow: none; }}

  /* ---- 重點提醒：標籤欄對齊 ---- */
  .hl-row {{ align-items: flex-start; }}
  .hl-tag {{ min-width: 7.6em; text-align: center; margin-top: 1px; }}

  /* ---- 月營收列 ---- */
  .rev-row {{
    display: flex; flex-wrap: wrap; align-items: center; gap: 4px 6px;
    background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 5px 8px; margin-bottom: 7px;
    font-size: 0.76rem; font-variant-numeric: tabular-nums;
  }}
  .rev-row.is-high {{ background: linear-gradient(90deg, #fffbeb, #fff7ed); border-color: #fcd34d; }}
  .rv-label {{ color: #475569; font-weight: 700; }}
  .rv-label .ui-ico {{ width: 13px; height: 13px; vertical-align: -2px; }}
  .rv-amt {{ font-size: 0.86rem; color: var(--primary); }}
  .rv-pill {{ font-weight: 700; padding: 0 6px; border-radius: 5px; border: 1px solid transparent; }}
  .rv-up {{ color: #b91c1c; background: #fef2f2; border-color: #fecaca; }}
  .rv-down {{ color: #15803d; background: #f0fdf4; border-color: #bbf7d0; }}
  .rv-flat {{ color: #475569; background: #f1f5f9; }}
  .rv-high {{
    font-weight: 800; color: #ffffff; padding: 0 7px; border-radius: 5px;
    background: linear-gradient(135deg, #f59e0b, #ea580c); box-shadow: 0 1px 3px rgba(234, 88, 12, 0.3);
  }}
  .rv-cum {{ color: var(--muted); font-size: 0.72rem; }}
  .rev-stack {{ display: flex; flex-direction: column; gap: 4px; margin-bottom: 7px; }}
  .rev-stack .rev-row {{ margin-bottom: 0; }}
  .rev-row.is-older {{ opacity: 0.78; font-size: 0.72rem; padding: 3px 8px; }}
  .rv-src {{ margin-left: auto; font-size: 0.66rem; color: var(--muted); border: 1px solid #e2e8f0; border-radius: 4px; padding: 0 4px; background: #fff; }}
  .hl-tag-high {{ background: linear-gradient(135deg, #f59e0b, #ea580c); color: #ffffff; }}
  .hl-high {{ background: #fffbeb; color: #9a3412; border: 1px solid #fdba74; }}

  /* ===== v5 精簡版型 ===== */
  .summary-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
  .stat-card .v {{ font-size: 1.12rem; }}
  .stat-card .k {{ display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }}
  .k-hint {{ font-weight: 500; font-size: 0.68rem; color: #94a3b8; }}
  .price-flat {{ color: var(--muted); }}
  .hl-list {{ list-style: none; display: flex; flex-direction: column; gap: 6px; margin: 2px 0 0; padding: 0; }}
  .hl-list li {{ display: flex; align-items: baseline; gap: 8px; font-size: 0.86rem; line-height: 1.5; }}
  .hl-dot, .fdot {{ width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; display: inline-block; transform: translateY(-1px); }}
  .dot-trim {{ background: #d97706; }} .dot-high {{ background: #f59e0b; box-shadow: 0 0 0 2px #fde68a; }}
  .dot-up {{ background: #dc2626; }} .dot-vol {{ background: #ea580c; }} .dot-buy {{ background: #1d4ed8; }}
  .dot-watch {{ background: #94a3b8; }} .dot-ok {{ background: #16a34a; }}
  .hl-k {{ font-weight: 700; color: #334155; min-width: 5.2em; flex-shrink: 0; }}
  .hl-v {{ color: #0f172a; }}
  .hl-name {{ background: none; border: 0; padding: 0; font: inherit; color: #1e40af; cursor: pointer; text-decoration: underline; text-decoration-color: #bfdbfe; text-underline-offset: 3px; }}
  .hl-name:hover {{ text-decoration-color: #1e40af; }}
  .hl-sep {{ color: #94a3b8; }}
  .filter-btn {{ display: inline-flex; align-items: center; gap: 6px; }}
  .filter-btn.active .fdot {{ box-shadow: 0 0 0 2px #fff; }}

  .mobile-list {{ display: grid; grid-template-columns: 1fr; gap: 10px; }}
  .stock-card {{ border-left: 4px solid #cbd5e1; padding: 12px 14px; }}
  .stock-card.act-buy {{ border-left-color: #1d4ed8; }}
  .stock-card.act-trim {{ border-left-color: #d97706; }}
  .sc-code {{ display: inline; margin: 0; font-size: 0.74rem; color: #94a3b8; font-variant-numeric: tabular-nums; }}
  .sc-title-text .sector-tag {{ margin-top: 3px; display: inline-block; }}
  .sig-row {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 10px 0 8px; }}
  dl.kv {{ display: grid; grid-template-columns: 2.6em 1fr; gap: 6px 10px; margin: 0 0 9px; font-size: 0.83rem; align-items: baseline; }}
  dl.kv dt {{ color: var(--muted); font-weight: 700; font-size: 0.76rem; }}
  dl.kv dd {{ margin: 0; color: #1e293b; font-variant-numeric: tabular-nums; min-width: 0; }}
  dl.kv dd.ma-chip-row {{ margin: 0; gap: 4px; }}
  dl.kv b.up {{ color: var(--up); }} dl.kv b.down {{ color: var(--down); }} dl.kv b.flat {{ color: var(--muted); }}
  dl.kv .sep {{ color: #cbd5e1; margin: 0 3px; }}
  .muted {{ color: var(--muted); font-size: 0.78rem; }}
  .ma-chip {{ font-size: 0.72rem; padding: 0 6px; }}
  dd.rv .rv-main {{ display: block; }}
  dd.rv .rv-sub {{ display: block; color: var(--muted); font-size: 0.74rem; margin-top: 2px; }}
  dd.rv .rv-sub b {{ font-weight: 600; }}
  dd.rv .rv-src {{ margin-left: 4px; }}
  dd.rv .rv-high {{ display: inline-block; margin: 2px 0 2px 12px; line-height: 1.5; vertical-align: baseline; }}
  dd.rv .rv-main {{ line-height: 1.9; }}
  dd.rv .rv-src {{ margin-left: 8px; white-space: nowrap; display: inline-block; max-width: 9.5em; overflow: hidden; text-overflow: ellipsis; vertical-align: middle; }}
  dd.rv .rv-tail {{ display: inline-block; white-space: nowrap; }}
  dd.rv .rv-high + .rv-src {{ margin-left: 6px; }}
  @media (max-width: 600px) {{ dd.rv .rv-high {{ margin-left: 8px; }} }}
  .stock-card.has-high {{ background: linear-gradient(180deg, #fffdf5, #ffffff 40%); }}
  .advice {{ margin: 0 0 8px; padding: 7px 10px; border-radius: 8px; font-size: 0.84rem; line-height: 1.55; background: #f8fafc; color: #334155; }}
  .act-buy .advice {{ background: #eff6ff; color: #1e3a8a; }}
  .act-trim .advice {{ background: #fffbeb; color: #92400e; }}
  .advice::before {{ content: "操作｜"; font-weight: 700; opacity: 0.75; }}
  @media (min-width: 900px) {{
    .summary-grid {{ grid-template-columns: repeat(3, 180px) 1fr; }}
    .mobile-list {{ grid-template-columns: repeat(auto-fill, minmax(380px, 1fr)); gap: 14px; align-items: start; }}
    .desktop-table-wrap {{ display: none !important; }}
  }}

  /* ===== v6 ===== */
  .macro-panel {{ background: #fffbeb; border: 1px solid #fde68a; border-left: 4px solid #f59e0b; border-radius: 12px; padding: 10px 12px; margin-bottom: 12px; }}
  .macro-head {{ display: flex; align-items: baseline; gap: 8px; margin-bottom: 8px; }}
  .macro-panel .macro-title {{ font-weight: 800; color: #92400e; font-size: 0.92rem; }}
  .macro-panel .macro-sub {{ color: #b45309; font-size: 0.72rem; }}
  .macro-panel .macro-empty {{ color: #78716c; font-size: 0.84rem; padding: 2px 0 4px; }}
  .macro-more {{ margin-top: 8px; border-top: 1px dashed #fcd34d; padding-top: 7px; }}
  .macro-more > summary {{ cursor: pointer; list-style: none; display: flex; justify-content: space-between; align-items: center; font-size: 0.8rem; font-weight: 700; color: #92400e; }}
  .macro-more > summary::-webkit-details-marker {{ display: none; }}
  .macro-more[open] > summary {{ margin-bottom: 8px; }}
  .macro-more[open] > summary .chevron {{ transform: rotate(180deg); }}
  .summary-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); align-items: stretch; }}
  .stat-card.full-mobile {{ grid-column: 1 / -1; }}
  .hl-list {{ }}
  @media (min-width: 900px) {{
    .summary-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .stat-card.full-mobile {{ grid-column: 1 / -1; }}
    .hl-list {{ }}
    .stat-card {{ padding: 12px 16px; }}
    .macro-panel .macro-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
  }}

  /* ===== v7 總經收折 + 明天標示 ===== */
  .summary-grid {{ margin-top: 2px; }}
  .macro-details.has-tomorrow {{ border-color: #fca5a5; border-left-color: #dc2626; }}
  .macro-tm {{ display: flex; align-items: baseline; gap: 6px; margin-top: 5px; font-size: 0.82rem; }}
  .macro-tm-tag {{ background: #dc2626; color: #fff; font-weight: 700; font-size: 0.68rem; padding: 0 6px; border-radius: 4px; flex-shrink: 0; }}
  .macro-tm-text {{ color: #7f1d1d; font-weight: 700; }}
  .macro-details .macro-grid {{ grid-template-columns: 1fr; }}
  @media (min-width: 900px) {{ .macro-details .macro-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }} }}

  /* ===== v8 精簡卡片 ===== */
  .sc-sub {{ font-size: 0.74rem; color: #94a3b8; margin-top: 2px; font-variant-numeric: tabular-nums; }}
  .sig-row {{ margin: 8px 0 6px; }}
  dl.kv {{ margin-bottom: 8px; gap: 5px 10px; }}
  .inst-split {{ display: block; font-size: 0.72rem; color: #94a3b8; margin-top: 1px; }}
  dl.kv .ma-chip {{ font-size: 0.7rem; }}
  .off-rev {{ font-size: 0.8rem; color: #475569; margin-bottom: 6px; }}
  .stock-card {{ padding: 12px 14px 8px; }}
  .more-details {{ margin-top: 4px; }}

  /* ===== v9 ===== */
  .hl-list {{ gap: 8px; }}
  .hl-list li {{ align-items: baseline; }}
  .hl-tag {{ display: inline-block; min-width: 6.4em; text-align: center; font-size: 0.74rem; font-weight: 800; padding: 1px 8px; border-radius: 6px; flex-shrink: 0; letter-spacing: 0.02em; }}
  .tag-trim {{ background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; }}
  .tag-high {{ background: #fff7ed; color: #c2410c; border: 1px solid #fdba74; }}
  .tag-up {{ background: #fee2e2; color: #b91c1c; border: 1px solid #fca5a5; }}
  .tag-vol {{ background: #ede9fe; color: #6d28d9; border: 1px solid #c4b5fd; }}
  .tag-ok {{ background: #dcfce7; color: #166534; border: 1px solid #86efac; }}
  .ma-chip.cross {{ border-width: 1.5px; font-weight: 800; }}
  dl.kv .ma-chip {{ font-size: 0.72rem; }}
  .inst-split {{ display: none; }}
  a.rv-high, a.rv-src {{ text-decoration: none; }}
  a.rv-src {{ color: #64748b; }}
  a.rv-high:hover, a.rv-src:hover {{ text-decoration: underline; }}

  /* ===== v11 ===== */
  .hl-list {{ display: flex; flex-direction: row; flex-wrap: wrap; gap: 8px 28px; }}
  .hl-list li {{ flex: 0 1 auto; }}
  dl.kv .rv-main > span, dl.kv .rv-main > b {{ white-space: nowrap; }}
  .act-watch .badge {{ background: transparent; border: 1px solid #cbd5e1; color: #64748b; font-weight: 600; }}
  .filter-btn {{ padding-left: 11px; padding-right: 11px; white-space: nowrap; }}
  .filter-bar {{ gap: 6px; }}

  /* ===== 財經要聞 ===== */
  .news-panel {{ background: #fff; border: 1px solid var(--border, #e2e8f0); border-radius: 12px; padding: 12px 14px 4px; margin-bottom: 12px; }}
  .news-head {{ display: flex; align-items: baseline; gap: 8px; margin-bottom: 4px; }}
  .news-title {{ font-weight: 800; font-size: 0.95rem; color: #0f172a; }}
  .news-sub {{ font-size: 0.72rem; color: var(--muted); }}
  .news-list {{ list-style: none; margin: 0; padding: 0; }}
  .news-list li {{ display: flex; gap: 10px; align-items: flex-start; padding: 9px 0; border-top: 1px solid #f1f5f9; }}
  .news-list li:first-child {{ border-top: 0; }}
  .news-block .news-list li {{ display: block; padding: 6px 0; line-height: 1.55; }}
  .news-tag {{ flex-shrink: 0; font-size: 0.68rem; font-weight: 800; padding: 1px 7px; border-radius: 5px; margin-top: 2px; min-width: 2.9em; text-align: center; }}
  .news-tag.tw {{ background: #dbeafe; color: #1d4ed8; }}
  .news-tag.us {{ background: #ede9fe; color: #6d28d9; }}
  .news-body {{ min-width: 0; }}
  .news-t {{ font-size: 0.88rem; line-height: 1.5; font-weight: 600; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
  .news-t a {{ color: #0f172a; text-decoration: none; }}
  .news-t a:hover {{ color: #1d4ed8; text-decoration: underline; }}
  .news-meta {{ font-size: 0.72rem; color: #94a3b8; margin-top: 1px; }}
  @media (min-width: 900px) {{
    .news-panel .news-list {{ display: block; }}
  }}

  /* ===== 切換鈕 ===== */
  .theme-toggle {{
    display: inline-flex; align-items: center; gap: 5px; cursor: pointer;
    background: rgba(255,255,255,0.1); border: 1px solid rgba(255,255,255,0.18); color: #e0e7ff;
    border-radius: 999px; padding: 2px 10px 2px 8px; font: inherit; font-size: 0.74rem; line-height: 1.6;
  }}
  .theme-toggle:hover {{ background: rgba(255,255,255,0.18); }}
  .theme-toggle svg {{ width: 14px; height: 14px; }}
  .theme-toggle .ico-sun {{ display: none; }}
  html[data-theme="dark"] .theme-toggle .ico-sun {{ display: inline; }}
  html[data-theme="dark"] .theme-toggle .ico-moon {{ display: none; }}

  /* ===== 深色模式 ===== */
  html[data-theme="dark"] {{
    color-scheme: dark;
    --bg: #0b1220; --card: #121b2f; --primary: #e8eef9; --text: #cdd7e6; --muted: #93a3bb;
    --border: #25324b; --up: #f87171; --down: #4ade80; --up-bg: rgba(248,113,113,0.12); --down-bg: rgba(74,222,128,0.12);
  }}
  html[data-theme="dark"] body {{ background: var(--bg); color: var(--text); }}
  html[data-theme="dark"] header {{ background: linear-gradient(135deg, #111c36 0%, #1b2f66 100%); box-shadow: 0 4px 14px rgba(0,0,0,0.45); }}
  html[data-theme="dark"] .stat-card, html[data-theme="dark"] .stat-card.full-mobile,
  html[data-theme="dark"] .news-panel, html[data-theme="dark"] .stock-card {{ background: var(--card); border-color: var(--border); box-shadow: 0 1px 3px rgba(0,0,0,0.35); }}
  html[data-theme="dark"] .stock-card {{ border-left-color: #334564; }}
  html[data-theme="dark"] .stock-card.act-buy {{ border-left-color: #3b82f6; }}
  html[data-theme="dark"] .stock-card.act-trim {{ border-left-color: #f59e0b; }}
  html[data-theme="dark"] .stock-card.has-high {{ background: linear-gradient(180deg, #1d1c1a, var(--card) 45%); }}
  html[data-theme="dark"] .filter-bar {{ background: var(--bg); }}
  html[data-theme="dark"] .filter-btn {{ background: var(--card); color: var(--text); border-color: var(--border); }}
  html[data-theme="dark"] .filter-btn.active {{ background: #e8eef9; color: #0b1220; border-color: #e8eef9; }}
  html[data-theme="dark"] .filter-btn.active .fdot {{ box-shadow: 0 0 0 2px #e8eef9; }}
  html[data-theme="dark"] .rank {{ background: #25324b; color: #e8eef9; }}
  html[data-theme="dark"] .rank.top {{ background: #2563eb; color: #fff; }}

  /* 文字色 */
  html[data-theme="dark"] .hl-k, html[data-theme="dark"] .hl-v, html[data-theme="dark"] .news-title,
  html[data-theme="dark"] .news-t a, html[data-theme="dark"] dl.kv dd, html[data-theme="dark"] .macro-name,
  html[data-theme="dark"] .dim-val, html[data-theme="dark"] .foot-brand {{ color: var(--text); }}
  html[data-theme="dark"] .news-title, html[data-theme="dark"] .news-t a {{ color: #e8eef9; }}
  html[data-theme="dark"] .news-t a:hover, html[data-theme="dark"] .hl-name:hover {{ color: #93c5fd; }}
  html[data-theme="dark"] .hl-name {{ color: #93c5fd; text-decoration-color: #3b5a96; }}
  html[data-theme="dark"] .sc-sub, html[data-theme="dark"] .sc-code, html[data-theme="dark"] .inst-split,
  html[data-theme="dark"] .news-meta, html[data-theme="dark"] .k-hint, html[data-theme="dark"] .hl-sep {{ color: #7385a3; }}
  html[data-theme="dark"] dl.kv .sep {{ color: #3a4a68; }}
  html[data-theme="dark"] .more-summary, html[data-theme="dark"] .news-summary {{ color: #93c5fd; }}
  html[data-theme="dark"] .more-details {{ border-top-color: #2f3e5c; }}
  html[data-theme="dark"] .news-list li {{ border-top-color: #1f2b44; }}
  html[data-theme="dark"] .kpi-warn {{ color: #fbbf24; }}

  /* 今日重點／標籤 */
  html[data-theme="dark"] .tag-trim {{ background: rgba(245,158,11,0.16); color: #fcd34d; border-color: rgba(245,158,11,0.45); }}
  html[data-theme="dark"] .tag-high {{ background: rgba(249,115,22,0.16); color: #fdba74; border-color: rgba(249,115,22,0.45); }}
  html[data-theme="dark"] .tag-up {{ background: rgba(248,113,113,0.16); color: #fca5a5; border-color: rgba(248,113,113,0.45); }}
  html[data-theme="dark"] .tag-down, html[data-theme="dark"] .tag-ok {{ background: rgba(74,222,128,0.14); color: #86efac; border-color: rgba(74,222,128,0.4); }}
  html[data-theme="dark"] .tag-vol {{ background: rgba(167,139,250,0.16); color: #c4b5fd; border-color: rgba(167,139,250,0.45); }}
  html[data-theme="dark"] .news-tag.tw {{ background: rgba(59,130,246,0.2); color: #93c5fd; }}
  html[data-theme="dark"] .news-tag.us {{ background: rgba(167,139,250,0.2); color: #c4b5fd; }}
  html[data-theme="dark"] .sector-tag {{ background: rgba(59,130,246,0.14); color: #93c5fd; border-color: rgba(59,130,246,0.35); }}

  /* 建議標籤與操作建議 */
  html[data-theme="dark"] .badge-buy {{ background: #2563eb; border-color: #2563eb; }}
  html[data-theme="dark"] .badge-trim {{ background: #d97706; border-color: #d97706; }}
  html[data-theme="dark"] .badge-watch, html[data-theme="dark"] .act-watch .badge {{ background: transparent; color: #93a3bb; border-color: #35445f; }}
  html[data-theme="dark"] .advice {{ background: #17223a; color: #b8c5db; }}
  html[data-theme="dark"] .act-buy .advice {{ background: rgba(37,99,235,0.18); color: #bfdbfe; }}
  html[data-theme="dark"] .act-trim .advice {{ background: rgba(245,158,11,0.14); color: #fcd34d; }}
  html[data-theme="dark"] .vol-up-badge {{ background: rgba(249,115,22,0.16); color: #fdba74; border-color: rgba(249,115,22,0.45); }}

  /* 均線 chips */
  html[data-theme="dark"] .ma-chip, html[data-theme="dark"] .ma-pill {{ background: #17223a; border-color: #2b3a58; }}
  html[data-theme="dark"] .ma-chip.chip-up {{ color: #fca5a5; }}
  html[data-theme="dark"] .ma-chip.chip-down {{ color: #86efac; }}
  html[data-theme="dark"] .ma-chip.chip-na, html[data-theme="dark"] .ma-na {{ color: #6b7c99; background: #17223a; border-color: #2b3a58; }}
  html[data-theme="dark"] .ma-chip.cross.chip-up {{ background: rgba(248,113,113,0.16); border-color: rgba(248,113,113,0.55); }}
  html[data-theme="dark"] .ma-chip.cross.chip-down {{ background: rgba(74,222,128,0.14); border-color: rgba(74,222,128,0.5); }}
  html[data-theme="dark"] .ma-txt-up {{ color: #f87171; }} html[data-theme="dark"] .ma-txt-down {{ color: #4ade80; }}

  /* 營收 */
  html[data-theme="dark"] .rv-high {{ background: linear-gradient(135deg, #d97706, #c2410c); }}
  html[data-theme="dark"] a.rv-src, html[data-theme="dark"] .rv-src {{ color: #8b9bb4; background: transparent; border-color: #2b3a58; }}
  html[data-theme="dark"] .off-rev {{ color: #a9b6cc; }}
  html[data-theme="dark"] .rev-row {{ background: #17223a; border-color: #2b3a58; }}
  html[data-theme="dark"] .rev-row.is-high {{ background: rgba(245,158,11,0.12); border-color: rgba(245,158,11,0.4); }}
  html[data-theme="dark"] .rv-up {{ color: #fca5a5; background: rgba(248,113,113,0.14); border-color: rgba(248,113,113,0.35); }}
  html[data-theme="dark"] .rv-down {{ color: #86efac; background: rgba(74,222,128,0.12); border-color: rgba(74,222,128,0.35); }}

  /* 詳細分析 */
  html[data-theme="dark"] .dim-item, html[data-theme="dark"] .cat-box {{ background: #17223a; border-color: #2b3a58; }}
  html[data-theme="dark"] .dim-tech .dim-label {{ background: rgba(248,113,113,0.16); color: #fca5a5; }}
  html[data-theme="dark"] .dim-flow .dim-label {{ background: rgba(59,130,246,0.18); color: #93c5fd; }}
  html[data-theme="dark"] .dim-fund .dim-label {{ background: rgba(167,139,250,0.18); color: #c4b5fd; }}
  html[data-theme="dark"] .cat-event {{ background: rgba(14,165,233,0.12); }}
  html[data-theme="dark"] .cat-title {{ color: #7dd3fc; }}
  html[data-theme="dark"] .ev-chip {{ background: #17223a; color: var(--text); border-color: #2b3a58; }}
  html[data-theme="dark"] .cat-rev {{ background: #17223a; }}
  html[data-theme="dark"] .cat-rev-pos {{ background: rgba(248,113,113,0.12); }}
  html[data-theme="dark"] .cat-rev-pos .cat-title {{ color: #fca5a5; }}
  html[data-theme="dark"] .cat-rev-val {{ color: var(--text); }}
  html[data-theme="dark"] .news-list a {{ color: #93c5fd; }}
  html[data-theme="dark"] .news-panel .news-t a {{ color: #e8eef9; }}
  html[data-theme="dark"] .news-panel .news-t a:hover {{ color: #93c5fd; }}
  html[data-theme="dark"] .sc-header {{ border-bottom-color: #25324b; }}
  html[data-theme="dark"] tbody tr + tr td, html[data-theme="dark"] th, html[data-theme="dark"] td {{ border-color: #25324b; }}
  html[data-theme="dark"] .sub-label {{ color: var(--muted); }}

  /* 總經行事曆、提醒 */
  html[data-theme="dark"] .macro-details, html[data-theme="dark"] .macro-panel {{ background: #20190d; border-color: rgba(245,158,11,0.4); border-left-color: #d97706; }}
  html[data-theme="dark"] .macro-details.has-tomorrow {{ border-color: rgba(248,113,113,0.5); border-left-color: #ef4444; background: #241315; }}
  html[data-theme="dark"] .macro-title, html[data-theme="dark"] .chevron, html[data-theme="dark"] .macro-more > summary {{ color: #fcd34d; }}
  html[data-theme="dark"] .macro-sub {{ color: #d6a95a; }}
  html[data-theme="dark"] .summary-pill {{ background: rgba(245,158,11,0.18); color: #fcd34d; border-color: rgba(245,158,11,0.5); }}
  html[data-theme="dark"] .macro-card {{ background: #162036; border-color: rgba(245,158,11,0.3); }}
  html[data-theme="dark"] .macro-card.urgent {{ background: #2a1620; border-color: rgba(248,113,113,0.5); }}
  html[data-theme="dark"] .macro-impact {{ color: #fca5a5; }}
  html[data-theme="dark"] .macro-time {{ color: #a9b6cc; }}
  html[data-theme="dark"] .macro-note {{ color: #b8c5db; }}
  html[data-theme="dark"] .macro-tm-text {{ color: #fca5a5; }}
  html[data-theme="dark"] .macro-more {{ border-top-color: rgba(245,158,11,0.35); }}
  html[data-theme="dark"] .stale-banner {{ background: #2a2110; border-color: rgba(245,158,11,0.45); color: #fcd34d; }}
  html[data-theme="dark"] .dot-watch {{ background: #64748b; }}
  html[data-theme="dark"] .limit-up-price {{ background-color: #dc2626; }}
  html[data-theme="dark"] .limit-down-price {{ background-color: #15803d; }}
  html[data-theme="dark"] footer, html[data-theme="dark"] footer a {{ color: var(--muted); }}
  html[data-theme="dark"] .stat-card .v {{ color: var(--primary); }}
  @media (prefers-reduced-motion: no-preference) {{
    body, .stat-card, .stock-card, .news-panel, .macro-details, .filter-btn {{ transition: background-color .2s, border-color .2s, color .2s; }}
  }}

  /* ===== 切換鈕：與資訊 chip 區隔 ===== */
  .theme-toggle {{
    background: linear-gradient(135deg, #6366f1, #8b5cf6); border: 1px solid rgba(255,255,255,0.35); color: #fff;
    font-weight: 700; padding: 3px 12px 3px 9px; box-shadow: 0 2px 8px rgba(99,102,241,0.45);
    transition: transform .15s, box-shadow .15s, filter .15s;
  }}
  .theme-toggle:hover {{ background: linear-gradient(135deg, #6366f1, #8b5cf6); filter: brightness(1.1); transform: translateY(-1px); box-shadow: 0 4px 12px rgba(99,102,241,0.55); }}
  .theme-toggle:active {{ transform: translateY(0); }}
  .theme-toggle:focus-visible {{ outline: 2px solid #fde68a; outline-offset: 2px; }}
  .theme-toggle svg {{ width: 15px; height: 15px; }}
  html[data-theme="dark"] .theme-toggle {{
    background: linear-gradient(135deg, #fbbf24, #f97316); border-color: rgba(255,255,255,0.4); color: #1c1203;
    box-shadow: 0 2px 8px rgba(251,146,60,0.4);
  }}
  html[data-theme="dark"] .theme-toggle:hover {{ background: linear-gradient(135deg, #fbbf24, #f97316); box-shadow: 0 4px 12px rgba(251,146,60,0.55); }}

  /* ===== 切換鈕配色微調 ===== */
  .theme-toggle, .theme-toggle:hover {{
    background: linear-gradient(135deg, #0b1220, #151f38); border: 1px solid rgba(255,255,255,0.32); color: #f1f5f9;
    box-shadow: 0 2px 8px rgba(2,6,23,0.55);
  }}
  .theme-toggle:hover {{ border-color: rgba(255,255,255,0.55); }}
  html[data-theme="dark"] .theme-toggle, html[data-theme="dark"] .theme-toggle:hover {{
    background: linear-gradient(135deg, #fde9a8, #f8d98a); border-color: rgba(255,255,255,0.45); color: #3b2a07;
    box-shadow: 0 2px 8px rgba(250,204,21,0.18);
  }}
  html[data-theme="dark"] .theme-toggle:hover {{ box-shadow: 0 3px 10px rgba(250,204,21,0.3); }}

  /* ===== v17：切換鈕獨立、版面與配色整理 ===== */
  header {{
    position: relative;
  }}
  .theme-toggle, .theme-toggle:hover {{
    width: 36px; height: 36px; padding: 0; border-radius: 50%; justify-content: center; flex-shrink: 0;
    gap: 0;
  }}
  .theme-toggle svg {{ width: 18px; height: 18px; }}
  .theme-toggle .theme-label {{ display: none; }}
  @media (max-width: 899px) {{
    .theme-toggle {{ position: absolute; bottom: 12px; right: 12px; top: auto; }}
  }}
  @media (min-width: 900px) {{
    header .meta {{ margin-left: auto; }}
    .theme-toggle {{ margin-left: 18px; }}
  }}
  .pc {{ white-space: nowrap; }}

  /* 區塊間距一致 */
  .news-panel, .macro-details, .stale-banner, .summary-grid {{ margin-bottom: 14px; }}
  .stale-banner {{
    margin-top: 0; padding: 8px 12px; font-size: 0.8rem; border-radius: 10px;
  }}

  /* 電腦版：網格列對齊；展開的卡片只向下延伸自己那一欄（其餘欄位列高、對齊不變，見 layoutCards） */
  .mobile-list {{ align-items: stretch; }}
  .stock-card .more-details {{ margin-top: auto; }}
  .mobile-list.measure-closed .more-details[open] .more-body {{ display: none; }}
  .stock-card {{ display: flex; flex-direction: column; }}
  .stock-card .advice {{ margin-top: 2px; }}

  /* 色彩：降低邊框雜訊、強化層次 */
  .stat-card, .news-panel, .stock-card {{ border-color: #e3e9f2; box-shadow: 0 1px 2px rgba(15,23,42,0.04), 0 4px 14px rgba(15,23,42,0.035); }}
  .stat-card .k, .news-sub, .macro-sub {{ letter-spacing: 0.2px; }}
  .stat-card .v {{ letter-spacing: 0.2px; }}
  .stock-card:hover {{ box-shadow: 0 2px 4px rgba(15,23,42,0.06), 0 8px 22px rgba(15,23,42,0.07); }}
  .news-title, .macro-title {{ letter-spacing: 0.3px; }}
  html[data-theme="dark"] .stat-card, html[data-theme="dark"] .news-panel, html[data-theme="dark"] .stock-card {{
    border-color: #223049; box-shadow: 0 1px 2px rgba(0,0,0,0.4), 0 6px 18px rgba(0,0,0,0.25);
  }}
  html[data-theme="dark"] .stock-card:hover {{ border-color: #2f4166; }}
  html[data-theme="dark"] .stale-banner {{ background: #231d10; }}

  /* ===== 資料落後提醒：與總經行事曆（琥珀）區隔，改用靛藍資訊色 ===== */
  .stale-banner {{ background: #eef2ff; border: 1px solid #c7d2fe; color: #3730a3; }}
  html[data-theme="dark"] .stale-banner {{ background: rgba(99,102,241,0.14); border-color: rgba(129,140,248,0.4); color: #c7d2fe; }}

  .inst-date {{ font-size: 0.72rem; color: #b45309; white-space: nowrap; }}
  html[data-theme="dark"] .inst-date {{ color: #fbbf24; }}

  .inst-old {{ color: #94a3b8; font-size: 0.8rem; }}
  html[data-theme="dark"] .inst-old {{ color: #6b7c99; }}

  /* ===== 深色模式 v2：統一冷灰藍底色，暖色/紅色只做重點點綴 ===== */
  html[data-theme="dark"] {{
    --bg: #0d1424; --card: #131c30; --border: #232f48; --text: #d3dbe8; --muted: #8d9bb3;
    --surface2: #18233a;
  }}
  html[data-theme="dark"] header {{ background: linear-gradient(135deg, #131c30 0%, #1a2747 100%); border: 1px solid #243251; box-shadow: 0 2px 10px rgba(0,0,0,0.35); }}
  html[data-theme="dark"] .stock-card.has-high {{ background: var(--card); }}
  html[data-theme="dark"] .stock-card.act-trim {{ border-left-color: #d97706; }}
  /* 總經行事曆：中性底色 + 左側色條，不再整塊染色 */
  html[data-theme="dark"] .macro-details, html[data-theme="dark"] .macro-panel {{
    background: var(--card); border-color: var(--border); border-left-color: #d9a441; }}
  html[data-theme="dark"] .macro-details.has-tomorrow {{
    background: var(--card); border-color: var(--border); border-left-color: #ef6a6a; }}
  html[data-theme="dark"] .macro-title, html[data-theme="dark"] .chevron, html[data-theme="dark"] .macro-more > summary {{ color: #e9c777; }}
  html[data-theme="dark"] .macro-sub {{ color: var(--muted); }}
  html[data-theme="dark"] .summary-pill {{ background: rgba(217,164,65,0.14); color: #e9c777; border-color: rgba(217,164,65,0.4); }}
  html[data-theme="dark"] .macro-card {{ background: var(--surface2); border-color: var(--border); }}
  html[data-theme="dark"] .macro-card.urgent {{ background: var(--surface2); border-color: var(--border); box-shadow: inset 3px 0 0 #ef6a6a; }}
  html[data-theme="dark"] .macro-more {{ border-top-color: var(--border); }}
  html[data-theme="dark"] .macro-impact {{ color: #f19a9a; }}
  html[data-theme="dark"] .macro-tm-tag {{ background: #c94a4a; }}
  html[data-theme="dark"] .macro-tm-text {{ color: #f4b4b4; }}
  /* 次層底色一致 */
  html[data-theme="dark"] .advice, html[data-theme="dark"] .ma-chip, html[data-theme="dark"] .ma-pill,
  html[data-theme="dark"] .rev-row, html[data-theme="dark"] .dim-item, html[data-theme="dark"] .cat-box,
  html[data-theme="dark"] .ev-chip, html[data-theme="dark"] .cat-rev {{ background: var(--surface2); border-color: var(--border); }}
  html[data-theme="dark"] .act-trim .advice {{ background: rgba(217,164,65,0.10); color: #ecd08f; box-shadow: inset 3px 0 0 #d9a441; }}
  html[data-theme="dark"] .act-buy .advice {{ background: rgba(59,130,246,0.12); }}
  html[data-theme="dark"] .rev-row.is-high {{ background: rgba(217,164,65,0.10); border-color: rgba(217,164,65,0.35); }}
  html[data-theme="dark"] .cat-rev-pos {{ background: rgba(240,120,120,0.08); }}
  html[data-theme="dark"] .rv-high {{ background: linear-gradient(135deg, #c98a1c, #b8541a); }}
  html[data-theme="dark"] .rank {{ background: #263654; }}
  html[data-theme="dark"] .more-details, html[data-theme="dark"] .news-list li, html[data-theme="dark"] .sc-header {{ border-color: var(--border); }}
  html[data-theme="dark"] .filter-btn {{ background: var(--card); border-color: var(--border); }}
  html[data-theme="dark"] .stale-banner {{ background: rgba(99,102,241,0.10); }}

  /* ===== v18：首屏重排、工具列、圖表、無障礙、配色分工 ===== */
  :root {{ --muted: #55657a; }}
  .sr-only {{ position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; border: 0; }}
  .skip-link {{ position: absolute; left: 8px; top: -48px; z-index: 100; background: #0f172a; color: #fff; padding: 8px 14px; border-radius: 8px; font-weight: 700; text-decoration: none; transition: top .15s; }}
  .skip-link:focus {{ top: 8px; }}
  :focus-visible {{ outline: 2px solid #3b82f6; outline-offset: 2px; }}
  .k-hint, .sc-sub, .sc-code, .inst-split, .news-meta, .ma-chip.chip-na, .hl-sep {{ color: var(--muted); }}

  /* 頁首結論句與日期說明 */
  header .verdict {{ margin: 10px 0 8px; font-size: 0.98rem; font-weight: 700; line-height: 1.5; color: #fff; padding-right: 54px; }}
  header .meta-chip.chip-next {{ background: rgba(251, 191, 36, 0.18); border-color: rgba(251, 191, 36, 0.55); color: #fde68a; }}

  /* 首屏：KPI＋今日重點（左）、漲跌分布（右） */
  .top-grid {{ display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; margin-bottom: 14px; align-items: start; }}
  .top-grid .summary-grid {{ margin-bottom: 0; }}
  @media (min-width: 1024px) {{ .top-grid {{ grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }} .dist-list {{ columns: 2; column-gap: 18px; }} .dist-list li {{ break-inside: avoid; }} .dist-row {{ grid-template-columns: 4.6em minmax(0, 1fr) 3.3em; gap: 6px; }} .top-grid .summary-grid {{ grid-template-columns: repeat(3, 1fr); }} }}
  .dist-panel {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 10px 14px 12px; box-shadow: 0 1px 2px rgba(15,23,42,0.04); }}
  .dist-sum {{ list-style: none; display: flex; align-items: baseline; gap: 8px; cursor: pointer; user-select: none; }}
  .dist-sum::-webkit-details-marker {{ display: none; }}
  .dist-h {{ font-size: 0.95rem; font-weight: 800; color: var(--primary); }}
  .dist-hint {{ font-size: 0.7rem; color: var(--muted); }}
  .dist-sum .chevron-sm {{ margin-left: auto; color: var(--muted); }}
  details[open] > .dist-sum .chevron-sm {{ transform: rotate(180deg); }}
  .dist-list {{ list-style: none; margin: 8px 0 0; padding: 0; }}
  @media (min-width: 640px) and (max-width: 1023px) {{ .dist-list {{ columns: 2; column-gap: 24px; }} .dist-list li {{ break-inside: avoid; }} }}
  .dist-row {{ display: grid; grid-template-columns: 5.2em minmax(0, 1fr) 3.6em; align-items: center; gap: 8px; width: 100%; background: none; border: 0; border-radius: 6px; padding: 2px 4px; font: inherit; font-size: 0.78rem; color: var(--text); cursor: pointer; text-align: left; }}
  .dist-row:hover {{ background: rgba(37, 99, 235, 0.08); }}
  .dist-name {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-weight: 600; }}
  .dist-track {{ position: relative; height: 12px; }}
  .dist-track::before {{ content: ""; position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1px; background: var(--border); }}
  .dist-bar {{ position: absolute; top: 1px; bottom: 1px; border-radius: 3px; }}
  .dist-bar.up {{ left: 50%; background: var(--up); }}
  .dist-bar.down {{ right: 50%; background: var(--down); }}
  .dist-val {{ text-align: right; font-weight: 700; font-variant-numeric: tabular-nums; }}
  .dist-val.up {{ color: var(--up); }} .dist-val.down {{ color: var(--down); }} .dist-val.flat {{ color: var(--muted); }}

  /* 財經要聞：預設 3 則 */
  .news-list li[hidden] {{ display: none !important; }}
  .news-toggle {{ display: block; margin: 2px auto 8px; padding: 5px 16px; border: 1px solid var(--border); background: var(--card); color: #1d4ed8; border-radius: 999px; font: inherit; font-size: 0.78rem; font-weight: 700; cursor: pointer; transition: background-color .15s; }}
  .news-toggle:hover {{ background: #e8f0fe; }}

  /* 工具列：篩選、搜尋、排序、檢視 */
  .toolbar {{ margin: 0 0 8px; padding: 6px 0 4px; background: var(--bg); }}
  @media (min-width: 900px) {{ .toolbar {{ position: sticky; top: 0; z-index: 20; }} }}
  .toolbar .filter-bar {{ position: static; flex-wrap: wrap; overflow: visible; padding: 2px 0 6px; margin: 0; gap: 6px; }}
  .filter-btn[aria-pressed="true"] {{ background: var(--primary); color: #fff; border-color: var(--primary); }}
  .filter-btn:disabled, .filter-btn.is-empty {{ opacity: 0.55; cursor: not-allowed; border-style: dashed; box-shadow: none; }}
  .tool-row {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }}
  .search-box {{ flex: 1 1 190px; min-width: 0; }}
  .search-box input, .sort-box select {{ width: 100%; height: 36px; border: 1px solid var(--border); background: var(--card); color: var(--text); border-radius: 10px; padding: 0 12px; font: inherit; font-size: 0.84rem; }}
  .search-box input::placeholder {{ color: var(--muted); }}
  .sort-box {{ flex: 0 1 190px; min-width: 0; }}
  .view-toggle {{ display: inline-flex; border: 1px solid var(--border); border-radius: 10px; overflow: hidden; background: var(--card); }}
  .vt-btn {{ border: 0; background: transparent; color: var(--text); padding: 0 14px; height: 34px; font: inherit; font-size: 0.8rem; font-weight: 700; cursor: pointer; }}
  .vt-btn + .vt-btn {{ border-left: 1px solid var(--border); }}
  .vt-btn.active, .vt-btn[aria-pressed="true"] {{ background: var(--primary); color: #fff; }}
  .result-count {{ margin-left: auto; font-size: 0.76rem; color: var(--muted); font-weight: 600; white-space: nowrap; }}
  .empty-note {{ text-align: center; color: var(--muted); padding: 28px 8px; font-size: 0.9rem; }}

  /* 卡片：法人四欄、距均線％、走勢小圖、建議＋觸發條件 */
  h3.sc-name {{ font-size: 1.03rem; font-weight: 700; margin: 0; }}
  .ik {{ white-space: nowrap; }}
  .ik-total {{ font-weight: 700; }}
  .ma-d {{ font-size: 0.64rem; font-weight: 600; margin-left: 2px; opacity: 0.9; font-variant-numeric: tabular-nums; }}
  .ma-pill .ma-val .ma-d {{ margin-left: 6px; }}
  dd.sp-row {{ display: flex; align-items: center; gap: 8px; }}
  .spark {{ display: block; flex-shrink: 0; overflow: visible; }}
  .spark .sp-line {{ fill: none; stroke-width: 1.7; stroke-linejoin: round; stroke-linecap: round; }}
  .spark .sp-ma {{ fill: none; stroke: #94a3b8; stroke-width: 1; stroke-dasharray: 3 2.5; }}
  .spark.sp-up .sp-line {{ stroke: var(--up); }} .spark.sp-up .sp-dot {{ fill: var(--up); }}
  .spark.sp-down .sp-line {{ stroke: var(--down); }} .spark.sp-down .sp-dot {{ fill: var(--down); }}
  .sp-pct {{ font-size: 0.76rem; font-weight: 700; color: var(--muted); }}
  .sp-pct.up {{ color: var(--up); }} .sp-pct.down {{ color: var(--down); }}
  .advice {{ display: block; }}
  .advice .adv-main {{ display: inline; }}
  .advice .adv-trig {{ display: block; margin-top: 3px; font-size: 0.79rem; opacity: 0.92; }}
  .advice .adv-trig::before {{ content: "觸發｜"; font-weight: 700; opacity: 0.75; }}
  .sc-line {{ display: none; }}

  /* 精簡列表模式 */
  .mobile-list.compact {{ grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 8px; }}
  .mobile-list.compact .stock-card {{ padding: 10px 12px; gap: 4px; }}
  .mobile-list.compact .stock-card .kv, .mobile-list.compact .stock-card .advice,
  .mobile-list.compact .stock-card .more-details, .mobile-list.compact .stock-card .vol-surge-badge,
  .mobile-list.compact .stock-card .vol-up-badge {{ display: none; }}
  .mobile-list.compact .sig-row {{ margin: 2px 0; }}
  .mobile-list.compact .sc-line {{ display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 0.8rem; color: var(--text); }}
  .mobile-list.compact .sc-line b.up {{ color: var(--up); }} .mobile-list.compact .sc-line b.down {{ color: var(--down); }} .mobile-list.compact .sc-line b.flat {{ color: var(--muted); }}

  /* 今日重點：股名改為標籤按鈕；分類色分工（警示＝琥珀、好消息＝紫、爆量＝青、漲＝紅、跌＝綠） */
  .hl-v {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .hl-sep {{ display: none; }}
  .hl-list li {{ align-items: center; }}
  .hl-name {{ display: inline-flex; align-items: center; min-height: 30px; padding: 2px 11px; border-radius: 999px; border: 1px solid #bfdbfe; background: #eff6ff; color: #1e40af; font-weight: 700; font-size: 0.84rem; text-decoration: none; cursor: pointer; transition: background-color .15s, box-shadow .15s; }}
  .hl-name:hover {{ background: #dbeafe; box-shadow: 0 1px 4px rgba(37,99,235,0.25); text-decoration: none; }}
  .hl-name.tag-trim {{ background: #fffbeb; border-color: #fcd34d; color: #92400e; }}
  .hl-name.tag-high {{ background: #f5f3ff; border-color: #c4b5fd; color: #5b21b6; }}
  .hl-name.tag-up {{ background: #fef2f2; border-color: #fca5a5; color: #b91c1c; }}
  .hl-name.tag-down {{ background: #f0fdf4; border-color: #86efac; color: #166534; }}
  .hl-name.tag-vol {{ background: #ecfeff; border-color: #67e8f9; color: #0e7490; }}
  .tag-high {{ background: #f5f3ff; color: #5b21b6; border: 1px solid #c4b5fd; }}
  .tag-vol {{ background: #ecfeff; color: #0e7490; border: 1px solid #67e8f9; }}
  .rv-high, .hl-tag-high {{ background: linear-gradient(135deg, #7c3aed, #a21caf); box-shadow: 0 1px 3px rgba(124, 58, 237, 0.35); }}
  .rev-row.is-high {{ background: linear-gradient(90deg, #faf5ff, #f5f3ff); border-color: #c4b5fd; }}
  .stock-card.has-high {{ background: linear-gradient(180deg, #fbf8ff, #ffffff 40%); }}

  /* 深色模式對應 */
  html[data-theme="dark"] .dist-panel, html[data-theme="dark"] .search-box input, html[data-theme="dark"] .sort-box select,
  html[data-theme="dark"] .view-toggle, html[data-theme="dark"] .news-toggle {{ background: var(--card); border-color: var(--border); color: var(--text); }}
  html[data-theme="dark"] .news-toggle {{ color: #93c5fd; }}
  html[data-theme="dark"] .news-toggle:hover {{ background: rgba(96,165,250,0.14); }}
  html[data-theme="dark"] .vt-btn {{ color: var(--text); }}
  html[data-theme="dark"] .vt-btn.active, html[data-theme="dark"] .vt-btn[aria-pressed="true"] {{ background: #e8eef9; color: #0b1220; }}
  html[data-theme="dark"] .filter-btn[aria-pressed="true"] {{ background: #e8eef9; color: #0b1220; border-color: #e8eef9; }}
  html[data-theme="dark"] .toolbar {{ background: var(--bg); }}
  html[data-theme="dark"] .dist-row:hover {{ background: rgba(96,165,250,0.12); }}
  html[data-theme="dark"] .spark .sp-ma {{ stroke: #6b7c99; }}
  html[data-theme="dark"] .hl-name {{ background: rgba(96,165,250,0.12); border-color: rgba(96,165,250,0.4); color: #bfdbfe; }}
  html[data-theme="dark"] .hl-name:hover {{ background: rgba(96,165,250,0.22); }}
  html[data-theme="dark"] .hl-name.tag-trim {{ background: rgba(217,164,65,0.14); border-color: rgba(217,164,65,0.45); color: #ecd08f; }}
  html[data-theme="dark"] .hl-name.tag-high {{ background: rgba(167,139,250,0.14); border-color: rgba(167,139,250,0.45); color: #ddd6fe; }}
  html[data-theme="dark"] .hl-name.tag-up {{ background: rgba(248,113,113,0.14); border-color: rgba(248,113,113,0.45); color: #fecaca; }}
  html[data-theme="dark"] .hl-name.tag-down {{ background: rgba(74,222,128,0.12); border-color: rgba(74,222,128,0.4); color: #bbf7d0; }}
  html[data-theme="dark"] .hl-name.tag-vol {{ background: rgba(34,211,238,0.12); border-color: rgba(34,211,238,0.4); color: #a5f3fc; }}
  html[data-theme="dark"] .tag-high {{ background: rgba(167,139,250,0.16); color: #ddd6fe; border-color: rgba(167,139,250,0.45); }}
  html[data-theme="dark"] .tag-vol {{ background: rgba(34,211,238,0.14); color: #a5f3fc; border-color: rgba(34,211,238,0.4); }}
  html[data-theme="dark"] .rv-high, html[data-theme="dark"] .hl-tag-high {{ background: linear-gradient(135deg, #8b5cf6, #c026d3); }}
  html[data-theme="dark"] .rev-row.is-high {{ background: rgba(139,92,246,0.13); border-color: rgba(167,139,250,0.42); }}
  html[data-theme="dark"] .stock-card.has-high {{ background: var(--card); }}
  html[data-theme="dark"] header .verdict {{ color: #f1f5f9; }}
  html[data-theme="dark"] .advice .adv-trig {{ opacity: 0.95; }}
  /* ===== v19 ===== */
  .hl-pills {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; }}
  .hl-ics {{ margin-right: 5px; letter-spacing: 1px; font-size: 0.78rem; }}
  .hl-legend {{ display: flex; flex-wrap: wrap; gap: 4px 12px; margin-top: 8px; font-size: 0.74rem; color: var(--muted); }}
  .hl-legend b {{ margin-right: 3px; }}
  .dist-axis {{ display: grid; grid-template-columns: 5.2em minmax(0, 1fr) 3.6em; gap: 8px; margin-top: 6px; padding: 0 4px; font-size: 0.68rem; color: var(--muted); }}
  .dist-ticks {{ display: flex; justify-content: space-between; border-top: 1px solid var(--border); padding-top: 2px; }}
  .dist-ticks i {{ font-style: normal; }}
  .dist-sum {{ flex-wrap: wrap; row-gap: 2px; }}
  .dh-prev {{ display: none; }}
  .dist-panel:not([open]) .dh-open {{ display: none; }}
  .dist-panel:not([open]) .dh-prev {{ display: inline; }}
  .dist-panel:not([open]) .dist-axis {{ display: none; }}
  @media (min-width: 1024px) {{ .dist-axis {{ grid-template-columns: 4.6em minmax(0, 1fr) 3.3em; }} }}
  .empty-why {{ font-size: 0.72rem; font-weight: 600; }}
  .filter-btn:disabled, .filter-btn.is-empty {{ background: transparent; color: var(--muted); }}
  .reset-btn {{ display: block; margin: 10px auto 0; min-height: 40px; padding: 0 18px; border-radius: 999px; border: 1px solid var(--border); background: var(--card); color: #1d4ed8; font: inherit; font-weight: 700; cursor: pointer; }}
  .float-nav {{ position: fixed; right: 12px; bottom: 14px; z-index: 50; display: flex; flex-direction: column; gap: 6px; align-items: flex-end; }}
  .float-nav[hidden] {{ display: none; }}
  .fn-btn {{ min-height: 40px; padding: 0 14px; border-radius: 999px; border: 1px solid var(--border); background: var(--card); color: var(--text); font: inherit; font-size: 0.8rem; font-weight: 700; box-shadow: 0 2px 10px rgba(15,23,42,0.18); cursor: pointer; }}
  .fn-back {{ background: #0f172a; color: #fff; border-color: #0f172a; }}
  .fn-back[hidden] {{ display: none; }}
  .mobile-list[data-sorted="1"] .rank {{ opacity: 0.55; }}
  .mobile-list[data-sorted="1"] .rank::before {{ content: "原"; font-size: 0.55em; margin-right: 1px; }}
  .sl-trig {{ flex-basis: 100%; color: var(--muted); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
  .c-toggle {{ margin-left: auto; min-height: 32px; border: 1px solid var(--border); background: transparent; color: #1d4ed8; border-radius: 999px; padding: 0 12px; font: inherit; font-size: 0.76rem; font-weight: 700; cursor: pointer; }}
  .mobile-list.compact .stock-card:not(.c-open) .advice, .mobile-list.compact .stock-card:not(.c-open) .kv {{ display: none; }}
  .mobile-list.compact .stock-card.c-open .advice {{ display: block; }}
  .mobile-list.compact .stock-card.c-open .kv {{ display: grid; }}
  .mobile-list.compact .stock-card .more-details {{ display: none; }}
  .mobile-list.compact .stock-card.c-open .sl-trig {{ display: none; }}
  /* 色彩語意：琥珀＝減碼警示；總經與隔日操作改用藍灰；紫＝營收新高；爆量＝青 */
  .macro-panel {{ background: #f1f5f9; border-color: #cbd5e1; border-left-color: #475569; }}
  .macro-panel .macro-title {{ color: #1e293b; }} .macro-panel .macro-sub {{ color: #475569; }}
  .macro-card {{ border-color: #cbd5e1; }}
  .macro-card.urgent {{ border-color: #93c5fd; background: #eff6ff; }}
  .macro-card.urgent .macro-countdown {{ background: #1d4ed8; }}
  .macro-impact {{ color: #334155; }}
  .dim-fund {{ border-left-color: #64748b; }} .dim-fund .dim-label {{ background: #f1f5f9; color: #334155; }}
  .news-tag.us {{ background: #e0f2fe; color: #0369a1; }}
  header .meta-chip.chip-next {{ background: rgba(125, 211, 252, 0.16); border-color: rgba(125, 211, 252, 0.5); color: #bae6fd; }}
  html[data-theme="dark"] .macro-panel {{ background: #131c2e; border-color: #28364f; border-left-color: #64748b; }}
  html[data-theme="dark"] .macro-panel .macro-title {{ color: #e2e8f0; }} html[data-theme="dark"] .macro-panel .macro-sub {{ color: #94a3b8; }}
  html[data-theme="dark"] .macro-card {{ border-color: #28364f; }}
  html[data-theme="dark"] .macro-card.urgent {{ box-shadow: inset 3px 0 0 #60a5fa; }}
  html[data-theme="dark"] .macro-impact {{ color: #cbd5e1; }}
  html[data-theme="dark"] .news-tag.us {{ background: rgba(56,189,248,0.16); color: #7dd3fc; }}
  html[data-theme="dark"] .fn-btn {{ background: var(--card); color: var(--text); }}
  html[data-theme="dark"] .fn-back {{ background: #e8eef9; color: #0b1220; }}
  /* 閱讀性與觸控 */
  .k-hint, .sc-sub, .sc-code, .inst-split, .news-meta, .hl-legend {{ font-size: 0.78rem; }}
  .news-old {{ color: #b45309; }}
  html[data-theme="dark"] .news-old {{ color: #e0b25a; }}
  footer {{ color: var(--muted); }}
  @media (pointer: coarse), (max-width: 640px) {{
    .hl-name {{ min-height: 40px; }}
    .filter-btn, .vt-btn, .search-box input, .sort-box select {{ min-height: 44px; height: 44px; }}
    .more-summary {{ min-height: 44px; }}
    .dist-row {{ min-height: 40px; }}
    .c-toggle {{ min-height: 40px; }}
  }}
  /* ===== v20 ===== */
  :root {{ --muted: #475569; }}
  .dist-cols {{ display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px 22px; }}
  @media (min-width: 640px) {{ .dist-cols {{ grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }} }}
  .dist-list {{ columns: auto !important; }}
  .dist-col .dist-axis {{ margin-top: 6px; }}
  .dist-axis {{ grid-template-columns: 4.6em minmax(0, 1fr) 3.5em; }}
  .dist-row {{ grid-template-columns: 4.6em minmax(0, 1fr) 3.5em; }}
  .rank-note {{ flex-basis: 100%; font-size: 0.76rem; color: var(--muted); }}
  .rank-note[hidden] {{ display: none; }}
  .ma-px {{ margin-left: 3px; font-weight: 700; font-variant-numeric: tabular-nums; }}
  .sp-meta {{ display: flex; flex-direction: column; gap: 1px; min-width: 0; }}
  .sp-leg {{ font-size: 0.7rem; color: var(--muted); line-height: 1.35; }}
  .sl-trig {{ display: block; -webkit-line-clamp: unset; overflow: visible; font-size: 0.8rem; line-height: 1.5; }}
  .rel-time.stale {{ color: #fcd34d; font-weight: 700; }}
  .float-nav {{ transition: opacity .2s; right: 10px; bottom: 12px; }}
  .float-nav.scrolling {{ opacity: 0; pointer-events: none; }}
  .fn-btn {{ opacity: 0.94; }}
  body {{ padding-bottom: 72px; }}
  header .verdict {{ font-size: 0.94rem; }}
  @media (max-width: 640px) {{
    header .verdict {{ font-size: 0.9rem; padding-right: 0; }}
    header .meta-chip {{ font-size: 0.68rem; padding: 2px 8px; }}
    .sp-row {{ flex-wrap: wrap; }}
  }}
  .k-hint, .sc-sub, .sc-code, .inst-split, .news-meta, .hl-legend, .kpi-sub, .sp-leg {{ color: var(--muted); }}
  .news-meta, .kpi-sub {{ font-size: 0.8rem; }}
  html[data-theme="dark"] {{ --muted: #9aa8bf; }}
  @media (pointer: coarse), (max-width: 640px) {{
    .hl-name, .fn-btn, .c-toggle, .reset-btn, .news-toggle, .vt-btn, .filter-btn, .dist-row, .more-summary, .theme-toggle {{ min-height: 44px; }}
    .dist-row {{ min-height: 44px; }}
    .vt-btn {{ height: 44px; }}
  }}
  .mobile-list.measure-closed.compact .stock-card.c-open .kv, .mobile-list.measure-closed.compact .stock-card.c-open .advice {{ display: none !important; }}
  .mobile-list.measure-closed.compact .stock-card.c-open .sl-trig {{ display: block !important; }}
  /* ===== v21：去重與精簡 ===== */
  header .meta-line {{ margin: 6px 0 0; font-size: 0.76rem; color: #cbd5e1; line-height: 1.6; }}
  header .meta-line .next-op {{ color: #bae6fd; }}
  header .meta-line .rel-time.stale {{ color: #fcd34d; }}
  .top-left {{ display: flex; flex-direction: column; gap: 8px; min-width: 0; }}
  .kpi-strip {{ margin: 0; font-size: 0.86rem; color: var(--text); }}
  .kpi-strip b {{ font-size: 1.02rem; }}
  .kpi-def {{ display: block; font-size: 0.74rem; color: var(--muted); margin-top: 1px; }}
  .list-legend {{ margin: 2px 0 8px; font-size: 0.76rem; color: var(--muted); }}
  .filter-btn[hidden] {{ display: none; }}
  .news-fold {{ margin: 14px 0 0; }}
  .news-fold > summary {{ list-style: none; display: flex; align-items: baseline; gap: 8px; cursor: pointer; min-height: 40px; }}
  .news-fold > summary::-webkit-details-marker {{ display: none; }}
  .news-fold > summary .chevron-sm {{ margin-left: auto; color: var(--muted); }}
  .news-fold[open] > summary .chevron-sm {{ transform: rotate(180deg); }}
  .news-panel .news-list {{ margin-top: 6px; }}
  .advice .adv-trig {{ display: inline; margin: 0 0 0 6px; font-size: inherit; opacity: 1; }}
  .advice .adv-trig::before {{ content: none; }}
  .kv-more {{ margin: 0 0 10px; }}
  .advice .tg {{ white-space: nowrap; }}

  /* 精簡模式：一檔一行（股名、收盤漲跌、徽章、觸發、法人、距月線、營收年增） */
  .mobile-list.compact {{ display: flex; flex-direction: column; gap: 6px; }}
  .mobile-list.compact .stock-card {{ flex-direction: row; flex-wrap: wrap; align-items: center; gap: 4px 14px; padding: 8px 12px; margin: 0; transform: none; min-height: 0; }}
  .mobile-list.compact .sc-header {{ flex: 0 0 min(100%, 330px); margin: 0; padding: 0; border: 0; }}
  .mobile-list.compact .sig-row {{ flex: 0 0 auto; margin: 0; }}
  .mobile-list.compact .sc-line {{ flex: 1 1 340px; min-width: 0; display: flex; flex-wrap: wrap; align-items: center; gap: 2px 14px; font-size: 0.8rem; }}
  .mobile-list.compact .sl-trig {{ flex: 1 1 260px; min-width: 0; order: -1; white-space: normal; }}
  @media (min-width: 1100px) {{
    .mobile-list.compact .sl-trig {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; display: block; }}
  }}
  .mobile-list.compact .sl-i {{ white-space: nowrap; }}
  .mobile-list.compact .stock-card .kv {{ display: none !important; }}
  .mobile-list.compact .stock-card:not(.c-open) .advice {{ display: none; }}
  .mobile-list.compact .stock-card.c-open .advice {{ display: block; flex: 1 0 100%; }}
  .mobile-list.compact .stock-card.c-open .more-details {{ display: block; flex: 1 0 100%; margin: 0; }}
  .mobile-list.compact .stock-card .more-summary {{ display: none; }}
  .mobile-list.compact .stock-card.c-open .kv.kv-more {{ display: grid !important; }}
  .mobile-list.compact .stock-card.c-open .sl-trig {{ white-space: normal; overflow: visible; }}
  .mobile-list.compact .vol-surge-badge, .mobile-list.compact .vol-up-badge {{ display: none; }}
  /* ===== v22 ===== */
  .top-grid {{ display: block; }}
  .kpi-strip {{ display: flex; flex-wrap: wrap; justify-content: space-between; gap: 2px 18px; }}
  .kpi-ext {{ font-weight: 700; color: var(--text); }}
  .hl-rows {{ display: flex; flex-direction: column; gap: 6px; margin-top: 4px; }}
  .hl-row {{ display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; font-size: 0.86rem; }}
  .hl-gt {{ font-weight: 800; }}
  .hl-g-trim .hl-gt {{ color: #b45309; }} .hl-g-down .hl-gt {{ color: var(--down); }} .hl-g-up .hl-gt {{ color: var(--up); }} .hl-g-vol .hl-gt {{ color: #0e7490; }}
  .hl-item {{ display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
  .hl-item .hl-name {{ min-height: 30px; padding: 2px 11px; }}
  .hl-pc {{ font-weight: 700; font-variant-numeric: tabular-nums; }}
  .hl-pc.up {{ color: var(--up); }} .hl-pc.down {{ color: var(--down); }}
  .hl-why {{ color: var(--muted); font-size: 0.8rem; }}
  .hl-note {{ margin: 8px 0 0; font-size: 0.82rem; color: var(--muted); }}
  .hl-link {{ border: 0; background: none; padding: 0; font: inherit; font-weight: 700; color: #1d4ed8; cursor: pointer; text-decoration: underline; min-height: 24px; }}
  html[data-theme="dark"] .hl-link {{ color: #93c5fd; }}
  html[data-theme="dark"] .hl-g-trim .hl-gt {{ color: #ecd08f; }} html[data-theme="dark"] .hl-g-vol .hl-gt {{ color: #a5f3fc; }}
  .hl-none {{ margin: 4px 0 0; }}
  @media (pointer: coarse), (max-width: 640px) {{ .hl-link {{ min-height: 44px; }} .hl-item .hl-name {{ min-height: 40px; }} }}
  /* ===== v23 視覺設計：墨藍＋紙感底，單一強調色，層次陰影 ===== */
  :root {{
    --bg: #eef1f7; --card: #ffffff; --primary: #0b1226; --accent: #3b5bdb;
    --up: #d92d3a; --down: #0f9d58; --border: #e1e7f0; --text: #1b2437; --muted: #4a5873;
    --ring: rgba(59, 91, 219, 0.28);
    --shadow-sm: 0 1px 2px rgba(16, 24, 40, 0.05);
    --shadow-md: 0 1px 2px rgba(16, 24, 40, 0.04), 0 10px 24px -12px rgba(16, 24, 40, 0.16);
    --r: 16px;
  }}
  body {{
    background: radial-gradient(1200px 380px at 50% -120px, #dfe6f6 0%, rgba(223, 230, 246, 0) 70%), var(--bg);
    background-repeat: no-repeat; font-variant-numeric: tabular-nums; -webkit-font-smoothing: antialiased;
    letter-spacing: 0.005em;
  }}
  header {{
    border-radius: 20px; position: relative; overflow: hidden; border: 1px solid rgba(255, 255, 255, 0.08);
    background: radial-gradient(520px 220px at 12% -30%, rgba(99, 131, 255, 0.45), rgba(99, 131, 255, 0) 70%),
                radial-gradient(420px 200px at 100% 120%, rgba(56, 189, 248, 0.22), rgba(56, 189, 248, 0) 70%),
                linear-gradient(135deg, #0a1128 0%, #15235a 100%);
    box-shadow: 0 18px 36px -18px rgba(10, 17, 40, 0.6), 0 2px 6px rgba(10, 17, 40, 0.18);
  }}
  header h1 {{ letter-spacing: 0.02em; text-shadow: 0 1px 12px rgba(120, 150, 255, 0.35); }}
  header .brand-en {{ color: #93b4ff; }}
  header .verdict {{ font-weight: 800; letter-spacing: 0.01em; }}
  header .meta-line {{ color: #b8c4e0; }}
  .stat-card, .news-panel, .macro-panel, .macro-details, .stock-card, .dist-panel {{
    border-radius: var(--r); border: 1px solid var(--border); box-shadow: var(--shadow-md);
  }}
  .stat-card .k, .hl-card .k {{ font-size: 0.74rem; font-weight: 800; letter-spacing: 0.08em; color: var(--muted); text-transform: none; }}
  .hl-card {{ background: linear-gradient(180deg, #ffffff, #f8faff); }}
  .kpi-strip {{ padding: 2px 4px; }}
  .kpi-strip b {{ color: var(--primary); }}
  .stock-card {{ transition: box-shadow .2s, transform .2s, border-color .2s; border-left-width: 4px; }}
  @media (hover: hover) {{ .stock-card:hover {{ box-shadow: 0 1px 2px rgba(16,24,40,0.05), 0 16px 32px -14px rgba(16,24,40,0.24); border-color: #cdd7e8; }} }}
  .stock-card.act-buy {{ border-left-color: #3b5bdb; }}
  .stock-card.act-trim {{ border-left-color: #e08a00; }}
  .stock-card.act-watch {{ border-left-color: #b6c1d4; }}
  h3.sc-name {{ font-size: 1.08rem; font-weight: 800; letter-spacing: 0.01em; color: var(--primary); }}
  .sc-price {{ font-size: 1.32rem; font-weight: 800; letter-spacing: -0.01em; }}
  .sc-chg {{ font-weight: 700; }}
  .badge {{ border-radius: 999px; padding: 3px 11px; font-weight: 700; letter-spacing: 0.02em; box-shadow: var(--shadow-sm); }}
  .badge-buy {{ background: linear-gradient(135deg, #3b5bdb, #2f46b8); border-color: #2f46b8; }}
  .badge-trim {{ background: linear-gradient(135deg, #f0a020, #d97706); border-color: #d97706; }}
  .badge-watch {{ background: #f3f5fa; color: #3d4b66; border-color: #d3dbea; box-shadow: none; }}
  .advice {{ border-radius: 12px; background: #f5f7fc; border: 1px solid #e6ebf5; }}
  .act-trim .advice {{ background: #fff9ef; border-color: #f6e2bb; }}
  .act-buy .advice {{ background: #f3f6ff; border-color: #dbe3fb; }}
  .ma-chip {{ border-radius: 999px; }}
  .more-summary {{ border-radius: 12px; }}
  /* 工具列與控制項 */
  .filter-btn {{ border-radius: 999px; border: 1px solid #d6deec; background: #fff; box-shadow: var(--shadow-sm); font-weight: 700; transition: background-color .15s, box-shadow .15s, transform .15s; }}
  @media (hover: hover) {{ .filter-btn:not(:disabled):not(.active):hover {{ background: #f3f6fd; box-shadow: 0 2px 8px -2px rgba(59,91,219,0.3); }} }}
  .filter-btn.active, .filter-btn[aria-pressed="true"] {{ background: linear-gradient(135deg, #0f1b3d, #1d2f6b); border-color: #0f1b3d; color: #fff; box-shadow: 0 4px 12px -4px rgba(15,27,61,0.55); }}
  .search-box input, .sort-box select {{ border-radius: 12px; border-color: #d6deec; box-shadow: var(--shadow-sm); transition: box-shadow .15s, border-color .15s; }}
  .search-box input:focus, .sort-box select:focus {{ outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px var(--ring); }}
  .view-toggle {{ border-radius: 12px; box-shadow: var(--shadow-sm); border-color: #d6deec; }}
  .vt-btn.active, .vt-btn[aria-pressed="true"] {{ background: linear-gradient(135deg, #0f1b3d, #1d2f6b); }}
  .toolbar {{ backdrop-filter: blur(8px); }}
  :focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
  /* 今日重點 */
  .hl-name {{ border-radius: 999px; background: #eef2ff; border-color: #c7d2fe; color: #2f3fa3; font-weight: 800; box-shadow: var(--shadow-sm); }}
  .hl-g-trim .hl-gt {{ color: #b45309; }}
  /* 摺疊區塊 */
  .news-fold > summary, .macro-details > summary {{ border-radius: 12px; }}
  .macro-panel, .macro-details {{ background: linear-gradient(180deg, #f6f8fc, #eef2f9); }}
  .news-fold {{ background: #fff; padding: 0 16px; }}
  header .meta-line .next-op {{ white-space: nowrap; }}
  /* 新高徽章：紫色保留給好消息 */
  .rv-high {{ border-radius: 999px; letter-spacing: 0.03em; }}
  footer {{ color: var(--muted); }}

  /* 深色：近黑藍底、靛藍光暈、霓虹感降低 */
  html[data-theme="dark"] {{
    --bg: #080d1a; --card: #111a2e; --border: #1f2b45; --text: #d5deee; --muted: #9aa9c3; --primary: #eef3fc;
    --surface2: #17223a; --accent: #7c9bff; --ring: rgba(124, 155, 255, 0.35);
    --up: #ff7a7a; --down: #4fd68a;
    --shadow-md: 0 1px 2px rgba(0, 0, 0, 0.4), 0 14px 28px -14px rgba(0, 0, 0, 0.7);
  }}
  html[data-theme="dark"] body {{
    background: radial-gradient(1000px 360px at 50% -140px, #16224a 0%, rgba(22, 34, 74, 0) 70%), var(--bg);
    background-repeat: no-repeat;
  }}
  html[data-theme="dark"] header {{
    background: radial-gradient(520px 220px at 10% -30%, rgba(99, 131, 255, 0.34), rgba(99, 131, 255, 0) 70%),
                radial-gradient(420px 200px at 100% 120%, rgba(56, 189, 248, 0.14), rgba(56, 189, 248, 0) 70%),
                linear-gradient(135deg, #0d1530 0%, #16255a 100%);
    border: 1px solid #243457; box-shadow: 0 18px 36px -20px rgba(0, 0, 0, 0.8);
  }}
  html[data-theme="dark"] .hl-card {{ background: linear-gradient(180deg, #131d34, #101a2f); }}
  html[data-theme="dark"] .stock-card.act-buy {{ border-left-color: #6b8cff; }}
  html[data-theme="dark"] .stock-card.act-trim {{ border-left-color: #e0a030; }}
  html[data-theme="dark"] .stock-card.act-watch {{ border-left-color: #35445f; }}
  html[data-theme="dark"] .advice {{ background: #16213a; border-color: #243452; }}
  html[data-theme="dark"] .act-trim .advice {{ background: #231d14; border-color: #4a3a1c; }}
  html[data-theme="dark"] .act-buy .advice {{ background: #141f3f; border-color: #26407a; }}
  html[data-theme="dark"] .badge-buy {{ background: linear-gradient(135deg, #5b7cf0, #3b5bdb); border-color: #4a6be8; }}
  html[data-theme="dark"] .badge-trim {{ background: linear-gradient(135deg, #e8a33a, #c77a0b); border-color: #c77a0b; color: #1c1405; }}
  html[data-theme="dark"] .filter-btn {{ background: #121b30; border-color: #263552; box-shadow: none; }}
  html[data-theme="dark"] .filter-btn:not(:disabled):not(.active):hover {{ background: #18243f; }}
  html[data-theme="dark"] .filter-btn.active, html[data-theme="dark"] .filter-btn[aria-pressed="true"],
  html[data-theme="dark"] .vt-btn.active, html[data-theme="dark"] .vt-btn[aria-pressed="true"] {{ background: linear-gradient(135deg, #e8eef9, #cdd9f0); color: #0b1220; border-color: #e8eef9; box-shadow: 0 4px 14px -6px rgba(180, 200, 255, 0.5); }}
  html[data-theme="dark"] .search-box input, html[data-theme="dark"] .sort-box select, html[data-theme="dark"] .view-toggle {{ background: #101829; border-color: #263552; box-shadow: none; }}
  html[data-theme="dark"] .hl-name {{ background: rgba(124, 155, 255, 0.14); border-color: rgba(124, 155, 255, 0.4); color: #c9d6ff; }}
  html[data-theme="dark"] .macro-panel, html[data-theme="dark"] .macro-details {{ background: linear-gradient(180deg, #121b30, #0f1729); }}
  html[data-theme="dark"] .news-fold {{ background: var(--card); }}
  html[data-theme="dark"] .toolbar {{ background: rgba(8, 13, 26, 0.82); }}
  html[data-theme="dark"] header .meta-line {{ color: #a9b8d8; }}
  /* ===== v24：簡要標題列、今日重點分組、要聞不收合 ===== */
  header {{ padding: 10px 16px; display: flex; align-items: center; gap: 12px; min-height: 0; }}
  header .brand {{ margin: 0; gap: 10px; }}
  header .brand svg {{ width: 36px; height: 36px; }}
  header h1 {{ font-size: 1.15rem; margin: 0; line-height: 1.2; }}
  header .hd-date {{ margin: 1px 0 0; font-size: 0.8rem; color: #c3d0ee; font-weight: 600; }}
  header .hd-upd {{ margin: 0 0 0 auto; font-size: 0.72rem; color: #9fb0d4; text-align: right; }}
  header .hd-upd .rel-time {{ display: inline; }}
  header .theme-toggle {{ position: static !important; margin: 0 0 0 4px !important; }}
  @media (max-width: 640px) {{
    header {{ padding: 10px 12px; gap: 8px; }}
    header .hd-upd {{ font-size: 0.68rem; }}
  }}
  .top-grid {{ margin-bottom: 12px; }}
  .hl-card {{ padding: 10px 14px 12px; }}
  .hl-groups {{ display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; margin-top: 6px; }}
  .hl-grp {{ border-left: 4px solid var(--g, #94a3b8); padding: 2px 0 2px 10px; background: var(--gbg, transparent); border-radius: 0 10px 10px 0; }}
  .hl-grp-buy {{ --g: #3b5bdb; --gbg: rgba(59, 91, 219, 0.06); }}
  .hl-grp-watch {{ --g: #94a3b8; --gbg: rgba(148, 163, 184, 0.10); }}
  .hl-grp-trim {{ --g: #e08a00; --gbg: rgba(224, 138, 0, 0.08); }}
  .hl-gh {{ display: flex; align-items: baseline; gap: 8px; margin: 2px 0 6px; }}
  .hl-gt {{ font-weight: 800; font-size: 0.9rem; color: var(--primary); }}
  .hl-gn {{ font-weight: 700; font-size: 0.82rem; color: var(--muted); }}
  .hl-grp-buy .hl-gt {{ color: #2f46b8; }} .hl-grp-trim .hl-gt {{ color: #b45309; }}
  .hl-gl {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .hl-chip {{ display: inline-flex; align-items: center; gap: 6px; min-height: 32px; padding: 3px 11px; border-radius: 999px; border: 1px solid var(--g, #cbd5e1); background: var(--card); color: var(--text); font: inherit; font-size: 0.82rem; cursor: pointer; transition: box-shadow .15s, background-color .15s; }}
  .hl-chip:hover {{ box-shadow: 0 2px 8px -2px rgba(15, 27, 61, 0.3); }}
  .hl-cn {{ font-weight: 800; color: var(--primary); }}
  .hl-cc {{ font-size: 0.72rem; color: var(--muted); }}
  .hl-chip .hl-pc {{ font-weight: 700; }}
  .hl-empty {{ font-size: 0.82rem; color: var(--muted); }}
  @media (min-width: 900px) {{ .hl-groups {{ gap: 8px; }} }}
  @media (pointer: coarse), (max-width: 640px) {{ .hl-chip {{ min-height: 40px; }} header .hd-date {{ white-space: nowrap; font-size: 0.74rem; }} header .hd-upd {{ max-width: 7.5em; }} }}
  html[data-theme="dark"] .hl-grp-buy {{ --g: #6b8cff; --gbg: rgba(107, 140, 255, 0.10); }}
  html[data-theme="dark"] .hl-grp-trim {{ --g: #e0a030; --gbg: rgba(224, 160, 48, 0.10); }}
  html[data-theme="dark"] .hl-grp-watch {{ --g: #4a5a78; --gbg: rgba(148, 163, 184, 0.06); }}
  html[data-theme="dark"] .hl-grp-buy .hl-gt {{ color: #a9bcff; }} html[data-theme="dark"] .hl-grp-trim .hl-gt {{ color: #ecd08f; }}
  html[data-theme="dark"] .hl-chip {{ background: #101829; }}
  .news-panel {{ margin-top: 12px; }}
</style>
</head>
<body>
<a class="skip-link" href="#mobileList">跳到持股清單</a>
<div class="container">
  <header>
    <div class="brand">
      {LOGO_SVG_INLINE}
      <div class="brand-text">
        <h1>持股日報</h1>
        <p class="hd-date">行情 {_md_wd(md)}收盤</p>
      </div>
    </div>
    <p class="hd-upd">更新 {generated_at[5:16]}<span class="rel-time" data-ts="{generated_iso}"></span></p>
    <button type="button" class="theme-toggle" id="themeToggle" aria-label="切換深色／淺色模式" aria-pressed="false" title="切換深色／淺色模式">
      <svg class="ico-moon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>
      <svg class="ico-sun" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>
    </button>
  </header>

  <main id="main">
  {stale_html}

  <!-- 先看持股結論（KPI、今日重點、漲跌分布），再看大盤要聞與總經，最後逐檔 -->
  <div class="top-grid">
    <div class="top-left">
      <div class="stat-card hl-card">
        <h2 class="k" id="sumH">今日重點</h2>
        {alert_banner_html}
      </div>
    </div>
  </div>

  {macro_html}

  {news_panel_html}

  <section class="toolbar" aria-label="篩選、搜尋與排序">
    <div class="filter-bar" role="group" aria-label="依操作建議篩選">
      {filter_btns_html}
    </div>
    <div class="tool-row">
      <label class="search-box"><span class="sr-only">搜尋股名、代號或族群</span>
        <input type="search" id="stockSearch" placeholder="搜尋股名／代號／族群" autocomplete="off" enterkeyhint="search"></label>
      <label class="sort-box"><span class="sr-only">排序方式</span>
        <select id="sortSel">
          <option value="rank">排序：預設</option>
          <option value="pct-desc">漲幅 高→低</option>
          <option value="pct-asc">跌幅 大→小</option>
          <option value="vol-desc">量比 高→低</option>
          <option value="inst-desc">法人合計 買超→賣超</option>
          <option value="yoy-desc">營收年增 高→低</option>
          <option value="dist-desc">距月線 高→低</option>
        </select></label>
      <div class="view-toggle" role="group" aria-label="顯示模式">
        <button type="button" class="vt-btn active" data-view="card" aria-pressed="true">卡片</button>
        <button type="button" class="vt-btn" data-view="compact" aria-pressed="false">精簡</button>
      </div>
      <span class="result-count" id="resultCount" role="status" aria-live="polite">顯示 {len(rows)} / {len(rows)} 檔</span>
    </div>
  </section>

  <p class="list-legend">走勢圖：實線＝近 20 日收盤、虛線＝20 日均線，紅＝區間上漲、綠＝下跌（日期見圖旁）。觸發價超過單日漲跌幅 10% 者為長線條件。</p>
  <section class="mobile-list" id="mobileList" aria-labelledby="listH">
    <h2 class="sr-only" id="listH">持股清單</h2>
    {"".join(mobile_cards_html)}
  </section>
  <p class="empty-note" id="emptyNote" hidden>沒有符合目前篩選或搜尋條件的個股。<button type="button" class="reset-btn" id="resetAll">清除搜尋／重置篩選</button></p>
  <nav class="float-nav" id="floatNav" aria-label="快速導覽" hidden>
    <button type="button" id="backPos" class="fn-btn fn-back" hidden>↩ 回到原位置</button>
    <button type="button" id="goTool" class="fn-btn">↑ 篩選列</button>
    <button type="button" id="goTop" class="fn-btn">⇡ 頂部</button>
  </nav>
  </main>

  <footer>
    <div class="foot-brand">{LOGO_SVG_INLINE.replace('logo-bg', 'logo-bg2')}<span>持股日報</span></div>
    資料來源：Yahoo Finance 行情、證交所／櫃買中心三大法人、月營收（公開資訊觀測站為主，OpenAPI 補充）、Google News。<br>
    免責聲明：本頁面由自動化腳本產出，僅供個人投資追蹤參考，不構成買賣建議。
  </footer>
</div>

<script>
  let currentAction = 'all';
  let currentSector = 'all';
  let currentQuery = '';

  function applyCombinedFilters() {{
    const q = currentQuery.trim().toLowerCase();
    let shown = 0, total = 0;
    document.querySelectorAll('#mobileList > [data-action]').forEach(el => {{
      total++;
      const isSurge = el.getAttribute('data-vol-surge') === '1';
      const matchAction = (currentAction === 'all')
        || (currentAction === 'vol_surge' && isSurge)
        || (el.getAttribute('data-action') === currentAction);
      let matchSector = true;
      if (currentSector.startsWith('p:')) matchSector = el.getAttribute('data-sector') === currentSector.slice(2);
      else if (currentSector.startsWith('s:')) matchSector = el.getAttribute('data-sub') === currentSector.slice(2);
      const hay = (el.dataset.name + ' ' + el.dataset.code + ' ' + el.dataset.sub + ' ' + el.dataset.sector).toLowerCase();
      const matchQuery = !q || hay.indexOf(q) !== -1;
      const ok = matchAction && matchSector && matchQuery;
      el.style.display = ok ? '' : 'none';
      if (ok) shown++;
    }});
    const rc = document.getElementById('resultCount');
    if (rc) rc.textContent = '顯示 ' + shown + ' / ' + total + ' 檔';
    const en = document.getElementById('emptyNote');
    if (en) en.hidden = shown > 0;
    if (window.layoutCards) window.layoutCards();
  }}

  function setActiveFilter(key) {{
    document.querySelectorAll('.filter-btn').forEach(b => {{
      const on = b.getAttribute('data-fkey') === key;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    }});
  }}

  // 展開卡片只延伸自己那一欄：展開的卡片以負 margin 不撐高所在列（其餘欄位列高與對齊不變），
  // 同欄下方的卡片整體往下位移多出的高度。單欄（手機）時不處理。
  (function () {{
    const list = document.getElementById('mobileList');
    if (!list) return;
    const getCards = () => Array.from(list.querySelectorAll(':scope > .stock-card'));
    const isOpen = c => !!c.querySelector('.more-details[open]') || c.classList.contains('c-open');
    window.layoutCards = function () {{
      list.classList.remove('measure-closed');
      const cards = getCards();
      cards.forEach(c => {{ c.style.marginBottom = ''; c.style.transform = ''; c.style.alignSelf = ''; c.style.minHeight = '';
        const dd = c.querySelector('.more-details'); if (dd) dd.style.marginTop = ''; }});
      list.style.paddingBottom = '';
      if (list.classList.contains('compact')) return;
      const nCols = getComputedStyle(list).gridTemplateColumns.split(' ').filter(Boolean).length;
      if (nCols < 2) return;
      const vis = cards.filter(c => c.style.display !== 'none');
      if (!vis.some(isOpen)) return;
      const rows = [];
      vis.forEach((c, i) => {{ (rows[Math.floor(i / nCols)] = rows[Math.floor(i / nCols)] || []).push(c); }});
      // 1) 以「全部收合」的狀態量測每列高度，展開後其他欄位維持這個高度、不跟著縮小
      list.classList.add('measure-closed');
      const rowH = rows.map(r => Math.max.apply(null, r.map(c => c.getBoundingClientRect().height)));
      // 收合時「詳細分析」列在卡片中的位置（貼底）；展開後維持同一位置，只往下延伸
      const sumTop = new Map();
      vis.forEach(c => {{ const m = c.querySelector('.more-summary'); if (isOpen(c) && m && m.offsetParent) sumTop.set(c, m.getBoundingClientRect().top - c.getBoundingClientRect().top); }});
      list.classList.remove('measure-closed');
      rows.forEach((r, ri) => r.forEach(c => {{
        if (isOpen(c)) {{
          c.style.alignSelf = 'start';
          const dd = c.querySelector('.more-details'), sm = c.querySelector('.more-summary');
          if (dd && sm && sumTop.has(c)) {{
            dd.style.marginTop = '0px';
            const top0 = sm.getBoundingClientRect().top - c.getBoundingClientRect().top;
            dd.style.marginTop = Math.max(0, sumTop.get(c) - top0) + 'px';
          }}
        }} else c.style.minHeight = rowH[ri] + 'px';
      }}));
      // 2) 展開卡片超出列高的部分以負 margin 吸收（不撐高所在列），同欄下方卡片整體下移
      const shift = new Array(nCols).fill(0);
      rows.forEach((r, ri) => r.forEach((c, ci) => {{
        if (shift[ci]) c.style.transform = 'translateY(' + shift[ci] + 'px)';
        if (isOpen(c)) {{
          const extra = Math.max(0, c.getBoundingClientRect().height - rowH[ri]);
          c.style.marginBottom = '-' + extra + 'px';
          shift[ci] += extra;
        }}
      }}));
      const pad = Math.max.apply(null, shift);
      if (pad > 0) list.style.paddingBottom = pad + 'px';
    }};
    window.layoutCards();
    // 點擊時同步完成「切換展開＋重排」，避免瀏覽器先畫出一幀未重排的畫面（旁邊卡片閃動）
    list.addEventListener('click', e => {{
      const sum = e.target.closest && e.target.closest('summary.more-summary');
      if (!sum || !list.contains(sum)) return;
      e.preventDefault();
      const det = sum.parentElement;
      det.open = !det.open;
      window.layoutCards();
    }});
    list.addEventListener('toggle', () => window.layoutCards(), true);
    window.addEventListener('load', () => window.layoutCards());
    let t = null;
    window.addEventListener('resize', () => {{ clearTimeout(t); t = setTimeout(() => window.layoutCards(), 100); }});
  }})();

  function filterByAction(type, btn) {{
    if (btn && btn.disabled) return;
    currentAction = type;
    setActiveFilter(type);
    applyCombinedFilters();
  }}

  function jumpToStock(ticker) {{
    // 重設篩選，找到目前畫面上可見（手機卡片或電腦表格）的那一檔
    currentAction = 'all'; currentSector = 'all'; currentQuery = '';
    const si = document.getElementById('stockSearch'); if (si) si.value = '';
    setActiveFilter('all');
    document.querySelectorAll('[data-filter]').forEach(b => b.classList.remove('active'));
    applyCombinedFilters();
    const target = Array.from(document.querySelectorAll('[data-ticker="' + ticker + '"]'))
      .find(el => el.offsetParent !== null);
    if (!target) return;
    window.__backY = window.__backY == null ? window.scrollY : window.__backY;
    const bb = document.getElementById('backPos'); if (bb) bb.hidden = false;
    const lst = document.getElementById('mobileList');
    if (lst && lst.classList.contains('compact') && !target.classList.contains('c-open')) {{
      const tg = target.querySelector('.c-toggle'); if (tg) tg.click();
    }}
    const tb = document.querySelector('.toolbar');
    const sticky = tb && getComputedStyle(tb).position === 'sticky';
    target.style.scrollMarginTop = (sticky ? tb.getBoundingClientRect().height + 8 : 12) + 'px';
    if (window.layoutCards) window.layoutCards();
    target.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
    target.classList.remove('flash'); void target.offsetWidth; target.classList.add('flash');
  }}

  (function showRelativeTime() {{
    const el = document.querySelector('.rel-time');
    if (!el) return;
    const ts = Date.parse(el.dataset.ts);
    if (isNaN(ts)) return;
    function upd() {{
      const mins = Math.round((Date.now() - ts) / 60000);
      let txt;
      if (mins < 1) txt = '剛剛';
      else if (mins < 60) txt = mins + ' 分鐘前';
      else if (mins < 60 * 48) txt = Math.round(mins / 60) + ' 小時前';
      else txt = Math.round(mins / 1440) + ' 天前';
      el.textContent = '・' + txt;
      el.classList.toggle('stale', mins > 60 * 20);
    }}
    upd();
    setInterval(upd, 30000);
    document.addEventListener('visibilitychange', () => {{ if (!document.hidden) upd(); }});
  }})();

  function filterBySector(sector, btn) {{
    if (currentSector === sector) {{
      currentSector = 'all';
      btn.classList.remove('active');
    }} else {{
      currentSector = sector;
      document.querySelectorAll('[data-filter]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
    }}
    applyCombinedFilters();
    const bar = document.querySelector('.filter-bar');
    if (bar && currentSector !== 'all') bar.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
  }}

  // 搜尋、排序、精簡／卡片模式、要聞展開、漲跌分布（窄螢幕預設收合）
  (function () {{
    const list = document.getElementById('mobileList');
    const search = document.getElementById('stockSearch');
    if (search) search.addEventListener('input', () => {{ currentQuery = search.value; applyCombinedFilters(); }});

    const sortSel = document.getElementById('sortSel');
    const keyOf = {{
      'rank': c => +c.dataset.rank,
      'pct-desc': c => -parseFloat(c.dataset.pct),
      'pct-asc': c => parseFloat(c.dataset.pct),
      'vol-desc': c => -parseFloat(c.dataset.vol),
      'inst-desc': c => -parseFloat(c.dataset.inst),
      'yoy-desc': c => -parseFloat(c.dataset.yoy),
      'dist-desc': c => -parseFloat(c.dataset.dist20),
    }};
    if (sortSel && list) sortSel.addEventListener('change', () => {{
      const f = keyOf[sortSel.value] || keyOf['rank'];
      const cards = Array.from(list.querySelectorAll(':scope > .stock-card'));
      cards.sort((a, b) => (f(a) - f(b)) || (+a.dataset.rank - +b.dataset.rank));
      cards.forEach(c => list.appendChild(c));
      list.dataset.sorted = sortSel.value === 'rank' ? '0' : '1';
      const rn = document.getElementById('rankNote'); if (rn) rn.hidden = sortSel.value === 'rank';
      if (window.layoutCards) window.layoutCards();
    }});
    window.resetAll = function () {{
      currentAction = 'all'; currentSector = 'all'; currentQuery = '';
      if (search) search.value = '';
      setActiveFilter('all');
      document.querySelectorAll('[data-filter]').forEach(b => b.classList.remove('active'));
      applyCombinedFilters();
    }};
    const ra = document.getElementById('resetAll'); if (ra) ra.addEventListener('click', window.resetAll);
    // 精簡模式：點「看建議」展開該檔的建議與觸發條件
    if (list) list.addEventListener('click', e => {{
      const t = e.target.closest && e.target.closest('.c-toggle');
      if (!t) return;
      const card = t.closest('.stock-card');
      const on = card.classList.toggle('c-open');
      const md = card.querySelector('.more-details'); if (md) md.open = on;
      t.setAttribute('aria-expanded', on ? 'true' : 'false');
      t.textContent = on ? '收合 ▴' : '看建議 ▾';
      if (window.layoutCards) window.layoutCards();
    }});
    // 快速導覽
    const fn = document.getElementById('floatNav');
    const tool = document.querySelector('.toolbar');
    if (fn) {{
      let idle = null;
      const upd = () => {{
        fn.hidden = window.scrollY < 500;
        fn.classList.add('scrolling');
        clearTimeout(idle); idle = setTimeout(() => fn.classList.remove('scrolling'), 700);
      }};
      window.addEventListener('scroll', upd, {{ passive: true }}); upd();
      document.getElementById('goTop').addEventListener('click', () => window.scrollTo({{ top: 0, behavior: 'smooth' }}));
      document.getElementById('goTool').addEventListener('click', () => {{ if (tool) tool.scrollIntoView({{ behavior: 'smooth', block: 'start' }}); }});
      document.getElementById('backPos').addEventListener('click', e => {{
        if (window.__backY != null) window.scrollTo({{ top: window.__backY, behavior: 'smooth' }});
        window.__backY = null; e.currentTarget.hidden = true;
      }});
    }}

    window.setView = function (v) {{
      if (!list) return;
      list.classList.toggle('compact', v === 'compact');
      document.querySelectorAll('.vt-btn').forEach(b => {{
        const on = b.getAttribute('data-view') === v;
        b.classList.toggle('active', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      }});
      try {{ localStorage.setItem('view', v); }} catch (e) {{}}
      if (window.layoutCards) window.layoutCards();
    }};
    document.querySelectorAll('.vt-btn').forEach(b => b.addEventListener('click', () => window.setView(b.getAttribute('data-view'))));
    let v0 = 'card';
    try {{ v0 = localStorage.getItem('view') === 'compact' ? 'compact' : 'card'; }} catch (e) {{}}
    if (v0 === 'compact') window.setView('compact');

    const nt = document.getElementById('newsToggle');
    if (nt) nt.addEventListener('click', () => {{
      const open = nt.getAttribute('aria-expanded') !== 'true';
      nt.setAttribute('aria-expanded', open ? 'true' : 'false');
      nt.textContent = open ? nt.dataset.less : nt.dataset.more;
      document.querySelectorAll('.news-extra').forEach(li => {{ li.hidden = !open; }});
    }});

    const dp = document.querySelector('.dist-panel');
    if (dp && window.innerWidth < 640) dp.open = false;
  }})();

  (function () {{
    var btn = document.getElementById("themeToggle");
    if (!btn) return;
    var root = document.documentElement;
    var meta = document.querySelector('meta[name="theme-color"]');
    function apply(t) {{
      root.setAttribute("data-theme", t);
      if (meta) meta.setAttribute("content", t === "dark" ? "#0b1220" : "#0f172a");
      var lab = btn.querySelector(".theme-label");
      if (lab) lab.textContent = t === "dark" ? "淺色" : "深色";
      btn.setAttribute("aria-pressed", t === "dark" ? "true" : "false");
    }}
    apply(root.getAttribute("data-theme") || "light");
    btn.addEventListener("click", function () {{
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      apply(next);
      try {{ localStorage.setItem("theme", next); }} catch (e) {{}}
    }});
    if (window.matchMedia) {{
      var mq = window.matchMedia("(prefers-color-scheme: dark)");
      var onChange = function (e) {{
        var saved = null;
        try {{ saved = localStorage.getItem("theme"); }} catch (err) {{}}
        if (!saved) apply(e.matches ? "dark" : "light");
      }};
      if (mq.addEventListener) mq.addEventListener("change", onChange);
    }}
  }})();
</script>
</body>
</html>
"""


def main() -> None:
    now_tw = datetime.now(TZ_TW)
    generated_at = now_tw.strftime("%Y-%m-%d %H:%M:%S")
    news_cache = load_news_cache()

    preloaded_dfs: dict[str, pd.DataFrame] = {}
    candidate_dates: list[str] = []
    for item in PORTFOLIO:
        df_i = download_latest_daily_df(item["ticker"])
        preloaded_dfs[item["ticker"]] = df_i
        if not df_i.empty:
            candidate_dates.append(df_i.index[-1].strftime("%Y-%m-%d"))
        time.sleep(0.1)

    if candidate_dates:
        from collections import Counter
        date_counts = Counter(candidate_dates)
        # 優先取出現次數最多的最新交易日，若平手則取較新日期
        latest_market_date = sorted(date_counts.items(), key=lambda x: (x[1], x[0]), reverse=True)[0][0]
    else:
        latest_market_date = now_tw.strftime("%Y-%m-%d")

    inst_flows = fetch_institutional_flows(latest_market_date)
    revenue_map = fetch_monthly_revenue()
    revenue_history = load_revenue_history()
    inst_date = next(iter(inst_flows.values()))["date"] if inst_flows else "尚未更新"

    results = []
    failed: list[str] = []
    for item in PORTFOLIO:
        stock_code = item["ticker"].split(".")[0]
        flow = inst_flows.get(stock_code)
        # 單一個股出錯（下市、代號錯誤、資料源暫時失效）時略過該檔，不讓整份報告停擺
        try:
            # 法人資料比行情日舊時，不把前一天的籌碼拿來下今日的操作判斷，只在法人列以淡色顯示供參考
            fresh_flow = flow if (flow and flow["date"] >= latest_market_date) else None
            metrics = fetch_stock_metrics(item, inst_flow=fresh_flow, preloaded_df=preloaded_dfs.get(item["ticker"]))
            metrics["inst_prev"] = flow if (flow and fresh_flow is None) else None
        except Exception as exc:
            print(f"[ERROR] {item['name']} ({item['ticker']}) 計算失敗，本次略過：{exc}")
            failed.append(f"{item['name']} ({item['ticker']})")
            continue
        metrics["inst_date"] = flow["date"] if flow else None
        metrics["inst_stale"] = False
        news_items = get_stock_news(item, cache=news_cache, now_str=generated_at)
        catalysts = extract_stock_catalysts(item, news_items)
        rev_info = revenue_map.get(stock_code)
        off_month = _ym_month(rev_info.get("ym", "")) if rev_info else None
        cand_months = {m for m in (off_month, (off_month % 12) + 1 if off_month else None) if m}
        if not cand_months:
            cand_months = {(datetime.now(TZ_TW).month - 2) % 12 + 1}
        rev_news = get_revenue_news(item, cand_months, news_cache, generated_at)
        news_pool = rev_news + [n for n in news_items if all(n["title"] != x["title"] for x in rev_news)]
        news_rev = parse_news_revenue(news_pool)
        rev_high, rev_high_month, rev_high_news = None, None, None
        if rev_info:
            n_high = update_revenue_history(revenue_history, stock_code, rev_info)
            # 新聞只採用「官方資料的下一個月」（官方彙總表尚未更新時）
            next_month = (off_month % 12) + 1 if off_month else None
            if not (news_rev and next_month and news_rev["month"] == next_month):
                news_rev = None
            if news_rev and news_rev.get("mom") is None:
                # 新聞沒寫月增：用「新聞金額 ÷ 官方上月營收」推算
                amt = news_amount_to_thousand(news_rev.get("amount"))
                if amt and rev_info.get("rev"):
                    est = (amt / rev_info["rev"] - 1) * 100
                    if -70 <= est <= 400:  # 差距過大多半是單位或月份對不上，寧可不顯示
                        news_rev["mom"] = round(est, 1)
                        news_rev["mom_est"] = True
            res = detect_revenue_high_ex(news_pool, news_rev["month"]) if news_rev else None
            if res:
                rev_high, rev_high_news = res[0], res[1]
                rev_high_month = news_rev["month"]
            else:
                res = detect_revenue_high_ex(news_pool, off_month)
                if res:
                    rev_high, rev_high_news = res[0], res[1]
                elif n_high:
                    rev_high = f"近 {n_high} 個月新高"
                rev_high_month = off_month if rev_high else None
        else:
            res = detect_revenue_high_ex(news_pool, news_rev["month"] if news_rev else None)
            if res:
                rev_high, rev_high_news = res[0], res[1]
            rev_high_month = news_rev["month"] if (rev_high and news_rev) else None
        # 月增為負代表低於上月，不可能是歷史／近 N 個月新高，視為誤判
        if rev_high:
            shown = news_rev if (news_rev and rev_high_month == news_rev.get("month")) else rev_info
            mom_v = (shown or {}).get("mom")
            if mom_v is not None and mom_v < 0:
                rev_high, rev_high_month, rev_high_news = None, None, None
        results.append({
            **item, **metrics, **catalysts, "news": news_items,
            "revenue": rev_info, "revenue_news": news_rev,
            "revenue_high": rev_high, "revenue_high_month": rev_high_month, "revenue_high_news": rev_high_news,
        })
        time.sleep(0.15)

    diversify_advice(results)
    if not results:
        # 全部失敗時不要覆寫 index.html，並讓 GitHub Actions 顯示失敗、寄信通知
        print("[FATAL] 所有持股皆無法取得行情，保留舊版 index.html 不覆寫。")
        sys.exit(1)

    market_news = fetch_market_news(news_cache, generated_at)
    print(f"[INFO] 財經要聞：{len(market_news)} 則")
    save_news_cache(news_cache)
    if revenue_map:
        save_revenue_history(revenue_history)

    upcoming_events = get_upcoming_macro_events(now_tw, days_ahead=14)
    html = build_html(
        results,
        macro_events=upcoming_events,
        generated_at=generated_at,
        latest_market_date=latest_market_date,
        inst_date=inst_date,
        market_news=market_news,
    )

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Generated index.html for market date {latest_market_date} (inst date: {inst_date})")
    if failed:
        print(f"[WARN] 本次略過 {len(failed)} 檔：{'、'.join(failed)}")


if __name__ == "__main__":
    main()

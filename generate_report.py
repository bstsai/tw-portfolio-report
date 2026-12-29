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
FILLER_NEWS_WORDS = ("個股概覽", "股價走勢", "股價查詢", "即時行情", "歷史股價", "同學會", "爆料", "財報狗", "基本資料", "個股資料", "即時新聞】")
CLICKBAIT_WORDS = ("必看", "竟然", "驚", "爆", "傳", "瘋", "秒懂", "一次看", "懶人", "名單", "不藏私")
MARKET_MOVER_WORDS = ("收盤", "指數", "加權", "外資", "三大法人", "Fed", "聯準會", "降息", "升息", "利率", "通膨", "CPI", "非農",
                      "財報", "輝達", "台積電", "費半", "道瓊", "那斯達克", "標普", "美債", "油價", "關稅", "匯率", "央行", "金管會")


_CLICKBAIT_RE = re.compile(r"[「『“\"]\s*(?:這|那|它|他)[一二三四五六七八九十\d]*(?:檔|家|間|支|隻|類|些|個|股|款)[^」』”\"]{0,4}[」』”\"]|這[一二三四五六七八九十\d]*檔(?:股|個股)?[，,！!？?]|絕對不能錯過|看這篇|你不可不知")


def is_clickbait_title(t: str) -> bool:
    """用「這檔」「這家」代替公司名、吊胃口的標題黨：直接剔除。"""
    return bool(_CLICKBAIT_RE.search(t or ""))


def fix_title(t: str) -> str:
    return t.replace("國價油價", "國際油價")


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


_SESSION_WORDS = ("收盤", "開盤", "盤中", "盤後", "盤前", "漲停", "跌停", "加權指數", "台股大盤")
_WEEKDAY_ZH = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


def _news_date_suspicious(title: str, ts: float | None) -> bool:
    """RSS pubDate 可能是轉載時間。標題內的日期／星期與發稿時間對不上，或週末卻出現盤勢用語，視為不可信。"""
    if not ts:
        return True
    dt = datetime.fromtimestamp(ts, tz=TZ_TW)
    for m in re.finditer(r"(\d{1,2})\s*[/月]\s*(\d{1,2})\s*日?", title):
        mo, d = int(m.group(1)), int(m.group(2))
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            continue
        for yr in (dt.year - 1, dt.year, dt.year + 1):
            try:
                if abs((datetime(yr, mo, d, tzinfo=dt.tzinfo) - dt).total_seconds()) <= 2 * 86400:
                    break
            except ValueError:
                continue
        else:
            return True
    m = re.search(r"(?:週|周|星期)([一二三四五六日天])", title)
    if m and any(w in title for w in _SESSION_WORDS):
        if _WEEKDAY_ZH[m.group(1)] not in ((dt.weekday() - 1) % 7, dt.weekday()):
            return True
    if dt.weekday() >= 5 and any(w in title for w in _SESSION_WORDS):
        # 週末發稿卻談盤勢：只容許週六凌晨(美股週五收盤)的美股稿
        if not (dt.weekday() == 5 and dt.hour < 9 and any(k in title for k in ("美股", "道瓊", "那斯達克", "標普", "費半"))):
            return True
    return False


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
                if any(w in n["title"] for w in SKIP_NEWS_WORDS + FILLER_NEWS_WORDS) or is_clickbait_title(n["title"]):
                    continue
                if not n.get("ts") or now_ts - n["ts"] > 24 * 3600 or n["ts"] > now_ts + 600:
                    continue
                if _news_date_suspicious(n["title"], n["ts"]):
                    continue
                n = dict(n)
                n["title"] = fix_title(_strip_source_suffix(n["title"], n.get("source", "")))
                n["market"] = _classify_market(n["title"], market)
                pool.append(n)
    except Exception as exc:
        print(f"[WARN] 抓取財經要聞失敗：{exc}")
    if not pool:
        old = cache.get("_market_news", {}).get("items", [])
        return [n for n in old if not is_clickbait_title(n["title"]) and n.get("ts") and now_ts - n["ts"] <= 24 * 3600 and not _news_date_suspicious(n["title"], n["ts"])]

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
        t = n["title"]
        sc += 0.8 * min(3, sum(1 for k in MARKET_MOVER_WORDS if k in t))   # 直接牽動大盤的主題加分
        sc -= 1.2 * min(2, sum(1 for k in CLICKBAIT_WORDS if k in t))      # 標題黨、名單類扣分
        if t.count("！") + t.count("!") >= 2:
            sc -= 1.0
        if len(t) < 10:
            sc -= 1.5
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
    picked.sort(key=lambda n: -(n.get("ts") or 0))   # 最新在前
    if picked:
        cache["_market_news"] = {"updated_at": now_str, "items": picked}
    return picked


STOCK_NEWS_MAX_AGE_DAYS = 7


def select_stock_news(items: list[dict], max_items: int = 3, name: str = "", code: str = "") -> list[dict]:
    """個股新聞：只留 7 天內、最新在前；剔除填充頁與標題黨；同一事件（標題相似或同類事件 3 天內）只留一則，不湊滿。"""
    now_ts = time.time()
    cand = [n for n in items if not (n.get("ts") and now_ts - n["ts"] > STOCK_NEWS_MAX_AGE_DAYS * 86400)]
    cand.sort(key=lambda n: -(n.get("ts") or 0))
    keys = ("營收", "月營收", "法說", "除息", "除權", "股利", "漲停", "跌停", "目標價", "財報", "獲利", "庫藏股", "外資", "投信", "擴產", "訂單")
    out: list[dict] = []
    seen: list[tuple] = []
    for n in cand:
        title = fix_title(_strip_source_suffix(n.get("title", ""), n.get("source", "")))
        if any(w in title for w in FILLER_NEWS_WORDS + SKIP_NEWS_WORDS) or is_clickbait_title(title):
            continue
        if name and name not in title and not (code and code in title):
            continue   # 標題沒提到這檔股票：多半是產業填充或別家公司的新聞
        g = _bigrams(title)
        if not g:
            continue
        # 股票代號、年份不算「同一事件的共同數字」，否則同一檔的標題幾乎都會被判成重複
        nums = {x for x in _title_numbers(title) if x != code and not re.fullmatch(r"20\d\d", x)}
        key = next((k for k in keys if k in title), None)
        ts = n.get("ts") or 0
        dup = False
        for og, on, ok, ots in seen:
            jac = len(g & og) / len(g | og)
            if jac >= 0.3 or (nums & on and jac >= 0.15) or (key and key == ok and jac >= 0.12 and abs(ts - ots) <= 1.5 * 86400):
                dup = True
                break
        if dup:
            continue
        seen.append((g, nums, key, ts))
        out.append({**n, "title": title})
        if len(out) >= max_items:
            break
    return out


_RAW_STOCK_NEWS: dict[str, list[dict]] = {}


def get_stock_news(item: dict, cache: dict, now_str: str) -> list[dict]:
    ticker = item["ticker"]
    query = item.get("query") or f"{item['name']} 法說 OR 營收"
    if "when:" not in query:
        query += f" when:{STOCK_NEWS_MAX_AGE_DAYS}d"
    try:
        raw = fetch_google_news_rss(query=query, max_items=40)
        # Google 依相關度排序、不是依時間：另用「股名 代號」查 7 天，再查最近 2 天，確保當天新聞不被擠掉
        code = ticker.split(".")[0]
        for extra in (f"{item['name']} {code} when:{STOCK_NEWS_MAX_AGE_DAYS}d", f"{item['name']} {code} when:2d", f"{item['name']} when:1d"):
            try:
                seen_k = {(n.get("link") or n.get("title")) for n in raw}
                raw += [n for n in fetch_google_news_rss(query=extra, max_items=40) if (n.get("link") or n.get("title")) not in seen_k]
            except Exception as exc:
                print(f"[WARN] {item['name']} 補查新聞失敗（{extra}）：{exc}")
        _RAW_STOCK_NEWS[ticker] = raw   # 營收創高判斷要看未經去重／過濾的標題
        fresh = select_stock_news(raw, name=item["name"], code=ticker.split(".")[0])
        if fresh:
            cache[ticker] = {
                "updated_at": now_str,
                "items": fresh,
            }
            return fresh
    except Exception as exc:
        print(f"[WARN] 抓取 {item['name']} ({ticker}) 新聞失敗：{exc}")

    cached_entry = cache.get(ticker, {})
    return select_stock_news(cached_entry.get("items", []), name=item["name"], code=ticker.split(".")[0])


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

    d_net = flow.get("dealer", 0) or 0
    parts = {"外資": f_net, "投信": t_net, "自營": d_net}
    detail = f"外資 {f_net:+,}、投信 {t_net:+,}、自營 {d_net:+,}"
    if all(v == 0 for v in parts.values()):
        flow_text = "三大法人當日進出持平，觀察隔日量能與換手。"
    else:
        top, tv = max(parts.items(), key=lambda kv: abs(kv[1]))
        pos = [k for k, v in parts.items() if v > 0]
        neg = [k for k, v in parts.items() if v < 0]
        if not neg:
            flow_text = f"{'、'.join(pos)}同步買超，{top}最大（{tv:+,} 張）；{detail}。"
        elif not pos:
            flow_text = f"{'、'.join(neg)}同步賣超，{top}最大（{tv:+,} 張）；{detail}。"
        else:
            side = "買超" if tv > 0 else "賣超"
            flow_text = f"{top}{side} {tv:+,} 張為主導，方向分歧（{detail}），合計 {tot:+,} 張。"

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


def backfill_revenue_history(history: dict, codes: list[str], months_back: int = 24) -> None:
    """持股的月營收歷史不足 13 個月時，從公開資訊觀測站往回補（一次性，補完會存進 revenue_history.json）。"""
    need = [c for c in codes if len(history.get(c, {})) < 13]
    if not need:
        return
    known = sorted({k for c in codes for k in history.get(c, {})})
    if not known:
        return
    y, m = int(known[-1][:-2]) + 1911, int(known[-1][-2:])
    misses = 0
    for _ in range(months_back):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        key = f"{y - 1911}{m:02d}"
        if all(key in history.get(c, {}) for c in need):
            continue
        data = fetch_mops_revenue(y - 1911, m)
        if not data:
            misses += 1
            if misses >= 3:
                break
            continue
        misses = 0
        for c in need:
            if c in data:
                history.setdefault(c, {})[key] = data[c]["rev"]
    print(f"[INFO] 月營收歷史補齊完成：{ {c: len(history.get(c, {})) for c in need} }")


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


def news_rv_month(news_rev: dict) -> int | None:
    return news_rev.get("month") if news_rev else None


def rev_news_fresh(n: dict, now_ts: float | None = None) -> bool:
    """營收新聞須是近 50 天內發稿，且標題月份必須早於發稿月份（12 月營收不可能在 12 月就公布）。"""
    ts = n.get("ts")
    if not ts:
        return False
    now_ts = now_ts or time.time()
    age_days = (now_ts - ts) / 86400
    if age_days > 50 or age_days < -1:
        return False
    mm = NEWS_REV_MONTH.search(n.get("title", ""))
    if mm:
        m = int(mm.group(1))
        tm = datetime.fromtimestamp(ts, tz=TZ_TW).month
        if not (m < tm or (m == 12 and tm == 1)):
            return False
    return True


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


def fmt_news_amount(amount: str | None) -> str:
    """新聞推得的金額統一成與官方資料相同的顯示規則（億，小數 2 位）。"""
    th = news_amount_to_thousand(amount)
    if th is None:
        return amount or ""
    return fmt_revenue_amount(th)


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
        if re.search(r"第[二三四五2-5]|次高", t):  # 「第二新高」「歷史次高」不是新高，且標題常同時提到多家公司，寧可略過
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
        return f"{yi:,.0f} 億"
    return f"{rev_thousand / 10:,.0f} 萬"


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
            return f'<span class="rv-high" title="營收{escape(high)}">新高</span>'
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
    ("法人說明會", "法說會"),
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


_EVENT_BAD_SRC = ("爆料", "同學會", "PTT", "Dcard", "股市爆料", "社群", "論壇", "部落格", "LINE", "YouTube", "Threads", "Facebook")
_EVENT_BAD_WORDS = ("對帳", "命中", "主角", "飆股", "明牌", "報牌", "老師", "預告", "名單", "懶人包", "整理", "一覽", "哪些", "這週", "本週", "下週", "多檔", "多家", "法說會行事曆", "法說行程")
_EVENT_ANNOUNCE = re.compile(r"(將於|訂於|定於|擬於|預計於|預定於|召開|舉行|舉辦|公告|宣布|宣佈|受邀|出席|參加)")


def _event_title_ok(title: str, source: str, item: dict) -> bool:
    """事件日期只採用「這檔公司自己的公告句」：標題要點名該股、用公告句型，且不是爆料／彙整／討論類貼文。"""
    if any(k in (source or "") for k in _EVENT_BAD_SRC) or any(k in title for k in _EVENT_BAD_SRC):
        return False
    if any(k in title for k in _EVENT_BAD_WORDS):
        return False
    name, code = str(item.get("name", "")), str(item.get("ticker", "")).split(".")[0]
    if not ((name and name in title) or (code and code in title)):
        return False
    return bool(_EVENT_ANNOUNCE.search(title))


def extract_stock_catalysts(item: dict, news_items: list[dict]) -> dict:
    titles = [n.get("title", "") for n in news_items if n.get("title")]
    combined = " ｜ ".join(titles)

    upcoming_events = []
    events_from_news = False
    today = datetime.now(TZ_TW).date()
    wk = "一二三四五六日"
    seen_ev: set[tuple] = set()
    for kw, label in EVENT_KEYWORDS:
        for n in news_items:
            t = n.get("title", "")
            if kw not in t or not _event_title_ok(t, n.get("source", ""), item):
                continue
            m = re.search(r"(\d{1,2})\s*[/月]\s*(\d{1,2})\s*日?", t)
            if not m:
                continue
            mo, d = int(m.group(1)), int(m.group(2))
            ev_date = None
            for yr in (today.year, today.year + 1):
                try:
                    cand = date(yr, mo, d)
                except ValueError:
                    continue
                if today <= cand <= today + timedelta(days=150):
                    ev_date = cand
                    break
            if not ev_date or (label, ev_date) in seen_ev:
                continue
            seen_ev.add((label, ev_date))
            upcoming_events.append((ev_date, f"{label} {ev_date.month}/{ev_date.day}（{wk[ev_date.weekday()]}）", n))
            break
    upcoming_events.sort(key=lambda x: x[0])
    event_srcs = [x[2] for x in upcoming_events[:2]]
    upcoming_events = [x[1] for x in upcoming_events[:2]]
    events_from_news = bool(upcoming_events)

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
        "event_srcs": event_srcs,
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


def compose_strategy(action: str, change_pct: float, flow_dir: str, inst_total: int, ma_dist: dict, ma_val: dict,
                     vol_ratio: float, limit_up: bool, limit_down: bool) -> str:
    """隔日操作句：依「法人方向 × 月線／季線實際位置 × 當日走勢」組句，並帶入實際數字，避免與狀態矛盾。"""
    d20, d60 = ma_dist.get(20), ma_dist.get(60)
    m20 = ma_val.get(20)
    a20 = d20 is not None and d20 >= 0
    a60 = d60 is not None and d60 >= 0
    flow = {"買": f"法人買超 {abs(inst_total):,} 張", "賣": f"法人賣超 {abs(inst_total):,} 張",
            "平": "法人未明顯進出", "未知": "法人資料未更新"}[flow_dir]
    if d20 is None:
        pos = ""
    elif a20 and (a60 or d60 is None):
        pos = f"站上月線 {d20:+.1f}%" + (f"、季線 {d60:+.1f}%" if d60 is not None else "")
    elif a20:
        pos = f"站上月線 {d20:+.1f}% 但仍在季線下 {abs(d60):.1f}%"
    elif a60:
        pos = f"跌破月線 {abs(d20):.1f}%、季線仍守住（{d60:+.1f}%）"
    elif d60 is not None:
        pos = f"月線下 {abs(d20):.1f}%、季線下 {abs(d60):.1f}%"
    else:
        pos = f"月線下 {abs(d20):.1f}%"
    head = f"{flow}，{pos}；" if pos else f"{flow}；"
    m20_txt = f"月線（約 {m20:,.1f}）" if m20 else "月線"
    vol_txt = f"放量 {vol_ratio:.1f} 倍，留意換手方向。" if vol_ratio >= 1.5 else ""

    if limit_down:
        body = "跌停不接刀；待跌停打開、量縮止穩後再評估，持股以停損紀律為先。"
    elif limit_up:
        if flow_dir == "買":
            body = "法人同步買超，隔日可續抱並設移動停利；開高不追，留意是否鎖單。"
        else:
            body = "法人未同步買超，隔日若開高量縮不追，設移動停利保護獲利。"
    elif action == "建議減碼":
        if flow_dir == "賣":
            body = f"反彈至{m20_txt}附近且量縮時分批減碼，不急著攤平。"
        elif flow_dir == "買":
            body = f"價格轉弱，先降部分比重，站回{m20_txt}再評估回補。"
        else:
            body = "以停損紀律為主，反彈量縮即減碼控管風險。"
    elif action == "偏多加碼／續抱":
        if flow_dir == "買":
            body = f"籌碼同向，拉回不破{m20_txt}可分批加碼；跌破則回到原部位。"
        else:
            body = f"趨勢偏多，守住{m20_txt}續抱；等法人轉買再加碼。"
    else:  # 觀察類
        if a20 and a60 and flow_dir == "賣":
            body = f"價位撐住但法人偏賣，守住{m20_txt}續抱、不追高。"
        elif a20 and a60:
            body = f"結構偏多，守住{m20_txt}可續抱；放量突破前高再考慮加碼。"
        elif a20:
            body = "月線已站回、季線尚未收復；續抱但先不加碼，觀察能否站上季線。"
        elif flow_dir == "買":
            body = f"站回{m20_txt}再考慮加碼，先觀察。"
        elif flow_dir == "賣":
            body = f"暫不承接，待{m20_txt}止穩、賣超收斂後再評估。"
        else:
            body = f"無明確籌碼方向；先觀察{m20_txt}能否止穩，不急於加減碼。"
    return head + body + (" " + vol_txt if vol_txt else "")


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
                vol_badge_html = f'<span class="vol-surge-badge">{ico("flame")} 量增暴衝 {vol_ratio:.1f}x</span>'
                vol_note_txt = f"成交量暴增至 {latest_lots:,} 張（20日均量 {avg_lots:,} 張，{vol_ratio:.1f} 倍）"
            elif vol_ratio >= 1.5:
                vol_elevated = True
                vol_badge_html = f'<span class="vol-up-badge">{ico("volume")} 明顯放量 {vol_ratio:.1f}x</span>'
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
    ma_up_n = 0
    ma_tot_n = 0
    ma_dist: dict[int, float] = {}
    ma_val: dict[int, float] = {}

    for label, win in ma_specs:
        if len(close) >= win:
            series_ma = close.rolling(win).mean()
            curr_ma = float(series_ma.iloc[-1])
            prev_ma = float(series_ma.iloc[-2]) if pd.notna(series_ma.iloc[-2]) else None
            above_now = latest_price >= curr_ma
            ma_dist[win] = (latest_price / curr_ma - 1) * 100
            ma_val[win] = curr_ma
            ma_tot_n += 1
            ma_up_n += 1 if above_now else 0

            crossed_up = (prev_ma is not None) and (prev_price < prev_ma) and (latest_price >= curr_ma)
            crossed_down = (prev_ma is not None) and (prev_price >= prev_ma) and (latest_price < curr_ma)

            ma_num_str = fmt_ma_num(curr_ma)
            if crossed_up:
                cross_events.append(f"剛站上{label}")
                pill_cls = "ma-pill ma-cross-up"
                tag_txt = f"剛站上{label}"
            elif crossed_down:
                cross_events.append(f"剛跌破{label}")
                pill_cls = "ma-pill ma-cross-down"
                tag_txt = f"剛跌破{label}"
            else:
                pill_cls = "ma-pill ma-txt-up" if above_now else "ma-pill ma-txt-down"
                dir_word = "上" if above_now else "下"
                tag_txt = f"{label}{dir_word}"

            short = label.replace("MA", "")
            arrow_c = "▲" if above_now else "▼"
            cls_c = "chip-up" if above_now else "chip-down"
            cross_cls = " cross" if (crossed_up or crossed_down) else ""
            hint = "今日剛站上" if crossed_up else ("今日剛跌破" if crossed_down else ("站上" if above_now else "低於"))
            dist_pct = (latest_price / curr_ma - 1) * 100
            tip_txt = f"{label} {ma_num_str}，{hint}（股價距均線 {dist_pct:+.1f}%）"
            ma_compact.append(f'<span class="ma-chip {cls_c}{cross_cls}" role="button" tabindex="0" aria-pressed="false" data-tip="{tip_txt}" title="{tip_txt}">{short}日{arrow_c}</span>')
            ma_pills.append(
                f'<span class="{pill_cls}">'
                f'<span class="ma-tag">{tag_txt}</span>'
                f'<span class="ma-val">{ma_num_str}</span>'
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

    inst_known = inst_flow is not None
    if ma_tot_n and ma_up_n == ma_tot_n:
        ma_state = f"{ma_tot_n} 條均線全數站上"
    elif ma_tot_n and ma_up_n == 0:
        ma_state = f"{ma_tot_n} 條均線全數跌破"
    elif ma_tot_n:
        ma_state = f"{ma_up_n} 條均線站上、{ma_tot_n - ma_up_n} 條跌破"
    else:
        ma_state = "均線資料不足"
    if not inst_known:
        flow_dir = "未知"
    elif inst_total > 0:
        flow_dir = "買"
    elif inst_total < 0:
        flow_dir = "賣"
    else:
        flow_dir = "平"
    lots = f"{abs(inst_total):,} 張"
    all_up = bool(ma_tot_n) and ma_up_n == ma_tot_n
    all_down = bool(ma_tot_n) and ma_up_n == 0

    if limit_up and not weak_flow:
        action_label = "漲停續強"
        action_type = "buy"
        badge_class = "badge-buy"
        tech_text = f"收漲停買盤強勁（{change_pct:+.2f}%），{ma_state}{vol_suffix}"
        strategy_text = "隔日留意開盤鎖單與量能，基本面與籌碼共振可順勢續抱、嚴設移動停利。"
    elif (change_pct <= -5.0 or has_cross_down) and (weak_flow or weak_fund or change_pct <= -7.0):
        action_label = "建議減碼"
        action_type = "trim"
        badge_class = "badge-trim"
        tech_text = f"單日 {change_pct:+.2f}%{'並出現均線跌破' if has_cross_down else ''}，{ma_state}{vol_suffix}"
        if flow_dir == "買":
            strategy_text = f"法人合計仍買超 {lots}，但股價已轉弱；可先降部分比重，待均線止穩再評估回補。"
        elif flow_dir == "賣":
            strategy_text = f"法人合計賣超 {lots}，賣壓未歇；反彈至均線附近量縮時分批減碼，不急著攤平。"
        else:
            strategy_text = "法人資料尚無明確方向；以停損紀律為主，反彈量縮即減碼控管風險。"
        if strong_fund and flow_dir != "賣":
            strategy_text += "基本面仍佳，減碼後可待止穩再接回。"
    elif (has_cross_up or above_ma20) and strong_fund and inst_total >= 0 and not below_ma60:
        action_label = "偏多加碼／續抱"
        action_type = "buy"
        badge_class = "badge-buy"
        base_t = "出現向上突破均線訊號，轉強格局明確" if has_cross_up else "站穩月線之上，均線結構偏多支撐"
        tech_text = f"{base_t}（{ma_state}）{vol_suffix}"
        if flow_dir == "買":
            strategy_text = f"法人合計買超 {lots}，基本面與均線同向；隔日拉回不破月線可分批加碼或續抱。"
        else:
            strategy_text = "基本面與均線支撐，法人未明顯進出；拉回不破月線可續抱，加碼待法人轉買確認。"
    elif (has_cross_up or above_ma20) and strong_fund:
        # 均線與基本面偏多，但法人合計賣超或仍在季線之下：訊號不一致，不建議加碼
        reasons = []
        if inst_total < 0:
            reasons.append(f"三大法人合計賣超 {abs(inst_total):,} 張")
        if below_ma60:
            reasons.append("股價仍在季線（60MA）之下")
        if not above_ma20 and not reasons:
            reasons.append("尚未站回月線")
        reason_txt = "、".join(reasons) if reasons else "訊號尚未一致"
        action_label = "續抱觀察"
        action_type = "watch"
        badge_class = "badge-watch"
        pos_txt = "站上月線" if above_ma20 else "短線站上均線"
        tech_text = f"{pos_txt}（{ma_state}）但{reason_txt}{vol_suffix}"
        watch_for = []
        if inst_total < 0:
            watch_for.append("法人賣壓是否收斂")
        if below_ma60:
            watch_for.append("能否站回季線")
        if not above_ma20:
            watch_for.append("能否站穩月線")
        strategy_text = f"基本面仍佳但{reason_txt}，暫不加碼；續抱並觀察{'、'.join(watch_for) or '訊號是否轉為一致'}。"
    else:
        action_label = "區間觀察"
        action_type = "watch"
        badge_class = "badge-watch"
        if all_up:
            tech_text = f"當日 {change_pct:+.2f}%，{ma_state}，趨勢偏多但基本面或籌碼未同步{vol_suffix}"
        elif all_down:
            tech_text = f"當日 {change_pct:+.2f}%，{ma_state}，趨勢偏弱{vol_suffix}"
        else:
            tech_text = f"當日 {change_pct:+.2f}%，{ma_state}，多空拉鋸{vol_suffix}"
        if flow_dir == "買" and all_down:
            strategy_text = f"法人買超 {lots}，但股價仍在均線下；等站回月線再考慮加碼，先以觀察為主。"
        elif flow_dir == "買":
            strategy_text = f"法人買超 {lots}、{ma_state}；量能續增且守住月線可續抱，暫不追價。"
        elif flow_dir == "賣" and all_down:
            strategy_text = f"法人賣超 {lots} 且均線全破；暫不承接，待賣壓收斂與月線止穩。"
        elif flow_dir == "賣":
            strategy_text = f"法人賣超 {lots}；觀察月線能否守住，守不住再降低比重。"
        elif all_up:
            strategy_text = "均線結構偏多、法人未明顯進出；續抱，等量能或法人轉買再加碼。"
        else:
            strategy_text = "法人未明顯進出、均線訊號分歧；先觀察量能與月線，不急於加減碼。"

    strategy_text = compose_strategy(action_label, change_pct, flow_dir, inst_total if inst_known else 0, ma_dist, ma_val,
                                     vol_ratio, bool(limit_up), bool(limit_down))

    return {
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
        "inst_d": (inst_flow or {}).get("dealer", 0) or 0,
        "has_inst": inst_flow is not None,
        "above_ma20": above_ma20,
        "below_ma20": ma20 is not None and latest_price < ma20,
        "above_ma60": ma60 is not None and latest_price >= ma60,
        "ma_compact_html": "".join(ma_compact),
    }


def fmt_price(val: float | None) -> str:
    return f"{val:,.2f}" if val is not None else "-"


def build_news_list_html(news_items: list[dict], fallback_note: str) -> str:
    if not news_items:
        return f'<div class="news-empty">重點摘要：{fallback_note}</div>'

    lis = []
    for n in news_items:
        # 新聞標題／來源／連結皆來自外部 RSS，一律跳脫以免破版或被注入 script
        age_txt = ""
        if n.get("ts"):
            age_days = int((time.time() - n["ts"]) // 86400)
            if age_days >= 1:
                age_txt = f"{age_days} 天前"
        meta_parts = [escape(str(p)) for p in [n.get("source"), n.get("pub_date"), age_txt] if p]
        meta_str = f' <span class="news-meta">({" · ".join(meta_parts)})</span>' if meta_parts else ""
        link = str(n.get("link") or "").strip()
        title_esc = escape(str(n.get("title", "")))
        if link.startswith(("https://", "http://")):
            title_html = f'<a href="{escape(link, quote=True)}" target="_blank" rel="noopener noreferrer">{title_esc}</a>'
        else:
            title_html = title_esc
        extra = ' class="news-extra"' if len(lis) >= 3 else ""
        lis.append(f'<li{extra}>{title_html}{meta_str}</li>')

    more_btn = (f'<button type="button" class="news-more" aria-expanded="false" data-n="{len(lis) - 3}">再看 {len(lis) - 3} 則</button>'
                if len(lis) > 3 else "")
    return f'<div class="news-fold"><ul class="news-list">{"".join(lis)}</ul>{more_btn}</div>'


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
    for n in items:
        mk = n.get("market", "tw")
        tag = '<span class="news-tag us">美股</span>' if mk == "us" else '<span class="news-tag tw">台股</span>'
        title = escape(n.get("title", ""))
        link = n.get("link", "")
        t_html = (f'<a href="{escape(link)}" target="_blank" rel="noopener noreferrer">{title}</a>'
                  if link.startswith(("http://", "https://")) else title)
        meta = "・".join(x for x in (escape(n.get("source", "")), escape(n.get("pub_date", ""))) if x)
        extra = " news-extra" if len(lis) >= 3 else ""
        lis.append(f'<li class="{extra.strip()}">{tag}<div class="news-body"><div class="news-t">{t_html}</div>'
                   f'<div class="news-meta">{meta}</div></div></li>')
    more_btn = (f'<button type="button" class="news-more" aria-expanded="false" data-n="{len(lis) - 3}">再看 {len(lis) - 3} 則</button>'
                if len(lis) > 3 else "")
    return f"""
    <section class="news-panel">
      <div class="news-head"><span class="news-title">財經要聞</span><span class="news-sub">台美股・近 24 小時重點</span></div>
      <div class="news-fold"><ol class="news-list">{"".join(lis)}</ol>{more_btn}</div>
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


def _hl_link(r: dict, cls: str = "", suffix: str = "", focus: str = "") -> str:
    arg = f", \'{focus}\'" if focus else ""
    return (f'<button type="button" class="hl-name {cls}" onclick="jumpToStock(\'{r["ticker"]}\'{arg})" '
            f'title="跳到 {r["name"]}">{r["name"]}{suffix}</button>')


def build_alert_banner_html(rows: list[dict]) -> str:
    """今日重點：每列 = 彩色分類標籤（文字＋底色）＋可點擊股名；沒有內容的分類不顯示。"""
    items = [
        ("tag-trim", "⚠ 建議減碼", [r for r in rows if r["action_type"] == "trim"], lambda r: ""),
        ("tag-high", "★ 營收創新高", [r for r in rows if r.get("revenue_high")], lambda r: ""),
        ("tag-up", "▲ 漲停", [r for r in rows if r["is_limit_up"]], lambda r: ""),
        ("tag-down", "▼ 跌停", [r for r in rows if r.get("is_limit_down")], lambda r: ""),
        ("tag-drop", "▼ 大跌", [r for r in rows if r["change_pct"] <= -5.0 and not r.get("is_limit_down")], lambda r: f" {r['change_pct']:+.1f}%"),
        ("tag-vol", "◆ 爆量", [r for r in rows if r.get("vol_surge")], lambda r: f" {r['vol_ratio']:.1f}x"),
        ("tag-event", "◷ 近期事件", [r for r in rows if r.get("events_from_news") and r.get("upcoming_events")],
         lambda r: f" {r['upcoming_events'][0]}"),
    ]
    lis = []
    for tag, title, rs, sfx in items:
        if not rs:
            continue
        fc = "ev" if tag == "tag-event" else ""
        names = '<span class="hl-sep">、</span>'.join(_hl_link(r, suffix=sfx(r), focus=fc) for r in rs)
        lis.append(f'<li><span class="hl-tag {tag}">{title}</span><span class="hl-v">{names}</span></li>')
    if not lis:
        lis.append('<li><span class="hl-tag tag-ok">✓ 無特別訊號</span></li>')
    return f'<ul class="hl-list">{"".join(lis)}</ul>'


def _signed(val: int, unit: str = "") -> str:
    cls = "up" if val > 0 else ("down" if val < 0 else "flat")
    return f'<b class="{cls}">{val:+,}{unit}</b>' if val else f'<b class="flat">0{unit}</b>'


def build_ma_kv(r: dict) -> str:
    """均線一行版：5／20／60／240 日四個 chip，綠／紅色區分站上與跌破，外框代表今日剛穿越。"""
    return r.get("ma_compact_html", "")


def _plain(v: int) -> str:
    return f"{v:+,}" if v else "0"


def build_inst_kv(r: dict) -> str:
    if not r.get("has_inst"):
        prev = r.get("inst_prev")
        if prev:
            d = prev["date"][5:].replace("-", "/")
            return (f'<span class="inst-old">外資 {_plain(prev["foreign"])}・投信 {_plain(prev["trust"])}・自營 {_plain(prev.get("dealer", 0) or 0)}・合計 {_plain(prev["total"])}</span>'
                    f' <span class="inst-date">（{d}，今日待更新）</span>')
        return '<span class="muted">盤後更新中</span>'
    return ('<span class="inst-row">'
            f'<span class="inst-i">外資 {_signed(r["inst_f"])}</span>'
            f'<span class="inst-i">投信 {_signed(r["inst_t"])}</span>'
            f'<span class="inst-i">自營 {_signed(r.get("inst_d", 0))}</span>'
            f'<span class="inst-i">合計 {_signed(r["inst_total"])}<span class="inst-u"> 張</span></span>'
            '</span>'
            + (f' <span class="inst-date">（{r["inst_date"][5:].replace("-", "/")} 資料）</span>' if r.get("inst_stale") else ""))


def _src_tag(news_rv: dict) -> str:
    link = news_rv.get("link", "")
    label = escape(news_rv.get("source") or "新聞")
    if link.startswith(("http://", "https://")):
        return (f'<a class="rv-src" href="{escape(link)}" target="_blank" rel="noopener noreferrer" '
                f'title="{escape(news_rv.get("title", ""))}">{label}</a>')
    return f'<span class="rv-src">{label}</span>'


def build_revenue_kv(r: dict, mode: str = "main") -> str:
    """營收一行版：優先顯示最新月份（新聞較新時用新聞），較舊的官方月份以小字附註。"""
    rv, news_rv = r.get("revenue"), r.get("revenue_news")
    high, high_month = r.get("revenue_high"), r.get("revenue_high_month")

    def pct(label, v):
        if v is None:
            return ""
        cls = "up" if v > 0 else ("down" if v < 0 else "flat")
        return f'<span class="sep">・</span><span class="pc">{label[0]}<span class="lb2">{label[1:]}</span> <b class="{cls}">{v:+.1f}%</b></span>'

    shown_months = {news_rv.get("month") if news_rv else None, _ym_month(rv.get("ym", "")) if rv else None}

    def badge(month):
        if high and (high_month is None or high_month == month or high_month not in shown_months):
            hn = r.get("revenue_high_news") or {}
            tip = escape(f'營收{high}｜{hn.get("source", "")}：{hn.get("title", "")}'.rstrip("：｜ ")) if hn else f"營收{escape(high)}（依歷史營收資料判斷）"
            link = hn.get("link", "")
            if link.startswith(("http://", "https://")):
                return (f' <a class="rv-high" href="{escape(link)}" target="_blank" rel="noopener noreferrer" '
                        f'title="{tip}">新高</a>')
            return f' <span class="rv-high" title="{tip}">新高</span>'
        return ""

    parts = []
    if news_rv and mode == "main":
        m = news_rv["month"]
        amt = f' <b class="rv-amt">{escape(fmt_news_amount(news_rv["amount"]))}</b>' if news_rv.get("amount") else ""
        yoy_txt = pct("年增", news_rv.get("yoy")) or '<span class="sep">・</span><span class="pc">年<span class="lb2">增</span> <span class="muted">待公布</span></span>'
        mom_txt = pct("月增", news_rv.get("mom"))
        if mom_txt and news_rv.get("mom_est"):
            mom_txt += '<span class="muted est" title="月增為推算值">（推算）</span>'
        parts.append(f'<span class="rv-main"><span class="rv-m">{m}月</span>{amt}{yoy_txt}{mom_txt}'
                     f'<span class="rv-tail">{badge(m)} {_src_tag(news_rv)}</span></span>')
    if rv and (mode == "official" or not news_rv):
        m = _ym_month(rv.get("ym", ""))
        line = (f'<span class="rv-m">{m or ""}月</span> <b class="rv-amt">{fmt_revenue_amount(rv["rev"])}</b>'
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
        ev_src_html = ""
        for sn in r.get("event_srcs") or []:
            lk, tt = sn.get("link", ""), escape(sn.get("title", ""))
            if lk.startswith(("http://", "https://")):
                ev_src_html += f'<a class="ev-src" href="{escape(lk)}" target="_blank" rel="noopener noreferrer">依據：{tt}</a>'
            else:
                ev_src_html += f'<span class="ev-src">依據：{tt}</span>'
        boxes.append(f"""
      <div class="cat-box cat-event">
        <span class="cat-title">{ico("calendar")} 即將事件／焦點</span>
        <div class="cat-body">{ev_chips}</div>
        {ev_src_html}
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

    dims_html = f"""
    <div class="dim-grid">
      <div class="dim-item dim-tech">
        <span class="dim-label">{ico("tech")} 技術面</span>
        <span class="dim-val">{r['tech_text']}</span>
      </div>
      <div class="dim-item dim-flow">
        <span class="dim-label">{ico("flow")} 籌碼面</span>
        <span class="dim-val">{r['flow_text']}</span>
      </div>
      <div class="dim-item dim-fund">
        <span class="dim-label">{ico("fund")} 基本面</span>
        <span class="dim-val">{r['fund_text']}</span>
      </div>
    </div>"""

    strategy_html = f"""
    <div class="strategy-callout strategy-{r['action_type']}">
      <span class="st-label">{ico("target")} 隔日操作</span>
      <span class="st-val">{r['strategy_text']}</span>
    </div>"""
    return {"catalyst": catalyst_html, "dims": dims_html, "strategy": strategy_html}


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
        common_attrs = (
            f'data-action="{r["action_type"]}" data-sector="{escape(sec)}" data-sub="{escape(sub)}" '
            f'data-vol-surge="{1 if r.get("vol_surge") else 0}" data-ticker="{r["ticker"]}"'
        )
        news_block = f"""
            <div class="news-block">
              <div class="sub-label"><svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2Zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"/><path d="M18 14h-8"/><path d="M15 18h-5"/><path d="M10 6h8v4h-8V6Z"/></svg> 個股新聞 / 法說動態</div>
              {news_html}
            </div>"""

        # 手機版：摘要（股價、建議、法人、均線方向、隔日操作）常駐；細節收進「展開分析」
        rev_kv = build_revenue_kv(r)
        off_kv = build_revenue_kv(r, "official") if r.get("revenue_news") else ""
        off_block = f'<div class="sub-label">官方營收</div><div class="off-rev">{off_kv}</div>' if off_kv else ""
        generic = r["strategy_text"].startswith("隔日先看量能與法人態度")
        advice_html = "" if generic else f'<p class="advice">{r["strategy_text"]}</p>'
        rev_row = f'<dt>營收</dt><dd class="rv">{rev_kv}</dd>' if rev_kv else ""
        high_cls = " has-high" if r.get("revenue_high") else ""
        mobile_cards_html.append(f"""
        <article class="stock-card act-{r['action_type']}{high_cls}" {common_attrs}>
          <div class="sc-header">
            <div class="sc-title-group">
              <span class="{top_cls}">{r['rank']}</span>
              <div class="sc-title-text">
                <div class="sc-name-row">
                  <span class="sc-name">{r['name']}</span>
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
          <dl class="kv">
            <dt class="no-line">法人</dt><dd class="no-line">{build_inst_kv(r)}</dd>
            <dt class="no-line">均線</dt><dd class="ma-chip-row no-line">{build_ma_kv(r)}</dd>
            {rev_row}
          </dl>
          {advice_html}
          <details class="more-details">
            <summary class="more-summary">
              <span>詳細分析{'・新聞 ' + str(n_news) + ' 則' if n_news else ''}</span>
              <span class="chevron-sm">▾</span>
            </summary>
            <div class="more-body">
              {parts['catalyst']}
              {parts['dims']}
              {off_block}
              <div class="sub-label">均線數值</div>
              <div class="sc-ma-row">{r['ma_pills_html']}</div>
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

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<title>持股日報｜{latest_market_date}｜{up_count}漲{down_count}跌</title>
<meta name="description" content="台股持股每日盤後報告：均線、三大法人、月營收與隔日操作建議（{latest_market_date} 收盤）。">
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
    --muted: #475569;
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
    color: var(--muted);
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
  .ma-chip.chip-na {{ color: var(--muted); border-style: dashed; }}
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
  .k-hint {{ font-weight: 500; font-size: 0.68rem; color: var(--muted); }}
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
  .sc-code {{ display: inline; margin: 0; font-size: 0.74rem; color: var(--muted); font-variant-numeric: tabular-nums; }}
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
  .sc-sub {{ font-size: 0.74rem; color: var(--muted); margin-top: 2px; font-variant-numeric: tabular-nums; }}
  .sig-row {{ margin: 8px 0 6px; }}
  dl.kv {{ margin-bottom: 8px; gap: 5px 10px; }}
  .inst-split {{ display: block; font-size: 0.72rem; color: var(--muted); margin-top: 1px; }}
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
  .news-meta {{ font-size: 0.72rem; color: var(--muted); margin-top: 1px; }}
  @media (min-width: 900px) {{
    .news-panel .news-list {{ display: grid; grid-template-columns: 1fr 1fr; column-gap: 28px; }}
    .news-panel .news-list li:nth-child(2) {{ border-top: 0; }}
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
    --bg: #0b1220; --card: #121b2f; --primary: #e8eef9; --text: #cdd7e6; --muted: #a9b6cc;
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
  html[data-theme="dark"] .ma-chip.chip-na, html[data-theme="dark"] .ma-na {{ color: #8d9bb3; background: #17223a; border-color: #2b3a58; }}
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

  .inst-old {{ color: var(--muted); font-size: 0.8rem; }}
  html[data-theme="dark"] .inst-old {{ color: #6b7c99; }}

  /* ===== 深色模式 v2：統一冷灰藍底色，暖色/紅色只做重點點綴 ===== */
  html[data-theme="dark"] {{
    --bg: #0d1424; --card: #131c30; --border: #232f48; --text: #d3dbe8; --muted: #a9b6cc;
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
  /* 篩選列：一排平均分配，不需左右捲動；極窄螢幕才換行 */
  .filter-bar {{ overflow: visible; flex-wrap: wrap; gap: 6px; }}
  .filter-btn {{ flex: 1 1 auto; min-width: 0; justify-content: center; text-align: center; }}
  @media (max-width: 520px) {{
    .filter-bar {{ flex-wrap: nowrap; gap: 5px; }}
    .filter-btn {{ padding: 6px 4px; font-size: 0.78rem; gap: 4px; }}
  }}
  @media (max-width: 340px) {{ .filter-bar {{ flex-wrap: wrap; }} }}
  /* 營收列緊密排列：新高標籤與數字同一行 */
  dd.rv .rv-main {{ line-height: 1.6; }}
  dd.rv .rv-tail {{ white-space: nowrap; }}
  dd.rv .rv-high {{ margin: 0 0 0 5px; padding: 1px 7px; font-size: 0.72rem; vertical-align: 1px; }}
  dd.rv .rv-src {{ margin-left: 5px; max-width: 6em; }}
  @media (max-width: 600px) {{
    dd.rv {{ font-size: 0.84rem; }}
    dl.kv dd.rv .sep {{ margin: 0 1px; }}
    dd.rv .pc {{ margin-left: 0; }}
    dd.rv .rv-high {{ margin-left: 4px; padding: 1px 6px; }}
    dd.rv .rv-src {{ display: none; }}
  }}
  /* 營收單行：月份、金額、年增、月增、新高標籤同一排，窄螢幕按螢幕寬度縮小字級 */
  dd.rv .rv-main {{ display: flex; flex-wrap: wrap; align-items: center; gap: 0 10px; line-height: 1.6; white-space: nowrap; row-gap: 0; }}
  dd.rv .rv-main > .sep {{ display: none; }}
  dd.rv .rv-tail {{ display: inline-flex; align-items: center; gap: 4px; flex: 0 0 auto; margin-left: 2px; }}
  dd.rv .rv-high {{ margin: 0; }}
  dd.rv .pc {{ white-space: nowrap; }}
  dd.rv .pc .muted {{ white-space: nowrap; }}
  @media (max-width: 600px) {{
    dd.rv {{ font-size: clamp(0.64rem, 3.15vw, 0.84rem); }}
    dd.rv .rv-main {{ gap: 0 7px; }}
    dd.rv .rv-high {{ font-size: 0.9em; padding: 1px 5px; }}
  }}
  dd.rv .rv-src {{ display: none; }}
  @media (max-width: 420px) {{
    dd.rv .est {{ display: none; }}
    dd.rv {{ font-size: clamp(0.6rem, 2.9vw, 0.84rem); }}
    dd.rv .rv-main {{ gap: 0 5px; }}
    dd.rv .rv-high {{ padding: 1px 4px; font-size: 0.86em; }}
  }}
  /* 篩選鈕：膠囊、靠左，不拉伸到最右邊（窄螢幕才平均分配） */
  .filter-btn {{ flex: 0 0 auto; }}
  @media (max-width: 520px) {{ .filter-btn {{ flex: 1 1 auto; }} }}
  /* 手機卡片：標籤欄與內容更貼近 */
  @media (max-width: 600px) {{
    dl.kv {{ grid-template-columns: 1.75rem 1fr; gap: 5px 6px; }}
    dd.rv .rv-high {{ padding: 1px 6px; font-size: 0.88em; }}
  }}
  /* 色彩分工：減碼＝琥珀橘；營收新高＝紫（好消息）；爆量＝青；美股標籤＝天藍 */
  .rv-high {{ background: linear-gradient(135deg, #7c3aed, #a21caf); box-shadow: 0 1px 3px rgba(124, 58, 237, 0.35); }}
  .hl-tag-high {{ background: linear-gradient(135deg, #7c3aed, #a21caf); color: #ffffff; }}
  .tag-high {{ background: #f5f3ff; color: #5b21b6; border: 1px solid #c4b5fd; }}
  .rev-row.is-high {{ background: linear-gradient(90deg, #faf5ff, #f5f3ff); border-color: #c4b5fd; }}
  .stock-card.has-high {{ background: linear-gradient(180deg, #fbf8ff, #ffffff 40%); }}
  .tag-vol {{ background: #ecfeff; color: #0e7490; border: 1px solid #67e8f9; }}
  .hl-tag-vol {{ background: #0891b2; color: #ffffff; }}
  .news-tag.us {{ background: #e0f2fe; color: #0369a1; }}
  .dim-fund {{ border-left-color: #64748b; }} .dim-fund .dim-label {{ background: #f1f5f9; color: #334155; }}
  html[data-theme="dark"] .rv-high, html[data-theme="dark"] .hl-tag-high {{ background: linear-gradient(135deg, #8b5cf6, #c026d3); }}
  html[data-theme="dark"] .tag-high {{ background: rgba(167,139,250,0.16); color: #ddd6fe; border-color: rgba(167,139,250,0.45); }}
  html[data-theme="dark"] .rev-row.is-high {{ background: rgba(139,92,246,0.13); border-color: rgba(167,139,250,0.42); }}
  html[data-theme="dark"] .stock-card.has-high {{ background: var(--card); }}
  html[data-theme="dark"] .tag-vol {{ background: rgba(34,211,238,0.14); color: #a5f3fc; border-color: rgba(34,211,238,0.4); }}
  html[data-theme="dark"] .news-tag.us {{ background: rgba(56,189,248,0.16); color: #7dd3fc; }}
  html[data-theme="dark"] .dim-fund .dim-label {{ background: rgba(148,163,184,0.16); color: #cbd5e1; }}
  /* 今日重點：放大點擊範圍（外觀不變） */
  .hl-name {{ position: relative; }}
  .hl-name::after {{ content: ""; position: absolute; inset: -9px -6px; }}
  @media (pointer: coarse) {{ .hl-name::after {{ inset: -12px -8px; }} }}
  .ma-chip[role="button"] {{ cursor: pointer; }}
  .ma-chip[role="button"]:focus-visible {{ outline: 2px solid #2563eb; outline-offset: 1px; }}
  .ma-chip.is-open {{ box-shadow: 0 0 0 1.5px currentColor inset; }}
  .ma-readout {{ flex-basis: 100%; font-size: 0.74rem; color: var(--text); font-weight: 600; padding: 2px 2px 0; font-variant-numeric: tabular-nums; }}
  .foot-rules {{ margin: 8px auto 6px; max-width: 760px; font-size: 0.74rem; color: var(--muted); line-height: 1.6; text-align: left; }}
  /* 法人：四項擠在同一行 */
  .inst-row {{ display: inline-flex; flex-wrap: nowrap; gap: 0 12px; white-space: nowrap; font-size: clamp(0.6rem, 2.7vw, 0.83rem); letter-spacing: -0.01em; vertical-align: baseline; max-width: 100%; overflow-x: auto; scrollbar-width: none; }}
  .inst-i {{ white-space: nowrap; }}
  .inst-u {{ color: var(--muted); }}
  @media (max-width: 520px) {{ .inst-u {{ display: none; }} .inst-row {{ gap: 0 8px; }} }}
  /* ===== 視覺層次優化 ===== */
  dl.kv {{ gap: 0 10px; }}
  dl.kv dt, dl.kv dd {{ padding: 5px 0; border-bottom: 1px solid #eef2f7; }}
  dl.kv dt:nth-last-of-type(1), dl.kv dd:nth-last-of-type(1) {{ border-bottom: 0; }}
  dl.kv dt {{ letter-spacing: 0.04em; }}
  .summary-grid .stat-card {{ border-top: 3px solid #e2e8f0; }}
  .summary-grid .stat-card:nth-child(1) {{ border-top-color: #f87171; }}
  .summary-grid .stat-card:nth-child(2) {{ border-top-color: #60a5fa; }}
  .summary-grid .stat-card:nth-child(3) {{ border-top-color: #fbbf24; }}
  .sc-price, .sc-header .price {{ font-variant-numeric: tabular-nums; letter-spacing: -0.01em; }}
  .strategy-callout, .advice {{ border-left-width: 3px; border-left-style: solid; }}
  .strategy-buy {{ border-left-color: #2563eb; }}
  .strategy-trim {{ border-left-color: #d97706; }}
  .strategy-watch {{ border-left-color: #94a3b8; }}
  @media (hover: hover) {{
    .stock-card {{ transition: box-shadow .18s ease, border-color .18s ease; }}
    .stock-card:hover {{ box-shadow: 0 6px 16px rgba(15, 23, 42, 0.09); }}
  }}
  html[data-theme="dark"] dl.kv dt, html[data-theme="dark"] dl.kv dd {{ border-bottom-color: #1f2b44; }}
  html[data-theme="dark"] .summary-grid .stat-card {{ border-top-color: #25324b; }}
  html[data-theme="dark"] .summary-grid .stat-card:nth-child(1) {{ border-top-color: #f87171; }}
  html[data-theme="dark"] .summary-grid .stat-card:nth-child(2) {{ border-top-color: #60a5fa; }}
  html[data-theme="dark"] .summary-grid .stat-card:nth-child(3) {{ border-top-color: #fbbf24; }}
  html[data-theme="dark"] .stock-card:hover {{ box-shadow: 0 6px 16px rgba(0, 0, 0, 0.45); }}
  /* ================= 視覺規格統一（色彩收斂／字級／圓角／間距） ================= */
  :root {{
    --bg: #EEF3F9; --card: #FFFFFF; --text: #17233B; --border: #DCE5F0; --muted: #5B6B82;
    --primary: #16365C; --link: #2563EB;
    --up: #D92D20; --up-bg: #FEF0EF; --down: #078A4B; --down-bg: #E6F4EA;
    --warn: #B54708; --warn-bg: #FFFAEB; --warn-bd: #FDBA74;
    --gold: #92400E; --gold-bg: #FEF3C7; --gold-bd: #F59E0B;
    --chip-bg: #E8EEF6; --chip-fg: #3A4B66; --chip-bd: #D2DCEA;
    --inner-bg: #F3F6FB; --r-card: 16px; --r-inner: 12px; --r-tag: 6px;
  }}
  html[data-theme="dark"] {{
    --bg: #0B1220; --card: #121E33; --text: #E6EEF8; --border: #24344D; --muted: #9FB0C6;
    --primary: #E6EEF8; --link: #60A5FA;
    --up: #FF6B5E; --up-bg: rgba(255,107,94,0.15); --down: #2FBF71; --down-bg: rgba(47,191,113,0.15);
    --warn: #FDBA74; --warn-bg: rgba(181,71,8,0.18); --warn-bd: rgba(253,186,116,0.40);
    --gold: #FCD34D; --gold-bg: rgba(245,158,11,0.18); --gold-bd: rgba(245,158,11,0.45);
    --chip-bg: rgba(159,176,198,0.14); --chip-fg: #C3D0E2; --chip-bd: rgba(159,176,198,0.28);
    --inner-bg: #17253D;
  }}
  body {{ background: var(--bg); color: var(--text); font-variant-numeric: tabular-nums; line-height: 1.65; }}

  /* 字級階層 */
  header h1 {{ font-size: 28px; font-weight: 700; line-height: 1.2; }}
  .news-title, .macro-title {{ font-size: 18px; font-weight: 700; letter-spacing: 0; color: var(--text); }}
  .sc-name {{ font-size: 17px; font-weight: 700; color: var(--text); }}
  .sc-price {{ font-size: 20px; font-weight: 700; }}
  .sc-price * {{ font-weight: inherit; }}
  .stat-card .v {{ font-weight: 700; }}
  .news-t {{ font-size: 15px; font-weight: 600; line-height: 1.5; }}
  .news-t a {{ color: var(--text); }}
  .news-list li {{ padding: 10px 0; }}
  .news-meta, .news-list .news-meta {{ font-size: 12px; font-weight: 400; }}
  .stat-card .k, .kpi-sub, .k-hint, .sc-code, .sc-sub, .inst-split, .group-meta {{ font-size: 12px; }}
  .stat-card .k {{ font-weight: 600; }}
  dl.kv {{ font-size: 13px; }}
  dl.kv dt {{ font-size: 12px; font-weight: 600; color: var(--muted); }}
  dl.kv dd {{ color: var(--text); }}
  dl.kv b, dl.kv b.up, dl.kv b.down, dl.kv b.flat {{ font-weight: 500; }}
  dl.kv dt, dl.kv dd {{ padding: 6px 0; border-bottom: 1px solid var(--border); }}
  dl.kv dt:nth-last-of-type(1), dl.kv dd:nth-last-of-type(1) {{ border-bottom: 0; }}
  .pc, .pc b, dd.rv .pc, .rv-up, .rv-down, .rv-flat {{ font-weight: 500; }}
  .rv-amt {{ font-weight: 600; }}
  dd.rv .rv-m {{ display: inline-block; min-width: 2.7em; }}
  dd.rv .rv-amt {{ display: inline-block; min-width: 3.9em; text-align: right; }}
  .advice, .strategy-callout {{ font-size: 14px; font-weight: 500; line-height: 1.65; color: var(--text); }}
  .advice::before {{ font-weight: 600; opacity: 1; color: var(--muted); }}
  .dim-val {{ font-size: 14px; line-height: 1.65; }}
  .dim-label {{ font-size: 12px; font-weight: 600; }}
  .hl-list li {{ font-size: 14px; line-height: 1.7; }}
  .hl-name {{ font-weight: 500; line-height: 1.7; color: var(--link); background: none; border: 0; border-radius: 0; padding: 0; text-decoration: underline; text-decoration-color: rgba(37,99,235,0.35); }}
  .hl-name:hover {{ color: var(--link); text-decoration-color: currentColor; }}

  /* 標籤統一：高 22、12px、600、左右 8、圓角 6、淺底深字 */
  .hl-tag, .tag-trim, .tag-high, .tag-up, .tag-down, .tag-vol, .tag-ok, .news-tag, .sector-tag, .badge, .vol-up-badge,
  .rv-high, dd.rv .rv-high, .hl-tag-high, .ev-chip, .dim-label {{
    display: inline-flex; align-items: center; min-height: 22px; line-height: 20px; font-size: 12px; font-weight: 600;
    padding: 0 8px; border-radius: var(--r-tag); border: 1px solid transparent; box-shadow: none; text-shadow: none; white-space: nowrap;
  }}
  .hl-tag {{ justify-content: center; margin-top: 0; }}
  /* 中性分類標籤 */
  .sector-tag, .news-tag.tw, .news-tag.us, .dim-label, .dim-tech .dim-label, .dim-flow .dim-label, .dim-fund .dim-label,
  .hl-tag-safe, .badge-watch, .act-watch .badge, .ev-chip {{ background: var(--chip-bg); color: var(--chip-fg); border-color: var(--chip-bd); }}
  .dim-item, .dim-tech, .dim-flow, .dim-fund {{ border-left-color: var(--border); }}
  /* 新高：金色（全站一致） */
  .rv-high, dd.rv .rv-high, .hl-tag-high, .tag-high, .hl-high {{ background: var(--gold-bg); color: var(--gold); border-color: var(--gold-bd); background-image: none; }}
  .dot-high {{ background: var(--gold-bd); box-shadow: none; }}
  /* 建議減碼：統一琥珀 */
  .hl-tag-trim, .tag-trim, .badge-trim, .hl-trim {{ background: var(--warn-bg); color: var(--warn); border-color: var(--warn-bd); }}
  .dot-trim {{ background: var(--warn); }}
  .kpi-warn {{ color: var(--warn); }}
  /* 偏多／主色 */
  .badge-buy, .hl-tag-buy {{ background: #E3ECFA; color: var(--primary); border-color: #9DB7DC; }}
  .dot-buy {{ background: var(--link); }}
  /* 爆量：中性深灰，不與減碼同色 */
  .tag-vol, .hl-tag-vol, .vol-up-badge {{ background: var(--chip-bg); color: var(--primary); border-color: var(--chip-fg); }}
  .dot-vol {{ background: #475569; }}
  /* 漲跌：色字＋淺底，無實心塊 */
  .hl-tag-up, .tag-up {{ background: var(--up-bg); color: var(--up); border-color: transparent; }}
  .tag-down, .tag-ok {{ background: var(--down-bg); color: var(--down); border-color: transparent; }}
  .limit-up-price {{ background-color: var(--up-bg); color: var(--up); font-weight: 700; border-radius: var(--r-tag); }}
  .limit-down-price {{ background-color: var(--down-bg); color: var(--down); font-weight: 700; border-radius: var(--r-tag); }}
  .price-up, .rv-up {{ color: var(--up); }} .price-down, .rv-down {{ color: var(--down); }}
  .price-up, .price-down, .price-flat {{ font-weight: inherit; }}
  html[data-theme="dark"] .badge-buy, html[data-theme="dark"] .hl-tag-buy {{ background: rgba(96,165,250,0.16); color: #BFDBFE; border-color: rgba(96,165,250,0.45); }}
  html[data-theme="dark"] .tag-vol, html[data-theme="dark"] .hl-tag-vol, html[data-theme="dark"] .vol-up-badge {{ color: var(--text); border-color: var(--chip-bd); background: var(--chip-bg); }}
  html[data-theme="dark"] .dot-vol {{ background: #9FB0C6; }}
  html[data-theme="dark"] .rv-high, html[data-theme="dark"] .hl-tag-high, html[data-theme="dark"] .tag-high, html[data-theme="dark"] .hl-high {{ background: var(--gold-bg); background-image: none; color: var(--gold); border-color: var(--gold-bd); }}
  html[data-theme="dark"] .tag-trim, html[data-theme="dark"] .badge-trim {{ background: var(--warn-bg); color: var(--warn); border-color: var(--warn-bd); }}
  html[data-theme="dark"] .tag-up {{ background: var(--up-bg); color: var(--up); border-color: transparent; }}
  html[data-theme="dark"] .tag-down, html[data-theme="dark"] .tag-ok {{ background: var(--down-bg); color: var(--down); border-color: transparent; }}
  html[data-theme="dark"] .news-tag.tw, html[data-theme="dark"] .news-tag.us, html[data-theme="dark"] .sector-tag, html[data-theme="dark"] .dim-label,
  html[data-theme="dark"] .dim-tech .dim-label, html[data-theme="dark"] .dim-flow .dim-label, html[data-theme="dark"] .dim-fund .dim-label,
  html[data-theme="dark"] .badge-watch, html[data-theme="dark"] .act-watch .badge, html[data-theme="dark"] .ev-chip {{ background: var(--chip-bg); color: var(--chip-fg); border-color: var(--chip-bd); }}
  html[data-theme="dark"] .limit-up-price {{ background-color: var(--up-bg); }}
  html[data-theme="dark"] .limit-down-price {{ background-color: var(--down-bg); }}

  /* 卡片：1px 邊框＋輕陰影（深色只用邊框）；圓角 16／12／6／999 */
  .stock-card, .stat-card, .news-panel, .macro-details {{ background: var(--card); border: 1px solid var(--border); border-radius: var(--r-card); box-shadow: 0 1px 2px rgba(23,35,59,0.06); padding: 16px; }}
  .stock-card, .stock-card.act-buy, .stock-card.has-high {{ border-left: 1px solid var(--border); background: var(--card); }}
  .stock-card.act-trim {{ border-left: 3px solid #D97706; }}
  html[data-theme="dark"] .stock-card.act-trim {{ border-left-color: #F59E0B; }}
  html[data-theme="dark"] .stock-card, html[data-theme="dark"] .stat-card, html[data-theme="dark"] .news-panel, html[data-theme="dark"] .macro-details,
  html[data-theme="dark"] .stock-card:hover {{ box-shadow: none; }}
  .summary-grid .stat-card, html[data-theme="dark"] .summary-grid .stat-card {{ border-top: 1px solid var(--border); }}
  .advice, .strategy-callout, .strategy-buy, .strategy-trim, .strategy-watch, .act-buy .advice, .act-trim .advice {{
    background: var(--inner-bg); color: var(--text); border: 0; border-left: 0; box-shadow: none; border-radius: var(--r-inner); padding: 8px 12px; }}
  html[data-theme="dark"] .advice, html[data-theme="dark"] .act-buy .advice, html[data-theme="dark"] .act-trim .advice {{ background: var(--inner-bg); color: var(--text); box-shadow: none; }}
  .dim-item, .cat-box, .stale-banner, .rev-row {{ border-radius: var(--r-inner); }}
  html[data-theme="dark"] .dim-item, html[data-theme="dark"] .cat-box {{ background: var(--inner-bg); border-color: var(--border); }}
  .ma-chip, .ma-pill, .filter-btn {{ border-radius: 999px; }}
  .filter-btn {{ min-height: 40px; padding-top: 0; padding-bottom: 0; }}
  .stock-card:hover {{ box-shadow: 0 2px 8px rgba(23,35,59,0.10); }}

  /* 間距（4px 為單位）：頁邊 16、卡內 16、列距 12、區塊 24 */
  .news-panel, .macro-details, .summary-grid {{ margin-bottom: 24px; }}
  .stale-banner {{ margin-bottom: 16px; }}

  /* 法人四欄等寬，合計欄左分隔線＋淺底 */
  .inst-row {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0; width: 100%; max-width: 30em; font-size: 12px; letter-spacing: 0; overflow-x: auto; }}
  .inst-i {{ padding: 0 6px; white-space: nowrap; }}
  .inst-i:first-child {{ padding-left: 0; }}
  .inst-i:last-child {{ border-left: 1px solid var(--border); background: var(--inner-bg); border-radius: 0 6px 6px 0; }}
  @media (min-width: 521px) {{ .inst-row {{ font-size: 13px; }} }}
  dd.rv {{ font-size: 12px; }}
  @media (min-width: 521px) {{ dd.rv {{ font-size: 13px; }} }}
  dd.rv .rv-main {{ gap: 0 8px; }}

  /* 深淺切換鈕：中性色，不再有黃色光暈 */
  .theme-toggle, .theme-toggle:hover, html[data-theme="dark"] .theme-toggle, html[data-theme="dark"] .theme-toggle:hover {{
    background: rgba(255,255,255,0.12); border: 1px solid rgba(255,255,255,0.35); color: #F1F5F9; box-shadow: none; filter: none; transform: none; }}
  .theme-toggle:hover, html[data-theme="dark"] .theme-toggle:hover {{ background: rgba(255,255,255,0.20); }}
  .theme-toggle:focus-visible {{ outline: 2px solid #93C5FD; }}
  .stock-card, .stat-card, .news-panel {{ padding: 16px; }}
  .macro-details {{ padding: 0; }}
  .summary-grid .stat-card:nth-child(n), html[data-theme="dark"] .summary-grid .stat-card:nth-child(n) {{ border-top-color: var(--border); }}
  @media (max-width: 520px) {{
    .summary-grid .stat-card:not(.full-mobile) {{ padding: 12px 10px; }}
    .summary-grid .stat-card:not(.full-mobile) .v {{ font-size: 17px; white-space: nowrap; }}
  }}
  dd.rv .rv-amt {{ min-width: 3em; text-align: left; }}
  dd.rv .rv-m {{ min-width: 2.6em; }}
  .inst-i {{ padding: 0 4px; }}
  .macro-details, html[data-theme="dark"] .macro-details, html[data-theme="dark"] .macro-panel {{ background: var(--card); border: 1px solid var(--border); border-left: 1px solid var(--border); }}
  .macro-details.has-tomorrow, html[data-theme="dark"] .macro-details.has-tomorrow {{ background: var(--card); border: 1px solid var(--border); border-left: 3px solid #D97706; }}
  .macro-summary {{ background: transparent; }}
  .macro-countdown, .macro-card.urgent .macro-countdown {{ background: var(--chip-bg); color: var(--chip-fg); border: 1px solid var(--chip-bd); font-size: 12px; font-weight: 600; }}
  .macro-card.urgent .macro-countdown {{ background: var(--warn-bg); color: var(--warn); border-color: var(--warn-bd); }}
  .stale-banner, html[data-theme="dark"] .stale-banner {{ background: var(--warn-bg); border: 1px solid var(--warn-bd); color: var(--warn); font-size: 13px; }}
  .macro-impact, html[data-theme="dark"] .macro-impact {{ font-size: 12px; font-weight: 600; }}
  .macro-title, .macro-panel .macro-title, html[data-theme="dark"] .macro-title {{ color: var(--text); font-size: 18px; font-weight: 700; }}
  .macro-sub, .macro-panel .macro-sub, html[data-theme="dark"] .macro-sub {{ color: var(--muted); font-size: 12px; }}
  .chevron, html[data-theme="dark"] .chevron, .macro-more > summary, html[data-theme="dark"] .macro-more > summary {{ color: var(--muted); }}
  .summary-pill, html[data-theme="dark"] .summary-pill {{ background: var(--chip-bg); color: var(--chip-fg); border: 1px solid var(--chip-bd); font-size: 12px; font-weight: 600; box-shadow: none; }}
  .inst-u {{ display: none; }}
  .inst-row {{ max-width: none; }}
  @media (max-width: 380px) {{
    .inst-row, dd.rv {{ font-size: 11px; }}
    .inst-i {{ padding: 0 2px; }}
    dd.rv .rv-main {{ gap: 0 5px; }}
    dd.rv .rv-m {{ min-width: 2.3em; }}
    dd.rv .rv-amt {{ min-width: 2.4em; }}
  }}
  .kpi-warn, html[data-theme="dark"] .kpi-warn {{ color: var(--warn); }}
  /* ================= 視覺修正 v2 ================= */
  :root {{
    --gold: #854D0E; --gold-bg: #FEF9C3; --gold-bd: #EAB308;
    --warn: #9A3412; --warn-bg: #FFF7ED; --warn-bd: #EA580C;
    --warn-line: #F0A27A; --vol: #2563EB; --vol-bg: #EFF6FF; --vol-fg: #1D4ED8; --vol-bd: #93C5FD;
    --solid-up: #D92D20; --solid-down: #078A4B;
  }}
  html[data-theme="dark"] {{
    --gold: #FDE047; --gold-bg: rgba(234,179,8,0.18); --gold-bd: rgba(234,179,8,0.5);
    --warn: #FB923C; --warn-bg: rgba(234,88,12,0.18); --warn-bd: rgba(234,88,12,0.5);
    --warn-line: rgba(251,146,60,0.55); --vol: #3B82F6; --vol-bg: rgba(59,130,246,0.18); --vol-fg: #93C5FD; --vol-bd: rgba(59,130,246,0.5);
    --solid-up: #D92D20; --solid-down: #078A4B;
  }}
  /* 一、首屏：新聞降權重 */
  .news-t {{ font-size: 14px; font-weight: 500; line-height: 1.5; }}
  .news-list li {{ padding: 8px 0; }}
  .news-meta, .news-list .news-meta {{ font-size: 12px; color: var(--muted); }}
  .news-block .news-list a, .news-list a {{ font-size: 14px; font-weight: 500; }}
  .news-panel .news-t a {{ font-weight: 500; }}
  .news-panel {{ padding: 14px 16px; }}
  @media (max-width: 520px) {{
    .news-panel, .macro-details, .summary-grid {{ margin-bottom: 16px; }}
    .news-panel {{ padding: 12px 14px; }}
    .news-head {{ margin-bottom: 0; }}
    .macro-summary {{ padding-top: 10px; padding-bottom: 10px; }}
  }}
  /* 二、金色／琥珀拉開；金色只給新高 */
  .stock-card.act-trim, .macro-details.has-tomorrow, html[data-theme="dark"] .stock-card.act-trim, html[data-theme="dark"] .macro-details.has-tomorrow {{ border-left-color: var(--warn-line); }}
  .ma-chip.cross, .ma-pill.ma-cross-up, .ma-pill.ma-cross-down {{ color: inherit; }}
  /* 三、漲停／跌停：實心色塊、白字、寬度依文字收合 */
  .limit-up-price, html[data-theme="dark"] .limit-up-price, .tag-up, html[data-theme="dark"] .tag-up {{
    background: var(--solid-up); background-color: var(--solid-up); color: #FFFFFF; border-color: var(--solid-up); }}
  .limit-down-price, html[data-theme="dark"] .limit-down-price, .tag-down, html[data-theme="dark"] .tag-down {{
    background: var(--solid-down); background-color: var(--solid-down); color: #FFFFFF; border-color: var(--solid-down); }}
  .limit-up-price, .limit-down-price {{ display: inline-block; padding: 0 8px; border-radius: 6px; font-weight: 700; line-height: 1.35; }}
  .hl-tag.tag-up, .hl-tag.tag-down {{ min-width: 0; width: fit-content; justify-self: start; }}
  /* 四、卡片重心 */
  .rank, .rank.top {{ background: var(--chip-bg); color: var(--primary); border: 1px solid var(--chip-bd); }}
  html[data-theme="dark"] .rank, html[data-theme="dark"] .rank.top {{ background: var(--chip-bg); color: var(--text); }}
  html[data-theme="dark"] .ma-chip.chip-up {{ color: var(--up); }}
  html[data-theme="dark"] .ma-chip.chip-down {{ color: var(--down); }}
  html[data-theme="dark"] .ma-pill.ma-txt-up, html[data-theme="dark"] .ma-txt-up {{ color: var(--up); }}
  html[data-theme="dark"] .ma-pill.ma-txt-down, html[data-theme="dark"] .ma-txt-down {{ color: var(--down); }}
  /* 五、爆量：主色藍（與減碼琥珀、觀察灰分開） */
  .dot-vol, html[data-theme="dark"] .dot-vol {{ background: var(--vol); }}
  .dot-buy {{ background: var(--primary); }}
  html[data-theme="dark"] .dot-buy {{ background: #BFDBFE; }}
  .tag-vol, .hl-tag-vol, .vol-up-badge, html[data-theme="dark"] .tag-vol, html[data-theme="dark"] .hl-tag-vol, html[data-theme="dark"] .vol-up-badge {{
    background: var(--vol-bg); color: var(--vol-fg); border-color: var(--vol-bd); }}
  /* 六、細節：今日重點股名淺色底線、數字對齊 */
  .hl-name {{ text-decoration-color: rgba(37,99,235,0.22); text-decoration-thickness: 1px; text-underline-offset: 4px; }}
  html[data-theme="dark"] .hl-name {{ text-decoration-color: rgba(96,165,250,0.3); color: var(--link); }}
  .inst-row, dd.rv, .inst-i, .pc {{ font-variant-numeric: tabular-nums; }}
  dd.rv .rv-amt {{ min-width: 3.6em; }}
  @media (min-width: 521px) {{ dd.rv .pc {{ min-width: 6.2em; display: inline-block; }} dd.rv .rv-tail .pc {{ min-width: 0; }} }}
  @media (max-width: 380px) {{ dd.rv .rv-amt {{ min-width: 2.8em; }} }}
  @media (max-width: 520px) {{
    header {{ padding-top: 12px; padding-bottom: 12px; margin-bottom: 12px; }}
    header h1 {{ font-size: 26px; }}
    .news-list li {{ padding: 6px 0; }}
    .news-meta, .news-list .news-meta {{ line-height: 1.3; }}
    .news-panel {{ padding: 10px 14px 8px; margin-bottom: 12px; }}
    .macro-details {{ margin-bottom: 12px; }}
    .macro-summary {{ padding-top: 8px; padding-bottom: 8px; }}
    .stale-banner {{ padding: 6px 10px; margin-bottom: 12px; }}
  }}
  /* ===== 留白收緊 ===== */
  .inst-row {{ display: inline-flex; width: auto; max-width: 100%; gap: 0 12px; }}
  .inst-i {{ padding: 0; }}
  .inst-i:last-child {{ padding: 0 8px; margin-left: 2px; }}
  dd.rv .rv-m {{ min-width: 0; }}
  dd.rv .rv-amt {{ min-width: 0; text-align: left; }}
  dd.rv .pc, dd.rv .rv-tail .pc {{ min-width: 0; display: inline; }}
  dd.rv .rv-main {{ gap: 0 8px; flex-wrap: nowrap; }}
  dd.rv .rv-main > * {{ flex: 0 0 auto; }}
  .ma-chip {{ padding-left: 8px; padding-right: 8px; }}
  @media (max-width: 520px) {{
    .inst-row {{ gap: 0 10px; }}
    dd.rv .rv-main {{ gap: 0 6px; }}
  }}
  @media (max-width: 380px) {{
    .inst-row {{ gap: 0 6px; }}
    dd.rv .rv-main {{ gap: 0 4px; }}
  }}
  /* 詳細分析：技術／籌碼／基本面三色還原 */
  .dim-item.dim-tech {{ border-left-color: #ef4444; }}
  .dim-item.dim-flow {{ border-left-color: #3b82f6; }}
  .dim-item.dim-fund {{ border-left-color: #8b5cf6; }}
  .dim-tech .dim-label {{ background: #fef2f2; color: #b91c1c; border-color: #fecaca; }}
  .dim-flow .dim-label {{ background: #eff6ff; color: #1d4ed8; border-color: #bfdbfe; }}
  .dim-fund .dim-label {{ background: #f5f3ff; color: #6d28d9; border-color: #ddd6fe; }}
  html[data-theme="dark"] .dim-tech .dim-label {{ background: rgba(248,113,113,0.16); color: #fca5a5; border-color: rgba(248,113,113,0.4); }}
  html[data-theme="dark"] .dim-flow .dim-label {{ background: rgba(59,130,246,0.18); color: #93c5fd; border-color: rgba(59,130,246,0.45); }}
  html[data-theme="dark"] .dim-fund .dim-label {{ background: rgba(167,139,250,0.18); color: #c4b5fd; border-color: rgba(167,139,250,0.45); }}
  /* 法人、均線兩列不要底線 */
  dl.kv dt.no-line, dl.kv dd.no-line {{ border-bottom: 0; }}
  /* 當天剛站上／跌破均線：實心色塊，比一般站上／低於更明顯 */
  .ma-chip.cross.chip-up, html[data-theme="dark"] .ma-chip.cross.chip-up, .ma-pill.ma-cross-up, html[data-theme="dark"] .ma-pill.ma-cross-up {{
    background: var(--solid-up); border-color: var(--solid-up); color: #FFFFFF; font-weight: 700; }}
  .ma-chip.cross.chip-down, html[data-theme="dark"] .ma-chip.cross.chip-down, .ma-pill.ma-cross-down, html[data-theme="dark"] .ma-pill.ma-cross-down {{
    background: var(--solid-down); border-color: var(--solid-down); color: #FFFFFF; font-weight: 700; }}
  .ma-chip.cross.is-open {{ box-shadow: 0 0 0 2px var(--card), 0 0 0 3.5px currentColor; }}
  /* 手機：新聞超過 3 則先折疊 */
  .news-more {{ display: none; }}
  @media (max-width: 520px) {{
    .news-fold:not(.open) .news-extra {{ display: none; }}
    .news-more {{ display: inline-flex; align-items: center; margin-top: 4px; min-height: 32px; padding: 0 12px; border-radius: 999px;
      border: 1px solid var(--border); background: var(--card); color: var(--link); font: inherit; font-size: 12px; font-weight: 600; cursor: pointer; }}
  }}
  /* 今日重點：新增分類 */
  .tag-drop, html[data-theme="dark"] .tag-drop {{ background: var(--down-bg); color: var(--down); border-color: transparent; }}
  .tag-event, html[data-theme="dark"] .tag-event {{ background: var(--chip-bg); color: var(--chip-fg); border-color: var(--chip-bd); }}
  /* 回到頂部 */
  .to-top {{ position: fixed; right: 14px; bottom: calc(16px + env(safe-area-inset-bottom, 0px)); width: 44px; height: 44px; border-radius: 999px;
    border: 1px solid var(--border); background: var(--card); color: var(--primary); font-size: 20px; line-height: 1; cursor: pointer; z-index: 60;
    box-shadow: 0 2px 8px rgba(23,35,59,0.18); opacity: 0; pointer-events: none; transform: translateY(8px); transition: opacity .2s, transform .2s; }}
  .to-top.show {{ opacity: 1; pointer-events: auto; transform: none; }}
  html[data-theme="dark"] .to-top {{ box-shadow: none; }}
  @media print {{ .to-top {{ display: none; }} }}
  @media (max-width: 520px) {{
    .news-more {{ display: flex; justify-content: center; width: 100%; min-height: 40px; margin-top: 6px; border-radius: 10px;
      background: var(--inner-bg); border: 1px solid var(--border); color: var(--link); font-size: 13px; }}
    .news-more::after {{ content: "▾"; margin-left: 6px; }}
    .news-fold.open .news-more::after {{ content: "▴"; }}
  }}
  /* ===== 全站檢視：對比與細節 ===== */
  :root {{ --up: #C9271B; --down: #067A43; --solid-up: #C9271B; --solid-down: #067A43; }}
  html[data-theme="dark"] {{ --muted: #AABACF; --up: #FF6B5E; --down: #2FBF71; --solid-up: #C9271B; --solid-down: #067A43; }}
  .ma-txt-up {{ color: var(--up); }}
  .ma-txt-down {{ color: var(--down); }}
  .ma-chip.chip-up {{ color: var(--up); }}
  .ma-chip.chip-down {{ color: var(--down); }}
  .hl-sep {{ color: var(--muted); }}
  .news-t, .news-list a, .hl-v, .sc-name, .advice, .dim-val {{ overflow-wrap: anywhere; }}
  html[data-theme="dark"] .news-meta, html[data-theme="dark"] .news-list .news-meta, html[data-theme="dark"] .k-hint,
  html[data-theme="dark"] .sc-sub, html[data-theme="dark"] .hl-sep {{ color: #AABACF; }}
  /* 跳轉閃爍：深色模式不可變白；事件區塊也閃 */
  html[data-theme="dark"] .stock-card.flash, html[data-theme="dark"] tr.flash {{ animation-name: flash-dark; }}
  @keyframes flash-dark {{ 0%, 40% {{ box-shadow: 0 0 0 3px #3B82F6; background-color: #1e3a5f; }} 100% {{ box-shadow: none; }} }}
  .cat-event.flash {{ animation: flash-ev 2s ease; }}
  @keyframes flash-ev {{ 0%, 50% {{ box-shadow: 0 0 0 3px #60a5fa; }} 100% {{ box-shadow: none; }} }}
  .ev-src {{ display: block; font-size: 0.72rem; line-height: 1.4; color: var(--muted); text-decoration: none; overflow-wrap: anywhere; }}
  a.ev-src {{ text-decoration: underline; text-underline-offset: 2px; }}
</style>
</head>
<body>
<div class="container">
  <header>
    <div class="brand">
      {LOGO_SVG_INLINE}
      <div class="brand-text">
        <h1>持股日報 <span class="brand-en">TW Portfolio Daily</span></h1>
        <p class="brand-sub">均線・三大法人・月營收・隔日操作建議</p>
      </div>
    </div>
    <div class="meta">
      <span class="meta-chip">行情 {latest_market_date}</span>
      <span class="meta-chip">法人 {inst_date}</span>
      <span class="meta-chip">更新 {generated_at[5:16]}<span class="rel-time" data-ts="{generated_iso}"></span></span>
    </div>
    <button type="button" class="theme-toggle" id="themeToggle" aria-label="切換深色／淺色模式" title="切換深色／淺色模式">
      <svg class="ico-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>
      <svg class="ico-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>
    </button>
  </header>

  <!-- 先看大盤：財經要聞、總經行事曆；再看持股：KPI、今日重點、個股 -->
  {news_panel_html}

  {macro_html}

  {stale_html}

  <div class="summary-grid">
    <div class="stat-card">
      <div class="k">今日漲跌</div>
      <div class="v"><span class="price-up">{up_count} 漲</span> <span class="price-down">{down_count} 跌</span>{flat_span}</div>
      <div class="kpi-sub">共 {len(rows)} 檔持股</div>
    </div>
    <div class="stat-card">
      <div class="k">站上月線</div>
      <div class="v">{above20_count}<small> / {len(rows)} 檔</small></div>
      <div class="kpi-sub">季線之上 {above60_count} 檔</div>
    </div>
    <div class="stat-card">
      <div class="k">建議減碼</div>
      <div class="v"><span class="{'kpi-warn' if trim_count else 'price-flat'}">{trim_count}</span><small> 檔</small></div>
      <div class="kpi-sub">明顯放量 {vol_count} 檔</div>
    </div>
    <div class="stat-card full-mobile">
      <div class="k">今日重點<span class="k-hint">點股名可跳到該檔</span></div>
      {alert_banner_html}
    </div>
  </div>

  <div class="filter-bar" role="tablist" aria-label="依建議篩選">
    <button class="filter-btn active" onclick="filterByAction('all', this)">全部 {len(rows)}</button>
    <button class="filter-btn" onclick="filterByAction('trim', this)"><span class="fdot dot-trim"></span>減碼 {sum(1 for r in rows if r['action_type']=='trim')}</button>
    <button class="filter-btn" onclick="filterByAction('buy', this)"><span class="fdot dot-buy"></span>偏多 {sum(1 for r in rows if r['action_type']=='buy')}</button>
    <button class="filter-btn" onclick="filterByAction('watch', this)"><span class="fdot dot-watch"></span>觀察 {sum(1 for r in rows if r['action_type']=='watch')}</button>
    <button class="filter-btn" onclick="filterByAction('vol_surge', this)"><span class="fdot dot-vol"></span>爆量 {sum(1 for r in rows if r.get('vol_surge'))}</button>
  </div>

  <section class="mobile-list" id="mobileList">
    {"".join(mobile_cards_html)}
  </section>

  <footer>
    <div class="foot-brand">{LOGO_SVG_INLINE.replace('logo-bg', 'logo-bg2')}<span>持股日報</span></div>
    資料來源：Yahoo Finance 行情、證交所／櫃買中心三大法人、月營收（公開資訊觀測站為主，OpenAPI 補充）、Google News。<br>
    <div class="foot-rules">判準：法人買賣超單位為張；爆量＝成交量 ≥ 20 日均量 2 倍（放量 ≥ 1.5 倍）；漲停／跌停標示＝單日漲跌幅 ≥ +9.6%／≤ −9.6%。<b>建議減碼</b>＝單日跌幅 ≥ 5% 或跌破均線，且法人賣超或基本面轉弱（或跌幅 ≥ 7%）；<b>偏多加碼／續抱</b>＝站上月線或剛突破均線、基本面佳、法人合計不賣且未跌破季線；其餘為<b>觀察</b>。財經要聞僅收發稿時間 24 小時內者，個股新聞僅收 7 天內且標題提及該公司者。</div>
    免責聲明：本頁面由自動化腳本產出，僅供個人投資追蹤參考，不構成買賣建議。
  </footer>
  <button type="button" id="toTop" class="to-top" aria-label="回到頂部" title="回到頂部">↑</button>
</div>

<script>
  let currentAction = 'all';
  let currentSector = 'all';

  function applyCombinedFilters() {{
    document.querySelectorAll('[data-action]').forEach(el => {{
      const isSurge = el.getAttribute('data-vol-surge') === '1';
      const matchAction = (currentAction === 'all')
        || (currentAction === 'vol_surge' && isSurge)
        || (el.getAttribute('data-action') === currentAction);
      let matchSector = true;
      if (currentSector.startsWith('p:')) matchSector = el.getAttribute('data-sector') === currentSector.slice(2);
      else if (currentSector.startsWith('s:')) matchSector = el.getAttribute('data-sub') === currentSector.slice(2);
      el.style.display = (matchAction && matchSector) ? '' : 'none';
    }});
    if (window.layoutCards) window.layoutCards();
  }}

  // 展開卡片只延伸自己那一欄：展開的卡片以負 margin 不撐高所在列（其餘欄位列高與對齊不變），
  // 同欄下方的卡片整體往下位移多出的高度。單欄（手機）時不處理。
  (function () {{
    const list = document.getElementById('mobileList');
    if (!list) return;
    const cards = Array.from(list.querySelectorAll(':scope > .stock-card'));
    const isOpen = c => !!c.querySelector('.more-details[open]');
    window.layoutCards = function () {{
      list.classList.remove('measure-closed');
      cards.forEach(c => {{ c.style.marginBottom = ''; c.style.transform = ''; c.style.alignSelf = ''; c.style.minHeight = '';
        const dd = c.querySelector('.more-details'); if (dd) dd.style.marginTop = ''; }});
      list.style.paddingBottom = '';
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
      vis.forEach(c => {{ if (isOpen(c)) sumTop.set(c, c.querySelector('.more-summary').getBoundingClientRect().top - c.getBoundingClientRect().top); }});
      list.classList.remove('measure-closed');
      rows.forEach((r, ri) => r.forEach(c => {{
        if (isOpen(c)) {{
          c.style.alignSelf = 'start';
          const dd = c.querySelector('.more-details'), sm = c.querySelector('.more-summary');
          dd.style.marginTop = '0px';
          const top0 = sm.getBoundingClientRect().top - c.getBoundingClientRect().top;
          dd.style.marginTop = Math.max(0, sumTop.get(c) - top0) + 'px';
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
    currentAction = type;
    document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    applyCombinedFilters();
  }}

  document.addEventListener('click', e => {{
    const chip = e.target.closest && e.target.closest('.ma-chip[data-tip]');
    if (!chip) return;
    const row = chip.parentElement;
    let out = row.querySelector('.ma-readout');
    const was = chip.classList.contains('is-open');
    row.querySelectorAll('.ma-chip').forEach(c => {{ c.classList.remove('is-open'); c.setAttribute('aria-pressed', 'false'); }});
    if (was) {{ if (out) out.remove(); return; }}
    if (!out) {{ out = document.createElement('span'); out.className = 'ma-readout'; out.setAttribute('role', 'status'); row.appendChild(out); }}
    chip.classList.add('is-open'); chip.setAttribute('aria-pressed', 'true');
    out.textContent = chip.dataset.tip;
    if (window.layoutCards) window.layoutCards();
  }});
  document.addEventListener('keydown', e => {{
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('.ma-chip[role="button"]')) {{
      e.preventDefault(); e.target.click();
    }}
  }});
  document.addEventListener('click', e => {{
    const btn = e.target.closest && e.target.closest('.news-more');
    if (!btn) return;
    const box = btn.closest('.news-fold');
    const open = box.classList.toggle('open');
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    btn.textContent = open ? '收合' : '再看 ' + btn.dataset.n + ' 則';
    if (window.layoutCards) window.layoutCards();
  }});
  (function () {{
    const b = document.getElementById('toTop');
    if (!b) return;
    const upd = () => b.classList.toggle('show', window.scrollY > 600);
    window.addEventListener('scroll', upd, {{ passive: true }});
    b.addEventListener('click', () => window.scrollTo({{ top: 0, behavior: 'smooth' }}));
    upd();
  }})();
  // 久未重新整理的分頁：回到前景時若頁面已超過 30 分鐘就自動重新載入，避免看到舊行情
  (function () {{
    const loadedAt = Date.now();
    document.addEventListener('visibilitychange', () => {{
      if (document.visibilityState === 'visible' && Date.now() - loadedAt > 30 * 60 * 1000) location.reload();
    }});
  }})();
  function jumpToStock(ticker, focus) {{
    // 重設篩選，找到目前畫面上可見（手機卡片或電腦表格）的那一檔
    currentAction = 'all'; currentSector = 'all';
    document.querySelectorAll('.filter-btn').forEach((b, i) => b.classList.toggle('active', i === 0));
    document.querySelectorAll('[data-filter]').forEach(b => b.classList.remove('active'));
    applyCombinedFilters();
    const target = Array.from(document.querySelectorAll('[data-ticker="' + ticker + '"]'))
      .find(el => el.offsetParent !== null);
    if (!target) return;
    target.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
    const more = target.querySelector('.more-details');
    if (more) more.open = true;
    if (window.layoutCards) window.layoutCards();
    target.classList.remove('flash'); void target.offsetWidth; target.classList.add('flash');
    if (focus === 'ev') {{
      // 直接帶到「即將事件」區塊並閃一下，不用自己在展開的卡片裡找
      setTimeout(() => {{
        const ev = target.querySelector('.cat-event');
        if (!ev) return;
        const y = ev.getBoundingClientRect().top + window.scrollY - 140;
        window.scrollTo({{ top: Math.max(0, y), behavior: 'smooth' }});
        ev.classList.remove('flash'); void ev.offsetWidth; ev.classList.add('flash');
      }}, 450);
    }}
  }}

  (function showRelativeTime() {{
    const el = document.querySelector('.rel-time');
    if (!el) return;
    const ts = Date.parse(el.dataset.ts);
    if (isNaN(ts)) return;
    const mins = Math.round((Date.now() - ts) / 60000);
    let txt;
    if (mins < 1) txt = '剛剛';
    else if (mins < 60) txt = mins + ' 分鐘前';
    else if (mins < 60 * 48) txt = Math.round(mins / 60) + ' 小時前';
    else txt = Math.round(mins / 1440) + ' 天前';
    el.textContent = '・' + txt;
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
    try:
        backfill_revenue_history(revenue_history, [it["ticker"].split(".")[0] for it in PORTFOLIO])
    except Exception as exc:
        print(f"[WARN] 月營收歷史補齊失敗：{exc}")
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
        _ev_pool = list(news_items)
        for _n in _RAW_STOCK_NEWS.get(item["ticker"], []):
            if item["name"] in _n.get("title", "") and all(_n["title"] != x["title"] for x in _ev_pool):
                _ev_pool.append(_n)
        catalysts = extract_stock_catalysts(item, _ev_pool)
        rev_info = revenue_map.get(stock_code)
        off_month = _ym_month(rev_info.get("ym", "")) if rev_info else None
        cand_months = {m for m in (off_month, (off_month % 12) + 1 if off_month else None) if m}
        if not cand_months:
            cand_months = {(datetime.now(TZ_TW).month - 2) % 12 + 1}
        rev_news = get_revenue_news(item, cand_months, news_cache, generated_at)
        _extra = [n for n in _RAW_STOCK_NEWS.get(item["ticker"], []) + news_items if item["name"][:2] in n.get("title", "")]
        news_pool = rev_news + [n for n in _extra if all(n["title"] != x["title"] for x in rev_news)]
        news_pool = [n for n in news_pool if rev_news_fresh(n)]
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
        if rev_high and news_rev and rev_high_month not in (None, news_rv_month(news_rev)):
            rev_high, rev_high_month, rev_high_news = None, None, None   # 新高屬於舊月份，卡片主列顯示的是較新月份，不再標示
        results.append({
            **item, **metrics, **catalysts, "news": news_items,
            "revenue": rev_info, "revenue_news": news_rev,
            "revenue_high": rev_high, "revenue_high_month": rev_high_month, "revenue_high_news": rev_high_news,
        })
        time.sleep(0.15)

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

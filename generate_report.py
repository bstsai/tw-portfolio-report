from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import yfinance as yf

TZ_TW = ZoneInfo("Asia/Taipei")

# 依投資比重由高至低排列（與截圖順序一致）
PORTFOLIO = [
    {"rank": 1, "name": "聯亞", "ticker": "3081.TWO", "note": "矽光擴產題材，觀察 2027 產能進度與高毛利折舊影響。"},
    {"rank": 2, "name": "瑞祺電通", "ticker": "6416.TW", "note": "法說釋出 BB 值與長約利多，留意零組件成本轉嫁進度。"},
    {"rank": 3, "name": "雍智科技", "ticker": "6683.TWO", "note": "獲利創高後短線震盪放大，嚴守月線支撐與獲利了結紀律。"},
    {"rank": 4, "name": "台積電", "ticker": "2330.TW", "note": "基本面與權值核心，留意除息時程與均線多頭排列。"},
    {"rank": 5, "name": "安碁資訊", "ticker": "6690.TWO", "note": "Q4 資安專案驗收旺季，觀察年底營收認列動能。"},
    {"rank": 6, "name": "旺矽", "ticker": "6223.TWO", "note": "明年成長預期強勁但高價股震盪大，留意整數關卡與月線。"},
    {"rank": 7, "name": "台達電", "ticker": "2308.TW", "note": "AI 電源與散熱中線偏多，觀察 Q4 旺季與關卡支撐。"},
    {"rank": 8, "name": "宏觀", "ticker": "6568.TWO", "note": "光通訊與車用 ASIC 穩健，處於區間震盪整理格局。"},
    {"rank": 9, "name": "久元", "ticker": "6261.TWO", "note": "半導體設備擴產中，留意資本支出對股利配發率影響。"},
    {"rank": 10, "name": "緯創", "ticker": "3231.TW", "note": "AI 伺服器組裝主力，觀察季線防守與法人籌碼流向。"},
    {"rank": 11, "name": "力旺", "ticker": "3529.TWO", "note": "先進製程與矽智財驗證推進，觀察波段底部支撐與量能。"},
    {"rank": 12, "name": "緯穎", "ticker": "6669.TW", "note": "高波動伺服器標的，留意長黑或破月線時的減碼風險控管。"},
    {"rank": 13, "name": "台光電", "ticker": "2383.TW", "note": "高階 CCL 與網通材料焦點，沿短期均線偏多追蹤。"},
    {"rank": 14, "name": "瑞昱", "ticker": "2379.TW", "note": "網通晶片年底庫存調整期，觀察區間築底與轉強訊號。"},
]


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

    ma_tags = []
    if ma5 is not None:
        ma_tags.append("站上5MA" if latest_price >= ma5 else "跌破5MA")
    if ma20 is not None:
        ma_tags.append("站上20MA" if latest_price >= ma20 else "跌破20MA")
    if ma60 is not None:
        ma_tags.append("站上60MA" if latest_price >= ma60 else "跌破60MA")

    # 簡易隔日操作建議規則（可依個人策略微調）
    if change_pct <= -5.0 or (ma20 is not None and latest_price < ma20 and change_pct < -2.0):
        action_label = "警戒減碼"
        badge_class = "badge-trim"
        advice = "短線跌幅較大或失守月線，隔日開盤若反彈無力，建議評估減碼控管波動。"
    elif ma20 is not None and latest_price >= ma20 and change_pct >= 0:
        action_label = "偏多續抱"
        badge_class = "badge-buy"
        advice = "站穩 20MA 且走勢抗跌，沿短期均線偏多續抱，留意追高乖離。"
    else:
        action_label = "區間觀察"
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
        "ma_summary": " / ".join(ma_tags) if ma_tags else "資料不足",
        "action_label": action_label,
        "badge_class": badge_class,
        "advice": advice,
    }


def fmt_price(val: float | None) -> str:
    return f"{val:,.2f}" if val is not None else "-"


def build_html(rows: list[dict], generated_at: str, latest_market_date: str) -> str:
    up_count = sum(1 for r in rows if r["change"] > 0)
    down_count = sum(1 for r in rows if r["change"] < 0)
    alert_stocks = [r["name"] for r in rows if r["action_label"] == "警戒減碼"]
    alert_text = "、".join(alert_stocks) if alert_stocks else "目前無高風險警示個股"

    table_rows_html = []
    for r in rows:
        is_up = r["change"] >= 0
        arrow = "▲" if is_up else "▼"
        price_cls = "price-up" if is_up else "price-down"
        top_cls = "rank top" if r["rank"] <= 5 else "rank"

        row_html = f"""
        <tr>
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
            <div class="ma-badge">{r['ma_summary']}</div>
            <div class="ma-detail">5MA: {fmt_price(r['ma5'])}｜20MA: {fmt_price(r['ma20'])}｜60MA: {fmt_price(r['ma60'])}</div>
          </td>
          <td>
            <span class="badge {r['badge_class']}">{r['action_label']}</span>
            <div class="advice-text">{r['advice']}</div>
            <div class="note-text">基本面重點：{r['note']}</div>
          </td>
        </tr>
        """
        table_rows_html.append(row_html)

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>每日持股均線與操作建議（{latest_market_date}）</title>
<style>
  :root {{
    --bg: #f4f6f9; --card: #ffffff; --primary: #0f172a; --accent: #2563eb;
    --up: #dc2626; --up-bg: #fef2f2; --down: #16a34a; --down-bg: #f0fdf4;
    --warn: #d97706; --warn-bg: #fffbeb; --border: #e2e8f0; --text: #334155; --muted: #64748b;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", sans-serif; background: var(--bg); color: var(--text); padding: 20px 14px; line-height: 1.55; }}
  .container {{ max-width: 1180px; margin: 0 auto; }}
  header {{ background: linear-gradient(135deg, #0f172a, #1d4ed8); color: #fff; padding: 24px 28px; border-radius: 12px; margin-bottom: 20px; }}
  header h1 {{ font-size: 1.5rem; margin-bottom: 6px; }}
  header .meta {{ font-size: 0.88rem; color: #dbeafe; display: flex; flex-wrap: wrap; gap: 14px; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; margin-bottom: 20px; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px 18px; }}
  .card .k {{ font-size: 0.82rem; color: var(--muted); font-weight: 600; }}
  .card .v {{ font-size: 1.35rem; font-weight: 700; color: var(--primary); margin-top: 4px; }}
  .table-wrap {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; min-width: 880px; font-size: 0.9rem; }}
  th, td {{ padding: 12px 14px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
  th {{ background: #f8fafc; color: var(--primary); font-weight: 700; white-space: nowrap; }}
  tr:hover {{ background: #f8fafc; }}
  .rank {{ display: inline-block; width: 24px; height: 24px; line-height: 24px; text-align: center; border-radius: 50%; background: #e2e8f0; font-weight: 700; font-size: 0.8rem; }}
  .rank.top {{ background: #1d4ed8; color: #fff; }}
  .stock-name {{ font-weight: 700; color: var(--primary); font-size: 0.96rem; }}
  .stock-code {{ font-size: 0.78rem; color: var(--muted); }}
  .price-up {{ color: var(--up); font-weight: 700; white-space: nowrap; }}
  .price-down {{ color: var(--down); font-weight: 700; white-space: nowrap; }}
  .ma-badge {{ font-weight: 700; color: var(--primary); margin-bottom: 4px; }}
  .ma-detail {{ font-size: 0.8rem; color: var(--muted); }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 0.76rem; font-weight: 700; margin-bottom: 5px; }}
  .badge-buy {{ background: var(--up-bg); color: var(--up); border: 1px solid #fecaca; }}
  .badge-trim {{ background: var(--down-bg); color: var(--down); border: 1px solid #bbf7d0; }}
  .badge-watch {{ background: var(--warn-bg); color: var(--warn); border: 1px solid #fde68a; }}
  .advice-text {{ font-size: 0.88rem; margin-bottom: 4px; }}
  .note-text {{ font-size: 0.8rem; color: var(--muted); }}
  footer {{ margin-top: 18px; text-align: center; font-size: 0.8rem; color: var(--muted); }}
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>📊 每日持股均線追蹤與隔日操作建議</h1>
    <div class="meta">
      <span>最新交易日：{latest_market_date}</span>
      <span>報告產生時間：{generated_at}（CST）</span>
      <span>持股檔數：{len(rows)} 檔（依比重排序）</span>
    </div>
  </header>
  <div class="cards">
    <div class="card"><div class="k">持股漲跌分布</div><div class="v"><span style="color:var(--up)">{up_count} 漲</span> / <span style="color:var(--down)">{down_count} 跌</span></div></div>
    <div class="card"><div class="k">隔日警戒減碼名單</div><div class="v" style="font-size:1.05rem;color:var(--warn)">{alert_text}</div></div>
    <div class="card"><div class="k">追蹤均線週期</div><div class="v">5MA / 20MA / 60MA</div></div>
  </div>
  <div class="table-wrap">
    <table>
      <thead>
        <tr>
          <th style="width:58px;">比重</th>
          <th style="width:115px;">股名/代號</th>
          <th style="width:115px;">收盤/漲跌</th>
          <th style="width:230px;">均線站上/跌破狀態</th>
          <th>隔日操作建議與重點</th>
        </tr>
      </thead>
      <tbody>
        {''.join(table_rows_html)}
      </tbody>
    </table>
  </div>
  <footer>免責聲明：本頁面由自動化腳本抓取公開行情產出，僅供個人研究與持股追蹤參考，不構成投資建議。</footer>
</div>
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
    html = build_html(results, generated_at=generated_at, latest_market_date=latest_market_date)

    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Generated index.html for market date {latest_market_date}")


if __name__ == "__main__":
    main()
import json
import csv
import os
import urllib.request
import urllib.parse
from datetime import datetime, timezone

# Aapke watchlist coins (Binance Futures)
SYMBOLS = ["DOGEUSDT", "SOLUSDT", "FILUSDT", "ZECUSDT"]
TIMEFRAME = "15m"
CANDLE_LIMIT = 200  # Historical match ke liye

def fetch_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

# 1. REAL DATA COLLECTOR (Binance Futures Public API)
def get_market_data(symbol):
    klines_url = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval={TIMEFRAME}&limit={CANDLE_LIMIT}"
    oi_url = f"https://fapi.binance.com/fapi/v1/openInterest?symbol={symbol}"
    funding_url = f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={symbol}"

    raw_klines = fetch_json(klines_url)
    oi_data = fetch_json(oi_url)
    funding_data = fetch_json(funding_url)

    candles = []
    for k in raw_klines:
        total_vol = float(k[5])
        taker_buy_vol = float(k[9])
        taker_sell_vol = total_vol - taker_buy_vol
        candles.append({
            "time": datetime.fromtimestamp(k[0] / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "open": float(k[1]),
            "high": float(k[2]),
            "low": float(k[3]),
            "close": float(k[4]),
            "volume": total_vol,
            "taker_buy": taker_buy_vol,
            "taker_sell": taker_sell_vol,
            "delta": taker_buy_vol - taker_sell_vol
        })

    return {
        "symbol": symbol,
        "price": candles[-1]["close"],
        "open_interest": float(oi_data.get("openInterest", 0)),
        "funding_rate": float(funding_data.get("lastFundingRate", 0)) * 100,
        "candles": candles
    }

# 3. LIVE NEWS WATCHER (CryptoCompare Free Public News API)
def get_news(coin_ticker):
    url = f"https://min-api.cryptocompare.com/data/v2/news/?categories={coin_ticker}&lang=EN"
    try:
        data = fetch_json(url)
        items = data.get("Data", [])[:3]
        news_list = []
        for n in items:
            title = n.get("title", "")
            news_list.append({
                "title": title,
                "source": n.get("source", "Unknown"),
                "url": n.get("url", "")
            })
        return news_list
    except Exception:
        return []

# 2, 4, 5 & 6. MERGE + LIVE READER + HISTORICAL MATCH + TRADE SETUP
def analyze_coin(data):
    candles = data["candles"]
    last = candles[-1]
    prev = candles[:-1]

    # Rolling 20-candle average volume & liquidity highs/lows
    recent_20 = prev[-20:]
    avg_vol = sum(c["volume"] for c in recent_20) / len(recent_20)
    swing_high = max(c["high"] for c in recent_20)
    swing_low = min(c["low"] for c in recent_20)

    vol_ratio = last["volume"] / avg_vol if avg_vol > 0 else 1.0
    body = abs(last["close"] - last["open"])
    candle_range = last["high"] - last["low"] if last["high"] > last["low"] else 0.000001
    upper_wick = last["high"] - max(last["open"], last["close"])
    lower_wick = min(last["open"], last["close"]) - last["low"]

    # 4. One-by-One Live Chart Reader
    reader_notes = []
    if last["high"] > swing_high and last["close"] < swing_high:
        reader_notes.append("UPAR KI LIQUIDITY SWEEP: Price ne pichhla swing high toda par neeche close hua (Stop-Hunt/Trap risk).")
    if last["low"] < swing_low and last["close"] > swing_low:
        reader_notes.append("NEECHE KI LIQUIDITY SWEEP: Price ne swing low ke neeche stops uthaye aur wapas upar close hua.")
    if vol_ratio >= 2.0 and body < (0.35 * candle_range):
        reader_notes.append(f"ABSORPTION: High volume ({vol_ratio:.1f}x avg) ke bawajood candle body chhoti hai — bade orders limit par absorb ho rahe hain.")
    elif vol_ratio >= 2.0:
        direction = "BULLISH" if last["delta"] > 0 else "BEARISH"
        reader_notes.append(f"AGGRESSIVE {direction} DISPLACEMENT: Volume {vol_ratio:.1f}x hai aur Taker Delta {'+' if last['delta']>=0 else ''}{last['delta']:.0f} hai.")
    if not reader_notes:
        reader_notes.append(f"Normal order flow chal raha hai (Volume: {vol_ratio:.2f}x avg).")

    # 5. Historical Pattern Matcher (pichhle 200 candles mein milana)
    matches = []
    for i in range(20, len(candles) - 5):
        c = candles[i]
        w_avg = sum(x["volume"] for x in candles[i-20:i]) / 20
        c_vol_ratio = c["volume"] / w_avg if w_avg > 0 else 1.0
        c_rng = c["high"] - c["low"] if c["high"] > c["low"] else 0.000001
        c_body_pct = abs(c["close"] - c["open"]) / c_rng
        last_body_pct = body / candle_range

        # Volume ratio, body structure aur delta direction match
        if abs(c_vol_ratio - vol_ratio) <= 0.6 and abs(c_body_pct - last_body_pct) <= 0.25 and (c["delta"] * last["delta"] >= 0):
            future_close = candles[i + 4]["close"]
            move_pct = ((future_close - c["close"]) / c["close"]) * 100
            matches.append({
                "time": c["time"],
                "next_4_candle_move_pct": round(move_pct, 2)
            })

    avg_hist_move = round(sum(m["next_4_candle_move_pct"] for m in matches) / len(matches), 2) if matches else 0.0

    # 6. Live Trade Setup Finder (Liquidity + Delta Logic)
    setup = "WAIT"
    entry = last["close"]
    sl = None
    tp = None
    reason = "Abhi koi clear liquidity sweep ya aggressive absorption setup nahi hai."

    if last["low"] < swing_low and last["close"] > swing_low and last["delta"] > 0:
        setup = "LONG"
        sl = round(last["low"] * 0.998, 6)
        tp = round(entry + (entry - sl) * 2.5, 6)
        reason = "Swing low sweep + positive taker delta (buyers absorption)."
    elif last["high"] > swing_high and last["close"] < swing_high and last["delta"] < 0:
        setup = "SHORT"
        sl = round(last["high"] * 1.002, 6)
        tp = round(entry - (sl - entry) * 2.5, 6)
        reason = "Swing high sweep + negative taker delta (sellers absorption)."

    return {
        "symbol": data["symbol"],
        "price": last["close"],
        "open_interest": data["open_interest"],
        "funding_rate_pct": round(data["funding_rate"], 4),
        "volume_ratio": round(vol_ratio, 2),
        "taker_delta": round(last["delta"], 2),
        "swing_high_20": swing_high,
        "swing_low_20": swing_low,
        "reader_notes": reader_notes,
        "historical_matches_count": len(matches),
        "avg_move_after_similar_setup_pct": avg_hist_move,
        "recent_matches": matches[-3:],
        "setup": setup,
        "entry": entry,
        "stop_loss": sl,
        "target_2_5R": tp,
        "reason": reason
    }

def save_to_csv(results, timestamp):
    file_exists = os.path.isfile("history_log.csv")
    with open("history_log.csv", mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["Timestamp", "Symbol", "Price", "OI", "Funding%", "VolRatio", "Delta", "Setup", "SL", "TP", "HistAvgMove%"])
        for r in results:
            writer.writerow([
                timestamp, r["symbol"], r["price"], r["open_interest"],
                r["funding_rate_pct"], r["volume_ratio"], r["taker_delta"],
                r["setup"], r["stop_loss"], r["target_2_5R"], r["avg_move_after_similar_setup_pct"]
            ])

def main():
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    report = {"updated_at": now_str, "timeframe": TIMEFRAME, "coins": []}

    for sym in SYMBOLS:
        try:
            market = get_market_data(sym)
            analysis = analyze_coin(market)
            ticker = sym.replace("USDT", "")
            analysis["news"] = get_news(ticker)
            report["coins"].append(analysis)
            print(f"[{sym}] Price: {analysis['price']} | Setup: {analysis['setup']} | Matches: {analysis['historical_matches_count']}")
        except Exception as e:
            print(f"[{sym}] Error: {e}")

    with open("live_report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    save_to_csv(report["coins"], now_str)

if __name__ == "__main__":
    main()

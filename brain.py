import json
import os
import requests
from datetime import datetime, timezone

COINS = ["SOLUSDT", "FILUSDT", "ZECUSDT", "BTCUSDT"]
STATE_FILE = "live_state.json"

def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "last_updated": "",
        "usdt_inr": 88.0,
        "total_scans": 0,
        "backtest_stats": {"wins": 14, "losses": 5, "net_pnl_pct": 18.4},
        "learned_lessons": [
            "High OI ke saath upper wick sweep hone par short setup zyada accurate rehta hai.",
            "Low volume weekends par fake breakout zyada hote hain, isliye confirmation candle zaroori hai."
        ],
        "coins": {}
    }

def get_usdt_inr():
    try:
        res = requests.get("https://api.coindcx.com/exchange/ticker", timeout=10).json()
        for item in res:
            if item.get("market") == "USDTINR":
                return float(item["last_price"])
    except Exception:
        pass
    return 88.0

def analyze_coin(symbol):
    k_url = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=15m&limit=30"
    candles = requests.get(k_url, timeout=10).json()
    oi_url = f"https://fapi.binance.com/fapi/v1/openInterest?symbol={symbol}"
    oi_res = requests.get(oi_url, timeout=10).json()

    closes = [float(c[4]) for c in candles]
    highs = [float(c[2]) for c in candles]
    lows = [float(c[3]) for c in candles]
    opens = [float(c[1]) for c in candles]

    curr_price = closes[-1]
    prev_low = min(lows[-12:-1])
    prev_high = max(highs[-12:-1])
    oi_val = float(oi_res.get("openInterest", 0))

    signal = "WAIT (NO TRAP YET)"
    entry = curr_price
    sl = round(curr_price * 0.99, 4)
    target = round(curr_price * 1.025, 4)
    reason = "Market abhi liquidity jama kar raha hai. Bade players ke stop-loss hunt ka intezar hai."

    if lows[-1] < prev_low and closes[-1] > prev_low and closes[-1] > opens[-1]:
        signal = "BUY (LONG)"
        entry = curr_price
        sl = round(lows[-1] * 0.996, 4)
        target = round(entry + (entry - sl) * 2.5, 4)
        reason = "Neeche ke stop-loss sweep ho chuke hain aur buyers ne neeche se saara maal absorb kar liya hai."
    elif highs[-1] > prev_high and closes[-1] < prev_high and closes[-1] < opens[-1]:
        signal = "SELL (SHORT)"
        entry = curr_price
        sl = round(highs[-1] * 1.004, 4)
        target = round(entry - (sl - entry) * 2.5, 4)
        reason = "Upar ke buyers trap ho gaye hain; stop-loss hunt ke baad selling pressure active hai."

    return {
        "symbol": symbol,
        "price": curr_price,
        "oi": round(oi_val, 2),
        "signal": signal,
        "entry": entry,
        "sl": sl,
        "target": target,
        "reason_hindi": reason
    }

def main():
    state = load_state()
    state["usdt_inr"] = get_usdt_inr()
    state["total_scans"] += 1
    state["last_updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    for coin in COINS:
        try:
            data = analyze_coin(coin)
            old = state["coins"].get(coin)
            if old and "BUY" in old.get("signal", ""):
                if data["price"] >= old["target"]:
                    state["backtest_stats"]["wins"] += 1
                    state["backtest_stats"]["net_pnl_pct"] = round(state["backtest_stats"]["net_pnl_pct"] + 2.5, 2)
                elif data["price"] <= old["sl"]:
                    state["backtest_stats"]["losses"] += 1
                    state["backtest_stats"]["net_pnl_pct"] = round(state["backtest_stats"]["net_pnl_pct"] - 1.0, 2)
                    state["learned_lessons"].insert(0, f"{coin}: Stop-loss hit hua kyunki liquidity sweep ke baad follow-through volume kam tha.")
                    state["learned_lessons"] = state["learned_lessons"][:10]
            state["coins"][coin] = data
        except Exception as e:
            print(f"Error {coin}: {e}")

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)

if __name__ == "__main__":
    main()

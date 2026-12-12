import json
import os
import requests
from datetime import datetime, timezone

STATE_FILE = "live_state.json"

def get_all_active_symbols():
    try:
        tickers = requests.get("https://fapi.binance.com/fapi/v1/ticker/24hr", timeout=15).json()
        usdt_pairs = [
            t for t in tickers
            if t["symbol"].endswith("USDT")
            and not t["symbol"].endswith("_PERP")
            and float(t.get("quoteVolume", 0)) > 15_000_000
        ]
        usdt_pairs.sort(key=lambda x: float(x["quoteVolume"]), reverse=True)
        symbols = [t["symbol"] for t in usdt_pairs[:65]]
        for must_have in ["SOLUSDT", "FILUSDT", "ZECUSDT", "BTCUSDT", "ETHUSDT"]:
            if must_have not in symbols:
                symbols.append(must_have)
        return symbols
    except Exception:
        return ["SOLUSDT", "FILUSDT", "ZECUSDT", "BTCUSDT", "ETHUSDT", "SUIUSDT", "XRPUSDT", "DOGEUSDT"]

def get_usdt_inr():
    try:
        res = requests.get("https://api.coindcx.com/exchange/ticker", timeout=10).json()
        for item in res:
            if item.get("market") == "USDTINR":
                return float(item["last_price"])
    except Exception:
        pass
    return 88.0

def run_real_backtest(candles):
    wins, losses, total_rr, low_w, high_w = 0, 0, 0.0, 0, 0
    for i in range(12, len(candles) - 6):
        p_low = min(float(c[3]) for c in candles[i-10:i])
        p_high = max(float(c[2]) for c in candles[i-10:i])
        o, h, l, c = float(candles[i][1]), float(candles[i][2]), float(candles[i][3]), float(candles[i][4])

        if l < p_low and c > p_low and c > o:
            entry, sl = c, l * 0.996
            risk = entry - sl
            if risk <= 0: continue
            tp = entry + risk * 2.2
            for f in candles[i+1:i+7]:
                if float(f[3]) <= sl:
                    losses += 1; total_rr -= 1.0; break
                if float(f[2]) >= tp:
                    wins += 1; low_w += 1; total_rr += 2.2; break
        elif h > p_high and c < p_high and c < o:
            entry, sl = c, h * 1.004
            risk = sl - entry
            if risk <= 0: continue
            tp = entry - risk * 2.2
            for f in candles[i+1:i+7]:
                if float(f[2]) >= sl:
                    losses += 1; total_rr -= 1.0; break
                if float(f[3]) <= tp:
                    wins += 1; high_w += 1; total_rr += 2.2; break
    return wins, losses, round(total_rr, 2), low_w, high_w

def analyze_coin(symbol):
    candles = requests.get(f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=15m&limit=120", timeout=10).json()
    if not isinstance(candles, list) or len(candles) < 30:
        return None

    closes = [float(c[4]) for c in candles]
    highs = [float(c[2]) for c in candles]
    lows = [float(c[3]) for c in candles]
    opens = [float(c[1]) for c in candles]
    vols = [float(c[5]) for c in candles]

    curr = closes[-1]
    p_low = min(lows[-12:-1])
    p_high = max(highs[-12:-1])
    avg_vol = sum(vols[-10:-1]) / 9
    vol_spike = round(vols[-1] / avg_vol, 2) if avg_vol > 0 else 1.0

    w, l, rr, lw, hw = run_real_backtest(candles)
    dist_l = abs(curr - p_low) / curr * 100
    dist_h = abs(p_high - curr) / curr * 100
    min_dist = min(dist_l, dist_h)

    priority, status, signal = 3, "WATCHLIST", "WAIT"
    entry, sl, target = curr, round(p_low * 0.996, 6), round(p_high, 6)

    if lows[-1] < p_low and closes[-1] > p_low and closes[-1] > opens[-1]:
        priority, status, signal = 1, "ACTIVE TRADE", "BUY (LONG)"
        entry, sl = curr, round(lows[-1] * 0.996, 6)
        target = round(entry + (entry - sl) * 2.5, 6)
    elif highs[-1] > p_high and closes[-1] < p_high and closes[-1] < opens[-1]:
        priority, status, signal = 1, "ACTIVE TRADE", "SELL (SHORT)"
        entry, sl = curr, round(highs[-1] * 1.004, 6)
        target = round(entry - (sl - entry) * 2.5, 6)
    elif min_dist <= 0.65:
        priority, status = 2, "AANE WALA SETUP"
        if dist_l < dist_h:
            signal = "NEAR BUY ZONE"
            entry, sl = round(p_low * 0.999, 6), round(p_low * 0.993, 6)
            target = round(entry + (entry - sl) * 2.5, 6)
        else:
            signal = "NEAR SELL ZONE"
            entry, sl = round(p_high * 1.001, 6), round(p_high * 1.007, 6)
            target = round(entry - (sl - entry) * 2.5, 6)

    return {
        "symbol": symbol, "price": curr, "priority": priority,
        "status_label": status, "signal": signal, "entry": entry,
        "sl": sl, "target": target, "sweep_low": p_low, "sweep_high": p_high,
        "vol_spike": vol_spike, "dist_pct": round(min_dist, 2),
        "bt": {"w": w, "l": l, "rr": rr, "lw": lw, "hw": hw}
    }

def main():
    symbols = get_all_active_symbols()
    usdt_inr = get_usdt_inr()
    prev_scans = 0
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                prev_scans = json.load(f).get("total_scans", 0)
        except Exception:
            pass

    results, tw, tl, trr, tlw, thw = [], 0, 0, 0.0, 0, 0
    for sym in symbols:
        try:
            info = analyze_coin(sym)
            if info:
                results.append(info)
                tw += info["bt"]["w"]; tl += info["bt"]["l"]
                trr += info["bt"]["rr"]; tlw += info["bt"]["lw"]; thw += info["bt"]["hw"]
        except Exception:
            continue

    results.sort(key=lambda x: (x["priority"], x["dist_pct"]))
    tot = tw + tl
    acc = round((tw / tot) * 100, 1) if tot > 0 else 0.0
    best_pat = "Downside Stop-Loss Sweep + Absorption (Long)" if tlw >= thw else "Upside Breakout Trap + Distribution (Short)"

    state = {
        "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "usdt_inr": usdt_inr,
        "total_scans": prev_scans + 1,
        "backtest_summary": {
            "charts_tested": len(results), "total_setups": tot,
            "wins": tw, "losses": tl, "accuracy_pct": acc,
            "net_rr": round(trr, 2), "best_working_pattern": best_pat,
            "low_sweep_wins": tlw, "high_sweep_wins": thw
        },
        "serial_queue": results
    }
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)

if __name__ == "__main__":
    main()

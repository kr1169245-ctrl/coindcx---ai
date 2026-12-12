import json
import os
import requests
from datetime import datetime, timezone

STATE_FILE = "live_state.json"

def get_all_active_symbols():
    try:
        # Fetch top 60 most liquid USDT perpetual futures pairs
        tickers = requests.get("https://fapi.binance.com/fapi/v1/ticker/24hr", timeout=15).json()
        usdt_pairs = [
            t for t in tickers
            if t["symbol"].endswith("USDT")
            and not t["symbol"].endswith("_PERP")
            and float(t.get("quoteVolume", 0)) > 15_000_000
        ]
        usdt_pairs.sort(key=lambda x: float(x["quoteVolume"]), reverse=True)
        symbols = [t["symbol"] for t in usdt_pairs[:60]]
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

def run_real_backtest(candles, symbol):
    # Walk-forward backtest on historical candles for Liquidity Sweep + Volume Absorption
    wins = 0
    losses = 0
    total_rr = 0.0
    sweep_low_wins = 0
    sweep_high_wins = 0

    for i in range(12, len(candles) - 6):
        prev_lows = [float(c[3]) for c in candles[i-10:i]]
        prev_highs = [float(c[2]) for c in candles[i-10:i]]
        p_low = min(prev_lows)
        p_high = max(prev_highs)

        o = float(candles[i][1])
        h = float(candles[i][2])
        l = float(candles[i][3])
        c = float(candles[i][4])

        # Long sweep test
        if l < p_low and c > p_low and c > o:
            entry = c
            sl = l * 0.996
            risk = entry - sl
            if risk <= 0:
                continue
            tp = entry + risk * 2.2
            for f in candles[i+1:i+7]:
                fh, fl = float(f[2]), float(f[3])
                if fl <= sl:
                    losses += 1
                    total_rr -= 1.0
                    break
                if fh >= tp:
                    wins += 1
                    sweep_low_wins += 1
                    total_rr += 2.2
                    break

        # Short sweep test
        elif h > p_high and c < p_high and c < o:
            entry = c
            sl = h * 1.004
            risk = sl - entry
            if risk <= 0:
                continue
            tp = entry - risk * 2.2
            for f in candles[i+1:i+7]:
                fh, fl = float(f[2]), float(f[3])
                if fh >= sl:
                    losses += 1
                    total_rr -= 1.0
                    break
                if fl <= tp:
                    wins += 1
                    sweep_high_wins += 1
                    total_rr += 2.2
                    break

    return wins, losses, round(total_rr, 2), sweep_low_wins, sweep_high_wins

def analyze_coin(symbol):
    k_url = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=15m&limit=120"
    candles = requests.get(k_url, timeout=10).json()
    if not isinstance(candles, list) or len(candles) < 30:
        return None

    closes = [float(c[4]) for c in candles]
    highs = [float(c[2]) for c in candles]
    lows = [float(c[3]) for c in candles]
    opens = [float(c[1]) for c in candles]
    vols = [float(c[5]) for c in candles]

    curr_price = closes[-1]
    prev_low = min(lows[-12:-1])
    prev_high = max(highs[-12:-1])
    avg_vol = sum(vols[-10:-1]) / 9
    vol_spike = round(vols[-1] / avg_vol, 2) if avg_vol > 0 else 1.0

    wins, losses, net_rr, low_w, high_w = run_real_backtest(candles, symbol)

    dist_low_pct = abs(curr_price - prev_low) / curr_price * 100
    dist_high_pct = abs(prev_high - curr_price) / curr_price * 100
    min_dist = min(dist_low_pct, dist_high_pct)

    priority = 3
    status_label = "WATCHLIST"
    signal = "WAIT"
    entry = curr_price
    sl = round(prev_low * 0.996, 6)
    target = round(prev_high, 6)
    reason = f"Price abhi {prev_low} (neeche liquidity) aur {prev_high} (upar liquidity) ke beech hai. Sweep ka intezar hai."

    # Active Long Setup
    if lows[-1] < prev_low and closes[-1] > prev_low and closes[-1] > opens[-1]:
        priority = 1
        status_label = "ACTIVE TRADE"
        signal = "BUY (LONG)"
        entry = curr_price
        sl = round(lows[-1] * 0.996, 6)
        target = round(entry + (entry - sl) * 2.5, 6)
        reason = f"Neeche {prev_low} ke stop-loss sweep ho chuke hain aur {vol_spike}x volume ke saath buyers ne absorption dikhaya hai."

    # Active Short Setup
    elif highs[-1] > prev_high and closes[-1] < prev_high and closes[-1] < opens[-1]:
        priority = 1
        status_label = "ACTIVE TRADE"
        signal = "SELL (SHORT)"
        entry = curr_price
        sl = round(highs[-1] * 1.004, 6)
        target = round(entry - (sl - entry) * 2.5, 6)
        reason = f"Upar {prev_high} ke breakout buyers trap ho gaye hain; {vol_spike}x volume ke saath selling pressure active hai."

    # Upcoming Setup (Price within 0.65% of Liquidity Pool)
    elif min_dist <= 0.65:
        priority = 2
        status_label = "AANE WALA SETUP"
        if dist_low_pct < dist_high_pct:
            signal = "NEAR BUY ZONE"
            entry = round(prev_low * 0.999, 6)
            sl = round(prev_low * 0.993, 6)
            target = round(entry + (entry - sl) * 2.5, 6)
            reason = f"Price neeche ke stop-loss pool ({prev_low}) se sirf {round(dist_low_pct, 2)}% door hai. Sweep hote hi Buy banega."
        else:
            signal = "NEAR SELL ZONE"
            entry = round(prev_high * 1.001, 6)
            sl = round(prev_high * 1.007, 6)
            target = round(entry - (sl - entry) * 2.5, 6)
            reason = f"Price upar ke liquidity pool ({prev_high}) se sirf {round(dist_high_pct, 2)}% door hai. Stop-hunt ke baad Short banega."

    return {
        "symbol": symbol,
        "price": curr_price,
        "priority": priority,
        "status_label": status_label,
        "signal": signal,
        "entry": entry,
        "sl": sl,
        "target": target,
        "sweep_low": prev_low,
        "sweep_high": prev_high,
        "vol_spike": vol_spike,
        "dist_pct": round(min_dist, 2),
        "reason_hindi": reason,
        "bt": {"w": wins, "l": losses, "rr": net_rr, "low_w": low_w, "high_w": high_w}
    }

def main():
    symbols = get_all_active_symbols()
    usdt_inr = get_usdt_inr()

    prev_scans = 0
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                old_state = json.load(f)
                prev_scans = old_state.get("total_scans", 0)
        except Exception:
            pass

    results = []
    tot_w, tot_l, tot_rr, tot_low_w, tot_high_w = 0, 0, 0.0, 0, 0

    for sym in symbols:
        try:
            info = analyze_coin(sym)
            if info:
                results.append(info)
                tot_w += info["bt"]["w"]
                tot_l += info["bt"]["l"]
                tot_rr += info["bt"]["rr"]
                tot_low_w += info["bt"]["low_w"]
                tot_high_w += info["bt"]["high_w"]
        except Exception:
            continue

    # Sort serial-wise: Priority 1 (Active) -> Priority 2 (Upcoming) -> Priority 3 (Watchlist)
    results.sort(key=lambda x: (x["priority"], x["dist_pct"]))

    total_trades = tot_w + tot_l
    accuracy = round((tot_w / total_trades) * 100, 1) if total_trades > 0 else 0.0
    best_pattern = (
        "Downside Stop-Loss Sweep + Absorption (Long)"
        if tot_low_w >= tot_high_w
        else "Upside Breakout Trap + Distribution (Short)"
    )

    state = {
        "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "usdt_inr": usdt_inr,
        "total_scans": prev_scans + 1,
        "coins_scanned_count": len(results),
        "backtest_summary": {
            "charts_tested": len(results),
            "total_setups": total_trades,
            "wins": tot_w,
            "losses": tot_l,
            "accuracy_pct": accuracy,
            "net_rr": round(tot_rr, 2),
            "best_working_pattern": best_pattern,
            "low_sweep_wins": tot_low_w,
            "high_sweep_wins": tot_high_w
        },
        "serial_queue": results
    }

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)

if __name__ == "__main__":
    main()

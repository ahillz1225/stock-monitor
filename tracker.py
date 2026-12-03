import sys, time, datetime as dt
import numpy as np, pandas as pd, requests, pytz, yfinance as yf

try:
    import streamlit as st
    NTFY_TOPIC = st.secrets.get("NTFY_TOPIC", "unset")
except Exception:
    NTFY_TOPIC = "unset"

WATCHLIST = ["AAPL", "MSFT", "NVDA", "SPY"]
POLL_SEC = 60
Z_DAY = 2.0
Z_FAST = 3.0
MIN_SAMPLES = 20
ET = pytz.timezone("America/New_York")

def notify(title, msg):
    print(f"[ALERT] {title}: {msg}")
    try:
        requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=msg.encode(),
                      headers={"Title": title}, timeout=10)
    except Exception as e:
        print("notify failed:", e)

def market_open():
    n = dt.datetime.now(ET)
    return n.weekday() < 5 and dt.time(9, 30) <= n.time() <= dt.time(16, 0)

def daily(sym, years=10):
    d = yf.Ticker(sym).history(period=f"{years}y", auto_adjust=True)
    d["ret"] = d["Close"].pct_change()
    d["gap"] = d["Open"] / d["Close"].shift(1) - 1
    d["oc"] = d["Close"] / d["Open"] - 1
    return d.dropna()

def baselines(sym):
    d = daily(sym, 2)
    intr = yf.Ticker(sym).history(period="30d", interval="5m")
    r5 = intr["Close"].pct_change().dropna()
    return d["ret"].std(), r5.std(), d["Close"].iloc[-1]

def monitor():
    base = {s: baselines(s) for s in WATCHLIST}
    last_alert = {}
    while True:
        if not market_open():
            print("Market closed", dt.datetime.now(ET).strftime("%H:%M ET"))
            time.sleep(300)
            continue
        for s in WATCHLIST:
            try:
                h = yf.Ticker(s).history(period="1d", interval="1m")
                if len(h) < 6:
                    continue
                dstd, r5std, prev_close = base[s]
                px = h["Close"].iloc[-1]
                day_ret = px / prev_close - 1
                r5 = px / h["Close"].iloc[-6] - 1
                zd, z5 = day_ret / dstd, r5 / r5std
                for kind, z, val in (("day", zd, day_ret), ("5min", z5, r5)):
                    thr = Z_DAY if kind == "day" else Z_FAST
                    key = (s, kind, np.sign(z))
                    if abs(z) >= thr and time.time() - last_alert.get(key, 0) > 3600:
                        last_alert[key] = time.time()
                        word = "RISING" if z > 0 else "DROPPING"
                        notify(f"{s} {word} fast ({kind})",
                               f"{s} ${px:.2f}, {val:+.2%} ({kind}), {z:+.1f} sigma vs. normal")
            except Exception as e:
                print(s, "error", e)
        time.sleep(POLL_SEC)

def plan(sym, today_ret=None):
    d = daily(sym)
    sd = d["ret"].rolling(60).std().shift(1)
    d["z"] = d["ret"] / sd
    d["next_gap"] = d["gap"].shift(-1)
    d["next_oc"] = d["oc"].shift(-1)
    d["next_ret"] = d["ret"].shift(-1)
    hist = d.dropna()
    z_now = d["z"].iloc[-1] if today_ret is None else today_ret / d["ret"].tail(60).std()
    sim = hist[(hist["z"] - z_now).abs() <= 0.5]
    n = len(sim)
    base_mean = hist["next_ret"].mean()
    out = {"symbol": sym, "z_today": round(float(z_now), 2), "analog_days": n,
           "baseline_next_day": f"{base_mean:+.3%}"}
    if n < MIN_SAMPLES:
        out["signal"] = "NO TRADE (too few similar days)"
        return out
    m, s = sim["next_ret"].mean(), sim["next_ret"].std()
    t = (m - base_mean) / (s / np.sqrt(n))
    out.update({"avg_next_day": f"{m:+.3%}",
                "win_rate": f"{(sim['next_ret'] > 0).mean():.0%}",
                "avg_gap": f"{sim['next_gap'].mean():+.3%}",
                "avg_open_to_close": f"{sim['next_oc'].mean():+.3%}",
                "t_stat_vs_baseline": round(float(t), 2)})
    if abs(t) < 2:
        out["signal"] = "NO EDGE (not statistically different from normal days)"
    else:
        side = "LONG (momentum)" if m > 0 else "SHORT/AVOID (reversal)"
        out["signal"] = f"{side}; target ~{abs(m):.2%}, stop ~{s:.2%} adverse; size small"
    return out

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "plan":
        for s in WATCHLIST:
            print(plan(s))
    else:
        monitor()

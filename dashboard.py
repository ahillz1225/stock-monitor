import time, datetime as dt
import pandas as pd, streamlit as st, yfinance as yf
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import tracker as T

st.set_page_config(page_title="Stock Monitor", layout="wide")
st.title("Live Stock Monitor")

with st.sidebar:
    raw = st.text_input("Watchlist (comma-separated)", ",".join(T.WATCHLIST))
    symbols = [s.strip().upper() for s in raw.split(",") if s.strip()]
    z_day = st.slider("Day-move alert (sigma)", 1.0, 4.0, T.Z_DAY, 0.1)
    z_fast = st.slider("5-min alert (sigma)", 2.0, 6.0, T.Z_FAST, 0.1)
    refresh = st.slider("Refresh (sec)", 15, 300, 60, 15)
    push = st.checkbox("Send push alerts (ntfy)", value=False)
    st.caption("Market hours: 9:30-16:00 ET (8:30-15:00 Fargo)")

@st.cache_data(ttl=3600)
def get_base(sym):
    return T.baselines(sym)

@st.cache_data(ttl=3600)
def get_plan(sym):
    return T.plan(sym)

@st.cache_data(ttl=30)
def get_intraday(sym, interval):
    h = yf.Ticker(sym).history(period="1d", interval=interval, prepost=False)
    if h.empty:
        return h
    h.index = h.index.tz_convert("America/Chicago")
    tp = (h["High"] + h["Low"] + h["Close"]) / 3
    h["VWAP"] = (tp * h["Volume"]).cumsum() / h["Volume"].cumsum()
    return h

def intraday_chart(sym, interval, style):
    h = get_intraday(sym, interval)
    if h.empty:
        return None
    dstd, _, prev = get_base(sym)
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True,
                        row_heights=[0.75, 0.25], vertical_spacing=0.03)
    if style == "Candles":
        fig.add_trace(go.Candlestick(x=h.index, open=h["Open"], high=h["High"],
                                     low=h["Low"], close=h["Close"], name="Price"), row=1, col=1)
    else:
        fig.add_trace(go.Scatter(x=h.index, y=h["Close"], name="Price",
                                 line=dict(width=2)), row=1, col=1)
    fig.add_trace(go.Scatter(x=h.index, y=h["VWAP"], name="VWAP",
                             line=dict(dash="dot", color="orange")), row=1, col=1)
    fig.add_hline(y=prev, line_dash="dash", line_color="gray",
                  annotation_text="Prev close", row=1, col=1)
    for mult, color in ((z_day, "red"), (-z_day, "green")):
        fig.add_hline(y=prev * (1 + mult * dstd), line_dash="dot", line_color=color,
                      annotation_text=f"{mult:+.1f} sigma alert", row=1, col=1)
    up = h["Close"] >= h["Open"]
    fig.add_trace(go.Bar(x=h.index, y=h["Volume"], name="Volume",
                         marker_color=up.map({True: "#26a69a", False: "#ef5350"})), row=2, col=1)
    fig.update_layout(height=560, xaxis_rangeslider_visible=False,
                      margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h"))
    return fig

if "alerts" not in st.session_state:
    st.session_state.alerts = []
if "sent" not in st.session_state:
    st.session_state.sent = {}

def check(sym):
    h = yf.Ticker(sym).history(period="1d", interval="1m")
    if len(h) < 6:
        return None
    dstd, r5std, prev = get_base(sym)
    px = h["Close"].iloc[-1]
    day_ret = px / prev - 1
    r5 = px / h["Close"].iloc[-6] - 1
    zd, z5 = day_ret / dstd, r5 / r5std
    for kind, z, val, thr in (("day", zd, day_ret, z_day), ("5min", z5, r5, z_fast)):
        key = (sym, kind, 1 if z > 0 else -1)
        if abs(z) >= thr and time.time() - st.session_state.sent.get(key, 0) > 3600:
            st.session_state.sent[key] = time.time()
            word = "RISING" if z > 0 else "DROPPING"
            msg = f"{sym} ${px:.2f}, {val:+.2%} ({kind}), {z:+.1f} sigma"
            st.session_state.alerts.insert(0, {"time": dt.datetime.now().strftime("%H:%M:%S"),
                                               "symbol": sym, "type": f"{word} ({kind})",
                                               "detail": msg})
            if push:
                T.notify(f"{sym} {word} fast ({kind})", msg)
    return {"sym": sym, "price": px, "day_ret": day_ret, "z_day": zd, "z_5m": z5,
            "series": h["Close"]}

@st.fragment(run_every=refresh)
def live():
    st.caption(f"Updated {dt.datetime.now().strftime('%H:%M:%S')} | "
               f"Market {'OPEN' if T.market_open() else 'CLOSED'}")
    rows, series = [], {}
    for s in symbols:
        try:
            r = check(s)
            if r:
                rows.append({"Symbol": s, "Price": round(r["price"], 2),
                             "Day %": round(r["day_ret"] * 100, 2),
                             "Day sigma": round(r["z_day"], 2),
                             "5-min sigma": round(r["z_5m"], 2)})
                series[s] = r["series"] / r["series"].iloc[0] * 100
        except Exception as e:
            st.warning(f"{s}: {e}")
    if rows:
        df = pd.DataFrame(rows)
        flag = lambda v: ("background-color:#7f1d1d" if v <= -z_day
                          else ("background-color:#14532d" if v >= z_day else ""))
        st.dataframe(df.style.map(flag, subset=["Day sigma"]),
                     use_container_width=True, hide_index=True)
        st.subheader("Intraday (indexed to 100 at first print)")
        st.line_chart(pd.DataFrame(series))
    else:
        st.info("No live data yet. The market may be closed.")
    st.subheader("Alerts")
    if st.session_state.alerts:
        st.dataframe(pd.DataFrame(st.session_state.alerts),
                     use_container_width=True, hide_index=True)
    else:
        st.write("No alerts yet.")

tab1, tab2, tab3 = st.tabs(["Live", "Intraday charts", "Next-day plan"])

with tab1:
    live()

with tab2:
    c1, c2, c3 = st.columns(3)
    csym = c1.selectbox("Symbol", symbols, key="chart_sym")
    interval = c2.selectbox("Interval", ["1m", "2m", "5m", "15m"], index=2)
    style = c3.radio("Style", ["Candles", "Line"], horizontal=True)

    @st.fragment(run_every=refresh)
    def chart_view():
        fig = intraday_chart(csym, interval, style)
        if fig is None:
            st.info("No intraday data yet. The market may be closed or before the open.")
        else:
            st.plotly_chart(fig, use_container_width=True)
    chart_view()

    st.subheader("All symbols, % change from open")
    cols = {}
    for s in symbols:
        h = get_intraday(s, "5m")
        if not h.empty:
            cols[s] = (h["Close"] / h["Open"].iloc[0] - 1) * 100
    if cols:
        st.line_chart(pd.DataFrame(cols))

with tab3:
    st.write("Based on historical next-day behavior after similar volatility-adjusted moves.")
    pick = st.selectbox("Symbol", symbols, key="plan_sym")
    if st.button("Generate plan"):
        p = get_plan(pick)
        st.json(p)
        st.info(p["signal"])
    st.caption("Daily close, 10 years")
    st.line_chart(T.daily(pick, 10)["Close"])

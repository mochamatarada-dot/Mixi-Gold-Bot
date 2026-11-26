import os
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import requests
import yfinance as yf

BOT_TOKEN = "9158426791:AAEZvFagD36-QKbksiAKqgSORnco2qgkAy4"
CHAT_ID = "8918051220"
SYMBOL = "GC=F"


def send_telegram(msg):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    data = {"chat_id": CHAT_ID, "text": msg, "parse_mode": "HTML"}
    try:
        requests.post(url, json=data, timeout=10)
    except Exception as e:
        print(f"Telegram Error: {e}")


def get_spot_price():
    base = "https://forex-data-feed.swissquote.com"
    path = "/public-quotes/bboquotes/instrument/XAU/USD"
    try:
        resp = requests.get(base + path, timeout=10)
        if resp.status_code == 200:
            item = resp.json()[0]["spreadProfilePrices"][0]
            mid = (float(item["bid"]) + float(item["ask"])) / 2
            return round(mid, 2)
    except Exception as e:
        print(f"Spot error: {e}")
    return None


def get_data():
    df = yf.download(SYMBOL, period="5d", interval="15m", progress=False)
    df1h = yf.download(SYMBOL, period="1mo", interval="1h", progress=False)

    if df.empty or df1h.empty:
        return None, None

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    if isinstance(df1h.columns, pd.MultiIndex):
        df1h.columns = df1h.columns.get_level_values(0)

    df1h["EMA50"] = df1h["Close"].ewm(span=50, adjust=False).mean()
    c_1h = float(df1h["Close"].iloc[-2])
    e_1h = float(df1h["EMA50"].iloc[-2])
    h1_trend = "UP" if c_1h > e_1h else "DOWN"

    df["EMA10"] = df["Close"].ewm(span=10, adjust=False).mean()
    df["EMA25"] = df["Close"].ewm(span=25, adjust=False).mean()
    df["EMA75"] = df["Close"].ewm(span=75, adjust=False).mean()
    df["EMA200"] = df["Close"].ewm(span=200, adjust=False).mean()

    h = df["High"]
    l = df["Low"]
    c = df["Close"]
    pc = c.shift(1)

    tr1 = h - l
    tr2 = (h - pc).abs()
    tr3 = (l - pc).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    df["ATR"] = tr.ewm(alpha=1 / 14, adjust=False).mean()

    up = h - h.shift(1)
    dn = l.shift(1) - l
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)

    s_pdm = pd.Series(pdm, index=df.index)
    s_mdm = pd.Series(mdm, index=df.index)
    ema_pdm = s_pdm.ewm(alpha=1 / 14, adjust=False).mean()
    ema_mdm = s_mdm.ewm(alpha=1 / 14, adjust=False).mean()

    pdi = 100 * (ema_pdm / df["ATR"])
    mdi = 100 * (ema_mdm / df["ATR"])
    dx = (abs(pdi - mdi) / (pdi + mdi)) * 100
    df["ADX"] = dx.ewm(alpha=1 / 14, adjust=False).mean()

    diff = c.diff()
    gain = diff.where(diff > 0, 0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-diff.where(diff < 0, 0)).ewm(alpha=1 / 14, adjust=False).mean()
    df["RSI"] = 100 - (100 / (1 + (gain / loss)))

    return df, h1_trend


def run_bot():
    tz = timezone(timedelta(hours=7))
    now = datetime.now(tz)
    t_str = now.strftime("%H:%M")

    df, h1_trend = get_data()
    if df is None or len(df) < 5:
        send_telegram(f"⚠️ [15m PB20 Pro] {t_str} น. ดึงกราฟไม่ได้")
        return

    bar = df.iloc[-2]
    op = float(bar["Open"])
    fut = float(bar["Close"])
    hi = float(bar["High"])
    lo = float(bar["Low"])

    spot = get_spot_price()
    spot_txt = f"{spot:.2f}" if spot else "N/A"
    diff_txt = f" (ต่างจาก Fut {fut - spot:+.2f})" if spot else ""

    e10 = float(bar["EMA10"])
    e25 = float(bar["EMA25"])
    e75 = float(bar["EMA75"])
    e200 = float(bar["EMA200"])
    adx = float(bar["ADX"])
    atr = float(bar["ATR"])
    rsi = float(bar["RSI"])

    hm = now.hour * 100 + now.minute
    in_time = (600 <= hm <= 1215) or (

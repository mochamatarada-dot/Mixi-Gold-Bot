from datetime import datetime, timedelta, timezone
import traceback
import numpy as np
import pandas as pd
import requests
import yfinance as yf

BOT_TOKEN = "9158426791:AAEZvFagD36-QKbksiAKqgSORnco2qgkAy4"
CHAT_ID = "8918051220"


def send_tg(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
    }
    try:
        r = requests.post(url, json=payload, timeout=15)
        print("TG Status:", r.status_code, r.text[:80])
    except Exception as e:
        print("TG Error:", e)


def get_spot():
    base = "https://forex-data-feed.swissquote.com"
    path = "/public-quotes/bboquotes/instrument/XAU/USD"
    try:
        r = requests.get(base + path, timeout=10).json()
        p = r[0]["spreadProfilePrices"][0]
        mid = (float(p["bid"]) + float(p["ask"])) / 2
        return round(mid, 2)
    except Exception as e:
        print("Spot Error:", e)
        return None


def prep_data():
    try:
        df = yf.download(
            "GC=F", period="7d", interval="15m", progress=False
        )
        df1h = yf.download(
            "GC=F", period="1mo", interval="1h", progress=False
        )
        if df is None or df1h is None:
            return None
        if df.empty or df1h.empty:
            return None

        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        if isinstance(df1h.columns, pd.MultiIndex):
            df1h.columns = df1h.columns.get_level_values(0)

        df.index = df.index.tz_convert("Asia/Bangkok")
        df1h.index = df1h.index.tz_convert("Asia/Bangkok")

        e50_1h = df1h["Close"].ewm(span=50, adjust=False).mean()
        df1h["E50"] = e50_1h
        h1_dir = np.where(df1h["Close"] > df1h["E50"], "UP", "DOWN")
        df1h["H1_DIR"] = h1_dir
        h1_s = df1h["H1_DIR"].shift(1)
        df["H1"] = h1_s.reindex(df.index, method="ffill")

        for s in [8, 21, 50]:
            df[f"E{s}"] = df["Close"].ewm(span=s, adjust=False).mean()

        h, l, c = df["High"], df["Low"], df["Close"]
        pc = c.shift(1)
        tr_df = pd.concat(
            [h - l, (h - pc).abs(), (l - pc).abs()], axis=1
        )
        tr = tr_df.max(axis=1)
        df["ATR"] = tr.ewm(alpha=1 / 14, adjust=False).mean()

        up = h - h.shift(1)
        dn = l.shift(1) - l
        pdm_v = np.where((up > dn) & (up > 0), up, 0.0)
        mdm_v = np.where((dn > up) & (dn > 0), dn, 0.0)
        pdm = pd.Series(pdm_v, index=df.index)
        mdm = pd.Series(mdm_v, index=df.index)

        a14 = 1 / 14
        pdi = 100 * pdm.ewm(alpha=a14, adjust=False).mean() / df["ATR"]
        mdi = 100 * mdm.ewm(alpha=a14, adjust=False).mean() / df["ATR"]
        dx = 100 * abs(pdi - mdi) / (pdi + mdi)
        df["ADX"] = dx.ewm(alpha=a14, adjust=False).mean()

        d = c.

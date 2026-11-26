import os
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import requests
import yfinance as yf

BOT_TOKEN = "9158426791:AAEZvFagD36-QKbksiAKqgSORnco2qgkAy4"
CHAT_ID = "8918051220"
SYMBOL_TREND = "GC=F"


def send_telegram(msg):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": msg, "parse_mode": "HTML"}
    try:
        requests.post(url, json=payload, timeout=10)
    except Exception as e:
        print(f"Telegram Error: {e}")


def get_realtime_xau_spot():
    url = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD"
    try:
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            prices = data[0]["spreadProfilePrices"][0]
            bid = float(prices["bid"])
            ask = float(prices["ask"])
            return round((bid + ask) / 2, 2)
    except Exception as e:
        print(f"Swissquote error: {e}")

    try:
        df_spot = yf.download("XAUUSD=X", period="2d", interval="1h", progress=False)
        if not df_spot.empty:
            if isinstance(df_spot.columns, pd.MultiIndex):
                df_spot.columns = df_spot.columns.get_level_values(0)
            return round(float(df_spot["Close"].iloc[-1]), 2)
    except Exception:
        pass
    return None


def fetch_and_calculate():
    df = yf.download(SYMBOL_TREND, period="5d", interval="15m", progress=False)
    df_1h = yf.download(SYMBOL_TREND, period="1mo", interval="1h", progress=False)

    if df.empty or df_1h.empty:
        return None, None

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    if isinstance(df_1h.columns, pd.MultiIndex):
        df_1h.columns = df_1h.columns.get_level_values(0)

    df_1h["EMA50_1H"] = df_1h["Close"].ewm(span=50, adjust=False).mean()
    h1_close = float(df_1h["Close"].iloc[-2])
    h1_ema50 = float(df_1h["EMA50_1H"].iloc[-2])
    h1_trend = "UP" if h1_close > h1_ema50 else "DOWN"

    df["EMA10"] = df["Close"].ewm(span=10, adjust=False).mean()
    df["EMA25"] = df["Close"].ewm(span=25, adjust=False).mean()
    df["EMA75"] = df["Close"].ewm(span=75, adjust=False).mean()
    df["EMA200"] = df["Close"].ewm(span=200, adjust=False).mean()

    high = df["High"]
    low = df["Low"]
    close = df["Close"]
    prev_close = close.shift(1)

    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    df["ATR"] = tr.ewm(alpha=1 / 14, adjust=False).mean()

    up_move = high - high.shift(1)
    down_move = low.shift(1) - low
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    plus_di = 100 * (pd.Series(plus_dm, index=df.index).

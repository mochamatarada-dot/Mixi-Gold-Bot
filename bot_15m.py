import os
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import requests
import yfinance as yf

# ==========================================
# 1. การตั้งค่า TELEGRAM
# ==========================================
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


# ==========================================
# 2. ดึงข้อมูลและคำนวณอินดิเคเตอร์ (15m + 1H Filter)
# ==========================================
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

    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    df["ATR"] = tr.ewm(alpha=1 / 14, adjust=False).mean()

    up_move = high - high.shift(1)
    down_move = low.shift(1) - low
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    plus_di = 100 * (
        pd.Series(plus_dm, index=df.index).ewm(alpha=1 / 14, adjust=False).mean()
        / df["ATR"]
    )
    minus_di = 100 * (
        pd.Series(minus_dm, index=df.index).ewm(alpha=1 / 14, adjust=False).mean()
        / df["ATR"]
    )
    dx = (abs(plus_di - minus_di) / (plus_di + minus_di)) * 100
    df["ADX"] = dx.ewm(alpha=1 / 14, adjust=False).mean()

    delta = close.diff()
    gain = delta.where(delta > 0, 0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.where(delta < 0, 0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss
    df["RSI"] = 100 - (100 / (1 + rs))

    return df, h1_trend


# ==========================================
# 3. ตรวจสอบเงื่อนไข PB20 Pro
# ==========================================
def run_bot():
    tz_th = timezone(timedelta(hours=7))
    now_th = datetime.now(tz_th)
    time_str = now_th.strftime("%H:%M")

    df, h1_trend = fetch_and_calculate()
    if df is None or len(df) < 5:
        send_telegram(f"⚠️ <b>[15m PB20 Pro] {time_str} น.</b>\nไม่สามารถดึงข้อมูลกราฟทองคำได้")
        return

    bar = df.iloc[-2]
    open_p = float(bar["Open"])
    fut_price = float(bar["Close"])
    high_p = float(bar["High"])
    low_p = float(bar["Low"])

    spot_price = get_realtime_xau_spot()
    spot_txt = f"{spot_price:.2f}" if spot_price else "N/A"
    spread_txt = f" (ต่างจาก Fut {fut_price - spot_price:+.2f})" if spot_price else ""

    ema10 = float(bar["EMA10"])
    ema25 = float(bar["EMA25"])
    ema75 = float(bar["EMA75"])
    ema200 = float(bar["EMA200"])
    adx = float(bar["ADX"])
    atr = float(bar["ATR"])
    rsi = float(bar["RSI"])

    # ช่วงเวลาเทรด: 06:00-12:15 น. และ 14:00-24:00 น. (พักรอยต่อตลาด 12:30-13:59 น.)
    current_hm = now_th.hour * 100 + now_th.minute
    in_session = (600 <= current_hm <= 1215) or (1400 <= current_hm <= 2359)

    uptrend = (ema10 > ema25) and (ema25 > ema75) and (ema75 > ema200)
    downtrend = (ema10 < ema25) and (ema25 < ema75) and (ema75 < ema200)

    bull_candle = fut_price > open_p
    bear_candle = fut_price < open_p

    # ตัวกรอง RSI กันเข้าปลายเทรนด์
    rsi_buy_ok = rsi <= 62.0
    rsi_sell_ok = rsi >= 38.0

    pullback_buy = (low_p <= ema25 + (0.2 * atr)) and (fut_price > ema25) and bull_candle
    pullback_sell = (high_p >= ema25 - (0.2 * atr)) and (fut_price < ema25) and bear_candle

    base_entry = spot_price if spot_price else fut_price
    h1_label = "ขาขึ้น 🟢" if h1_trend == "UP" else "ขาลง 🔴"

    if in_session and uptrend and (h1_trend == "UP") and adx > 22 and rsi_buy_ok and pullback_buy:
        sl = base_entry - (1.2 * atr)
        be = base_entry + (1.0 * atr)
        tp = base_entry + (2.4 * atr)
        msg = (

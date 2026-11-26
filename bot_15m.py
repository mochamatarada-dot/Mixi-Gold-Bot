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

SYMBOL_TREND = "GC=F"  # ใช้คำนวณอินดิเคเตอร์ 15m และ 1H (กราฟเสถียร)


def send_telegram(msg):
  url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
  payload = {"chat_id": CHAT_ID, "text": msg, "parse_mode": "HTML"}
  try:
    requests.post(url, json=payload, timeout=10)
  except Exception as e:
    print(f"Telegram Error: {e}")


def get_realtime_xau_spot():
  """ดึงราคา XAU/USD (Spot) เรียลไทม์จาก Swissquote Public Feed (ไม่ติดบล็อก)"""
  url = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD"
  try:
    resp = requests.get(url, timeout=10)
    if resp.status_code == 200:
      data = resp.json()
      # ดึงราคา Bid และ Ask ล่าสุดมาหาค่ากลาง (Mid Price)
      prices = data[0]["spreadProfilePrices"][0]
      bid = float(prices["bid"])
      ask = float(prices["ask"])
      return round((bid + ask) / 2, 2)
  except Exception as e:
    print(f"Swissquote fetch error: {e}")

  # ตัวสำรอง: ดึงราคาปิดล่าสุดจาก Yahoo Finance (1d)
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

  # คำนวณ 1H EMA50 เพื่อคุมทิศทางเทรนด์ใหญ่
  df_1h["EMA50_1H"] = df_1h["Close"].ewm(span=50, adjust=False).mean()
  h1_close = float(df_1h["Close"].iloc[-2])
  h1_ema50 = float(df_1h["EMA50_1H"].iloc[-2])
  h1_trend = "UP" if h1_close > h1_ema50 else "DOWN"

  # คำนวณ 4-EMA บนกราฟ 15m
  df["EMA10"] = df["Close"].ewm(span=10, adjust=False).mean()
  df["EMA25"] = df["Close"].ewm(span=25, adjust=False).mean()
  df["EMA75"] = df["Close"].ewm(span=75, adjust=False).mean()
  df["EMA200"] = df["Close"].ewm(span=200, adjust=False).mean()

  # คำนวณ ATR (14) และ ADX (14)
  high = df["High"]
  low = df["Low"]
  close = df["Close"]
  prev_close = close.shift(1)

  tr = pd.concat(
      [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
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

  # คำนวณ RSI (14)
  delta = close.diff()
  gain = delta.where(delta > 0, 0).ewm(alpha=1 / 14, adjust=False).mean()
  loss = (-delta.where(delta < 0, 0)).ewm(alpha=1 / 14, adjust=False).mean()
  rs = gain / loss
  df["RSI"] = 100 - (100 / (1 + rs))

  return df, h1_trend


# ==========================================
# 3. ตรวจสอบเงื่อนไข PB20+ (Spot Real-time + ตัวกรอง 2 ชั้น)
# ==========================================
def run_bot():
  tz_th = timezone(timedelta(hours=7))
  now_th = datetime.now(tz_th)
  time_str = now_th.strftime("%H:%M")

  df, h1_trend = fetch_and_calculate()
  if df is None or len(df) < 5:
    send_telegram(f"⚠️ <b>[15m PB20+] {time_str} น.</b>\nไม่สามารถดึงข้อมูลกราฟทองคำได้")
    return

  bar = df.iloc[-2]
  open_p = float(bar["Open"])
  fut_price = float(bar["Close"])
  high_p = float(bar["High"])
  low_p = float(bar["Low"])

  spot_price = get_realtime_xau_spot()
  spot_txt = f"{spot_price:.2f}" if spot_price else "N/A"
  spread_txt = (
      f" (ต่างจาก Fut {fut_price - spot_price:+.2f})" if spot_price else ""
  )

  ema10 = float(bar["EMA10"])
  ema25 = float(bar["EMA25"])
  ema75 = float(bar["EMA75"])
  ema200 = float(bar["EMA200"])
  adx = float(bar["ADX"])
  atr = float(bar["ATR"])
  rsi = float(bar["RSI"])

  # ช่วงเวลาเทรด 06:00 - 24:00 น.
  current_hm = now_th.hour * 100 + now_th.minute
  in_session = 600 <= current_hm <= 2359

  uptrend = (ema10 > ema25) and (ema25 > ema75) and (ema75 > ema200)
  downtrend = (ema10 < ema25) and (ema25 < ema75) and (ema75 < ema200)

  bull_candle = fut_price > open_p
  bear_candle = fut_price < open_p

  pullback_buy = (low_p <= ema25 + (0.2 * atr)) and (fut_price > ema25) and bull_candle
  pullback_sell = (high_p >= ema25 - (0.2 * atr)) and (fut_price < ema25) and bear_candle

  # คำนวณ SL/TP บนฐานราคา Spot XAU/USD ทันที
  base_entry = spot_price if spot_price else fut_price
  h1_label = "ขาขึ้น 🟢" if h1_trend == "UP" else "ขาลง 🔴"

  if in_session and uptrend and (h1_trend == "UP") and adx > 22 and pullback_buy:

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
  requests.post(
      url,
      json={"chat_id": CHAT_ID, "text": msg, "parse_mode": "HTML"},
      timeout=10,
  )


def run_backtest():
  # ดึงข้อมูล 15m และ 1H
  df = yf.download(SYMBOL, period="5d", interval="15m", progress=False)
  df_1h = yf.download(SYMBOL, period="1mo", interval="1h", progress=False)

  if isinstance(df.columns, pd.MultiIndex):
    df.columns = df.columns.get_level_values(0)
  if isinstance(df_1h.columns, pd.MultiIndex):
    df_1h.columns = df_1h.columns.get_level_values(0)

  # แปลงเวลาเป็นเวลาไทย (UTC+7)
  if df.index.tz is None:
    df.index = df.index.tz_localize("UTC").tz_convert("Asia/Bangkok")
  else:
    df.index = df.index.tz_convert("Asia/Bangkok")

  if df_1h.index.tz is None:
    df_1h.index = df_1h.index.tz_localize("UTC").tz_convert("Asia/Bangkok")
  else:
    df_1h.index = df_1h.index.tz_convert("Asia/Bangkok")

  # คำนวณ 1H EMA50 และระบุเทรนด์ใหญ่ของแต่ละแท่ง 1H (ใช้แท่งที่ปิดแล้ว)
  df_1h["EMA50_1H"] = df_1h["Close"].ewm(span=50, adjust=False).mean()
  df_1h["H1_TREND"] = np.where(df_1h["Close"] > df_1h["EMA50_1H"], "UP", "DOWN")
  df_1h["H1_TREND_CONFIRMED"] = df_1h["H1_TREND"].shift(1)

  # จับคู่เทรนด์ 1H เข้ากับทุกแท่ง 15m (asof merge เพื่อไม่ให้เกิดการมองเห็นอนาคต)
  df = df.sort_index()
  df_1h_trend = df_1h[["H1_TREND_CONFIRMED"]].dropna().sort_index()
  df = pd.merge_asof(df, df_1h_trend, left_index=True, right_index=True, direction="backward")

  # คำนวณอินดิเคเตอร์บนกราฟ 15m เหมือนตัวบอทจริง 100%
  df["EMA10"] = df["Close"].ewm(span=10, adjust=False).mean()
  df["EMA25"] = df["Close"].ewm(span=25, adjust=False).mean()
  df["EMA75"] = df["Close"].ewm(span=75, adjust=False).mean()
  df["EMA200"] = df["Close"].ewm(span=200, adjust=False).mean()

  high, low, close = df["High"], df["Low"], df["Close"]
  tr = pd.concat(
      [
          high - low,
          (high - close.shift(1)).abs(),
          (low - close.shift(1)).abs(),
      ],
      axis=1,
  ).max(axis=1)
  df["ATR"] = tr.ewm(alpha=1 / 14, adjust=False).mean()

  up_move = high - high.shift(1)
  down_move = low.shift(1) - low
  plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
  minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

  plus_di = 100 * (
      pd.Series(plus_dm, index=df.index).ewm(alpha=1 /

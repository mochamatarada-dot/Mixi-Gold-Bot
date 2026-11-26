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

SYMBOL_TREND = "GC=F"  # ใช้คำนวณอินดิเคเตอร์ (ข้อมูล 15m เสถียร)
SYMBOL_SPOT = "XAUUSD=X"  # ใช้ดึงราคา Spot XAU/USD ล่าสุดมาแสดง


def send_telegram(msg):
  url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
  payload = {"chat_id": CHAT_ID, "text": msg, "parse_mode": "HTML"}
  try:
    requests.post(url, json=payload, timeout=10)
  except Exception as e:
    print(f"Telegram Error: {e}")


def get_spot_price():
  try:
    df_spot = yf.download(SYMBOL_SPOT, period="1d", interval="1m", progress=False)
    if not df_spot.empty:
      if isinstance(df_spot.columns, pd.MultiIndex):
        df_spot.columns = df_spot.columns.get_level_values(0)
      return float(df_spot["Close"].iloc[-1])
  except Exception:
    pass
  return None


# ==========================================
# 2. ดึงข้อมูลและคำนวณอินดิเคเตอร์ (15m)
# ==========================================
def fetch_and_calculate():
  df = yf.download(SYMBOL_TREND, period="5d", interval="15m", progress=False)
  if df.empty:
    return None

  if isinstance(df.columns, pd.MultiIndex):
    df.columns = df.columns.get_level_values(0)

  df["EMA10"] = df["Close"].ewm(span=10, adjust=False).mean()
  df["EMA25"] = df["Close"].ewm(span=25, adjust=False).mean()
  df["EMA75"] = df["Close"].ewm(span=75, adjust=False).mean()
  df["EMA200"] = df["Close"].ewm(span=200, adjust=False).mean()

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

  delta = close.diff()
  gain = delta.where(delta > 0, 0).ewm(alpha=1 / 14, adjust=False).mean()
  loss = (-delta.where(delta < 0, 0)).ewm(alpha=1 / 14, adjust=False).mean()
  rs = gain / loss
  df["RSI"] = 100 - (100 / (1 + rs))

  return df


# ==========================================
# 3. ตรวจสอบเงื่อนไข PB20 และส่งแจ้งเตือนทุก 15 นาที
# ==========================================
def run_bot():
  tz_th = timezone(timedelta(hours=7))
  now_th = datetime.now(tz_th)
  time_str = now_th.strftime("%H:%M")

  df = fetch_and_calculate()
  if df is None or len(df) < 5:
    send_telegram(f"⚠️ <b>[15m PB20] {time_str} น.</b>\nไม่สามารถดึงข้อมูลกราฟทองคำได้")
    return

  bar = df.iloc[-2]
  fut_price = float(bar["Close"])
  spot_price = get_spot_price()
  spot_txt = f"{spot_price:.2f}" if spot_price else "N/A"

  high_p = float(bar["High"])
  low_p = float(bar["Low"])
  ema10 = float(bar["EMA10"])
  ema25 = float(bar["EMA25"])
  ema75 = float(bar["EMA75"])
  ema200 = float(bar["EMA200"])
  adx = float(bar["ADX"])
  atr = float(bar["ATR"])
  rsi = float(bar["RSI"])

  current_hm = now_th.hour * 100 + now_th.minute
  in_session = 1300 <= current_hm <= 2130

  uptrend = (ema10 > ema25) and (ema25 > ema75) and (ema75 > ema200)
  downtrend = (ema10 < ema25) and (ema25 < ema75) and (ema75 < ema200)

  pullback_buy = (low_p <= ema25 + (0.2 * atr)) and (fut_price > ema25)
  pullback_sell = (high_p >= ema25 - (0.2 * atr)) and (fut_price < ema25)

  # คำนวณระยะ SL/TP อ้างอิงบนราคา Spot (ถ้าดึง Spot ได้)
  base_entry = spot_price if spot_price else fut_price

  if in_session and uptrend and adx > 22 and pullback_buy:
    sl = base_entry - (1.8 * atr)
    tp = base_entry + (3.6 * atr)
    msg = (
        f"🟢 <b>BUY SIGNAL [15m PB20]</b> ({time_str} น.)\n"
        f"━━━━━━━━━━━━━━\n"
        f"💰 <b>XAU/USD (Spot):</b> {spot_txt}\n"
        f"🏛️ <b>Futures (GC=F):</b> {fut_price:.2f}\n"
        f"🛑 <b>SL (1.8x ATR):</b> {sl:.2f}\n"
        f"🎯 <b>TP (3.6x ATR):</b> {tp:.2f}\n"
        f"📊 <b>ADX:</b> {adx:.1f} | <b>RSI:</b> {rsi:.1f}\n"
        f"📈 <b>เทรนด์:</b> ขาขึ้นเรียงตัวสมบูรณ์ + ย่อแตะโซนรับ"
    )
  elif in_session and downtrend and adx > 22 and pullback_sell:
    sl = base_entry + (1.8 * atr)
    tp = base_entry - (3.6 * atr)
    msg = (
        f"🔴 <b>SELL SIGNAL [15m PB20]</b> ({time_str} น.)\n"
        f"━━━━━━━━━━━━━━\n"
        f"💰 <b>XAU/USD (Spot):</b> {spot_txt}\n"
        f"🏛️ <b>Futures (GC=F):</b> {fut_price:.2f}\n"
        f"🛑 <b>SL (1.8x ATR):</b> {sl:.2f}\n"
        f"🎯 <b>TP (3.6x ATR):</b> {tp:.2f}\n"
        f"📊 <b>ADX:</b> {adx:.1f} | <b>RSI:</b> {rsi:.1f}\n"
        f"📉 <b>เทรนด์:</b> ขาลงเรียงตัวสมบูรณ์ + เด้งแตะโซนต้าน"
    )
  else:
    if not in_session:
      reason = "อยู่นอกเวลาเทรด (13:00 - 21:30 น.)"
    elif not (uptrend or downtrend):
      reason = "EMA ยังไม่เรียงตัว (Sideway)"
    elif adx <= 22:
      reason = f"แรงเทรนด์อ่อน (ADX {adx:.1f} ≤ 22)"
    else:
      reason = "เทรนด์มาแล้ว รอราคาย่อแตะโซน EMA"

    trend_txt = (
        "ขาขึ้น 🟢"
        if uptrend
        else ("ขาลง 🔴" if downtrend else "ไซด์เวย์ 🟡")
    )
    msg = (
        f"⏳ <b>WAIT [15m PB20]</b> ({time_str} น.)\n"
        f"━━━━━━━━━━━━━━\n"
        f"💰 <b>XAU/USD (Spot):</b> {spot_txt}\n"
        f"🏛️ <b>Futures (GC=F):</b> {fut_price:.2f}\n"
        f"📊 <b>เทรนด์:</b> {trend_txt} | <b>ADX:</b> {adx:.1f} | <b>RSI:</b>"
        f" {rsi:.1f}\n"
        f"📝 <b>สถานะ:</b> {reason}"
    )

  send_telegram(msg)
  print("Sent report:", msg)


if __name__ == "__main__":
  run_bot()

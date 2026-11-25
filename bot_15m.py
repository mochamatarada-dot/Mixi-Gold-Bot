import os
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import requests
import yfinance as yf

# ==========================================
# 1. การตั้งค่า TELEGRAM (ใส่ค่าของคุณให้ตรง)
# ==========================================
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "ใส่_BOT_TOKEN_ของคุณตรงนี้")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "ใส่_CHAT_ID_ของคุณตรงนี้")

SYMBOL = "GC=F"


def send_telegram(msg):
  url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
  payload = {"chat_id": CHAT_ID, "text": msg, "parse_mode": "HTML"}
  try:
    requests.post(url, json=payload, timeout=10)
  except Exception as e:
    print(f"Telegram Error: {e}")


# ==========================================
# 2. ดึงข้อมูลและคำนวณอินดิเคเตอร์ (15m)
# ==========================================
def fetch_and_calculate():
  df = yf.download(SYMBOL, period="5d", interval="15m", progress=False)
  if df.empty:
    return None

  if isinstance(df.columns, pd.MultiIndex):
    df.columns = df.columns.get_level_values(0)

  # คำนวณ EMA 10, 25, 75, 200
  df["EMA10"] = df["Close"].ewm(span=10, adjust=False).mean()
  df["EMA25"] = df["Close"].ewm(span=25, adjust=False).mean()
  df["EMA75"] = df["Close"].ewm(span=75, adjust=False).mean()
  df["EMA200"] = df["Close"].ewm(span=200, adjust=False).mean()

  # คำนวณ ATR (14) และ ADX (14)
  high = df["High"]
  low = df["Low"]
  close = df["Close"]
  prev_close = close.shift(1)

  tr1 = high - low
  tr2 = (high - prev_close).abs()
  tr3 = (low - prev_close).abs()
  tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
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

  # ใช้แท่งล่าสุดที่ปิดสมบูรณ์แล้ว (iloc[-2])
  bar = df.iloc[-2]
  price = float(bar["Close"])
  high_p = float(bar["High"])
  low_p = float(bar["Low"])
  ema10 = float(bar["EMA10"])
  ema25 = float(bar["EMA25"])
  ema75 = float(bar["EMA75"])
  ema200 = float(bar["EMA200"])
  adx = float(bar["ADX"])
  atr = float(bar["ATR"])
  rsi = float(bar["RSI"])

  # ตรวจสอบช่วงเวลาเทรด (13:00 - 21:30 น.)
  current_hm = now_th.hour * 100 + now_th.minute
  in_session = 1300 <= current_hm <= 2130

  # เงื่อนไขเทรนด์ 4-EMA เรียงตัว
  uptrend = (ema10 > ema25) and (ema25 > ema75) and (ema75 > ema200)
  downtrend = (ema10 < ema25) and (ema25 < ema75) and (ema75 < ema200)

  # เงื่อนไขย่อแตะ EMA25 (หรือโซนใกล้เคียง 0.2*ATR)
  pullback_buy = (low_p <= ema25 + (0.2 * atr)) and (price > ema25)
  pullback_sell = (high_p >= ema25 - (0.2 * atr)) and (price < ema25)

  # ตัดสินใจสัญญาณ
  if in_session and uptrend and adx > 22 and pullback_buy:
    sl = price - (1.8 * atr)
    tp = price + (3.6 * atr)
    msg = (
        f"🟢 <b>BUY SIGNAL [15m PB20]</b> ({time_str} น.)\n"
        f"━━━━━━━━━━━━━━\n"
        f"💰 <b>ราคา:</b> {price:.2f}\n"
        f"🛑 <b>SL (1.8x ATR):</b> {sl:.2f}\n"
        f"🎯 <b>TP (3.6x ATR):</b> {tp:.2f}\n"
        f"📊 <b>ADX:</b> {adx:.1f} | <b>RSI:</b> {rsi:.1f}\n"
        f"📈 <b>เทรนด์:</b> ขาขึ้นเรียงตัวสมบูรณ์ + ย่อแตะโซนรับ"
    )
  elif in_session and downtrend and adx > 22 and pullback_sell:
    sl = price + (1.8 * atr)
    tp = price - (3.6 * atr)
    msg = (
        f"🔴 <b>SELL SIGNAL [15m PB20]</b> ({time_str} น.)\n"
        f"━━━━━━━━━━━━━━\n"
        f"💰 <b>ราคา:</b> {price:.2f}\n"
        f"🛑 <b>SL (1.8x ATR):</b> {sl:.2f}\n"
        f"🎯 <b>TP (3.6x ATR):</b> {tp:.2f}\n"
        f"📊 <b>ADX:</b> {adx:.1f} | <b>RSI:</b> {rsi:.1f}\n"
        f"📉 <b>เทรนด์:</b> ขาลงเรียงตัวสมบูรณ์ + เด้งแตะโซนต้าน"
    )
  else:
    # สถานะ WAIT (รายงานทุก 15 นาที)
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
        f"💰 <b>ราคา:</b> {price:.2f}\n"
        f"📊 <b>เทรนด์:</b> {trend_txt} | <b>ADX:</b> {adx:.1f} | <b>RSI:</b>"
        f" {rsi:.1f}\n"
        f"📝 <b>สถานะ:</b> {reason}"
    )

  send_telegram(msg)
  print("Sent report:", msg)


if __name__ == "__main__":
  run_bot()

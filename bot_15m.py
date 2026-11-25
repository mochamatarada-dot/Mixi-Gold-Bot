
import yfinance as yf
import pandas as pd
import numpy as np
import requests
from datetime import datetime, timezone, timedelta

BOT_TOKEN = "9158426791:AAEZvFagD36-QKbksiAKqgSORnco2qgkAy4"
CHAT_ID = "8918051220"
ACCOUNT_BALANCE = 1000.0  # แก้ตัวเลขเงินทุนในพอร์ต (USD) เพื่อให้บอทคำนวณ Lot 3.5% ให้อัตโนมัติ

def send_telegram(msg):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        requests.post(url, data={"chat_id": CHAT_ID, "text": msg}, timeout=10)
    except Exception as e:
        print("Telegram Error:", e)

def check_15m_pb20():
    th_tz = timezone(timedelta(hours=7))
    now_th = datetime.now(th_tz)
    now_str = now_th.strftime("%d/%m %H:%M น.")
    time_val = now_th.hour + (now_th.minute / 60.0)

    # ทำงานเฉพาะช่วง 13:00 - 21:35 น. เวลาไทยตามผล Backtest
    if not (13.0 <= time_val <= 21.6):
        print(f"[{now_str}] นอกเวลาเทรดของสูตร 15m PB20 (13:00-21:30 น.) -> SKIP")
        return

    df15 = yf.download("GC=F", period="15d", interval="15m", progress=False, auto_adjust=True)
    if df15.empty:
        print("❌ ดึงข้อมูลกราฟ 15m ไม่สำเร็จ")
        return
    if isinstance(df15.columns, pd.MultiIndex):
        df15.columns = df15.columns.get_level_values(0)

    c = df15['Close'].astype(float)
    h = df15['High'].astype(float)
    l = df15['Low'].astype(float)
    o = df15['Open'].astype(float)

    e20 = c.ewm(span=20, adjust=False).mean()
    e50 = c.ewm(span=50, adjust=False).mean()
    e200 = c.ewm(span=200, adjust=False).mean()
    e800 = c.ewm(span=800, adjust=False).mean()

    d = c.diff()
    g = d.clip(lower=0).rolling(14).mean()
    ls = (-d.clip(upper=0)).rolling(14).mean().replace(0, 1e-10)
    rsi = 100 - (100 / (1 + (g / ls)))

    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean()

    up, dn = h.diff(), -l.diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df15.index).ewm(alpha=1/14, adjust=False).mean()
    ndm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df15.index).ewm(alpha=1/14, adjust=False).mean()
    pdi, ndi = 100 * (pdm / tr.rolling(14).mean()), 100 * (ndm / tr.rolling(14).mean())
    adx = ((abs(pdi - ndi) / (pdi + ndi).replace(0, 1e-10)) * 100).ewm(alpha=1/14, adjust=False).mean()

    # ใช้แท่งเทียนที่เพิ่งปิดสมบูรณ์ล่าสุด (iloc[-2]) เพื่อความแม่นยำไม่หลอกระหว่างแท่ง
    i = -2
    curr_h, curr_l, curr_c, curr_o = h.iloc[i], l.iloc[i], c.iloc[i], o.iloc[i]
    a_val = adx.iloc[i]
    r_val, r_prev = rsi.iloc[i], rsi.iloc[i-1]
    atr_val = atr.iloc[i]
    live_price = c.iloc[-1]

    risk_usd = ACCOUNT_BALANCE * 0.035  # Risk 3.5%

    # ฝั่งขาขึ้น (PB20-LONG)
    if (a_val > 22) and (e20.iloc[i] > e50.iloc[i] > e200.iloc[i] > e800.iloc[i]):
        touched = (curr_l <= e20.iloc[i]) or (l.iloc[i-1] <= e20.iloc[i-1])
        if touched and (curr_c > e20.iloc[i]) and (curr_c > curr_o) and (48 <= r_val <= 66) and (r_val > r_prev):
            risk_d = 1.8 * atr_val
            sl = curr_c - risk_d
            tp = curr_c + (1.5 * risk_d)
            rec_lot = max(0.01, round(risk_usd / (risk_d * 100), 2))
            msg = (
                f"⚡🔥 [15m PB20 PRO] BUY LONG\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"⏰ เวลา: {now_str}\n"
                f"🎯 Entry: ${curr_c:,.2f} (ราคาสด: ${live_price:,.2f})\n"
                f"🛑 SL: ${sl:,.2f} (ระยะ {risk_d:.1f} จุด)\n"
                f"💰 TP: ${tp:,.2f} (เป้า +1.5R / +5.25%)\n"
                f"⚖️ แนะนำ Lot (Risk 3.5% / ${risk_usd:.0f}): {rec_lot} Lot\n"
                f"📊 ADX: {a_val:.1f} | RSI: {r_val:.1f}"
            )
            print(msg)
            send_telegram(msg)
            return

    # ฝั่งขาลง (PB20-SHORT)
    if (a_val > 22) and (e20.iloc[i] < e50.iloc[i] < e200.iloc[i] < e800.iloc[i]):
        touched = (curr_h >= e20.iloc[i]) or (h.iloc[i-1] >= e20.iloc[i-1])
        if touched and (curr_c < e20.iloc[i]) and (curr_c < curr_o) and (34 <= r_val <= 52) and (r_val < r_prev):
            risk_d = 1.8 * atr_val
            sl = curr_c + risk_d
            tp = curr_c - (1.5 * risk_d)
            rec_lot = max(0.01, round(risk_usd / (risk_d * 100), 2))
            msg = (
                f"⚡🚨 [15m PB20 PRO] SELL SHORT\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"⏰ เวลา: {now_str}\n"
                f"🎯 Entry: ${curr_c:,.2f} (ราคาสด: ${live_price:,.2f})\n"
                f"🛑 SL: ${sl:,.2f} (ระยะ {risk_d:.1f} จุด)\n"
                f"💰 TP: ${tp:,.2f} (เป้า +1.5R / +5.25%)\n"
                f"⚖️ แนะนำ Lot (Risk 3.5% / ${risk_usd:.0f}): {rec_lot} Lot\n"
                f"📊 ADX: {a_val:.1f} | RSI: {r_val:.1f}"
            )
            print(msg)
            send_telegram(msg)
            return

    print(f"⏱️ [{now_str}] 15m PB20: ${live_price:,.2f} | ADX: {a_val:.1f} | RSI: {r_val:.1f} -> WAIT")

if __name__ == "__main__":
    check_15m_pb20()

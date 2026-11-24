import yfinance as yf
import pandas as pd
import numpy as np
import requests
from datetime import datetime, timezone, timedelta

BOT_TOKEN = "9158426791:AAEZvFagD36-QKbksiAKqgSORnco2qgkAy4"

def get_chat_id():
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates"
    try:
        res = requests.get(url, timeout=10).json()
        if res.get("result"):
            for item in reversed(res["result"]):
                if "message" in item and "chat" in item["message"]:
                    return str(item["message"]["chat"]["id"])
    except Exception as e:
        print("Error getting Chat ID:", e)
    return None

def send_telegram(chat_id, msg):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        requests.post(url, data={"chat_id": chat_id, "text": msg}, timeout=10)
    except Exception as e:
        print("Telegram Error:", e)

def check_gold_signal():
    chat_id = get_chat_id()
    if not chat_id:
        print("❌ ยังไม่พบ Chat ID!")
        return

    print(f"✅ พบ Chat ID: {chat_id}")
    df = yf.download("GC=F", period="30d", interval="1h", progress=False, auto_adjust=True)
    if df.empty:
        print("❌ ดึงข้อมูลกราฟทองคำไม่สำเร็จ")
        return
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    c, h, l = df['Close'].astype(float), df['High'].astype(float), df['Low'].astype(float)
    e10 = c.ewm(span=10, adjust=False).mean().iloc[-1]
    e25 = c.ewm(span=25, adjust=False).mean().iloc[-1]
    e75 = c.ewm(span=75, adjust=False).mean().iloc[-1]
    e200 = c.ewm(span=200, adjust=False).mean().iloc[-1]

    d = c.diff()
    g = d.clip(lower=0).rolling(14).mean()
    ls = (-d.clip(upper=0)).rolling(14).mean().replace(0, 1e-10)
    rsi = (100 - (100 / (1 + (g / ls)))).iloc[-1]

    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean().iloc[-1]

    up, dn = h.diff(), -l.diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index).ewm(alpha=1/14, adjust=False).mean()
    ndm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index).ewm(alpha=1/14, adjust=False).mean()
    pdi, ndi = 100 * (pdm / tr.rolling(14).mean()), 100 * (ndm / tr.rolling(14).mean())
    adx = ((abs(pdi - ndi) / (pdi + ndi).replace(0, 1e-10)) * 100).ewm(alpha=1/14, adjust=False).mean().iloc[-1]

    cp = c.iloc[-1]
    th_tz = timezone(timedelta(hours=7))
    now_str = datetime.now(th_tz).strftime("%d/%m %H:%M น.")

    if (25 <= adx <= 42) and (e10 > e25 > e75 > e200) and (45 <= rsi <= 60):
        sl = cp - (1.5 * atr)
        msg = (
            f"🟢 GOLD SIGNAL: BUY LONG (1H)\n"
            f"เวลา: {now_str}\n"
            f"Entry: ${cp:,.2f}\n"
            f"Initial SL: ${sl:,.2f} (ระยะห่าง {1.5*atr:.1f} จุด)\n"
            f"Step 1: ถ้าบวกถึง {2.5*atr:.1f} จุด -> เลื่อน SL ล็อกกำไร {1.0*atr:.1f} จุด\n"
            f"ADX: {adx:.1f} | RSI: {rsi:.1f}"
        )
        print(msg)
        send_telegram(chat_id, msg)

    elif (25 <= adx <= 42) and (e10 < e25 < e75 < e200) and (40 <= rsi <= 55):
        sl = cp + (1.5 * atr)
        msg = (
            f"🟣 GOLD SIGNAL: SELL SHORT (1H)\n"
            f"เวลา: {now_str}\n"
            f"Entry: ${cp:,.2f}\n"
            f"Initial SL: ${sl:,.2f} (ระยะห่าง {1.5*atr:.1f} จุด)\n"
            f"Step 1: ถ้าบวกถึง {2.5*atr:.1f} จุด -> เลื่อน SL ล็อกกำไร {1.0*atr:.1f} จุด\n"
            f"ADX: {adx:.1f} | RSI: {rsi:.1f}"
        )
        print(msg)
        send_telegram(chat_id, msg)
    else:
        print(f"[{now_str}] Price: ${cp:,.2f} | ADX: {adx:.1f} | RSI: {rsi:.1f} -> WAIT")

if __name__ == "__main__":
    check_gold_signal()

from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import requests
import yfinance as yf

BOT_TOKEN = "9158426791:AAEZvFagD36-QKbksiAKqgSORnco2qgkAy4"
CHAT_ID = "8918051220"


def send_tg(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML"}
    requests.post(url, json=payload, timeout=10)


def get_spot():
    u = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD"
    try:
        r = requests.get(u, timeout=10).json()
        p = r[0]["spreadProfilePrices"][0]
        return round((float(p["bid"]) + float(p["ask"])) / 2, 2)
    except Exception:
        return None


def get_data():
    df = yf.download("GC=F", period="5d", interval="15m", progress=False)
    df1h = yf.download("GC=F", period="1mo", interval="1h", progress=False)
    if df.empty or df1h.empty:
        return None, None

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    if isinstance(df1h.columns, pd.MultiIndex):
        df1h.columns = df1h.columns.get_level_values(0)

    df1h["E50"] = df1h["Close"].ewm(span=50, adjust=False).mean()
    h1 = "UP" if df1h["Close"].iloc[-2] > df1h["E50"].iloc[-2] else "DOWN"

    for s in [10, 25, 75, 200]:
        df[f"E{s}"] = df["Close"].ewm(span=s, adjust=False).mean()

    h, l, c = df["High"], df["Low"], df["Close"]
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    df["ATR"] = tr.ewm(alpha=1 / 14, adjust=False).mean()

    up, dn = h - h.shift(1), l.shift(1) - l
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    mdm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    pdi = 100 * pdm.ewm(alpha=1 / 14, adjust=False).mean() / df["ATR"]
    mdi = 100 * mdm.ewm(alpha=1 / 14, adjust=False).mean() / df["ATR"]
    dx = 100 * abs(pdi - mdi) / (pdi + mdi)
    df["ADX"] = dx.ewm(alpha=1 / 14, adjust=False).mean()

    d = c.diff()
    g = d.where(d > 0, 0).ewm(alpha=1 / 14, adjust=False).mean()
    ls = (-d.where(d < 0, 0)).ewm(alpha=1 / 14, adjust=False).mean()
    df["RSI"] = 100 - (100 / (1 + g / ls))
    return df, h1


def run_bot():
    now = datetime.now(timezone(timedelta(hours=7)))
    if now.weekday() >= 5:
        print("Weekend: Skip alert.")
        return

    t_str = now.strftime("%H:%M")
    df, h1 = get_data()
    if df is None or len(df) < 5:
        send_tg(f"[15m PB20 Pro] {t_str} น. ดึงกราฟไม่ได้")
        return

    b = df.iloc[-2]
    op, fut, hi, lo = float(b["Open"]), float(b["Close"]), float(b["High"]), float(b["Low"])
    e10, e25, e75, e200 = float(b["E10"]), float(b["E25"]), float(b["E75"]), float(b["E200"])
    adx, atr, rsi = float(b["ADX"]), float(b["ATR"]), float(b["RSI"])

    spot = get_spot()
    s_txt = f"{spot:.2f}" if spot else "N/A"
    d_txt = f" ({fut - spot:+.2f})" if spot else ""
    entry = spot if spot else fut

    hm = now.hour * 100 + now.minute
    in_time = (0 <= hm <= 5) or (600 <= hm <= 1215) or (1400 <= hm <= 2359)
    is_morning = 600 <= hm <= 900

    up_ok = e10 > e25 > e75 > e200
    dn_ok = e10 < e25 < e75 < e200

    # เงื่อนไขเข้า 3 แบบ: ย่อ EMA25 / ย่อตื้น EMA10 (เทรนด์แรง) / ยืนเหนือ EMA10 ช่วงเปิดตลาดเช้า
    pb25_b = (lo <= e25 + 0.25 * atr) and (fut > e25) and (fut > op)
    pb10_b = (adx > 25) and (lo <= e10 + 0.15 * atr) and (fut > e10) and (fut > op)
    open_b = is_morning and (fut > e10) and (fut > op) and ((fut - e10) <= 0.8 * atr)
    buy_trig = pb25_b or pb10_b or open_b

    pb25_s = (hi >= e25 - 0.25 * atr) and (fut < e25) and (fut < op)
    pb10_s = (adx > 25) and (hi >= e10 - 0.15 * atr) and (fut < e10) and (fut < op)
    open_s = is_morning and (fut < e10) and (fut < op) and ((e10 - fut) <= 0.8 * atr)
    sell_trig = pb25_s or pb10_s or open_s

    lines = []
    if in_time and up_ok and h1 == "UP" and adx > 22 and rsi <= 68 and buy_trig:
        mode = "ย่อ EMA25" if pb25_b else ("ย่อตื้น EMA10" if pb10_b else "ยืนเทรนด์เปิดตลาดเช้า")
        lines.append(f"🟢 <b>BUY SIGNAL [15m PB20 Pro]</b> ({t_str} น.)")
        lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
        lines.append(f"🛑 SL: {entry - 1.2 * atr:.2f}")
        lines.append(f"🛡️ จุดบังทุน (BE): {entry + 1.0 * atr:.2f}")
        lines.append(f"🎯 TP: {entry + 2.4 * atr:.2f}")
        lines.append(f"📊 1H: UP | ADX: {adx:.1f} | RSI: {rsi:.1f}")
        lines.append(f"⚡ จังหวะเข้า: {mode}")
    elif in_time and dn_ok and h1 == "DOWN" and adx > 22 and rsi >= 32 and sell_trig:
        mode = "เด้ง EMA25" if pb25_s else ("เด้งตื้น EMA10" if pb10_s else "ยืนเทรนด์เปิดตลาดเช้า")
        lines.append(f"🔴 <b>SELL SIGNAL [15m PB20 Pro]</b> ({t_str} น.)")
        lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
        lines.append(f"🛑 SL: {entry + 1.2 * atr:.2f}")
        lines.append(f"🛡️ จุดบังทุน (BE): {entry - 1.0 * atr:.2f}")
        lines.append(f"🎯 TP: {entry - 2.4 * atr:.2f}")
        lines.append(f"📊 1H: DOWN | ADX: {adx:.1f} | RSI: {rsi:.1f}")
        lines.append(f"⚡ จังหวะเข้า: {mode}")
    else:
        if 1216 <= hm <= 1359:
            rsn = "พักช่วงรอยต่อตลาด (12:30 - 14:00 น.)"
        elif not in_time:
            rsn = "อยู่นอกเวลาเทรด (06:00-12:15, 14:00-00:05)"
        elif not up_ok and not dn_ok:
            rsn = "EMA 15m ยังไม่เรียงตัว (Sideway)"
        elif (up_ok and h1 != "UP") or (dn_ok and h1 != "DOWN"):
            rsn = f"กรองออก: เทรนด์ 15m สวนทางกับ 1H ({h1})"
        elif adx <= 22:
            rsn = f"แรงเทรนด์อ่อน (ADX {adx:.1f} <= 22)"
        elif (up_ok and rsi > 68) or (dn_ok and rsi < 32):
            rsn = f"กรองออก: RSI ตึงเกินไป ({rsi:.1f})"
        else:
            rsn = "เทรนด์มาแล้ว รอย่อแตะ EMA10/25 + ปิดแท่งยืนยัน"

        t_txt = "UP" if up_ok else ("DOWN" if dn_ok else "SIDEWAY")
        lines.append(f"⏳ <b>WAIT [15m PB20 Pro]</b> ({t_str} น.)")
        lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
        lines.append(f"📊 15m: {t_txt} | 1H: {h1} | ADX: {adx:.1f} | RSI: {rsi:.1f}")
        lines.append(f"📝 สถานะ: {rsn}")

    send_tg("\n".join(lines))
    print("Done")


if __name__ == "__main__":
    run_bot()

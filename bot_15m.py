from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import requests
import yfinance as yf

BOT_TOKEN = "9158426791:AAEZvFagD36-QKbksiAKqgSORnco2qgkAy4"
CHAT_ID = "8918051220"
SYMBOL = "GC=F"

# ตั้งค่า Risk:Reward ให้ใช้ค่าเดียวกันทั้ง bot_15m.py และ backtest_15m.py
SL_MULT = 1.5
BE_MULT = 1.2
TP_MULT = 3.0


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
    df = yf.download(SYMBOL, period="5d", interval="15m", progress=False)
    df1h = yf.download(SYMBOL, period="1mo", interval="1h", progress=False)
    if df.empty or df1h.empty:
        return None

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    if isinstance(df1h.columns, pd.MultiIndex):
        df1h.columns = df1h.columns.get_level_values(0)

    for data in (df, df1h):
        if data.index.tz is None:
            data.index = data.index.tz_localize("UTC").tz_convert("Asia/Bangkok")
        else:
            data.index = data.index.tz_convert("Asia/Bangkok")

    df1h["EMA50_1H"] = df1h["Close"].ewm(span=50, adjust=False).mean()
    df1h["H1_TREND"] = np.where(df1h["Close"] > df1h["EMA50_1H"], "UP", "DOWN")
    h1_series = df1h["H1_TREND"].shift(1).dropna()

    df = df.sort_index()
    df["H1_TREND_CONFIRMED"] = h1_series.reindex(df.index, method="ffill")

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

    return df


def check_active_position(df, now):
    """จำลองสถานะย้อนหลัง 48 ชม. ด้วยลอจิกเดียวกับ backtest_15m.py"""
    cutoff = now - timedelta(hours=48)
    recent_df = df[df.index >= cutoff].iloc[:-1]  # ใช้เฉพาะแท่งที่ปิดสมบูรณ์แล้ว
    in_pos = None
    last_closed_time = None

    for i in range(len(recent_df)):
        row = recent_df.iloc[i]
        ts = recent_df.index[i]
        op, cl = float(row["Open"]), float(row["Close"])
        hi, lo = float(row["High"]), float(row["Low"])
        atr, adx = float(row["ATR"]), float(row["ADX"])
        h1_trend = row["H1_TREND_CONFIRMED"]

        if in_pos:
            if in_pos["side"] == "BUY":
                if lo <= in_pos["sl"] or hi >= in_pos["tp"]:
                    in_pos = None
                    last_closed_time = ts
            elif in_pos["side"] == "SELL":
                if hi >= in_pos["sl"] or lo <= in_pos["tp"]:
                    in_pos = None
                    last_closed_time = ts
            continue

        hm = ts.hour * 100 + ts.minute
        if not (600 <= hm <= 2359):
            continue

        # Cooldown 4 แท่งเทียน (1 ชม.) หลังปิดออเดอร์ ป้องกันเข้าซ้ำรัวๆ
        if last_closed_time and (ts - last_closed_time) < timedelta(minutes=60):
            continue

        up_ok = row["E10"] > row["E25"] > row["E75"] > row["E200"]
        dn_ok = row["E10"] < row["E25"] < row["E75"] < row["E200"]

        if up_ok and h1_trend == "UP" and adx > 22 and (lo <= row["E25"] + 0.2 * atr) and (cl > row["E25"]) and (cl > op):
            in_pos = {
                "time": ts.strftime("%d/%m %H:%M"),
                "bar_ts": ts,
                "side": "BUY",
                "entry": cl,
                "sl": cl - SL_MULT * atr,
                "be": cl + BE_MULT * atr,
                "tp": cl + TP_MULT * atr,
            }
        elif dn_ok and h1_trend == "DOWN" and adx > 22 and (hi >= row["E25"] - 0.2 * atr) and (cl < row["E25"]) and (cl < op):
            in_pos = {
                "time": ts.strftime("%d/%m %H:%M"),
                "bar_ts": ts,
                "side": "SELL",
                "entry": cl,
                "sl": cl + SL_MULT * atr,
                "be": cl - BE_MULT * atr,
                "tp": cl - TP_MULT * atr,
            }

    return in_pos


def run_bot():
    now = datetime.now(timezone(timedelta(hours=7)))
    t_str = now.strftime("%H:%M")
    df = get_data()
    if df is None or len(df) < 5:
        send_tg(f"[15m PB20 Pro] {t_str} น. ดึงกราฟไม่ได้")
        return

    b = df.iloc[-2]
    b_ts = df.index[-2]
    fut = float(b["Close"])
    e10, e25, e75, e200 = float(b["E10"]), float(b["E25"]), float(b["E75"]), float(b["E200"])
    adx = float(b["ADX"])
    h1 = b["H1_TREND_CONFIRMED"]

    spot = get_spot()
    s_txt = f"{spot:.2f}" if spot else "N/A"
    d_txt = f" ({fut - spot:+.2f})" if spot else ""
    cur_price = spot if spot else fut

    active_pos = check_active_position(df, now)
    lines = []

    if active_pos:
        is_new = active_pos["bar_ts"] == b_ts   # <--- แก้บรรทัดนี้ครับ
        diff = (cur_price - active_pos["entry"]) if active_pos["side"] == "BUY" else (active_pos["entry"] - cur_price)

        if is_new:
            icon = "🟢" if active_pos["side"] == "BUY" else "🔴"
            lines.append(f"{icon} <b>NEW {active_pos['side']} SIGNAL [15m PB20 Pro]</b> ({t_str} น.)")
        else:
            lines.append(f"⏳ <b>HOLD {active_pos['side']} [15m PB20 Pro]</b> ({t_str} น.)")

        lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
        lines.append(f"📌 เข้าไม้ ({active_pos['time']}): {active_pos['entry']:.2f} (<b>{diff:+.2f} จุด</b>)")
        lines.append(f"🛑 SL: {active_pos['sl']:.2f} | 🛡️ BE: {active_pos['be']:.2f}")
        lines.append(f"🎯 TP: {active_pos['tp']:.2f}")
        lines.append(f"📊 1H: {h1} | ADX: {adx:.1f}")
    else:
        hm = now.hour * 100 + now.minute
        in_time = 600 <= hm <= 2359
        up_ok = e10 > e25 > e75 > e200
        dn_ok = e10 < e25 < e75 < e200

        if not in_time:
            rsn = "อยู่นอกเวลาเทรด (06:00 - 24:00 น.)"
        elif not up_ok and not dn_ok:
            rsn = "EMA 15m ยังไม่เรียงตัว (Sideway)"
        elif (up_ok and h1 != "UP") or (dn_ok and h1 != "DOWN"):
            rsn = f"กรองออก: เทรนด์ 15m สวนทางกับ 1H ({h1})"
        elif adx <= 22:
            rsn = f"แรงเทรนด์อ่อน (ADX {adx:.1f} <= 22)"
        else:
            rsn = "เทรนด์มาแล้ว รอย่อแตะ EMA25 + ปิดแท่งยืนยัน"

        t_txt = "UP" if up_ok else ("DOWN" if dn_ok else "SIDEWAY")
        lines.append(f"⏸️ <b>WAIT [15m PB20 Pro]</b> ({t_str} น.)")
        lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
        lines.append(f"📊 15m: {t_txt} | 1H: {h1} | ADX: {adx:.1f}")
        lines.append(f"📝 สถานะ: {rsn}")

    send_tg("\n".join(lines))
    print("Done")


if __name__ == "__main__":
    run_bot()

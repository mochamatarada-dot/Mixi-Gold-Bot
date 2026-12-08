from datetime import datetime, timedelta, timezone
import traceback
import numpy as np
import pandas as pd
import requests
import yfinance as yf

BOT_TOKEN = "9158426791:AAEZvFagD36-QKbksiAKqgSORnco2qgkAy4"
CHAT_ID = "8918051220"


def send_tg(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML"}
    try:
        r = requests.post(url, json=payload, timeout=15)
        print("TG Status:", r.status_code, r.text[:100])
    except Exception as e:
        print("TG Error:", e)


def get_spot():
    u = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD"
    try:
        r = requests.get(u, timeout=10).json()
        p = r[0]["spreadProfilePrices"][0]
        return round((float(p["bid"]) + float(p["ask"])) / 2, 2)
    except Exception as e:
        print("Spot Error:", e)
        return None


def prep_data():
    try:
        df = yf.download("GC=F", period="7d", interval="15m", progress=False)
        df1h = yf.download("GC=F", period="1mo", interval="1h", progress=False)
        if df is None or df1h is None or df.empty or df1h.empty:
            return None

        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        if isinstance(df1h.columns, pd.MultiIndex):
            df1h.columns = df1h.columns.get_level_values(0)

        df.index = df.index.tz_convert("Asia/Bangkok")
        df1h.index = df1h.index.tz_convert("Asia/Bangkok")

        df1h["E50"] = df1h["Close"].ewm(span=50, adjust=False).mean()
        df1h["H1_DIR"] = np.where(df1h["Close"] > df1h["E50"], "UP", "DOWN")
        df["H1"] = df1h["H1_DIR"].shift(1).reindex(df.index, method="ffill")

        for s in [8, 21, 50]:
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

        df["RES20"] = df["High"].shift(1).rolling(20).max()
        df["SUP20"] = df["Low"].shift(1).rolling(20).min()
        return df.iloc[:-1].copy()
    except Exception as e:
        print("Data Error:", e)
        traceback.print_exc()
        return None


def check_sig(row, prev, ts):
    hm = ts.hour * 100 + ts.minute
    in_t = (600 <= hm <= 1215) or (1400 <= hm <= 2345)
    if not in_t or pd.isna(row["RES20"]):
        return None, "นอกเวลาเทรด"

    op, cl = float(row["Open"]), float(row["Close"])
    hi, lo = float(row["High"]), float(row["Low"])
    rng = hi - lo
    if rng <= 0:
        return None, "ไม่มีระยะแท่งเทียน"

    up_al = row["E8"] > row["E21"] > row["E50"]
    dn_al = row["E8"] < row["E21"] < row["E50"]
    adx_ok = (row["ADX"] > 20) and (row["ADX"] >= prev["ADX"])
    not_spk = abs(cl - op) <= (1.5 * row["ATR"])

    u_wick = (hi - max(op, cl)) / rng
    l_wick = (min(op, cl) - lo) / rng

    b_ok = up_al and row["H1"] == "UP" and adx_ok and (55 <= row["RSI"] <= 68)
    b_brk = (cl > row["RES20"]) and (cl > op) and not_spk and (u_wick <= 0.30)

    s_ok = dn_al and row["H1"] == "DOWN" and adx_ok and (32 <= row["RSI"] <= 45)
    s_brk = (cl < row["SUP20"]) and (cl < op) and not_spk and (l_wick <= 0.30)

    if b_ok and b_brk:
        return "BUY", "เข้าเงื่อนไข Breakout Buy"
    if s_ok and s_brk:
        return "SELL", "เข้าเงื่อนไข Breakout Sell"

    if not up_al and not dn_al:
        return None, "EMA 8/21/50 ยังไม่เรียงตัว"
    if (up_al and row["H1"] != "UP") or (dn_al and row["H1"] != "DOWN"):
        return None, f"กรองออก: สวนเทรนด์ 1H ({row['H1']})"
    if not adx_ok:
        return None, f"ADX ยังไม่เร่งตัว ({row['ADX']:.1f})"
    if (up_al and row["RSI"] > 68) or (dn_al and row["RSI"] < 32):
        return None, f"RSI ตึงเกินเกณฑ์ ({row['RSI']:.1f})"
    if (up_al and u_wick > 0.30) or (dn_al and l_wick > 0.30):
        return None, "กรองออก: ไส้เทียนยาวเสี่ยง Fakeout"
    return None, f"EMA เรียงตัวแล้ว รอทะลุกรอบ ({row['SUP20']:.1f}-{row['RES20']:.1f})"


def run_bot():
    now = datetime.now(timezone(timedelta(hours=7)))
    if now.weekday() >= 5:
        print("Weekend: Skip alert.")
        return

    t_str = now.strftime("%H:%M")
    df = prep_data()
    if df is None or len(df) < 30:
        send_tg(f"⚠️ <b>[15m Breakout V2]</b> ({t_str} น.) ดึงข้อมูลกราฟ GC=F ไม่สำเร็จ")
        return

    cutoff = df.index[-1] - pd.Timedelta(hours=48)
    s_idx = df.index.get_indexer([cutoff], method="nearest")[0]

    trades, pos = [], None
    new_sig = False

    for i in range(s_idx, len(df)):
        r, p, ts = df.iloc[i], df.iloc[i - 1], df.index[i]
        is_last = i == len(df) - 1

        if pos is not None:
            if pos["type"] == "BUY":
                if r["Low"] <= pos["sl"]:
                    pnl = round(pos["sl"] - pos["entry"], 2)
                    tag = "🛡️ BE" if pos["be_hit"] else "🛑 SL"
                    trades.append({**pos, "out_t": ts,

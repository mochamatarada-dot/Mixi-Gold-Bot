from datetime import datetime, timedelta, timezone
import traceback
import numpy as np
import pandas as pd
import requests
import yfinance as yf

BOT_TOKEN = "9158426791:AAEZvFagD36-QKbksiAKqgSORnco2qgkAy4"
CHAT_ID = "8918051220"


def send_tg(text):
    u = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    data = {"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML"}
    try:
        r = requests.post(u, json=data, timeout=15)
        print("TG Status:", r.status_code)
    except Exception as e:
        print("TG Error:", e)


def get_spot():
    u = (
        "https://forex-data-feed.swissquote.com"
        "/public-quotes/bboquotes/instrument/XAU/USD"
    )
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
        d1 = yf.download("GC=F", period="1mo", interval="1h", progress=False)
        if df is None or d1 is None or df.empty or d1.empty:
            return None

        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        if isinstance(d1.columns, pd.MultiIndex):
            d1.columns = d1.columns.get_level_values(0)

        df.index = df.index.tz_convert("Asia/Bangkok")
        d1.index = d1.index.tz_convert("Asia/Bangkok")

        d1["E50"] = d1["Close"].ewm(span=50, adjust=False).mean()
        d1["DIR"] = np.where(d1["Close"] > d1["E50"], "UP", "DOWN")
        df["H1"] = d1["DIR"].shift(1).reindex(df.index, method="ffill")

        for s in [8, 21, 50]:
            df[f"E{s}"] = df["Close"].ewm(span=s, adjust=False).mean()

        h, l, c = df["High"], df["Low"], df["Close"]
        pc = c.shift(1)
        tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1)
        a14 = 1 / 14
        df["ATR"] = tr.max(axis=1).ewm(alpha=a14, adjust=False).mean()

        up, dn = h - h.shift(1), l.shift(1) - l
        pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
        mdm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
        pdi = 100 * pdm.ewm(alpha=a14, adjust=False).mean() / df["ATR"]
        mdi = 100 * mdm.ewm(alpha=a14, adjust=False).mean() / df["ATR"]
        dx = 100 * abs(pdi - mdi) / (pdi + mdi)
        df["ADX"] = dx.ewm(alpha=a14, adjust=False).mean()

        diff_c = c.diff()
        gain = diff_c.where(diff_c > 0, 0).ewm(alpha=a14, adjust=False).mean()
        loss = (-diff_c.where(diff_c < 0, 0)).ewm(alpha=a14, adjust=False).mean()
        df["RSI"] = 100 - (100 / (1 + gain / loss))

        df["RES20"] = df["High"].shift(1).rolling(20).max()
        df["SUP20"] = df["Low"].shift(1).rolling(20).min()
        return df.iloc[:-1].copy()
    except Exception as e:
        print("Data Error:", e)
        traceback.print_exc()
        return None


def check_sig(r, p, ts):
    hm = ts.hour * 100 + ts.minute
    if not ((600 <= hm <= 1215) or (1400 <= hm <= 2345)) or pd.isna(r["RES20"]):
        return None, "นอกเวลาเทรด"

    op, cl = float(r["Open"]), float(r["Close"])
    hi, lo = float(r["High"]), float(r["Low"])
    rng = hi - lo
    if rng <= 0:
        return None, "ไม่มีระยะแท่งเทียน"

    up_al = r["E8"] > r["E21"] > r["E50"]
    dn_al = r["E8"] < r["E21"] < r["E50"]
    adx_ok = (r["ADX"] > 20) and (r["ADX"] >= p["ADX"])
    not_spk = abs(cl - op) <= (1.5 * r["ATR"])
    u_wick = (hi - max(op, cl)) / rng
    l_wick = (min(op, cl) - lo) / rng
    rsi = r["RSI"]

    if (
        up_al
        and r["H1"] == "UP"
        and adx_ok
        and (55 <= rsi <= 68)
        and (cl > r["RES20"])
        and (cl > op)
        and not_spk
        and (u_wick <= 0.30)
    ):
        return "BUY", "Breakout Buy"

    if (
        dn_al
        and r["H1"] == "DOWN"
        and adx_ok
        and (32 <= rsi <= 45)
        and (cl < r["SUP20"])
        and (cl < op)
        and not_spk
        and (l_wick <= 0.30)
    ):
        return "SELL", "Breakout Sell"

    if not up_al and not dn_al:
        return None, "EMA 8/21/50 ยังไม่เรียงตัว"
    if (up_al and r["H1"] != "UP") or (dn_al and r["H1"] != "DOWN"):
        return None, f"กรองออก: สวนเทรนด์ 1H ({r['H1']})"
    if not adx_ok:
        return None, f"ADX ยังไม่เร่งตัว ({r['ADX']:.1f})"
    if (up_al and rsi > 68) or (dn_al and rsi < 32):
        return None, f"RSI ตึงเกินเกณฑ์ ({rsi:.1f})"
    if (up_al and u_wick > 0.30) or (dn_al and l_wick > 0.30):
        return None, "กรองออก: ไส้เทียนยาวเสี่ยง Fakeout"
    return None, f"EMA เรียงตัวแล้ว รอทะลุ ({r['SUP20']:.1f}-{r['RES20']:.1f})"


def run_bot():
    now = datetime.now(timezone(timedelta(hours=7)))
    if now.weekday() >= 5:
        return

    t_str = now.strftime("%H:%M")
    df = prep_data()
    if df is None or len(df) < 30:
        send_tg(f"⚠️ <b>[15m Breakout V2]</b> ({t_str} น.) ดึงกราฟไม่ได้")
        return

    cutoff = df.index[-1] - pd.Timedelta(hours=48)
    s_idx = df.index.get_indexer([cutoff], method="nearest")[0]
    trades, pos, new_sig = [], None, False

    for i in range(s_idx, len(df)):
        r, p, ts = df.iloc[i], df.iloc[i - 1], df.index[i]
        if pos is not None:
            is_b = pos["type"] == "BUY"
            hit_sl = (r["Low"] <= pos["sl"]) if is_b else (r["High"] >= pos["sl"])
            hit_tp = (r["High"] >= pos["tp"]) if is_b else (r["Low"] <= pos["tp"])
            hit_be = (r["High"] >= pos["be"]) if is_b else (r["Low"] <= pos["be"])

            if hit_sl:
                pnl = (pos["sl"] - pos["entry"]) if is_b else (pos["entry"] - pos["sl"])
                tag = "🛡️ BE" if pos["be_hit"] else "🛑 SL"
                trades.append({**pos, "pnl": round(pnl, 2), "tag": tag})
                pos = None
            elif hit_tp:
                pnl = (pos["tp"] - pos["entry"]) if is_b else (pos["entry"] - pos["tp"])
                trades.append({**pos, "pnl": round(pnl, 2), "tag": "🎯 TP"})
                pos = None
            elif not pos["be_hit"] and hit_be:
                pos["be_hit"] = True
                pos["sl"] = pos["entry"]

        if pos is None:
            sig, _ = check_sig(r, p, ts)
            if sig in ("BUY", "SELL"):
                ent, atr = float(r["Close"]), float(r["ATR"])
                m = 1 if sig == "BUY" else -1
                pos = {
                    "type": sig,
                    "in_t": ts,
                    "entry": ent,
                    "sl": round(ent - m * 1.5 * atr, 2),
                    "be": round(ent + m * 0.8 * atr, 2),
                    "tp": round(ent + m * 2.5 * atr, 2),
                    "be_hit": False,
                }
                if i == len(df) - 1:
                    new_sig = True

    lr, pr, lts = df.iloc[-1], df.iloc[-2], df.index[-1]
    _, last_rsn = check_sig(lr, pr, lts)
    fut = float(lr["Close"])
    spot = get_spot()
    s_txt = f"{spot:.2f}" if spot else "N/A"
    diff = (spot - fut) if spot else 0.0
    d_txt = f" ({fut - spot:+.2f})" if spot else ""

    lines = []
    if pos is not None:
        s_ent = pos["entry"] + diff if spot else pos["entry"]
        s_sl = pos["sl"] + diff if spot else pos["sl"]
        s_be = pos["be"] + diff if spot else pos["be"]
        s_tp = pos["tp"] + diff if spot else pos["tp"]
        if new_sig:
            ic = "🚀" if pos["type"] == "BUY" else "☄️"
            lines.append(f"{ic} <b>BREAKOUT {pos['type']} [15m V2]</b> ({t_str} น.)")
            lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
            lines.append(f"📌 จุดเข้า (Spot): {s_ent:.2f}")
        else:
            pnl_n = (fut - pos["entry"]) if pos["type"] == "BUY" else (pos["entry"] - fut)
            in_s = pos["in_t"].strftime("%d/%m %H:%M")
            lines.append(f"⏳ <b>HOLD {pos['type']} [15m V2]</b> ({t_str} น.)")
            lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
            lines.append(f"📌 เข้า ({in_s}): {s_ent:.2f} ({pnl_n:+.2f})")
        be_st = " [ล็อกทุนแล้ว]" if pos["be_hit"] else ""
        lines.append(f"🛑 SL: {s_sl:.2f}{be_st} | 🛡️ BE: {s_be:.2f}")
        lines.append(f"🎯 TP: {s_tp:.2f}")
    else:
        hm = now.hour * 100 + now.minute
        if 1216 <= hm <= 1359:
            last_rsn = "พักช่วงรอยต่อตลาด (12:30 - 14:00 น.)"
        lines.append(f"⏸️ <b>WAIT [15m Breakout V2]</b> ({t_str} น.)")
        lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
        lines.append(f"📊 1H: {lr['H1']} | ADX: {lr['ADX']:.1f} | RSI: {lr['RSI']:.1f}")
        lines.append(f"📝 สถานะ: {last_rsn}")

    lines.append("━━━━━━━━━━━━━━")
    lines.append("📊 <b>สรุปผลย้อนหลัง 48 ชม.</b>")
    tot = 0.0
    if not trades and pos is None:
        lines.append("• ยังไม่มีรายการเทรดในรอบ 48 ชม.")
    else:
        for idx, t in enumerate(trades[-3:], 1):
            tot += t["pnl"]
            t_in = t["in_t"].strftime("%d/%m %H:%M")
            lines.append(f"{idx}. {t['type']} ({t_in}) ➔ {t['tag']} ({t['pnl']:+.2f})")
        if pos is not None:
            lines.append(f"• กำลังถือ {pos['type']} ({pos['in_t'].strftime('%d/%m %H:%M')})")
    lines.append(f"💰 รวมปิดแล้ว: <b>{tot:+.2f} จุด</b>")

    send_tg("\n".join(lines))
    print("Done")


if __name__ == "__main__":
    run_bot()

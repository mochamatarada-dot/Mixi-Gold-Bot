from datetime import datetime, timedelta, timezone
import traceback
import numpy as np
import pandas as pd
import requests
import yfinance as yf

BOT_TOKEN = "9158426791:AAEZvFagD36-QKbksiAKqgSORnco2qgkAy4"
CHAT_ID = "8918051220"
CAPITAL = 2000.0
RISK_PCT = 0.01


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
        df = yf.download(
            "GC=F", period="10d", interval="15m", progress=False, auto_adjust=True
        )
        d1 = yf.download(
            "GC=F", period="1mo", interval="1h", progress=False, auto_adjust=True
        )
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

        for s in [9, 21, 50]:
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

        df["HI10"] = df["High"].shift(1).rolling(10).max()
        df["LO10"] = df["Low"].shift(1).rolling(10).min()
        return df.iloc[:-1].copy()
    except Exception as e:
        print("Data Error:", e)
        traceback.print_exc()
        return None


def check_sig(r, ts):
    hm = ts.hour * 100 + ts.minute
    # เปิดเทรด 06:00 - 00:00 น. (แท่งสุดท้ายรอบ 23:45)
    in_t = (600 <= hm <= 2345) or (hm == 0)
    if not in_t or pd.isna(r["HI10"]):
        return None, "นอกเวลาเทรด (06:00 - 00:00 น.)"

    cl, op = float(r["Close"]), float(r["Open"])
    atr = float(r["ATR"])
    not_spk = abs(cl - op) <= (1.6 * atr)
    adx_ok = r["ADX"] > 18

    up_al = r["E9"] > r["E21"] > r["E50"]
    dn_al = r["E9"] < r["E21"] < r["E50"]

    if up_al and (r["H1"] == "UP") and (cl > r["HI10"]) and (cl > op) and adx_ok and not_spk:
        return "LONG", "Breakout Long"
    if dn_al and (r["H1"] == "DOWN") and (cl < r["LO10"]) and (cl < op) and adx_ok and not_spk:
        return "SHORT", "Breakout Short"

    if not up_al and not dn_al:
        return None, "EMA 9/21/50 ยังไม่เรียงตัว"
    if (up_al and r["H1"] != "UP") or (dn_al and r["H1"] != "DOWN"):
        return None, f"กรองออก: สวนเทรนด์ 1H ({r['H1']})"
    if not adx_ok:
        return None, f"แรงเทรนด์อ่อน (ADX {r['ADX']:.1f} <= 18)"
    if not not_spk:
        return None, "กรองออก: แท่งเทียนยาวผิดปกติ"
    return None, f"EMA เรียงตัวแล้ว รอทะลุ ({r['LO10']:.1f}-{r['HI10']:.1f})"


def run_bot():
    now = datetime.now(timezone(timedelta(hours=7)))
    if now.weekday() >= 5:
        return

    t_str = now.strftime("%H:%M")
    df = prep_data()
    if df is None or len(df) < 30:
        send_tg(f"⚠️ <b>[15m V3.4]</b> ({t_str} น.) ดึงข้อมูลกราฟไม่ได้")
        return

    cutoff = df.index[-1] - pd.Timedelta(hours=72)
    s_idx = df.index.get_indexer([cutoff], method="nearest")[0]
    trades, pos, new_sig = [], None, False

    for i in range(s_idx, len(df)):
        r, ts = df.iloc[i], df.index[i]
        cl, hi, lo = float(r["Close"]), float(r["High"]), float(r["Low"])
        atr = float(r["ATR"])

        if pos is not None:
            is_l = pos["type"] == "LONG"
            if is_l:
                hit_sl = (cl <= pos["sl"]) if pos["step"] >= 1 else (lo <= pos["sl"])
                t_end = r["E9"] < r["E21"]
            else:
                hit_sl = (cl >= pos["sl"]) if pos["step"] >= 1 else (hi >= pos["sl"])
                t_end = cl > r["E21"]

            if hit_sl or t_end:
                if hit_sl:
                    out_p = cl if pos["step"] >= 1 else pos["sl"]
                    tag = f"🔒 TrailSL(S{pos['step']})" if pos["step"] >= 1 else "🛑 SL"
                else:
                    out_p = cl
                    tag = "🔄 EMA9x21" if is_l else "🔄 Close>EMA21"
                pnl = (out_p - pos["entry"]) if is_l else (pos["entry"] - out_p)
                trades.append({**pos, "pnl": round(pnl, 2), "tag": tag})
                pos = None
            else:
                if is_l:
                    if pos["step"] == 0 and cl >= pos["entry"] + 1.0 * pos["atr0"]:
                        pos["step"] = 1
                        pos["sl"] = pos["entry"]
                        pos["tp"] = round(pos["entry"] + 3.5 * pos["atr0"], 2)
                    elif pos["step"] >= 1 and cl >= pos["tp"] - 1.0 * atr:
                        pos["step"] += 1
                        pos["tp"] = round(pos["tp"] + 1.5 * atr, 2)
                        pos["sl"] = max(pos["sl"], round(cl - 1.2 * atr, 2))
                else:
                    if pos["step"] == 0 and cl <= pos["entry"] - 1.5 * pos["atr0"]:
                        pos["step"] = 1
                        pos["sl"] = pos["entry"]
                        pos["tp"] = round(pos["entry"] - 4.5 * pos["atr0"], 2)
                    elif pos["step"] >= 1 and cl <= pos["tp"] + 1.0 * atr:
                        pos["step"] += 1
                        pos["tp"] = round(pos["tp"] - 2.0 * atr, 2)
                        pos["sl"] = min(pos["sl"], round(cl + 1.5 * atr, 2))

        if pos is None:
            sig, _ = check_sig(r, ts)
            if sig in ("LONG", "SHORT"):
                is_l = sig == "LONG"
                m = 1 if is_l else -1
                sl_d = (1.4 if is_l else 1.8) * atr
                tp_d = (2.0 if is_l else 2.5) * atr
                lot = max(0.01, round((CAPITAL * RISK_PCT) / (sl_d * 100), 2))
                pos = {
                    "type": sig,
                    "in_t": ts,
                    "entry": cl,
                    "atr0": atr,
                    "sl": round(cl - m * sl_d, 2),
                    "tp": round(cl + m * tp_d, 2),
                    "lot": lot,
                    "step": 0,
                }
                if i == len(df) - 1:
                    new_sig = True

    lr, lts = df.iloc[-1], df.index[-1]
    _, last_rsn = check_sig(lr, lts)
    fut = float(lr["Close"])
    spot = get_spot()
    s_txt = f"{spot:.2f}" if spot else "N/A"
    diff = (spot - fut) if spot else 0.0
    d_txt = f" ({fut - spot:+.2f})" if spot else ""

    lines = []
    if pos is not None:
        s_ent = pos["entry"] + diff if spot else pos["entry"]
        s_sl = pos["sl"] + diff if spot else pos["sl"]
        s_tp = pos["tp"] + diff if spot else pos["tp"]
        if new_sig:
            ic = "🟢" if pos["type"] == "LONG" else "🔴"
            lines.append(f"{ic} <b>SIGNAL {pos['type']} [15m V3.4]</b> ({t_str} น.)")
            lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
            lines.append(f"📌 จุดเข้า (Spot): {s_ent:.2f} | Lot (1%): {pos['lot']:.2f}")
        else:
            pnl_n = (fut - pos["entry"]) if pos["type"] == "LONG" else (pos["entry"] - fut)
            in_s = pos["in_t"].strftime("%d/%m %H:%M")
            lines.append(f"⏳ <b>HOLD {pos['type']} [15m V3.4]</b> ({t_str} น.)")
            lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
            lines.append(f"📌 เข้า ({in_s}): {s_ent:.2f} ({pnl_n:+.2f} จุด)")
        st_txt = f" [ขยายเป้า S{pos['step']}]" if pos["step"] >= 1 else ""
        lines.append(f"🛑 Trail SL: {s_sl:.2f}{st_txt}")
        lines.append(f"🎯 Dynamic TP: {s_tp:.2f}")
    else:
        lines.append(f"⏸️ <b>WAIT [15m V3.4]</b> ({t_str} น.)")
        lines.append(f"💰 Spot: {s_txt} | Fut: {fut:.2f}{d_txt}")
        lines.append(f"📊 1H: {lr['H1']} | ADX: {lr['ADX']:.1f}")
        lines.append(f"📝 สถานะ: {last_rsn}")

    lines.append("━━━━━━━━━━━━━━")
    lines.append("📊 <b>สรุปผลย้อนหลัง 72 ชม.</b>")
    tot = 0.0
    if not trades and pos is None:
        lines.append("• ยังไม่มีรายการเทรดในรอบ 72 ชม.")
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

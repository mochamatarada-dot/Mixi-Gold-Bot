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
    df = yf.download(SYMBOL, period="5d", interval="15m", progress=False)
    df_1h = yf.download(SYMBOL, period="1mo", interval="1h", progress=False)

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    if isinstance(df_1h.columns, pd.MultiIndex):
        df_1h.columns = df_1h.columns.get_level_values(0)

    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC").tz_convert("Asia/Bangkok")
    else:
        df.index = df.index.tz_convert("Asia/Bangkok")

    if df_1h.index.tz is None:
        df_1h.index = df_1h.index.tz_localize("UTC").tz_convert("Asia/Bangkok")
    else:
        df_1h.index = df_1h.index.tz_convert("Asia/Bangkok")

    df_1h["EMA50_1H"] = df_1h["Close"].ewm(span=50, adjust=False).mean()
    df_1h["H1_TREND"] = np.where(df_1h["Close"] > df_1h["EMA50_1H"], "UP", "DOWN")
    h1_series = df_1h["H1_TREND"].shift(1).dropna()

    df = df.sort_index()
    df["H1_TREND_CONFIRMED"] = h1_series.reindex(df.index, method="ffill")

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
        pd.Series(plus_dm, index=df.index).ewm(alpha=1 / 14, adjust=False).mean()
        / df["ATR"]
    )
    minus_di = 100 * (
        pd.Series(minus_dm, index=df.index).ewm(alpha=1 / 14, adjust=False).mean()
        / df["ATR"]
    )
    dx = (abs(plus_di - minus_di) / (plus_di + minus_di)) * 100
    df["ADX"] = dx.ewm(alpha=1 / 14, adjust=False).mean()

    cutoff = datetime.now(timezone(timedelta(hours=7))) - timedelta(hours=48)
    recent_df = df[df.index >= cutoff]

    trades = []
    in_pos = None
    last_closed_time = None

    for i in range(len(recent_df)):
        row = recent_df.iloc[i]
        ts = recent_df.index[i]
        open_p = float(row["Open"])
        price = float(row["Close"])
        h_p, l_p = float(row["High"]), float(row["Low"])
        atr = float(row["ATR"])
        h1_trend = row["H1_TREND_CONFIRMED"]

        if in_pos:
            if in_pos["side"] == "BUY":
                if l_p <= in_pos["sl"]:
                    in_pos["result"] = f"❌ แพ้ (SL) -{in_pos['risk']:.1f} จุด"
                    in_pos["pnl"] = -in_pos["risk"]
                    trades.append(in_pos)
                    in_pos = None
                    last_closed_time = ts
                elif h_p >= in_pos["tp"]:
                    in_pos["result"] = f"✅ ชนะ (TP) +{in_pos['reward']:.1f} จุด"
                    in_pos["pnl"] = in_pos["reward"]
                    trades.append(in_pos)
                    in_pos = None
                    last_closed_time = ts
            elif in_pos["side"] == "SELL":
                if h_p >= in_pos["sl"]:
                    in_pos["result"] = f"❌ แพ้ (SL) -{in_pos['risk']:.1f} จุด"
                    in_pos["pnl"] = -in_pos["risk"]
                    trades.append(in_pos)
                    in_pos = None
                    last_closed_time = ts
                elif l_p <= in_pos["tp"]:
                    in_pos["result"] = f"✅ ชนะ (TP) +{in_pos['reward']:.1f} จุด"
                    in_pos["pnl"] = in_pos["reward"]
                    trades.append(in_pos)
                    in_pos = None
                    last_closed_time = ts
            continue

        hm = ts.hour * 100 + ts.minute
        if not (600 <= hm <= 2359):
            continue

        if last_closed_time and (ts - last_closed_time) < timedelta(minutes=60):
            continue

        uptrend = (row["EMA10"] > row["EMA25"]) and (row["EMA25"] > row["EMA75"]) and (row["EMA75"] > row["EMA200"])
        downtrend = (row["EMA10"] < row["EMA25"]) and (row["EMA25"] < row["EMA75"]) and (row["EMA75"] < row["EMA200"])
        adx = float(row["ADX"])

        bull_candle = price > open_p
        bear_candle = price < open_p

        if uptrend and (h1_trend == "UP") and adx > 22 and (l_p <= row["EMA25"] + 0.2 * atr) and (price > row["EMA25"]) and bull_candle:
            risk, reward = 1.5 * atr, 3.0 * atr
            in_pos = {"time": ts.strftime("%d/%m %H:%M"), "side": "BUY", "entry": price, "sl": price - risk, "tp": price + reward, "risk": risk, "reward": reward}
        elif downtrend and (h1_trend == "DOWN") and adx > 22 and (h_p >= row["EMA25"] - 0.2 * atr) and (price < row["EMA25"]) and bear_candle:
            risk, reward = 1.5 * atr, 3.0 * atr
            in_pos = {"time": ts.strftime("%d/%m %H:%M"), "side": "SELL", "entry": price, "sl": price + risk, "tp": price - reward, "risk": risk, "reward": reward}

    if in_pos:
        in_pos["result"] = "⏳ ยังถือสถานะอยู่ (ยังไม่ชน SL/TP)"
        in_pos["pnl"] = 0.0
        trades.append(in_pos)

    if not trades:
        msg = (
            "📊 <b>สรุปผลย้อนหลัง [15m PB20+] (48 ชม. ล่าสุด)</b>\n"
            "━━━━━━━━━━━━━━\n"
            "🛡️ <b>จำนวนสัญญาณ:</b> 0 ออเดอร์\n"
            "📝 <b>สรุป:</b> ตัวกรองใหม่ (1H EMA50 + สีแท่งเทียน) ตัดสัญญาณหลอกช่วงตลาดสวิงออกทั้งหมด (รักษาทุน 100%)"
        )
    else:
        lines = [f"📊 <b>สรุปผลย้อนหลัง [15m PB20+] (48 ชม. ล่าสุด)</b>\n━━━━━━━━━━━━━━"]
        total_pnl = 0.0
        for idx, t in enumerate(trades, 1):
            total_pnl += t["pnl"]
            lines.append(f"{idx}. <b>{t['side']}</b> ({t['time']}) @ {t['entry']:.2f}\n   ➔ {t['result']}")
        lines.append(f"━━━━━━━━━━━━━━\n💰 <b>ผลรวมสุทธิ:</b> {total_pnl:+.1f} จุด")
        msg = "\n".join(lines)

    send_telegram(msg)
    print(msg)


if __name__ == "__main__":
    run_backtest()

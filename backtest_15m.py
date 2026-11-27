trades = []
    in_pos = None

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
                elif h_p >= in_pos["tp"]:
                    in_pos["result"] = f"✅ ชนะ (TP) +{in_pos['reward']:.1f} จุด"
                    in_pos["pnl"] = in_pos["reward"]
                    trades.append(in_pos)
                    in_pos = None
            elif in_pos["side"] == "SELL":
                if h_p >= in_pos["sl"]:
                    in_pos["result"] = f"❌ แพ้ (SL) -{in_pos['risk']:.1f} จุด"
                    in_pos["pnl"] = -in_pos["risk"]
                    trades.append(in_pos)
                    in_pos = None
                elif l_p <= in_pos["tp"]:
                    in_pos["result"] = f"✅ ชนะ (TP) +{in_pos['reward']:.1f} จุด"
                    in_pos["pnl"] = in_pos["reward"]
                    trades.append(in_pos)
                    in_pos = None
            continue

        hm = ts.hour * 100 + ts.minute
        if not (600 <= hm <= 2359):
            continue

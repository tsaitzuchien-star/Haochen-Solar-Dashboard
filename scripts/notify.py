"""LINE 通知：GitHub Actions 每 30 分鐘執行一次，有狀況或到了固定時間才發訊息 (LINE 官方帳號廣播給所有好友)。

- 異常 (隨時)：逆變器超過 30 分鐘沒回傳、放電中電壓低於 48.5 V (每顆約 3.03 V，快沒電)、白天顯示 100% 卻只有 53.6 V 以下 (BMS 偏高)
- 每天早上 6:00–12:00 (當天第一次執行)：今日發電預測與用電建議、東西兩串比例異常
- 每天晚上 19:00–23:30：預估今晚電池撐不到天亮時才提醒
- 每月 1 日早上：上個月報告
同一種通知在冷卻時間內不重發，每天最多 MAX_PER_DAY 則；發送紀錄存在 data/notify_state.json。

用法：GROWATT_TOKEN=... LINE_TOKEN=... python scripts/notify.py [--test]
"""
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pv_forecast  # noqa: E402
import solar_core as C  # noqa: E402

clean = lambda v: (v or "").strip().strip('"').strip("'").strip() or None
GROWATT_TOKEN = clean(os.environ.get("GROWATT_TOKEN"))
LINE_TOKEN = clean(os.environ.get("LINE_TOKEN"))
# 樹莓派即時資料 (私人 Gist)：用來發現樹莓派當機 / 斷線 (12/14 樹莓派當機半天沒人知道，熱水器保底沒加熱)
GIST_TOKEN = clean(os.environ.get("GIST_TOKEN"))
LIVE_GIST_ID = clean(os.environ.get("LIVE_GIST_ID"))
PI_STALE_MIN = 15
DEVICE_SN = os.environ.get("GROWATT_DEVICE_SN", "KQQ0N6200N")
FLOOR = int(os.environ.get("BATT_FLOOR") or C.DISCHARGE_FLOOR)        # 放電下限 (%)，可在 GitHub 的 Variables 設定 BATT_FLOOR
SITE = "https://haochen-solar-dashboard.streamlit.app/"
STATE = ROOT / "data" / "notify_state.json"
MAX_PER_DAY = 6
COOLDOWN_H = {"pi_down": 3, "offline": 6, "lowv": 6, "calib": 24, "fault": 6, "socv": 6, "socv_red": 2}


def growatt(endpoint, **data):
    r = requests.post(f"https://openapi.growatt.com/v4/new-api/{endpoint}", headers={"token": GROWATT_TOKEN},
                      data={"deviceSn": DEVICE_SN, "deviceType": "sph-s", **data}, timeout=30)
    r.raise_for_status()
    d = r.json()
    if d.get("code") != 0:
        raise RuntimeError(d.get("message"))
    return d["data"]


def line_send(text):
    text = re.sub(r"<[^>]+>", "", text)
    if not LINE_TOKEN:
        print("::error::沒有 LINE_TOKEN：請到 GitHub → Settings → Secrets and variables → Actions 新增 LINE_TOKEN")
        print(text)
        return False
    r = requests.post("https://api.line.me/v2/bot/message/broadcast", timeout=30,
                      headers={"Authorization": f"Bearer {LINE_TOKEN}"},
                      json={"messages": [{"type": "text", "text": text[:4900]}]})
    if r.status_code != 200:
        print(f"::error::LINE 發送失敗 {r.status_code}: {r.text[:200]}")
        return False
    print("已發送：", text.splitlines()[0])
    return True


def yesterday_review(now):
    """昨天回顧 (每日存檔 00:40 寫入)：發電、預測誤差、自給率、省下的電費。"""
    try:
        daily = pd.read_csv(ROOT / "data" / "daily.csv", parse_dates=["date"])
        fc = pd.read_csv(ROOT / "data" / "forecast.csv", parse_dates=["date"])
    except Exception as e:
        print(f"::warning::讀不到存檔：{e}")
        return ""
    y = pd.Timestamp(now.date()) - pd.Timedelta(days=1)
    row = daily[(daily["date"] == y) & (daily["source"] != "plant")]
    if row.empty:
        return ""
    r = row.iloc[0]
    # 電池滿了、家裡用不完被限發的部分也算進「可發電量」，才能跟預測比 (預測的是板子發得出來的量)
    lost = float(r["lost"]) if pd.notna(r.get("lost")) and str(r.get("lost")).strip() != "" else 0.0
    pot = r["pv"] + lost
    p = fc[fc["date"] == y]
    # 誤差以「預測」為基準：實際比預測多 / 少幾 % (以實際為分母時，陰天實際很小會被放大成 100% 以上)
    if len(p) and p.iloc[0]["pv"] > 0:
        d = pot / p.iloc[0]["pv"] - 1
        err = (f"，預測 {p.iloc[0]['pv']:.1f}，" + ("準確" if abs(d) < 0.05 else
               f"實際{'多' if d > 0 else '少'}了 {abs(d) * 100:.0f}%，雲比凌晨預報{'薄' if d > 0 else '厚'}"))
    else:
        err = ""
    if lost >= 0.5:
        txt = (f"\n📊 昨天可發電 {pot:.1f} 度{err}\n"
               f"（實際用到 {r['pv']:.1f} 度，電池滿了、家裡用不完被限發 {lost:.1f} 度）")
    else:
        txt = f"\n📊 昨天發電 {r['pv']:.1f} 度" + (f"（{err[1:]}）" if err else "")
    # 省下的錢：本月至今的累進電費省下金額 ÷ 本月太陽能供應的度數 = 每度省多少，再乘上昨天太陽能供應的度數
    m = daily[(daily["source"] != "plant") & (daily["date"].dt.to_period("M") == y.to_period("M")) & (daily["date"] <= y)]
    own = m["load"].sum() - m["buy"].sum()
    if own > 0 and r["load"] > 0:
        saved = C.monthly_savings(m["load"].sum(), m["buy"].sum(), y.month, len(m), y.days_in_month)[0]
        self_r = (1 - r["buy"] / r["load"]) * 100
        txt += f"\n用電 {r['load']:.1f} 度，自給率 {self_r:.0f}%，省下約 {saved / own * (r['load'] - r['buy']):.0f} 元"
    return txt


def main():
    now = dt.datetime.now(C.TW_TZ)
    today = now.date().isoformat()
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    sent_today = state.get("sent_today", {})
    if sent_today.get("date") != today:
        sent_today = {"date": today, "n": 0}
    msgs = []   # (key, text)

    if "--test" in sys.argv:
        ok = line_send(f"✅ 澔宸小窩太陽能通知設定成功！\n之後有異常、每天早上的發電預測、月報都會傳到這裡。\n{SITE}")
        sys.exit(0 if ok else 1)

    def due(key, hours):
        last = state.get("last", {}).get(key)
        return last is None or now - dt.datetime.fromisoformat(last) >= dt.timedelta(hours=hours)

    # 即時資料：異常偵測
    rt = None
    if GROWATT_TOKEN:
        try:
            rt = growatt("queryLastData")["sph-s"][0]
        except Exception as e:
            print(f"::warning::Growatt 即時資料讀取失敗：{e}")
    f = lambda k: float((rt or {}).get(k) or 0)
    if rt:
        age = (now - dt.datetime.fromtimestamp(rt["calendar"] / 1000, C.TW_TZ)).total_seconds() / 60
        soc, vbat, dis = int(f("soc")), f("vbat"), f("pdischarge1") / 1000
        if age > 30 and due("offline", COOLDOWN_H["offline"]):
            msgs.append(("offline", f"⚠️ 逆變器已經 {age:.0f} 分鐘沒有回傳資料，請檢查逆變器與採集器網路。\n{SITE}"))
        if 0 < vbat < 48.5 and dis > 0.05 and due("lowv", COOLDOWN_H["lowv"]):
            msgs.append(("lowv", f"🔴 電池電壓 {vbat:.1f} V（顯示 {soc}%），每顆約 {vbat / 16:.2f} V，電池其實快沒電了。"
                                 f"建議把放電下限調高到 {soc}% 左右，讓台電接手。"))
        # 故障 / 警告碼：出現新的代碼立刻推播 (同一組代碼 6 小時內不重發)，恢復正常時也通知一次
        faults = C.fault_codes(rt)
        sig = ",".join(f"{k}={v}" for k, _, v in faults)
        if faults and (sig != state.get("fault_sig") or due("fault", COOLDOWN_H["fault"])):
            msgs.append(("fault", "🚨 逆變器回報異常：" + "、".join(f"{n} = {v}" for _, n, v in faults)
                                  + f"\n請打開 ShinePhone App 查看代碼說明，必要時聯絡安裝商。\n{SITE}"))
        elif not faults and state.get("fault_sig"):
            msgs.append(("fault_clear", "✅ 逆變器的故障 / 警告碼已經恢復正常。"))
        state["fault_sig"] = sig
        # SOC 與電壓落差 (BMS 偏高)：顯示 30% 但電壓已掉到 50 V 這類情況，馬上推播並說明怎麼處理
        sv = C.soc_voltage_check(soc, vbat, dis, f("pcharge1") / 1000)
        if sv and due("socv", COOLDOWN_H["socv_red" if sv["level"] == "red" else "socv"]):
            msgs.append(("socv", f"{'🔴' if sv['level'] == 'red' else '🟠'} SOC 與電壓有落差\n{sv['msg']}。\n👉 {sv['action']}。\n{SITE}"))
        # 充滿後休息時每顆會回落到 3.38~3.40 V (54 V 上下) 屬正常；只有白天、有太陽能、電壓卻低於 53.6 V 才是 BMS 偏高
        if (soc >= 99 and 0 < vbat < 53.6 and dis < 0.1 and f("pcharge1") < 500 and 9 <= now.hour < 15
                and due("calib", COOLDOWN_H["calib"])):
            msgs.append(("calib", f"🔧 電池顯示 {soc}%、逆變器停止充電，但電壓只有 {vbat:.1f} V（每顆 {vbat / 16:.2f} V，充滿應有 3.40 V 以上），"
                                  "BMS 電量可能偏高（假滿）。樹莓派會在條件持續 10 分鐘後自動用藍牙校正，並另外通知結果。"))

    # 樹莓派還活著嗎：讀它上傳到 Gist 的最後時間
    if GIST_TOKEN and LIVE_GIST_ID:
        try:
            r = requests.get(f"https://api.github.com/gists/{LIVE_GIST_ID}", timeout=15,
                             headers={"Authorization": f"Bearer {GIST_TOKEN}", "Accept": "application/vnd.github+json"})
            r.raise_for_status()
            fj = r.json()["files"]["solar_live.json"]
            content = fj["content"] if not fj.get("truncated") else requests.get(fj["raw_url"], timeout=15).text
            pi_t = dt.datetime.fromisoformat(json.loads(content)["time"])
            pi_age = (now - pi_t).total_seconds() / 60
            print(f"樹莓派最後上傳 {pi_t:%m/%d %H:%M}（{pi_age:.0f} 分鐘前）")
            if pi_age > PI_STALE_MIN:
                net = rt is not None and age > 30      # 逆變器雲端也斷了 → 多半是家裡網路
                if due("pi_down", COOLDOWN_H["pi_down"]):
                    msgs.append(("pi_down", f"🍓 樹莓派已經 {pi_age:.0f} 分鐘沒有上傳資料（最後 {pi_t:%m/%d %H:%M}）。"
                                 + ("逆變器雲端也同時斷線，多半是家裡網路 (4G 路由器) 斷了，請重開路由器。"
                                    if net else "家裡網路看起來正常，可能是樹莓派當機或斷電。")
                                 + "\n這段時間熱水器、機房冷氣的自動控制與電池校正都會暫停。\n"
                                   "檢查方法：SSH 進樹莓派執行 journalctl -u solar-logger -n 20\n" + SITE))
                state["pi_down_active"] = True
            elif state.get("pi_down_active"):
                msgs.append(("pi_up", f"✅ 樹莓派恢復上傳資料了（{pi_t:%H:%M}），自動控制已恢復。"))
                state["pi_down_active"] = False
        except Exception as e:                          # noqa: BLE001  讀不到 Gist 不影響其他通知
            print(f"::warning::讀不到樹莓派即時資料：{e}")

    # 預報 (早上、晚上才需要)
    # GitHub 的排程常常延遲好幾小時，時段放寬：當天第一次在時段內執行就發
    morning = dt.time(6, 0) <= now.time() < dt.time(12, 0) and state.get("morning") != today
    evening = dt.time(19, 0) <= now.time() < dt.time(23, 30) and state.get("evening") != today
    hourly, days = (pv_forecast.forecast(soc7={now.date(): f("soc")} if rt else {})
                    if morning or evening else (None, None))
    day_load = sum(pv_forecast.LOAD_PROFILE.values())

    if morning:
        s = days.get(now.date())
        if s:
            full = s.get("full_at")
            batt = (f"電池目前 {f('soc'):.0f}%" + ("" if f("soc") >= 98
                    else f"，預估 {full:%H:%M} 充滿" if full is not None and full.hour >= 7
                    else f"，白天最高約 {s['peak_soc']:.0f}%")) if rt else ""
            lines = [f"☀️ 早安！今天預估發電約 {s['pv']:.0f} 度（西 {s['PV1']:.0f}／東 {s['PV3']:.0f}）",
                     batt, C.day_advice(s, "今天", day_load), yesterday_review(now)]
            try:
                daily = pd.read_csv(ROOT / "data" / "daily.csv", parse_dates=["date"])
                fc = pd.read_csv(ROOT / "data" / "forecast.csv", parse_dates=["date"])
                al = C.string_ratio_alerts(daily[daily["source"] != "plant"], fc)
                al = al[al["date"] >= daily["date"].max() - pd.Timedelta(days=1)]
                if len(al) >= 2:
                    lines.append("🩺 最近兩天東西兩串發電比例跟預測差超過 15%，可能有遮蔭、髒污或接頭鬆脫。")
                pa = C.panel_alerts(daily)
                if pa:
                    lines.append(f"🔬 {pa}。")
                vmax = pd.to_numeric(daily["vmax"], errors="coerce").tail(2).max() if "vmax" in daily else float("nan")
                if vmax >= C.INV_MAX_DC_V - 20:
                    lines.append(f"⚡ 昨天 PV 最高電壓 {vmax:.0f} V，接近逆變器上限 {C.INV_MAX_DC_V} V（冬天清晨低溫時開路電壓會升高）。")
            except Exception as e:
                print(f"::warning::兩串比例檢查失敗：{e}")
            msgs.append(("morning", "\n".join(x for x in lines if x)))

    if evening and rt:
        out = C.battery_outlook(pd.Timestamp(now.replace(tzinfo=None)), f("soc"), FLOOR, hourly)
        if out["empty_at"] is not None:
            msgs.append(("evening", f"🌙 今晚電池預計 {out['empty_at']:%H:%M} 降到放電下限 {FLOOR}%，"
                                    f"之後到天亮約需台電供應 {out['grid_kwh']:.1f} 度（台電會自動接手，不用處理）。"))
        else:
            state["evening"] = today   # 撐得到就不發訊息，今天不再檢查

    # 月報：每月 1 日早上
    if now.day == 1 and now.hour >= 8 and state.get("monthly") != now.strftime("%Y-%m"):
        try:
            daily = pd.read_csv(ROOT / "data" / "daily.csv", parse_dates=["date"])
            prev = (now.replace(day=1) - dt.timedelta(days=1))
            m = daily[(daily["source"] != "plant") & (daily["date"].dt.year == prev.year) & (daily["date"].dt.month == prev.month)]
            if len(m):
                saved = C.monthly_savings(m["load"].sum(), m["buy"].sum(), prev.month, len(m), prev.day)[0]
                normal = C.CLIMATE_DAILY[prev.month]
                avg = m["pv"].mean()
                self_r = (1 - m["buy"].sum() / m["load"].sum()) * 100
                msgs.append(("monthly", f"📋 {prev.month} 月報告\n發電 {m['pv'].sum():,.0f} 度（平均每天 {avg:.1f} 度，"
                                        f"比正常年{'好' if avg >= normal else '少'} {abs(avg / normal - 1) * 100:.0f}%）\n"
                                        f"用電 {m['load'].sum():,.0f} 度，自給率 {self_r:.0f}%\n省下電費約 {saved:,.0f} 元\n{SITE}"))
        except Exception as e:
            print(f"::warning::月報失敗：{e}")

    for key, text in msgs:
        if sent_today["n"] >= MAX_PER_DAY and not key.startswith(("fault", "socv", "lowv", "pi_")):   # 安全相關通知不受每日上限限制
            print(f"今天已發 {MAX_PER_DAY} 則，略過：{key}")
            continue
        if line_send(text):
            sent_today["n"] += 1
            state.setdefault("last", {})[key] = now.isoformat(timespec="minutes")
            if key in ("morning", "evening"):
                state[key] = today
            if key == "monthly":
                state["monthly"] = now.strftime("%Y-%m")
    if not msgs:
        print("沒有需要通知的事")
    state["sent_today"] = sent_today
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    if not LINE_TOKEN:
        sys.exit(1)


if __name__ == "__main__":
    main()

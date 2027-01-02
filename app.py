import hashlib
import hmac
import importlib
import io
import json
import math
import os
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
import streamlit.components.v1 as components
from streamlit_autorefresh import st_autorefresh

import power_flow
import pv_forecast
import battery_page
import home_map
import home_overview
import house_3d
import smart_home
import solar_core

# Streamlit Cloud 更新程式後只會重跑 app.py，已載入的模組可能還是舊版 (曾因此讀不到新欄位而 KeyError)；
# 每次重跑都重新載入這幾個小模組，確保 app.py 與它們同版
importlib.reload(power_flow)
importlib.reload(pv_forecast)
importlib.reload(solar_core)
importlib.reload(battery_page)
importlib.reload(smart_home)
importlib.reload(home_map)
importlib.reload(house_3d)
importlib.reload(home_overview)
power_flow_html = power_flow.power_flow_html
from solar_core import (CAPACITY_KWP, TW_TZ, analyze_curve, grid_buy_kw, rows_to_curve,  # noqa: E402
                        soc_jumps, solar_charge_kw, solar_surplus, sun_shape)

# ==========================================
# 1. 頁面設定與樣式
#    全站顏色語意固定：綠=太陽能、橘=用電、紫=電池、藍=台電
# ==========================================
st.set_page_config(page_title="澔宸小窩 - 智慧能源", layout="wide", initial_sidebar_state="collapsed")
# 有樹莓派即時資料時每分鐘刷新，否則 5 分鐘 (官方資料約每 5 分鐘更新一次)
def _has_live():
    try:
        return bool(os.environ.get("LIVE_GIST_ID") or st.secrets.get("LIVE_GIST_ID"))
    except Exception:
        return False


st_autorefresh(interval=60000 if _has_live() else 300000, key="datarefresh")

C_PV, C_LOAD, C_BAT, C_GRID = "#10B981", "#F97316", "#A78BFA", "#38BDF8"
# 人字屋頂、正面朝東：2026/10 起改為東西兩坡各 12 片一串 (PV1 = 西坡、PV3 = 東坡，PV2 停用)
# (逆變器輸入編號, 名稱, 說明, 顏色)；顏色與 3D 屋頂外框一致
DISCHARGE_FLOOR = solar_core.DISCHARGE_FLOOR   # 逆變器設定的電池放電下限 (SOC %)
BAT_KWH = solar_core.BATT_KWH_PER_PCT * 100   # 4 組 x 323 Ah x 51.2 V ≈ 66 kWh
STRINGS = [(1, "PV1", "西坡 12 片 · 下午較強", "#3B82F6"), (3, "PV3", "東坡 12 片 · 上午較強", "#F59E0B")]

st.markdown("""
<style>
#MainMenu {visibility: hidden;}
footer {visibility: hidden;}
header[data-testid="stHeader"] {background: transparent;}
.stApp {background-color: #0F172A; font-family: 'Segoe UI', Roboto, 'Noto Sans TC', sans-serif;}
.block-container {padding-top: 2.2rem; max-width: 1400px;}
.card {background:#1E293B; border:1px solid #334155; border-radius:12px; padding:14px 16px;}
.kpi-label {color:#94A3B8; font-size:13px;}
.kpi-value {color:#F8FAFC; font-size:28px; font-weight:700; line-height:1.25;}
.kpi-unit {color:#64748B; font-size:13px; font-weight:400; margin-left:3px;}
.kpi-sub {color:#64748B; font-size:12px; margin-top:2px;}
.section-title {color:#E2E8F0; font-size:17px; font-weight:700; margin:22px 0 10px;}
.chip {display:inline-block; padding:2px 10px; border-radius:999px; font-size:12px; font-weight:600;}
.grid2 {display:grid; grid-template-columns:1fr 1fr; gap:10px;}
.grid3 {display:grid; grid-template-columns:repeat(3, 1fr); gap:10px;}
@media (max-width: 640px) {.grid3 {grid-template-columns:1fr;}}
[data-testid="stExpander"] summary, [data-testid="stExpander"] summary p {color:#CBD5E1 !important;}
[data-testid="stRadio"] label p {color:#CBD5E1 !important;}
[data-testid="stNumberInput"] label p {color:#CBD5E1 !important;}
[data-testid="stNumberInput"] [data-testid="stTooltipIcon"] svg, [data-testid="stNumberInput"] label svg {color:#CBD5E1 !important; stroke:#CBD5E1 !important;}
[data-testid="stNumberInput"] input {background:#1E293B !important; color:#F8FAFC !important; -webkit-text-fill-color:#F8FAFC !important;}
[data-testid="stNumberInput"] div[data-baseweb="input"] {background:#1E293B !important; border-color:#334155 !important;}
[data-testid="stNumberInput"] button {background:#1E293B !important; color:#F8FAFC !important;}
[data-testid="stNumberInput"] button svg {fill:#F8FAFC !important;}
.stTabs [data-baseweb="tab-list"] {gap: 6px;}
/* 分頁 (Streamlit 1.66 的 stTab)：黑底白字，選到的分頁白色粗體 + 白色底線 */
[data-testid="stTab"] {color:#CBD5E1 !important;}
[data-testid="stTab"] p {color:#CBD5E1 !important; font-size:16px !important;}
[data-testid="stTab"][aria-selected="true"] {color:#FFFFFF !important; border-bottom-color:#FFFFFF !important;}
[data-testid="stTab"][aria-selected="true"] p {color:#FFFFFF !important; font-weight:700 !important;}
[data-testid="stTabs"] .react-aria-SelectionIndicator {background-color:#FFFFFF !important; height:3px !important;}
</style>
""", unsafe_allow_html=True)


# ==========================================
# 2. Growatt 官方 OpenAPI (Token 驗證)
#    Token 請放在 Streamlit secrets 或環境變數 GROWATT_TOKEN，切勿寫進程式碼
# ==========================================
def get_secret(key, default=None):
    try:
        return st.secrets[key]
    except Exception:
        return os.environ.get(key, default)


TOKEN = get_secret("GROWATT_TOKEN")
DEVICE_SN = get_secret("GROWATT_DEVICE_SN", "KQQ0N6200N")
API_BASE = "https://openapi.growatt.com/"
DEVICE_TYPE = "sph-s"

# 溫度判定門檻 (一般參考值，可依原廠規格調整)
INV_TEMP_LEVELS = [(60, "正常", "#2DD4BF"), (70, "偏高", "#F59E0B"), (math.inf, "過高", "#EF4444")]
BAT_TEMP_LEVELS = [(10, "低溫", "#60A5FA"), (35, "正常", "#2DD4BF"), (45, "偏高", "#F59E0B"), (math.inf, "過高", "#EF4444")]

if not TOKEN:
    st.error("⚠️ 尚未設定 GROWATT_TOKEN。請在 Streamlit Cloud → App settings → Secrets 加入：GROWATT_TOKEN = \"你的Token\"")
    st.stop()


def api_v4(endpoint, **data):
    r = requests.post(API_BASE + "v4/new-api/" + endpoint, headers={"token": TOKEN}, data=data, timeout=30)
    r.raise_for_status()
    res = r.json()
    if res.get("code") != 0:
        raise RuntimeError(f"{endpoint}: {res.get('message')}")
    return res["data"]


@st.cache_data(ttl=300)
def fetch_realtime():
    rows = api_v4("queryLastData", deviceSn=DEVICE_SN, deviceType=DEVICE_TYPE)[DEVICE_TYPE]
    if not rows:
        raise RuntimeError("查無即時資料")
    return rows[0]



@st.cache_data(ttl=600)
def fetch_day_curve(day):
    return rows_to_curve(api_v4("queryHistoricalData", deviceSn=DEVICE_SN, deviceType=DEVICE_TYPE, date=day)["datas"] or [])



@st.cache_resource
def last_good():
    # 跨使用者共用的「最後一次成功資料」，API 限流 (FREQUENTLY_ACCESS) 時改顯示這份
    return {}


RETRY_COOLDOWN = timedelta(minutes=5)


def with_fallback(key, fn, *args):
    # 失敗後冷卻 5 分鐘再重試，避免每次刷新都打 API 而讓限流一直無法解除
    store = last_good()
    failed_at = store.get(f"{key}:failed_at")
    if failed_at and datetime.now(TW_TZ) - failed_at < RETRY_COOLDOWN:
        if key in store:
            return store[key]
        raise RuntimeError(store[f"{key}:error"])
    try:
        store[key] = fn(*args)
        store.pop(f"{key}:failed_at", None)
    except Exception as e:
        store[f"{key}:failed_at"], store[f"{key}:error"] = datetime.now(TW_TZ), str(e)
        if key not in store:
            raise
        st.toast("Growatt 暫時限流，顯示上一次資料", icon="⏳")
    return store[key]


ARCHIVE_RAW = "https://raw.githubusercontent.com/tsaitzuchien-star/Haochen-Solar-Dashboard/main/data/"


@st.cache_data(ttl=3600)
def load_archive():
    """每日存檔 (GitHub Actions 每天更新)：優先讀 GitHub 上最新的，讀不到用部署時的檔案。"""
    out = []
    for name in ("daily.csv", "forecast.csv"):
        try:
            r = requests.get(ARCHIVE_RAW + name, timeout=10)
            r.raise_for_status()
            df = pd.read_csv(io.StringIO(r.text))
        except Exception:
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", name)
            df = pd.read_csv(path) if os.path.exists(path) else pd.DataFrame(columns=["date"])
        df["date"] = pd.to_datetime(df["date"])
        out.append(df)
    return out


def api_error_text(e):
    if "FREQUENTLY_ACCESS" in str(e):
        return "Growatt 查詢次數暫時達到上限，約 5 分鐘後會自動恢復"
    if "TOKEN_IS_INVALID" in str(e):
        return "Token 無效，請到 Streamlit → Settings → Secrets 更新 GROWATT_TOKEN"
    return f"資料讀取失敗: {e}"



def temp_level(value, levels):
    for limit, label, color in levels:
        if value < limit:
            return label, color
    return levels[-1][1], levels[-1][2]


def sparkline_svg(values, color, w=240, h=42):
    v = [x for x in values if x > 0]
    if len(v) < 2:
        return ""
    lo, hi = min(v), max(v)
    span = max(hi - lo, 1.0)
    pts = " ".join(f"{i * w / (len(v) - 1):.1f},{h - 4 - (x - lo) / span * (h - 8):.1f}" for i, x in enumerate(v))
    return (f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" style="width:100%;height:{h}px;display:block;">'
            f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/></svg>')


# ==========================================
# 4. 取得資料
# ==========================================
def _fetch_live(gist_id, token):
    """樹莓派每 15 秒上傳到私人 Gist 的即時資料；讀不到回傳 None。"""
    try:
        r = requests.get(f"https://api.github.com/gists/{gist_id}", timeout=10,
                         headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        r.raise_for_status()
        f = r.json()["files"]["solar_live.json"]
        content = f["content"] if not f.get("truncated") else requests.get(f["raw_url"], timeout=10).text
        return json.loads(content)
    except Exception:
        return None


@st.cache_data(ttl=60, show_spinner=False)
def load_live_bms(gist_id, token):
    return _fetch_live(gist_id, token)


def merge_live_inverter(rec, live):
    """樹莓派 3 分鐘內的逆變器即時讀數蓋過原廠雲端 (5 分鐘才更新) 的即時欄位；今日累計等計數仍用雲端。"""
    inv = (live or {}).get("inverter")
    if not inv:
        return rec, False
    t = datetime.fromisoformat(live["time"])
    if (datetime.now(TW_TZ) - t).total_seconds() > 180:
        return rec, False
    r = dict(rec)
    r.update({
        "calendar": t.timestamp() * 1000, "ppv": inv["pv_w"],
        "ppv1": inv["pv1"]["w"], "vpv1": inv["pv1"]["v"], "ipv1": inv["pv1"]["a"],
        "ppv3": inv["pv3"]["w"], "vpv3": inv["pv3"]["v"], "ipv3": inv["pv3"]["a"],
        "plocalLoadTotal": inv["out_w"], "upsPac1": inv["load_l1_w"], "upsPac2": inv["load_l2_w"],
        "pacToUserTotal": max(inv["buy_w"], 0), "pacToGridTotal": max(inv["sell_w"], 0),
        "pdischarge1": max(inv["dis_w"], 0), "pcharge1": 0,      # 充電功率由「太陽能 − 送進家裡 − 賣電」推算
        "soc": inv["soc"], "vbat": inv["vbat"], "temp1": inv["inv_t"], "temp2": inv["ipm_t"],
        "bmsBatteryTemp": inv["bat_t"], "fac": inv["fac"], "vac1": inv["vac1"], "vac2": inv["vac2"],
    })
    return r, True


_live_gid, _live_tok = get_secret("LIVE_GIST_ID"), get_secret("GIST_TOKEN")
live = load_live_bms(_live_gid, _live_tok) if _live_gid and _live_tok else None
# 放電下限由樹莓派自動調整：有讀到逆變器的實際設定就用實際的 (時間段 1–3 取最高)
_tou = ((live or {}).get("tou") or {}).get("soc")
if _tou and all(16 <= v <= 100 for v in _tou[:3]):
    DISCHARGE_FLOOR = max(_tou[:3])
battery_page.FLOOR = DISCHARGE_FLOOR
try:
    s = with_fallback("realtime", fetch_realtime)
except Exception as e:
    s = None
    if not (live and live.get("inverter")):
        st.error(f"⚠️ {api_error_text(e)}")
        st.stop()
# 樹莓派有即時資料時優先用 (每分鐘更新)；雲端讀不到時也能顯示
s, live_inv = merge_live_inverter(s or {}, live)

now_tw = datetime.now(TW_TZ)
curve_error = None
try:
    curve = with_fallback(f"curve-{now_tw:%Y-%m-%d}", fetch_day_curve, now_tw.strftime("%Y-%m-%d"))
except Exception as e:
    curve, curve_error = pd.DataFrame(), e
ana = analyze_curve(curve)


def _today_kwh(col):
    """今天 5 分鐘資料積分 (kWh)；沒有資料時回傳 None。"""
    if curve.empty or col not in curve:
        return None
    hrs = curve["time"].diff().dt.total_seconds().div(3600).clip(upper=0.25).fillna(5 / 60)
    return float((curve[col] * hrs).sum())

f = lambda k: float(s.get(k) or 0)
last_update = datetime.fromtimestamp(s["calendar"] / 1000, TW_TZ)
age_min = max(int((now_tw - last_update).total_seconds() // 60), 0)
stale = age_min > 20
pv_kw, load_kw = f("ppv") / 1000, f("plocalLoadTotal") / 1000
p_charge, p_discharge = f("pcharge1") / 1000, f("pdischarge1") / 1000
p_buy = grid_buy_kw(f("pacToUserTotal"), f("plocalLoadTotal"), f("ppv"), f("pdischarge1"), f("pcharge1"))
# 台電供電：用今日購電累計每跳一格的間隔推算，並補進家中負載 (逆變器輸出不含台電直接供給的電)
if not curve.empty and "eto_user" in curve:
    now_naive = last_update.replace(tzinfo=None)
    hist = curve[curve["time"] < now_naive]
    rate = solar_core.grid_now_kw(list(hist["time"]) + [now_naive], list(hist["eto_user"]) + [f("etoUserToday")], now_naive,
                                  f("plocalLoadTotal"), f("ppv"), f("pdischarge1"),
                                  solar_charge_kw(p_charge, p_discharge, pv_kw, f("plocalLoadTotal") / 1000, f("pacToGridTotal") / 1000) * 1000)
    if solar_surplus(f("ppv"), f("pcharge1")):   # 太陽能正在幫電池充電：電有剩，台電一定已停止供電 (累計量要等跳格才會反應)
        rate = 0.0
    if rate > p_buy:
        load_kw += rate - p_buy
        p_buy = rate
p_sell = f("pacToGridTotal") / 1000
p_charge = solar_charge_kw(p_charge, p_discharge, pv_kw, f("plocalLoadTotal") / 1000, p_sell)
p_discharge = solar_core.battery_discharge_kw(p_discharge, pv_kw, f("plocalLoadTotal") / 1000)
soc = int(f("soc"))
inv_temp = f("temp1") or f("invTemp")
bat_temp = f("bmsBatteryTemp")
str_kw = [(f(f"ppv{n}") or f(f"vpv{n}") * f(f"ipv{n}")) / 1000 for n, *_ in STRINGS]
# PV 電流：沒在發電 (電壓低於 50 V) 時，電流感測器有固定 0.2~0.3 A 的零點偏移，不是真的有電流，顯示為 0
ipv = lambda n: f(f"ipv{n}") if f(f"vpv{n}") >= 50 else 0.0
str_today = [f(f"epv{n}Today") for n, *_ in STRINGS]
# 電池滿了、逆變器把太陽能壓低到「剛好夠家裡用」：組串電壓會被推高到 420–440 V (正常追蹤最大功率時約 340–370 V)，
# 電池也只剩很小的涓流充電；用電壓判斷比只看充電功率可靠 (11/15 涓流 0.13 kW 時舊條件判斷失敗，3D 誤顯示多雲)
_v_high = max((f(f"vpv{n}") for n, *_ in STRINGS), default=0) >= 400
is_limited = (pv_kw > 0.05 and soc >= 95 and p_sell < 0.05 and 8 <= last_update.hour < 16
              and (p_charge < 0.1 or (_v_high and p_charge < 0.6)))

# ==========================================
# 5. 頂部狀態列
# ==========================================
if age_min < 1:
    age_text = "剛剛更新"
elif age_min < 60:
    age_text = f"{age_min} 分鐘前更新"
else:
    age_text = f"{age_min // 60} 小時 {age_min % 60} 分鐘前更新"
if live_inv:
    age_text += "・樹莓派即時"
dot_color, dot_text = ("#F59E0B", "資料延遲") if stale else ("#22C55E", "正常")

# 狀態標籤放在標題同一行、資料時間放在副標題下方，手機上也不會錯位
_ry, _rm, _rd, run_days = solar_core.runtime(now_tw.date())
run_txt = (f"{_ry} 年 " if _ry else "") + f"{_rm} 個月 {_rd} 天"

st.markdown(f"""<div style="padding-bottom:12px; border-bottom:1px solid #334155; margin-bottom:16px;">
  <div style="display:flex; align-items:center; gap:12px; flex-wrap:wrap;">
    <span style="color:#F8FAFC; font-size:26px; font-weight:800;">澔宸小窩</span>
    <span class="chip" style="background:{dot_color}22; color:{dot_color};">● {dot_text}</span>
  </div>
  <div style="color:#64748B; font-size:12px; letter-spacing:1px; margin-top:2px;">SPH 10000TL-HU · {CAPACITY_KWP} kWp · 南投 · ⏱️ 已運轉 {run_txt}</div>
  <div style="color:#94A3B8; font-size:12px; margin-top:6px; font-family:monospace;">
    資料 {last_update:%m/%d %H:%M}（{age_text}）· 網頁 {now_tw:%H:%M:%S}</div>
</div>""", unsafe_allow_html=True)

# ==========================================
# 6. 一句話狀態 + 用電建議
# ==========================================
if stale:
    status = f"⚠️ 已經 {age_text.replace('更新', '')}沒有收到新資料，請檢查採集器網路"
elif is_limited:
    status = "☀️ 電池已充滿，太陽能正被限制輸出 — 現在用電等於免費"
elif pv_kw > 0.05 and p_buy > 0.05:
    status = f"☀️ 太陽能 {pv_kw:.1f} kW 不夠用，台電即時補上 {p_buy:.1f} kW"
elif pv_kw > 0.05 and p_charge > 0.05:
    status = f"☀️ 太陽能供電中，同時為電池充電 {p_charge:.1f} kW（電量 {soc}%）"
elif pv_kw > 0.05 and p_discharge > 0.05:
    status = f"☀️ 太陽能 {pv_kw:.1f} kW + 電池 {p_discharge:.1f} kW 一起供電（剩 {soc}%）"
elif pv_kw > 0.05:
    status = f"☀️ 太陽能供電中（{pv_kw:.1f} kW）"
elif p_buy > 0.05 and p_buy >= p_discharge:
    status = f"🪫 電池剩 {soc}%，改由台電即時供電 {p_buy:.1f} kW"
elif p_discharge > 0.05:
    status = f"🔋 電池供電中，剩餘 {soc}%，正在提供 {p_discharge:.1f} kW"
elif p_buy > 0.05:
    status = f"🔌 台電即時供電中（{p_buy:.1f} kW）"
elif soc < 95:   # 沒太陽能、電池也沒放電：家裡的電只可能來自台電 (購電累計還沒跳格，暫時算不出 kW)
    status = f"🪫 電池暫停放電（剩 {soc}%），家中用電由台電供應"
else:
    status = "💤 系統待機中"

@st.cache_data(ttl=50, show_spinner=False)
def load_live_fast(gist_id, token):
    return _fetch_live(gist_id, token)


@st.fragment(run_every=60)
def live_strip():
    """樹莓派即時區塊：只有這一塊每分鐘自己更新 (整頁仍是每分鐘)，數字跟電池卡片同樣的修正方式。"""
    lv = load_live_fast(_live_gid, _live_tok) if _live_gid and _live_tok else None
    inv = (lv or {}).get("inverter")
    if not inv:
        return
    t = datetime.fromisoformat(lv["time"])
    age = (datetime.now(TW_TZ) - t).total_seconds()
    if age > 180:
        return
    pv, out, sell, buy = inv["pv_w"] / 1000, inv["out_w"] / 1000, max(inv["sell_w"], 0) / 1000, max(inv["buy_w"], 0) / 1000
    dis = solar_core.battery_discharge_kw(max(inv["dis_w"], 0) / 1000, pv, out)
    chg = solar_core.solar_charge_kw(0.0, dis, pv, out, sell)
    if not curve.empty and "eto_user" in curve:   # 逆變器量不到台電直供 (buy_w 恆為 0)，跟標題用同一個推算
        tn = t.astimezone(TW_TZ).replace(tzinfo=None)
        h = curve[curve["time"] < tn]
        buy = max(buy, solar_core.grid_now_kw(list(h["time"]) + [tn], list(h["eto_user"]) + [f("etoUserToday")], tn,
                                              inv["out_w"], inv["pv_w"], max(inv["dis_w"], 0), chg * 1000))
    packs = lv.get("packs") or []
    soc_v = (sum(p["remain_ah"] / p["full_ah"] for p in packs if p.get("full_ah")) / len(packs) * 100) if packs else inv["soc"]
    bat_txt, bat_c = ((f"充 {chg:.2f}", "#34D399") if chg > 0.05 else (f"放 {dis:.2f}", "#60A5FA") if dis > 0.05 else ("待機", "#94A3B8"))
    cells = [("☀️ 太陽能", f"{pv:.2f}", "kW", "#FBBF24", f"西 {inv['pv1']['w'] / 1000:.2f} · 東 {inv['pv3']['w'] / 1000:.2f}"),
             ("🏠 家裡用電", f"{out + buy:.2f}", "kW", "#F97316", f"L1 {inv['load_l1_w'] / 1000:.2f} · L2 {inv['load_l2_w'] / 1000:.2f}"),
             ("🔋 電池", bat_txt, "kW", bat_c, f"{soc_v:.0f}% · {inv['vbat']:.1f} V"),
             ("⚡ 台電", f"{buy:.2f}", "kW", "#38BDF8", "賣電 " + f"{sell:.2f}" if sell > 0.01 else "沒有買賣電" if buy < 0.01 else "買電中")]
    st.markdown(
        '<div style="display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:8px; margin:-4px 0 6px;">'
        + "".join(f'<div style="background:#1E293B; border:1px solid #334155; border-radius:12px; padding:8px 12px;">'
                  f'<div style="color:#94A3B8; font-size:12px;">{a}</div>'
                  f'<div style="color:{c}; font-size:22px; font-weight:800;">{b}<span style="font-size:12px; color:#94A3B8; margin-left:3px;">{u}</span></div>'
                  f'<div style="color:#64748B; font-size:11px;">{d}</div></div>' for a, b, u, c, d in cells)
        + f'</div><div style="color:#64748B; font-size:11px; margin-bottom:10px;">🔴 即時 · 樹莓派 {t:%H:%M:%S}（{age:.0f} 秒前）· 這一塊每分鐘自動更新</div>',
        unsafe_allow_html=True)


live_strip()

st.markdown(f'<div style="color:#F1F5F9; font-size:19px; font-weight:600; margin:2px 0 12px;">{status}</div>',
            unsafe_allow_html=True)

# 電池低電壓提醒：48.5 V ≈ 每顆 3.03 V，已經接近沒電 (不論當時顯示幾 %)；BMS 在每顆 2.90 V (46.4 V) 把電量校正成 0%，
# 2.80 V (44.8 V) 斷電保護。所以接近時提醒提高放電下限 (SOC) 讓台電接手
vbat = f("vbat")
# 只在電池「還在放電」時提醒：電池已停止放電 (台電接手或待機) 就沒有要調整的東西，上面的狀態句已說明
if 0 < vbat < 49 and not stale and p_discharge > 0.05:
    red = vbat < 48.5
    c = "#EF4444" if red else "#F59E0B"
    if vbat < 48:
        msg = f"電池電壓 {vbat:.1f} V，電池其實快沒電了（顯示的 {soc}% 偏高），樹莓派會自動調高放電下限；10 分鐘後還在放電，請到面板把時間段 1–3 調到 {soc}% 以上，避免跌到 44.8 V 斷電保護"
    elif red:
        msg = f"電池電壓 {vbat:.1f} V（每顆約 {vbat / 16:.2f} V），已接近沒電，樹莓派會自動調高放電下限；15 分鐘後還在放電，請到面板調到 {soc}% 附近"
    else:
        msg = f"電池電壓 {vbat:.1f} V 偏低（顯示 {soc}%，實際可能更少），樹莓派會視電壓自動調高放電下限"
    st.markdown(f'<div style="background:{c}1F; border:1px solid {c}; color:{c}; border-radius:10px; padding:10px 14px; '
                f'font-size:15px; font-weight:600; margin:-4px 0 12px;">{"🔴" if red else "🟡"} {msg}</div>', unsafe_allow_html=True)

# SOC 與電壓落差：顯示的電量明顯高於電壓對得上的電量 (BMS 偏高)，在首頁最上面提醒並說明怎麼處理
# 樹莓派資料 15 分鐘內有效時帶入目前的放電下限與自動控制狀態，說明才會跟實際一致；樹莓派已經在處理就用灰色說明，不當警告
_ta, _tou_soc = {}, []
try:
    if live and (datetime.now(TW_TZ) - datetime.fromisoformat(live["time"])).total_seconds() < 900:
        _ta, _tou_soc = live.get("tou_auto") or {}, (live.get("tou") or {}).get("soc") or []
except (KeyError, TypeError, ValueError):
    pass
_sv = (solar_core.soc_voltage_check(soc, vbat, p_discharge, p_charge, max(_tou_soc[:3]) if _tou_soc else None, _ta.get("enabled"))
       if not stale else None)
if _sv:
    _calm = _sv["handled"] and _sv["level"] != "red"
    _c = "#94A3B8" if _calm else "#EF4444" if _sv["level"] == "red" else "#F59E0B"
    _icon = "🤖" if _calm else "🔴" if _sv["level"] == "red" else "🟠"
    _ttl = "樹莓派控制放電中" if _calm else "SOC 與電壓有落差"
    st.markdown(f'<div style="background:{_c}1F; border:1px solid {_c}; color:{_c}; border-radius:10px; padding:10px 14px; '
                f'font-size:15px; font-weight:600; margin:-4px 0 12px;">{_icon} {_ttl}：{_sv["msg"]}'
                f'<div style="font-weight:400; font-size:14px; margin-top:4px; color:#F1F5F9;">👉 {_sv["action"]}</div></div>',
                unsafe_allow_html=True)

# 逆變器故障 / 警告碼：正常時全部是 0，有任何非 0 就在首頁最上面紅色提醒
_faults = solar_core.fault_codes(s)
if _faults and not stale:
    st.markdown('<div style="background:#EF44441F; border:1px solid #EF4444; color:#EF4444; border-radius:10px; padding:10px 14px; '
                'font-size:15px; font-weight:600; margin:-4px 0 12px;">🚨 逆變器回報 '
                + "、".join(f"{n} = {v}" for _, n, v in _faults) + '，請到 ShinePhone App 查看代碼說明</div>', unsafe_allow_html=True)

# 東西兩串比例異常 (每日存檔比對預測)：最近 2 天都偏離就在首頁提醒
try:
    _daily, _fc = load_archive()
    _al = solar_core.string_ratio_alerts(_daily[_daily["source"] != "plant"], _fc)
    _last = _daily["date"].max()
    _al = _al[_al["date"] >= _last - pd.Timedelta(days=1)]
except Exception:
    _al = pd.DataFrame()
if len(_al) >= 2 and not stale:
    st.markdown('<div style="background:#F59E0B1F; border:1px solid #F59E0B; color:#F59E0B; border-radius:10px; padding:10px 14px; '
                'font-size:15px; font-weight:600; margin:-4px 0 12px;">🩺 最近兩天東西兩串的發電比例跟預測差超過 15%，'
                '可能有遮蔭、髒污或接頭鬆脫，詳見「📊 趨勢」分頁的系統健康</div>', unsafe_allow_html=True)

# BMS 電量偏高：顯示 99~100% 時逆變器就停止充電、太陽能被限發。但充滿後休息的鋰鐵電池每顆會從 3.45 V 慢慢回落到
# 3.38~3.40 V (整組 54~54.4 V，10/31 實測) 屬正常；只有白天正在限發、電壓卻低於 53.6 V (每顆 3.35 V) 才代表 BMS 偏高
if (soc >= 99 and 0 < vbat < 53.6 and not stale and p_discharge < 0.1 and p_charge < 0.5
        and 9 <= now_tw.hour < 15):
    st.markdown(f'<div style="background:#F59E0B1F; border:1px solid #F59E0B; color:#F59E0B; border-radius:10px; padding:10px 14px; '
                f'font-size:15px; font-weight:600; margin:-4px 0 12px;">🔧 電池顯示 {soc}% 而停止充電、太陽能被限發，但電壓只有 {vbat:.1f} V'
                f'（每顆約 {vbat / 16:.2f} V，充滿應有 3.40 V 以上）。BMS 電量可能偏高，可以校正讓太陽能繼續充</div>', unsafe_allow_html=True)

if is_limited and not stale:
    spare = f"，估計還有約 <b>{ana['lost_now']:.1f} kW</b> 用不到" if ana and ana["lost_now"] >= 0.3 else ""
    st.markdown(f"""<div class="card" style="border-color:#10B98166; background:linear-gradient(90deg,#064E3B66,#1E293B); margin-bottom:14px;">
      <div style="color:#6EE7B7; font-weight:700; font-size:15px;">💡 現在很適合用電{spare}</div>
      <div style="color:#CBD5E1; font-size:13px; margin-top:4px;">洗衣機、烘衣機、熱水器、電動車充電、冷氣預冷 —— 這段時間多用 1 度，就少浪費 1 度</div>
    </div>""", unsafe_allow_html=True)

# ==========================================
# 6.5 天氣預報 (預測區與 3D 場景共用)
# ==========================================
@st.cache_data(ttl=3600)
def fetch_pv_forecast(soc7, version, scale=None):
    return pv_forecast.forecast(soc7=soc7, scale=scale)


def intraday_ratio(fc_hourly):
    """今天到目前為止：實際可發電 (含電池滿被限發的部分) ÷ 預測。預測到目前不到 3 度 (清晨) 時不修正。"""
    if fc_hourly is None or ana is None or stale:
        return None, 0.0, 0.0
    now_naive = pd.Timestamp(now_tw.replace(tzinfo=None))
    c = ana["df"]
    c = c[c["time"].dt.date == now_tw.date()]
    actual = float((c["pv"] + c["lost"]).sum() * 5 / 60)
    t = fc_hourly[fc_hourly["time"].dt.date == now_tw.date()]
    done = t[t["time"] <= now_naive.floor("h")]["pv"].sum()      # 時間標記在該小時結束
    cur = t[t["time"] == now_naive.floor("h") + pd.Timedelta(hours=1)]["pv"].sum() * now_naive.minute / 60
    so_far = float(done + cur)
    if so_far < 3:
        return None, actual, so_far
    return float(np.clip(actual / so_far, 0.2, 1.5)), actual, so_far


def today_soc7():
    """今天早上 7 點的電量：7 點後取 7:00~7:30 的第一筆實測，7 點前以目前電量扣掉到 7 點的預估用電。"""
    seven = now_tw.replace(hour=7, minute=0, second=0, microsecond=0, tzinfo=None)
    if now_tw.hour >= 7:
        after = curve[curve["time"] >= seven] if not curve.empty else curve
        if not after.empty and after["time"].iloc[0] <= seven + timedelta(minutes=30):
            return float(after["soc"].iloc[0]), "actual"
        return None, None
    left = sum(pv_forecast.LOAD_PROFILE[h] for h in range(now_tw.hour, 7)) - pv_forecast.LOAD_PROFILE[now_tw.hour] * now_tw.minute / 60
    return max(soc - left / pv_forecast.BATT_KWH_PER_PCT, pv_forecast.BATT_MIN_SOC), "estimate"


soc7_val, soc7_how = today_soc7()
fc_hourly, fc_days, fc_error = None, None, None
fc_ratio, fc_raw_today, fc_actual_sofar, fc_pred_sofar = None, None, 0.0, 0.0
try:
    fc_hourly, fc_days = with_fallback(f"pv_forecast-v{pv_forecast.MODEL_VERSION}", fetch_pv_forecast,
                                       {now_tw.date(): round(soc7_val)} if soc7_val is not None else {},
                                       pv_forecast.MODEL_VERSION)
    # 白天即時修正：今天實際跟預測差超過 10% 就整天乘上這個比例重算 (比例取到 0.05，讓快取可以重複用)
    fc_raw_today = (fc_days or {}).get(now_tw.date())
    fc_ratio, fc_actual_sofar, fc_pred_sofar = intraday_ratio(fc_hourly)
    if fc_ratio is not None and abs(fc_ratio - 1) >= 0.1:
        fc_ratio = round(fc_ratio * 20) / 20
        fc_hourly, fc_days = fetch_pv_forecast({now_tw.date(): round(soc7_val)} if soc7_val is not None else {},
                                               pv_forecast.MODEL_VERSION, {now_tw.date(): fc_ratio})
    else:
        fc_ratio = None
except Exception as e:
    fc_error = e

# ==========================================
# 6.5 熱水器：樹莓派自動開關後顯示真實狀態；沒有樹莓派資料時才用用電推測的建議
# ==========================================
_hw = ((live or {}).get("climate") or {}).get("heater")
_hw_fresh = _hw and _hw.get("on") is not None and \
    (datetime.now(TW_TZ) - datetime.fromisoformat(live["time"])).total_seconds() <= 300
if _hw_fresh:
    _m, _hm = _hw.get("minutes_today", 0), now_tw.hour + now_tw.minute / 60
    if _hw["on"]:
        _txt = {"surplus": "🔥 開啟：電池滿了，自動用多的太陽能加熱", "fallback": "🔥 陰天保底加熱中，16:00 自動關"}.get(
            _hw.get("mode") if _hw.get("auto_on") else None, "🔥 開啟（手動或排程）")
        if _hw.get("heating") is False:
            _txt += "，水已經熱了（保溫中）"
        _c = "#F97316"
    elif _hm < 15 and _hm >= 9:
        _txt, _c = "⚪ 待命：電池到 98% 且有太陽時會自動開", "#64748B"
    elif 15 <= _hm < 16.5:
        _txt, _c = ("✅ 今天已經加熱夠了" if _m >= 50 else "⚪ 待命"), "#34D399" if _m >= 50 else "#64748B"
    else:
        _txt, _c = f"⚪ 關閉：{'今天' if _hm < 9 else '明天'} 9:00 起有多的太陽能就自動加熱（陰天 15:00 保底 1 小時）", "#64748B"
    st.markdown(f'<div style="border:1px solid {_c}55; background:{_c}14; border-radius:10px; padding:8px 14px; margin:0 0 10px; '
                f'font-size:14px; color:#E2E8F0;">♨️ <b>熱水器</b> {_txt} · 今天已加熱 {_m:.0f} 分鐘'
                f'<span style="color:#64748B; font-size:12px;">（樹莓派自動控制）</span></div>', unsafe_allow_html=True)
elif not stale:
    _recent = curve[curve["time"] > pd.Timestamp(now_tw.replace(tzinfo=None)) - pd.Timedelta(minutes=16)] if not curve.empty else curve
    _sustained = len(_recent) >= 3 and bool((_recent["load"] >= solar_core.HEATER_KW * 0.85 + 0.3).all())
    _lvl, _txt = solar_core.heater_advice(now_tw.hour, soc, pv_kw, load_kw, ana["lost_now"] if ana else 0.0, _sustained)
    _c = {"go": "#34D399", "keep": "#34D399", "topup": "#FBBF24", "stop": "#F97316"}.get(_lvl, "#64748B")
    _icon = {"go": "🟢", "keep": "🟢", "topup": "🟡", "stop": "🟠"}.get(_lvl, "⚪")
    st.markdown(f'<div style="border:1px solid {_c}55; background:{_c}14; border-radius:10px; padding:8px 14px; margin:0 0 10px; '
                f'font-size:14px; color:#E2E8F0;">♨️ <b>熱水器</b> {_icon} {_txt}</div>', unsafe_allow_html=True)

# ==========================================
# 6.6 今晚電池撐得到嗎：下午 2 點到隔天早上 7 點顯示
# ==========================================
if (fc_hourly is not None and not stale and (now_tw.hour >= 14 or now_tw.hour < 7)
        and (fc_hourly["time"] > pd.Timestamp(now_tw.replace(tzinfo=None))).any()):
    floor = DISCHARGE_FLOOR
    now_naive = pd.Timestamp(now_tw.replace(tzinfo=None))
    # 今晚用電跟平常比：最近 3 小時實際用電 ÷ 平常同時段 (夜間開冷氣、煮飯時會比平常高)
    recent = curve[curve["time"] > now_naive - pd.Timedelta(hours=3)] if not curve.empty else curve
    usual = np.mean([pv_forecast.LOAD_PROFILE[t.hour] for t in recent["time"]]) if len(recent) >= 12 else 0
    scale = float(np.clip(recent["load"].mean() / usual, 0.6, 1.8)) if usual else 1.0
    out = solar_core.battery_outlook(now_naive, soc, floor, fc_hourly, scale)
    until = out["until"]
    morning_word = "今早" if now_tw.hour < 12 else "明早"
    until_txt = f"{morning_word} {until:%H:%M} 太陽能接手" if until is not None else ("今天白天" if now_tw.hour < 12 else "明天白天")
    usage = ("比平常高 " if scale > 1.05 else "比平常低 " if scale < 0.95 else "") + (f"{abs(scale - 1) * 100:.0f}%" if abs(scale - 1) >= 0.05 else "跟平常差不多")
    if out["empty_at"] is None:
        icon, color = "✅", "#10B981"
        left_kwh = max(out["soc_end"] - floor, 0) * solar_core.BATT_KWH_PER_PCT * solar_core.DISCHARGE_EFF
        head = f"電池撐得到{until_txt}，屆時約剩 <b>{out['soc_end']:.0f}%</b>（距離 {floor}% 還有 {left_kwh:.0f} 度）"
    else:
        icon, color = "⚠️", "#F59E0B"
        when = out["empty_at"]
        day_txt = ("今天" if when.date() == now_naive.date() and (now_naive.hour >= 12 or when.hour >= 7)
                   else "凌晨" if when.hour < 7 else "明天")
        head = (f"預計<b>{day_txt} {when:%H:%M}</b>  降到放電下限 {floor}%，之後到{until_txt}"
                f"前，約需台電供應 <b>{out['grid_kwh']:.1f} 度</b>")
    # 電量讀數偏高時 (BMS 尚未校正)，實際可用時間可能更短
    warn = ("<br>⚠️ 目前電壓偏低、電量讀數可能偏高，實際可撐的時間可能比估計短"
            if soc >= 50 and 0 < vbat < 51.6 and p_discharge < 1.0 else "")
    st.markdown(f"""<div class="card" style="border-left:4px solid {color}; margin-bottom:6px;">
      <div style="color:#E2E8F0; font-size:15px; font-weight:700;">🌙 今晚電池 {icon}</div>
      <div style="color:#F1F5F9; font-size:15px; margin-top:4px;">{head}</div>
      <div style="color:#94A3B8; font-size:12px; margin-top:4px;">目前 {soc}%（距離 {floor}% 還剩約 {max(soc - floor, 0) * solar_core.BATT_KWH_PER_PCT * solar_core.DISCHARGE_EFF:.0f} 度）·
        最近 3 小時用電{usage}（只套用在接下來幾小時）· 依平常各時段用電與明天預報推估{warn}</div>
    </div>""", unsafe_allow_html=True)


def current_weather():
    """3D 場景的天氣：降雨看 ECMWF 這一小時的預報；雲量白天優先用實測發電 ÷ 晴天應有發電判斷 (最接近現場)，
    電池滿被限發或天黑時改用預報的低 / 中 / 高雲。"""
    rain, eff = 0.0, 0.0
    if fc_hourly is not None:
        hr = fc_hourly[fc_hourly["time"] == pd.Timestamp(now_tw.replace(tzinfo=None)).floor("h") + pd.Timedelta(hours=1)]
        if not hr.empty:
            r = hr.iloc[0]
            rain = float(r.get("precipitation", 0) or 0)
            eff = max(float(r.get("cloud_cover_low", 0)), float(r.get("cloud_cover_mid", 0)), 0.35 * float(r.get("cloud_cover_high", 0)))
    shape = float(sun_shape([now_tw.replace(tzinfo=None)])[0])
    if shape > 0.15 and not is_limited and not stale:
        clear_kw = 0.8 * CAPACITY_KWP * shape
        eff = float(np.clip((1 - pv_kw / clear_kw) * 100, 0, 100))
    kind = "rain" if rain >= 0.3 else "overcast" if eff >= 70 else "cloudy" if eff >= 35 else "sunny"
    return {"kind": kind, "cloud": round(eff), "rain": round(rain, 1)}


# ==========================================
# 7. 主畫面：3D 能源流向 | 今日數字 + 溫度
# ==========================================
col_main, col_side = st.columns([1.55, 1], gap="medium")

with col_main:
    is_night = pv_kw < 0.05 and not (6 <= last_update.hour < 18)
    components.html(power_flow_html(pv=pv_kw, load=load_kw, batt=p_charge - p_discharge, soc=soc,
                                    grid=p_buy - p_sell, night=is_night,
                                    strings=[(f"{name} {where[:2]}", color, kw, f(f"vpv{n}"), ipv(n))
                                             for (n, name, where, color), kw in zip(STRINGS, str_kw)],
                                    battery={"v": f("vbat"), "temp": bat_temp or None},
                                    grid_today={"buy": f("etoUserToday"), "sell": f("etoGridToday")},
                                    hour=last_update.hour + last_update.minute / 60, weekend=last_update.weekday() >= 5, doy=last_update.timetuple().tm_yday, ts=last_update.timestamp(),
                                    weather=current_weather()), height=520)


def kpi(label, value, unit, color, sub=""):
    return f"""<div class="card" style="border-top:3px solid {color}; height:100%;">
      <div class="kpi-label">{label}</div>
      <div class="kpi-value">{value}<span class="kpi-unit">{unit}</span></div>
      <div class="kpi-sub">{sub}</div></div>"""


def temp_card(title, value, levels, series, unit_color):
    if value <= 0:
        return f'<div class="card"><div class="kpi-label">{title}</div><div class="kpi-value">—</div></div>'
    label, color = temp_level(value, levels)
    peak = ""
    if series is not None and (series > 0).any():
        i = series.idxmax()
        peak = f"今日最高 {series.max():.1f}°C（{curve.loc[i, 'time']:%H:%M}）"
    # 單行輸出：sparkline 為空字串時若留下空白行，Markdown 會把後面的 HTML 當成程式碼區塊顯示
    return (f'<div class="card" style="height:100%;"><div style="display:flex; justify-content:space-between; align-items:center;">'
            f'<span class="kpi-label">{title}</span><span class="chip" style="background:{color}22; color:{color};">{label}</span></div>'
            f'<div class="kpi-value" style="color:{color};">{value:.1f}<span class="kpi-unit">°C</span></div>'
            f'{sparkline_svg(series.tolist() if series is not None else [], unit_color)}<div class="kpi-sub">{peak}</div></div>')


with col_side:
    # 今日用電 = 逆變器今日輸出 (eacToday，跟逆變器螢幕的「負載」一致) + 跟台電買的電。
    # 原廠的 elocalLoadToday 實測約多算 1.5 倍 (RS485 對照：同 5 分鐘輸出 2 kW，它卻增加 0.4 度)，不採用
    day_load = (f("eacToday") + f("etoUserToday")) if f("eacToday") > 0 else f("elocalLoadToday")
    # 剛過午夜時逆變器的「今日」計數還沒歸零 (半夜卻有發電量)，顯示的其實是昨天整天的總量
    carried = now_tw.hour < 5 and f("epvToday") > 0.3
    day_word = "昨日" if carried else "今日"
    carry_note = "（逆變器還沒歸零）" if carried else ""
    self_rate = (1 - f("etoUserToday") / day_load) * 100 if day_load > 0 else 0
    lost_text = f"{ana['lost_kwh']:.1f}" if ana and ana["calibrated"] else "—"
    # 用 CSS grid 排版，手機上也維持兩欄
    st.markdown('<div class="grid2">'
                + kpi(f"☀️ {day_word}發電", f"{f('epvToday'):.1f}", "kWh", C_PV, f"{f('epvToday') / CAPACITY_KWP:.2f} kWh/kWp")
                + kpi(f"🏠 {day_word}用電", f"{day_load:.1f}", "kWh", C_LOAD, f"買電 {f('etoUserToday'):.1f} kWh{carry_note}")
                + kpi("⚖️ 自給率", f"{self_rate:.0f}", "%", C_GRID, "不靠台電的用電比例"
                      if not carry_note else "昨天整天，不靠台電的用電比例")
                + kpi("🗑️ 浪費掉", lost_text, "kWh", "#F59E0B", "電池滿後被限發（晴天推估）")
                + "</div>", unsafe_allow_html=True)

    st.markdown("<div class='section-title' style='margin-top:16px;'>🌡️ 設備溫度</div>", unsafe_allow_html=True)
    st.markdown('<div class="grid2">'
                + temp_card("逆變器", inv_temp, INV_TEMP_LEVELS, curve["inv_temp"] if not curve.empty else None, "#94A3B8")
                + temp_card("電池（主機那組）", bat_temp, BAT_TEMP_LEVELS, curve["bat_temp"] if not curve.empty else None, C_BAT)
                + "</div>", unsafe_allow_html=True)

chart_layout = dict(
    paper_bgcolor="#1E293B", plot_bgcolor="rgba(0,0,0,0)", font=dict(color="#94A3B8"),
    height=380, margin=dict(l=50, r=50, t=40, b=40), hovermode="x unified",
    legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, traceorder="normal", font=dict(color="#E2E8F0")),
)


# ==========================================
# 7.5 發電預測 (Open-Meteo ECMWF 短波輻射)
# ==========================================
st.markdown("<div class='section-title'>🌤️ 天氣與發電預測（ECMWF 短波輻射）</div>", unsafe_allow_html=True)
# 下午 2 點前預設看今天，之後看明天
day_opts = {"今天": now_tw.date(), "明天": (now_tw + timedelta(days=1)).date()}
pick = st.radio("預測日", list(day_opts), index=0 if now_tw.hour < 14 else 1, horizontal=True, label_visibility="collapsed")
tomorrow = day_opts[pick]
fd = fc_days.get(tomorrow) if fc_days else None
if fc_error is not None:
    st.markdown(f'<div class="card" style="color:#94A3B8;">⏳ 天氣預報暫時讀不到（{fc_error}），稍後會自動重試。</div>', unsafe_allow_html=True)

if fd:
    # 天空狀態看會擋光的雲：低雲、中雲照算，高空卷雲很薄只算三成 (總雲量 90% 但全是高雲時，實際仍接近晴天)
    lo, mi, hi = (fd.get(f"cloud_{k}", fd["cloud"]) for k in ("low", "mid", "high"))
    eff = max(lo, mi, hi * 0.35)
    thin = "（高空薄雲）" if hi >= 50 and eff < 65 else ""
    sky = ("☀️ 晴" if eff < 35 else "⛅ 多雲" if eff < 65 else "☁️ 陰") + thin
    sky += f"<span style='color:#64748B'> · 低/中/高雲 {lo:.0f}/{mi:.0f}/{hi:.0f}%</span>"
    rain = f"，預估降雨 {fd['rain']:.0f} mm" if fd["rain"] >= 1 else ""
    full_txt = (f"約 <b>{fd['full_at']:%H:%M}</b> 充滿" if fd["full_at"] is not None
                else f"最高約 <b>{fd['peak_soc']:.0f}%</b><span style='font-size:14px; color:#94A3B8;'>（{fd['peak_at']:%H:%M} 左右）</span>"
                if fd["peak_at"] is not None else f"<b>約 {fd['soc7']:.0f}%</b><span style='font-size:14px; color:#94A3B8;'>（發電剛好夠家裡用，沒有多餘的電可充）</span>")
    if tomorrow == now_tw.date() and ana and ana["full_time"] is not None and ana["full_time"].hour >= 8:
        full_txt = f"已於 <b>{ana['full_time']:%H:%M}</b> 充滿"
    soc7_txt = {
        "actual": f"以今早 7:00 實測電量 {fd['soc7']:.0f}% 估算",
        "carry": f"推估今晚用電後，7 點約剩 {fd['soc7']:.0f}%",
        "default": f"以早上 7 點電量 {fd['soc7']:.0f}%（歷史中位數）估算",
    }[fd["soc7_src"]]
    if fd["soc7_src"] == "actual" and soc7_how == "estimate":
        soc7_txt = f"以目前 {soc}% 扣掉清晨用電，推估 7 點約 {fd['soc7']:.0f}%"
    hrs = fd["best_hours"]
    best = solar_core.day_advice(fd, pick, sum(pv_forecast.LOAD_PROFILE.values()))
    strings_txt = "　".join(f'<span style="color:{c}">{n}</span> {fd[n]:.1f}' for _, n, _, c in STRINGS)
    adj = ""
    if tomorrow == now_tw.date() and fc_ratio is not None and fc_raw_today:
        adj = (f'<div style="margin-bottom:10px; padding:8px 12px; border-radius:10px; background:#F59E0B14; border:1px solid #F59E0B55; '
               f'color:#FDE68A; font-size:13px;">🔄 已依今天實際發電修正：早上預報 {fc_raw_today["pv"]:.0f} kWh，'
               f'到 {now_tw:%H:%M} 實際只有預測的 <b>{fc_ratio * 100:.0f}%</b>（{fc_actual_sofar:.1f} / {fc_pred_sofar:.1f} kWh）'
               f'{"，雲比預報厚" if fc_ratio < 1 else "，雲比預報薄"}，下面的數字已經照這個比例調整</div>')
    st.markdown(f"""<div class="card">{adj}
      <div style="display:flex; flex-wrap:wrap; gap:16px 36px; align-items:flex-end;">
        <div><div class="kpi-label">預估可發電量</div><div class="kpi-value" style="color:{C_PV};">{fd['pv']:.0f}<span class="kpi-unit">kWh</span></div>
          <div class="kpi-sub">{sky}{rain} · 日照 {fd['ghi']:.1f} kWh/m²</div></div>
        <div><div class="kpi-label">電池</div><div style="color:#F1F5F9; font-size:20px; margin-top:4px;">{full_txt}</div>
          <div class="kpi-sub">{soc7_txt}</div></div>
        <div><div class="kpi-label">預估浪費</div><div class="kpi-value" style="color:#F59E0B;">{fd['lost']:.0f}<span class="kpi-unit">kWh</span></div>
          <div class="kpi-sub">家用 {fd['home']:.0f} · 充電 {fd['charge']:.0f} kWh</div></div>
        <div><div class="kpi-label">東西兩組預估（kWh）</div><div style="color:#CBD5E1; font-size:14px; margin-top:8px;">{strings_txt}</div></div>
      </div>
      <div style="margin-top:12px; padding-top:10px; border-top:1px solid #334155; color:#E2E8F0; font-size:14px;">{best}</div>
    </div>""", unsafe_allow_html=True)

    t = fc_hourly[fc_hourly["time"].dt.date == tomorrow]
    t = t[(t["time"].dt.hour >= 6) & (t["time"].dt.hour <= 19)]
    tx = t["time"] - pd.Timedelta(minutes=30)
    ff = go.Figure()
    ff.add_trace(go.Bar(x=tx, y=t["pv_home"], name="供應家用", marker_color="#10B981"))
    ff.add_trace(go.Bar(x=tx, y=t["pv_charge"], name="充進電池", marker_color="#A78BFA"))
    ff.add_trace(go.Bar(x=tx, y=t["lost"].where(t["lost"] >= 0.05), name="浪費掉", marker=dict(
        color="rgba(245,158,11,0.35)", line=dict(color="#F59E0B", width=1), pattern=dict(shape="/", fgcolor="#F59E0B", size=6))))
    ff.add_trace(go.Scatter(x=tx, y=t["ghi"], name="短波輻射 W/m²", yaxis="y2", line=dict(color="#FDE68A", width=1.5, dash="dot")))
    ff.update_layout(**{**chart_layout, "height": 280, "margin": dict(l=50, r=50, t=40, b=40)}, barmode="stack", bargap=0.15,
                     xaxis=dict(showgrid=False, tickformat="%H時", dtick=2 * 3600000),
                     yaxis=dict(gridcolor="#334155", title="預估 kWh", rangemode="tozero"),
                     yaxis2=dict(overlaying="y", side="right", showgrid=False, title="W/m²", rangemode="tozero"))
    st.plotly_chart(ff, width="stretch", theme=None)
    st.markdown('<div style="color:#94A3B8; font-size:13px; margin-top:-6px;">資料來源：Open-Meteo ECMWF 逐時短波輻射預報（與中創需量預測同源），'
                "換算到東西坡板面後估算兩組發電；電池與用電依本站實測平均推估。依 7–10 月與改線後晴天實測校正（晴天效率較高、雲天較低），逐時誤差中位數約 10%；午後雷陣雨或雲量多的日子誤差可能達 30% 以上。</div>",
                unsafe_allow_html=True)

# ==========================================
# 8. 今日：太陽能的電去了哪裡
# ==========================================
st.markdown("<div class='section-title'>📈 今天太陽能的電去了哪裡？</div>", unsafe_allow_html=True)
if ana is None or ana["df"]["pv"].sum() * 5 / 60 < 0.1:
    msg = api_error_text(curve_error) if curve_error else "今天太陽還沒出來，日出後這裡會顯示今天的發電去向；可先看上方的今天預測。"
    st.markdown(f'<div class="card" style="text-align:center; color:#94A3B8; padding:28px;">🌙 {msg}</div>', unsafe_allow_html=True)
else:
    c = ana["df"]
    full = ana["full_time"]
    to_kwh = lambda col: float(c[col].sum() * 5 / 60)
    parts = [("供應家用", to_kwh("pv_home"), "#10B981", ""), ("充進電池", to_kwh("pv_charge"), "#A78BFA", "")]
    if ana["calibrated"]:
        parts.append(("浪費掉（估計）", ana["lost_kwh"], "#F59E0B",
                      "background-image:repeating-linear-gradient(45deg, rgba(0,0,0,0.25) 0 4px, transparent 4px 9px);"))
    total = sum(v for _, v, _, _ in parts) or 1

    # (1) 一條比例長條：今天的太陽能分到哪裡
    segs = "".join(
        f'<div style="flex:{v:.3f}; background:{col}; {pat} display:flex; align-items:center; justify-content:center; '
        f'color:#0F172A; font-weight:700; font-size:13px; white-space:nowrap; overflow:hidden;">'
        f'{v / total * 100:.0f}%</div>' for _, v, col, pat in parts if v > 0.05)
    legend = "".join(
        f'<div style="display:flex; align-items:center; gap:6px;"><span style="width:12px; height:12px; border-radius:3px; background:{col}; {pat}"></span>'
        f'<span style="color:#CBD5E1;">{name}</span><b style="color:#F8FAFC;">{v:.1f} kWh</b></div>' for name, v, col, pat in parts)
    st.markdown(f"""<div class="card">
      <div style="display:flex; height:34px; border-radius:8px; overflow:hidden; gap:2px;">{segs}</div>
      <div style="display:flex; flex-wrap:wrap; gap:8px 22px; margin-top:12px; font-size:14px;">{legend}</div>
    </div>""", unsafe_allow_html=True)

    # (2) 每小時長條圖：只留三種顏色，標出電池充滿時間
    hourly = c.set_index("time")[["pv_home", "pv_charge", "lost"]].resample("1h").sum() * 5 / 60
    hourly = hourly[(hourly.index.hour >= 5) & (hourly.index.hour <= 19)]
    hx = hourly.index + pd.Timedelta(minutes=30)
    fig = go.Figure()
    fig.add_trace(go.Bar(x=hx, y=hourly["pv_home"], name="供應家用", marker_color="#10B981"))
    fig.add_trace(go.Bar(x=hx, y=hourly["pv_charge"], name="充進電池", marker_color="#A78BFA"))
    if ana["calibrated"]:
        fig.add_trace(go.Bar(x=hx, y=hourly["lost"].where(hourly["lost"] >= 0.05), name="浪費掉（估計）", marker=dict(
            color="rgba(245,158,11,0.35)", line=dict(color="#F59E0B", width=1), pattern=dict(shape="/", fgcolor="#F59E0B", size=6))))
    if full is not None:
        fig.add_vline(x=full, line=dict(color="#E2E8F0", width=1, dash="dot"))
        fig.add_annotation(x=full, y=1, yref="paper", text=f"🔋 {full:%H:%M} 電池充滿", showarrow=False,
                           xanchor="left", yanchor="top", font=dict(color="#E2E8F0", size=12), bgcolor="rgba(15,23,42,0.7)")
    fig.update_layout(**{**chart_layout, "height": 300}, barmode="stack", bargap=0.15,
                      xaxis=dict(showgrid=False, tickformat="%H時", dtick=2 * 3600000),
                      yaxis=dict(gridcolor="#334155", title="每小時 kWh", rangemode="tozero"))
    st.plotly_chart(fig, width="stretch", theme=None)
    st.markdown(f"""<div style="color:#94A3B8; font-size:13px; margin-top:-6px;">
      每根長條是一小時的太陽能發電。電池充滿後，因為不能賣電，多出來的日照用不到（橘色斜線，以晴天推估，多雲時可能高估）。
      今日賣電 {f('etoGridToday'):.1f} kWh。</div>""", unsafe_allow_html=True)

# ==========================================
# 8.5 東西兩組太陽能板 (PV1 西坡 / PV3 東坡)
# ==========================================
st.markdown("<div class='section-title'>☀️ 東西兩組太陽能板</div>", unsafe_allow_html=True)
string_kwp = CAPACITY_KWP / len(STRINGS)
total_today = sum(str_today)
best = max(str_today) if str_today else 0
cards_html = ""
for i, (n, name, where, color) in enumerate(STRINGS):
    kw, today = str_kw[i], str_today[i]
    share = today / total_today * 100 if total_today > 0 else 0
    # 兩組朝向相反 (東坡 / 西坡)，即時功率差異屬正常；兩張卡片都標上資料時間，較強的一組標「最強」，較弱的標差多少
    other_kw = max(k for j, k in enumerate(str_kw) if j != i) if len(str_kw) > 1 else 0
    other = next(w[:2] for j, (_, _, w, _) in enumerate(STRINGS) if j != i) if len(STRINGS) > 1 else ""
    hm = f"{last_update:%H:%M}"
    if kw <= 0.05 and other_kw <= 0.05:
        note = f'<div class="kpi-sub" style="margin-top:4px;">🕐 {hm} 未發電</div>'
    elif kw >= other_kw:
        note = f'<div class="kpi-sub" style="margin-top:4px; color:#2DD4BF;">☀️ {hm} 發電最強</div>'
    else:
        note = f'<div class="kpi-sub" style="margin-top:4px;">🕐 {hm} 比{other}少 {(1 - kw / other_kw) * 100:.0f}%</div>'
    cards_html += f"""<div class="card" style="border-top:3px solid {color};">
      <div style="display:flex; justify-content:space-between; align-items:baseline;">
        <span style="color:{color}; font-weight:700;">{name}</span><span class="kpi-sub">{where}</span></div>
      <div class="kpi-value">{kw:.2f}<span class="kpi-unit">kW</span></div>
      <div class="kpi-sub">{f(f'vpv{n}'):.0f} V · {ipv(n):.1f} A</div>
      <div style="color:#CBD5E1; font-size:13px; margin-top:6px;">今日 <b>{today:.1f}</b> kWh（{share:.0f}%）</div>
      <div class="kpi-sub">{today / string_kwp:.2f} kWh/kWp</div>{note}</div>"""
st.markdown(f'<div class="grid2">{cards_html}</div>', unsafe_allow_html=True)

if not curve.empty and curve[["pv1", "pv2", "pv3"]].to_numpy().sum() > 0:
    # 每小時堆疊長條：總高度 = 該小時總發電，顏色看出東西兩組占比；改線當天 PV2 還有資料時另以灰色顯示
    hs = curve.set_index("time")[["pv1", "pv2", "pv3"]].resample("1h").sum() * 5 / 60
    hs = hs[(hs.index.hour >= 5) & (hs.index.hour <= 19)]
    hx = hs.index + pd.Timedelta(minutes=30)
    fh = go.Figure()
    for n, name, where, color in STRINGS:
        fh.add_trace(go.Bar(x=hx, y=hs[f"pv{n}"], name=f"{name} {where.split(' ')[0]}",
                            marker=dict(color=color, line=dict(color="#1E293B", width=1)),
                            hovertemplate=f"{name}：%{{y:.2f}} kWh<extra></extra>"))
    if hs["pv2"].sum() > 0.05:
        fh.add_trace(go.Bar(x=hx, y=hs["pv2"], name="PV2（已停用）", marker=dict(color="#64748B", line=dict(color="#1E293B", width=1)),
                            hovertemplate="PV2：%{y:.2f} kWh<extra></extra>"))
    fh.update_layout(**{**chart_layout, "height": 300, "margin": dict(l=50, r=20, t=70, b=40)}, barmode="stack", bargap=0.15,
                     title=dict(text="每小時發電（東西兩組堆疊）", font=dict(color="#E2E8F0", size=15), x=0.01, y=0.97),
                     xaxis=dict(showgrid=False, tickformat="%H時", dtick=2 * 3600000),
                     yaxis=dict(gridcolor="#334155", title="kWh", rangemode="tozero"))
    st.plotly_chart(fh, width="stretch", theme=None)

    # 每組一條橫向長條，切成上午 / 下午，直接看出朝向造成的差異
    noon = curve["time"].dt.hour < 12
    halves = [(float(curve.loc[noon, f"pv{n}"].sum() * 5 / 60), float(curve.loc[~noon, f"pv{n}"].sum() * 5 / 60)) for n, *_ in STRINGS]
    vmax = max(am + pm for am, pm in halves) or 1
    rows = ""
    for (_, name, where, color), (am, pm) in zip(STRINGS, halves):
        tot = am + pm
        am_pct = am / tot * 100 if tot > 0 else 0
        width = tot / vmax * 100
        rows += f"""<div style="display:grid; grid-template-columns:120px 1fr; gap:10px; align-items:center; margin:10px 0;">
          <div><div style="color:{color}; font-weight:700;">{name}</div><div class="kpi-sub">{where.split(" · ")[0]}</div></div>
          <div>
            <div style="display:flex; width:{width:.1f}%; height:26px; border-radius:6px; overflow:hidden; gap:2px;">
              <div style="flex:{am:.3f}; background:#E2E8F0; color:#1F2937; font-size:12px; font-weight:700; display:flex; align-items:center; padding-left:8px; white-space:nowrap; overflow:hidden;">上午 {am:.1f}</div>
              <div style="flex:{pm:.3f}; background:#64748B; color:#F8FAFC; font-size:12px; font-weight:700; display:flex; align-items:center; padding-left:8px; white-space:nowrap; overflow:hidden;">下午 {pm:.1f}</div>
            </div>
            <div class="kpi-sub" style="margin-top:3px;">共 {tot:.1f} kWh · 上午占 {am_pct:.0f}%</div>
          </div></div>"""
    full_t = ana["full_time"] if ana else None
    curtail_note = (f'<div style="color:#FBBF24; font-size:12px; margin-top:4px;">⚠️ 電池在 {full_t:%H:%M} 充滿後兩組一起被限發，'
                    "下午的數字會偏低；要比較朝向差異，請看電池未充滿的日子。</div>") if full_t is not None and full_t.hour < 15 else ""
    st.markdown(f"""<div class="card" style="margin-top:10px;">
      <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:6px;">
        <span style="color:#E2E8F0; font-weight:700;">上午 vs 下午發電（kWh）</span>
        <span style="font-size:12px; color:#94A3B8;"><span style="display:inline-block; width:10px; height:10px; background:#E2E8F0; border-radius:2px;"></span> 上午（12 點前）
        　<span style="display:inline-block; width:10px; height:10px; background:#64748B; border-radius:2px;"></span> 下午</span></div>
      {rows}{curtail_note}</div>""", unsafe_allow_html=True)

st.markdown('<div style="color:#94A3B8; font-size:13px; margin-top:10px;">屋頂為人字型、正面朝東，東西兩坡各 12 片串成一組（各約 5.34 kWp）：'
            "<b style='color:#F59E0B'>PV3 = 東坡</b>，上午日照直射發電較多；<b style='color:#3B82F6'>PV1 = 西坡</b>，下午較多；正午前後兩組會接近。"
            "PV2 輸入已停用（原本東西各 4 片混串，早晚會被較弱的一邊拖累）。"
            "若同一時段某組長期明顯低於往常，再檢查是否有遮蔭、落葉或髒污。電池充滿限發時兩組會一起被壓低。</div>",
            unsafe_allow_html=True)

# 下載逐 5 分鐘明細 (東西兩組電壓、電流、功率)，方便離線分析；Growatt 只保留最近 3 個月
with st.expander("📥 下載逐 5 分鐘明細（CSV）"):
    dl_day = st.date_input("日期", value=now_tw.date(), min_value=now_tw.date() - timedelta(days=89), max_value=now_tw.date())
    cols = solar_core.CSV_COLS
    try:
        dl = curve if dl_day == now_tw.date() else with_fallback(f"curve-{dl_day}", fetch_day_curve, dl_day.strftime("%Y-%m-%d"))
        out = dl[[c for c in cols if c in dl.columns]].rename(columns=cols)
        st.download_button(f"下載 {dl_day} 明細（{len(out)} 筆）", out.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"haochen_{dl_day}.csv", mime="text/csv", disabled=out.empty)
    except Exception as e:
        st.caption(api_error_text(e))

    # 一次下載一段日期：逐日向 Growatt 查詢 (每天一次，中間稍停避免被限流)，合併成一個 CSV
    st.markdown("<div style='height:10px'></div>**一次下載一段日期**", unsafe_allow_html=True)
    rng = st.date_input("日期區間", value=(now_tw.date() - timedelta(days=6), now_tw.date()),
                        min_value=now_tw.date() - timedelta(days=89), max_value=now_tw.date(), key="dl_range")
    if isinstance(rng, (tuple, list)) and len(rng) == 2:
        d0, d1 = rng
        days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
        st.caption(f"共 {len(days)} 天，每天約需 1–2 秒，下載期間請不要關閉頁面。")
        if st.button(f"準備 {d0:%m/%d}–{d1:%m/%d} 的 CSV"):
            import time
            parts, failed = [], []
            bar = st.progress(0.0)
            for i, day in enumerate(days):
                try:
                    df_day = curve if day == now_tw.date() else with_fallback(f"curve-{day}", fetch_day_curve, day.strftime("%Y-%m-%d"))
                    if not df_day.empty:
                        parts.append(df_day[[c for c in cols if c in df_day.columns]])
                except Exception:
                    failed.append(day)
                bar.progress((i + 1) / len(days), text=f"{day:%m/%d}（{i + 1}/{len(days)}）")
                time.sleep(1.0)
            bar.empty()
            merged = pd.concat(parts).rename(columns=cols) if parts else pd.DataFrame()
            st.session_state["dl_range_csv"] = (f"{d0}_{d1}", merged.to_csv(index=False).encode("utf-8-sig"), len(merged), failed)
        if st.session_state.get("dl_range_csv"):
            tag, data, n, failed = st.session_state["dl_range_csv"]
            st.download_button(f"下載 {tag.replace('_', ' 至 ')} 明細（{n} 筆）", data, file_name=f"haochen_{tag}.csv", mime="text/csv", disabled=n == 0)
            if failed:
                st.caption("以下日期查詢失敗（可能被 Growatt 限流，稍後再試）：" + "、".join(f"{d:%m/%d}" for d in failed))

# ==========================================
# 9. 分頁：設備與溫度 / 趨勢
# ==========================================
st.markdown("<div style='height:18px'></div>", unsafe_allow_html=True)
tab_ov, tab_dev, tab_bat, tab_home, tab_pi, tab_trend = st.tabs(["🏡 家庭總覽", "🌡️ 溫度與設備", "🔋 儲能", "🏠 智慧家庭", "🍓 樹莓派", "📊 趨勢"])

def home_authed():
    """家人專用連結 (?k=…)：樹莓派產生隨機鑰匙並用 LINE 傳連結，Gist 只放 SHA-256；比對通過才顯示燈、鐵捲門等。
    通過後記在這次瀏覽 (session)，之後網址沒有 k 也維持登入。
    屋主決定不要訪客模式 (只有自己在用)：預設一律顯示全部；Streamlit Secrets 設 HOME_GUEST_MODE = true 可恢復訪客模式。"""
    if str(get_secret("HOME_GUEST_MODE", "")).lower() not in ("1", "true", "yes"):
        return True
    if st.session_state.get("home_ok"):
        return True
    k = st.query_params.get("k")
    want = ((live or {}).get("home") or {}).get("key_sha")
    if k and want and hmac.compare_digest(hashlib.sha256(k.encode()).hexdigest(), want):
        st.session_state["home_ok"] = True
        return True
    return False



@st.cache_data(ttl=3600, show_spinner=False)
def load_house_render(gist_id, token, night):
    """擬真房子圖不放公開 repo，放在另一個 secret Gist（Streamlit secret HOUSE_GIST_ID；檔名 house_render.jpg.b64 /
    house_render_night.jpg.b64，內容是 base64 文字）。沒設 HOUSE_GIST_ID 時，自動在 GIST_TOKEN 帳號的 Gist 裡找。不放進 solar_live.json 那個 Gist，免得每分鐘抓即時資料都要多下載 2 MB。"""
    if not token:
        return None
    H = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    try:
        if not gist_id:   # 沒設 HOUSE_GIST_ID：在同一帳號的 Gist 裡找含 house_render.jpg.b64 的那個
            r = requests.get("https://api.github.com/gists?per_page=100", timeout=10, headers=H)
            r.raise_for_status()
            gist_id = next((g["id"] for g in r.json() if "house_render.jpg.b64" in (g.get("files") or {})), None)
            if not gist_id:
                return None
        r = requests.get(f"https://api.github.com/gists/{gist_id}", timeout=10, headers=H)
        r.raise_for_status()
        files = r.json()["files"]
        for name in (["house_render_night.jpg.b64"] if night else []) + ["house_render.jpg.b64"]:
            f = files.get(name)
            if f:
                txt = f["content"] if not f.get("truncated") else requests.get(
                    f["raw_url"], timeout=20, headers={"Authorization": f"Bearer {token}"}).text
                return "".join(txt.split())
    except Exception:
        return None
    return None


def overview_data():
    """家庭總覽要的數字：全部沿用上面主畫面算好的值 (同一套口徑)，這裡只是收集起來。"""
    clim = (live or {}).get("climate") or {}
    ind, out, ac = clim.get("indoor") or {}, clim.get("outdoor") or {}, clim.get("ac")
    hourly = None
    if not curve.empty and {"pv", "load"} <= set(curve.columns):
        hrs = curve["time"].diff().dt.total_seconds().div(3600).clip(upper=0.25).fillna(5 / 60)
        g = pd.DataFrame({"h": curve["time"].dt.hour, "pv": curve["pv"] * hrs, "load": curve["load"] * hrs}).groupby("h").sum()
        hourly = [(float(g["pv"].get(h, 0)), float(g["load"].get(h, 0))) for h in range(24)]
    fc_hi = fc_lo = fc_rain = None
    if fc_hourly is not None and "temp" in fc_hourly:
        td = fc_hourly[fc_hourly["time"].dt.date == now_tw.date()]
        if not td.empty:
            fc_hi, fc_lo = float(td["temp"].max()), float(td["temp"].min())
            fc_rain = float(td["precipitation"].sum()) if "precipitation" in td else None
    hm = home_map.build(live, home_authed())
    items = [(k, x, hm["kinds"].get(k)) for k, x in hm["slots"].items() if x["st"] in ("on", "off")]
    home = {"lights_on": sum(1 for _k, x, kd in items if x["st"] == "on" and kd in ("light", "lamp")),
            "ac_on": sum(1 for k, x, kd in items if x["st"] == "on" and (kd == "ac" or k == "f4_solar_ac")),
            "total": len(((live or {}).get("home") or {}).get("devices") or []) or None} if items else {}
    hw = hm["slots"].get("f2_heater") or {}
    pi_ok = None
    if live and live.get("time"):
        pi_ok = (datetime.now(TW_TZ) - datetime.fromisoformat(live["time"])).total_seconds() <= 180
    return {
        "now": now_tw, "kwp": CAPACITY_KWP, "data_time": f"{last_update:%m/%d %H:%M}", "stale": stale, "status": status,
        "night": pv_kw < 0.05 and not (6 <= last_update.hour < 18),
        "pv_kw": pv_kw, "load_kw": load_kw, "buy_kw": p_buy, "sell_kw": p_sell,
        "charge_kw": p_charge, "discharge_kw": p_discharge, "soc": soc,
        "pv_today": f("epvToday"), "load_today": day_load, "buy_today": f("etoUserToday"),
        "self_rate": self_rate if day_load > 0 else None, "day_word": day_word, "hourly": hourly,
        "weather": current_weather(), "t_out": out.get("temp"), "h_out": out.get("hum"),
        "fc_hi": fc_hi, "fc_lo": fc_lo, "fc_rain": fc_rain,
        "t_room": ind.get("temp"), "t_cell": clim.get("cell_max"), "t_inv": inv_temp or None,
        "ac_txt": ("機房冷氣運轉中" if ac.get("on") else "機房冷氣關機") if ac else "",
        "heater_txt": (hw.get("t") or ("開啟" if hw.get("st") == "on" else "")) if hw.get("st") in ("on", "off") else None,
        "home": home, "pi_ok": pi_ok, "mi_login": hm.get("login"), "mi_qr": hm.get("qr"),
    }


def mi_login_card(login, qr):
    """小米雲端需要重新登入時，在網站 (家人連結) 直接顯示 QR，不必在 LINE 裡找 (LINE 額度用完時訊息根本送不到)。"""
    if login != "need":
        return
    import html as _h
    if qr and qr.get("img"):
        left = max(0, round((qr.get("until") or 0) - datetime.now(TW_TZ).timestamp()) // 60)
        phone = (f'<br>只有手機：<a href="{_h.escape(qr["url"])}" target="_blank" style="color:#60A5FA">用手機瀏覽器打開這個連結</a>'
                 if qr.get("url") else "")
        st.markdown(f"""<div class="card" style="color:#E5E7EB;font-size:14px;line-height:1.8;display:flex;gap:16px;align-items:center;flex-wrap:wrap">
          <img src="{_h.escape(qr["img"])}" width="180" height="180" style="background:#fff;border-radius:8px;padding:6px">
          <div><b>🔑 樹莓派需要登入小米帳號</b>，登入後才看得到燈光、冷氣等家電（只讀取、不會控制）。<br>
          用<b>米家 App</b> 右上角「+」→「掃一掃」掃左邊的 QR，約 1 分鐘後重新整理本頁。<br>
          這張 QR 約 {left} 分鐘內有效，過期樹莓派會自動換一張新的。{phone}</div></div>""", unsafe_allow_html=True)
    else:
        st.markdown('<div class="card" style="color:#FBBF24;font-size:14px">🔑 樹莓派需要登入小米帳號：新的 QR 正在產生，'
                    '約 5 分鐘內重新整理本頁就會出現在這裡。</div>', unsafe_allow_html=True)


with tab_ov:
    try:
        _ov = overview_data()
        if home_authed():   # 私人 Gist 裡的擬真房子圖只給家人連結看；公開網址看到的是示意圖
            _ov["house_img_b64"] = load_house_render(get_secret("HOUSE_GIST_ID"), _live_tok, _ov["night"])
        mi_login_card(_ov.get("mi_login"), _ov.get("mi_qr"))
        components.html(home_overview.render(_ov), height=1080, scrolling=True)
    except Exception as _e:   # 新分頁出錯不能拖垮其他分頁
        st.warning(f"家庭總覽暫時無法顯示：{_e}")

with tab_home:
    _authed = home_authed()
    _hm = home_map.build(live, _authed)
    mi_login_card(_hm.get("login"), _hm.get("qr"))
    components.html(house_3d.render(live, _authed), height=624)
    _oth = house_3d.others_html(live, _authed)
    if _oth:
        st.html(_oth)
    st.html(smart_home.render(live))

with tab_pi:
    # 樹莓派本身的狀態：每次上傳一起帶過來
    pi = (live or {}).get("pi")
    if not pi:
        st.markdown('<div class="card" style="color:#94A3B8;">還沒有收到樹莓派的狀態資料（樹莓派更新程式後就會出現）。</div>',
                    unsafe_allow_html=True)
    else:
        age_s = (datetime.now(TW_TZ) - datetime.fromisoformat(live["time"])).total_seconds()
        online = age_s <= 180
        t_ = pi.get("cpu_temp")
        t_lvl = ("正常", "#34D399") if t_ is None or t_ < 65 else ("偏高", "#F59E0B") if t_ < 80 else ("過熱", "#EF4444")
        ram_pct = pi["ram_used_mb"] / pi["ram_total_mb"] * 100 if pi.get("ram_total_mb") else 0
        disk_pct = pi["disk_used_gb"] / pi["disk_total_gb"] * 100 if pi.get("disk_total_gb") else 0
        thr = pi.get("throttled", 0) or 0
        thr_txt = ("✅ 無" if thr == 0 else
                   ("⚠️ 目前" if thr & 0xF else "曾經") + "有" + "、".join(n for b, n in ((0, "電壓不足"), (2, "降速"), (3, "溫度限制"),
                                                                                   (16, "電壓不足"), (18, "降速"), (19, "溫度限制")) if thr >> b & 1))
        up = pi.get("uptime_h", 0)
        up_txt = f"{int(up // 24)} 天 {int(up % 24)} 小時" if up >= 24 else f"{up:.1f} 小時"

        def bar(pct, color):
            return (f'<div style="height:8px; background:#0F172A; border-radius:4px; overflow:hidden; margin-top:6px;">'
                    f'<div style="width:{min(pct, 100):.0f}%; height:100%; background:{color};"></div></div>')

        cards = [
            ("🌡️ CPU 溫度", f"{t_:.1f}" if t_ is not None else "—", "°C", t_lvl[1],
             f"{t_lvl[0]}（85°C 開始降速）" + (f" · 風扇 {pi['fan_rpm']:,} rpm" if pi.get("fan_rpm") is not None else ""),
             bar((t_ or 0) / 85 * 100, t_lvl[1])),
            ("⚙️ CPU 使用率", f"{pi.get('cpu_pct', 0):.0f}", "%", "#60A5FA", f"負載 {pi.get('load1', 0):.2f}（4 核心）",
             bar(pi.get("cpu_pct", 0), "#60A5FA")),
            ("🧠 記憶體", f"{ram_pct:.0f}", "%", "#A78BFA", f"{pi.get('ram_used_mb', 0):,} / {pi.get('ram_total_mb', 0):,} MB",
             bar(ram_pct, "#A78BFA")),
            ("💾 記憶卡", f"{disk_pct:.0f}", "%", "#F59E0B" if disk_pct > 85 else "#34D399",
             f"{pi.get('disk_used_gb', 0):.1f} / {pi.get('disk_total_gb', 0):.0f} GB", bar(disk_pct, "#F59E0B" if disk_pct > 85 else "#34D399")),
        ]
        st.markdown('<div class="grid2">' + "".join(
            f'<div class="card"><div class="kpi-label">{a}</div>'
            f'<div class="kpi-value" style="color:{c};">{v}<span class="kpi-unit">{u}</span></div>'
            f'<div class="kpi-sub">{sub}</div>{b}</div>' for a, v, u, c, sub, b in cards) + "</div>", unsafe_allow_html=True)
        st.markdown(f"""<div class="card" style="color:#CBD5E1; font-size:14px; line-height:1.9;">
          {"🟢 連線中" if online else "🔴 離線"}（最後回報 {datetime.fromisoformat(live["time"]):%H:%M:%S}，{age_s:.0f} 秒前）<br>
          ⏱️ 已連續運轉 {up_txt}<br>⚡ 電壓不足 / 降速紀錄：{thr_txt}
          <div style="color:#64748B; font-size:12px; margin-top:4px;">Raspberry Pi 5 · 每分鐘讀取逆變器、4 組電池與儲能室溫濕度並上傳；CPU 80°C 以上會用 LINE 通知</div>
        </div>""", unsafe_allow_html=True)
        # 診斷資訊 (只有家人連結看得到)：程式版本、自動更新、最近的紀錄，出門在外截圖給 Claude 就能除錯，不用 SSH
        if home_authed():
            import html as _h
            hm = (live or {}).get("home") or {}
            logs = pi.get("log") or []
            tou, ta = (live or {}).get("tou") or {}, (live or {}).get("tou_auto") or {}
            tou_txt = "還沒讀到"
            if tou.get("soc"):
                tou_txt = (f"{tou['t']}　時間段 1–6：" + "、".join(f"{v}%" for v in tou["soc"])
                           + f"　自動控制{'開啟' if ta.get('enabled') else '停用 ' + str(ta.get('disabled') or '')}"
                           + (f"　每顆 {ta['cell']:.2f} V" if ta.get("cell") else "") + f"　上次調整：{ta.get('last') or '無'}")
            st.markdown(f"""<div class="card" style="color:#CBD5E1; font-size:13px; line-height:1.7; margin-top:10px;">
              <b>🩺 診斷資訊</b>（只有家人連結看得到）<br>
              程式版本 <code>{_h.escape(str(pi.get("commit") or "—"))}</code>　自動更新 {_h.escape(str(pi.get("auto_update") or "還沒啟用"))}<br>
              小米雲端 {_h.escape(str(hm.get("login") or "—"))}　家電 {len(hm.get("devices") or [])} 台<br>
              放電下限 {_h.escape(tou_txt)}
              <div style="font-family:monospace; font-size:12px; color:#94A3B8; background:#0F172A; border-radius:8px;
                   padding:8px 10px; margin-top:6px; white-space:pre-wrap; max-height:340px; overflow:auto;">{
                _h.escape(chr(10).join(logs[-25:])) or "（還沒有紀錄）"}</div></div>""", unsafe_allow_html=True)

with tab_bat:
    # 4 組 JK BMS 電池：樹莓派即時資料 (15 分鐘內) 優先，否則用人工旁聽的快照 (data/bms_snapshot.json)
    snap = battery_page.load_snapshot()
    if live and not live.get("packs") and live.get("inverter"):
        st.markdown(f'<div style="color:#F59E0B; font-size:14px; font-weight:600; margin-bottom:6px;">⚠️ 樹莓派在線上，但目前讀不到電池 BMS（電池 RS485C 那條線），'
                    f'以下是 {datetime.fromisoformat(snap["time"]):%m/%d %H:%M} 的人工快照，不是即時資料</div>', unsafe_allow_html=True)
    if live and live.get("packs"):
        age = (datetime.now(TW_TZ) - datetime.fromisoformat(live["time"])).total_seconds() / 60
        if age <= 15:
            live["settings"] = live.get("settings") or (snap or {}).get("settings", {})
            snap = live
            if age > 3:   # 首頁 3 分鐘就改用雲端，這裡也要講清楚是舊資料，避免兩邊看起來矛盾
                st.markdown(f'<div style="color:#F59E0B; font-size:14px; font-weight:600; margin-bottom:6px;">⚠️ 樹莓派已經 {age:.0f} 分鐘沒有更新，'
                            f'以下是 {datetime.fromisoformat(live["time"]):%H:%M} 的資料，可能跟首頁 (原廠雲端) 不一樣</div>',
                            unsafe_allow_html=True)
        else:
            st.markdown(f'<div style="color:#F59E0B; font-size:13px; margin-bottom:6px;">⚠️ 樹莓派已經 {age:.0f} 分鐘沒有更新，'
                        '以下顯示上一次的人工快照</div>', unsafe_allow_html=True)
    st.html(battery_page.render(snap, live_soc=soc))

with tab_dev:
    if not curve.empty:
        ft = go.Figure()
        ft.add_hrect(y0=60, y1=70, fillcolor="#F59E0B", opacity=0.08, line_width=0)
        ft.add_hrect(y0=70, y1=90, fillcolor="#EF4444", opacity=0.08, line_width=0)
        # temp1 = 逆變器內部溫度、temp2 = 功率模組 (IPM)；IPM 熱容量小、靠風扇散熱，風扇啟停時會鋸齒狀起伏 (RS485 實測對照)
        ft.add_trace(go.Scatter(x=curve["time"], y=curve["inv_temp"].replace(0, np.nan), name="逆變器內部", line=dict(color="#E2E8F0", width=2)))
        ft.add_trace(go.Scatter(x=curve["time"], y=curve["inv_temp2"].replace(0, np.nan), name="功率模組 (IPM)", line=dict(color="#94A3B8", width=1.3, dash="dot")))
        ft.add_trace(go.Scatter(x=curve["time"], y=curve["bat_temp"].replace(0, np.nan), name="電池", line=dict(color=C_BAT, width=2)))
        ft.update_layout(**{**chart_layout, "height": 320}, xaxis=dict(showgrid=False, tickformat="%H:%M"),
                         yaxis=dict(gridcolor="#334155", title="°C", range=[15, 80]))
        st.plotly_chart(ft, width="stretch", theme=None)
        st.markdown('<div style="color:#94A3B8; font-size:13px;">' + "黃色區 60–70°C 偏高、紅色區 70°C 以上過高（逆變器）；電池（鋰鐵）10–35°C 為理想範圍。門檻為一般參考值，可依原廠規格調整。"
                   "逆變器夜間放電時溫度也會上升，屬正常現象。" + "</div>", unsafe_allow_html=True)

        # 電池電量與電壓：電量已去掉瞬間跳動，並標出手動校正 / BMS 重新估算
        fb = go.Figure()
        fb.add_trace(go.Scatter(x=curve["time"], y=curve["soc"], name="電量 %", line=dict(color=C_BAT, width=2.2)))
        if (curve["vbat"] > 0).any():
            fb.add_trace(go.Scatter(x=curve["time"], y=curve["vbat"].replace(0, np.nan), name="電壓 V", yaxis="y2",
                                    line=dict(color="#E2E8F0", width=1.3, dash="dot")))
            for v, txt, col in ((46.4, "46.4 V 電量校正為 0%", "#EF4444"), (55.2, "55.2 V 充滿校正點", "#10B981")):
                fb.add_hline(y=v, yref="y2", line=dict(color=col, width=1, dash="dash"), opacity=0.6,
                             annotation_text=txt, annotation_position="top left", annotation_font=dict(color=col, size=11))
        for t, a, b, kind in soc_jumps(curve):
            label = {"full": "✅ 充滿校正", "manual": "🔧 手動校正", "bms": "⚠️ BMS 重新估算"}[kind]
            fb.add_annotation(x=t, y=b, text=f"{label} {a:.0f}→{b:.0f}%",
                              showarrow=True, arrowhead=2, arrowcolor="#FBBF24", ay=-34, bgcolor="rgba(15,23,42,0.8)",
                              font=dict(color="#FDE68A", size=12))
        fb.update_layout(**{**chart_layout, "height": 300}, xaxis=dict(showgrid=False, tickformat="%H:%M"),
                         yaxis=dict(gridcolor="#334155", title="電量 %", range=[0, 105]),
                         yaxis2=dict(overlaying="y", side="right", showgrid=False, title="V", range=[44, 58]))
        st.plotly_chart(fb, width="stretch", theme=None)
        st.markdown('<div style="color:#94A3B8; font-size:13px;">'
                    "電量讀數偶爾會瞬間跳一下又回來，圖上已自動平滑。快充滿時電量一下跳到 100%（✅），是最高那顆電芯碰到 3.45 V、"
                    "BMS 把累積誤差校正回來，屬正常；白天往下跳是在 BMS App 寫入容量（🔧，BMS 會用電壓重估，不準）；"
                    "夜間的突降是 BMS 自己重新估算（⚠️，例如碰到每顆 2.90 V 校正成 0%）。"
                    "電壓在 20–90% 之間幾乎不動，看電量要以 BMS 為準；充滿後休息時每顆約 3.38–3.40 V（54 V 上下）是正常的。</div>", unsafe_allow_html=True)

    def diag_card(title, color, rows):
        rows_html = "".join(f'<div style="display:flex; justify-content:space-between; margin-bottom:7px; font-size:13px;">'
                            f'<span style="color:#94A3B8;">{k}</span><span style="color:#F8FAFC; font-family:monospace;">{v}</span></div>' for k, v in rows)
        return (f'<div class="card" style="border-top:3px solid {color}; height:100%;">'
                f'<div style="color:{color}; font-weight:700; margin-bottom:10px;">{title}</div>{rows_html}</div>')

    d1, d2, d3 = st.columns(3)
    d1.markdown(diag_card("☀️ 太陽能陣列 (MPPT)", C_PV, [
        (f"PV{i} 電壓 / 功率", f"{f(f'vpv{i}'):.0f} V / {f(f'ppv{i}'):.0f} W") for i in (1, 2, 3)
    ]), unsafe_allow_html=True)
    d2.markdown(diag_card("🔋 電池", C_BAT, [
        ("電量 / 電壓", f"{soc} % / {f('vbat'):.1f} V"),
        ("目前狀態", f"充電 {p_charge * 1000:.0f} W" if p_charge > 0.02 else f"放電 {p_discharge * 1000:.0f} W" if p_discharge > 0.02 else "待機 0 W"),
        # 儲能度數：BMS 容量 4 組 x 323 Ah (≈ 66 度) x SOC；逆變器的電流 / 充電計數只算到主機那組，不顯示
        ("目前儲存", f"{soc * solar_core.BATT_KWH_PER_PCT:.1f} / {BAT_KWH:.0f} 度"),
        ("還差多少充滿", (lambda need: "已充滿" if soc >= 99 else
                          f"{need:.1f} 度" + (f"（照目前速度約 {need / p_charge:.1f} 小時）"
                                              if p_charge >= 1.0 and need / p_charge <= 12 else ""))(
                              (100 - soc) * solar_core.BATT_KWH_PER_PCT)),
        (f"距離 {DISCHARGE_FLOOR}% 還剩", f"{max(soc - DISCHARGE_FLOOR, 0) * solar_core.BATT_KWH_PER_PCT * solar_core.DISCHARGE_EFF:.1f} 度"),
        ("今日充 / 放電", (f"{_tc:.1f} / {_td:.1f} kWh"
                          if (_tc := _today_kwh("charge")) is not None and (_td := _today_kwh("discharge")) is not None
                          else "—")),
        ("溫度（主機那組）", f"{bat_temp:.1f} °C"),
    ]), unsafe_allow_html=True)
    # 家裡的負載接在逆變器的備援 (EPS) 輸出：平常家中用電都經過這裡 (L1 + L2)；
    # 電池到放電下限時逆變器切到旁路，台電經內部繼電器直接供電給家裡，這裡就量不到 (接近 0)
    eps_w = f("upsPac1") + f("upsPac2")
    eps_txt = f"{eps_w:.0f} W" + ("（台電直供中）" if eps_w < 50 and p_buy > 0.05
                                  else f"（L1 {f('upsPac1'):.0f} / L2 {f('upsPac2'):.0f}）" if f("upsPac2") > 0 else "")
    d3.markdown(diag_card("⚡ 市電 / 逆變器供電", C_GRID, [
        ("電網電壓 L1 / L2", f"{f('vac1'):.1f} / {f('vac2'):.1f} V"),
        ("電網頻率", f"{f('fac'):.2f} Hz"),
        ("逆變器送進家裡", eps_txt),
    ]), unsafe_allow_html=True)

with tab_trend:
    daily, fc_log = load_archive()
    if daily.empty:
        st.markdown('<div class="card" style="color:#94A3B8;">還沒有存檔資料。</div>', unsafe_allow_html=True)
    else:
        # 只用 5 分鐘明細積分的日子 (Growatt 電站日報偏低約 3 成且每天誤差很大，不拿來比)
        d = daily[daily["source"] != "plant"].copy()
        if not curve.empty:   # 加上今天 (即時)
            d = pd.concat([d[d["date"] < pd.Timestamp(now_tw.date())],
                           pd.DataFrame([{**solar_core.daily_summary(curve, source="today"), "date": pd.Timestamp(now_tw.date())}])])
        d = d.sort_values("date").reset_index(drop=True)
        # 今天的摘要在資料不足時 (例如半夜) 會有空字串，全部轉成數字，避免加總時型別錯誤
        # 存檔還沒有新欄位 (例如剛加上的板子檢查)、半夜又還沒有今天的資料時，缺的欄位補空值，避免 KeyError
        num = [c for c in solar_core.DAILY_COLUMNS if c not in ("date", "source")]
        d = d.reindex(columns=list(dict.fromkeys(list(d.columns) + num)))
        d[num] = d[num].apply(pd.to_numeric, errors="coerce")
        # 正常年是改線後的配置；改線前 PV2 東西混串約少 6%
        d["normal"] = d["date"].dt.month.map(solar_core.CLIMATE_DAILY) * np.where(d["date"] < pd.Timestamp("2026-10-22"), 0.94, 1.0)
        span = st.radio("期間", ["近 30 天", "近 90 天", "全部"], horizontal=True, label_visibility="collapsed", key="trend_span")
        days_back = {"近 30 天": 30, "近 90 天": 90}.get(span)
        v = d[d["date"] > d["date"].max() - pd.Timedelta(days=days_back)] if days_back else d

        # KPI：本月
        m = d[d["date"].dt.to_period("M") == pd.Timestamp(now_tw.date()).to_period("M")]
        full_m = m[m["source"] != "today"]
        avg = full_m["pv"].mean() if len(full_m) else float("nan")
        normal = full_m["normal"].mean() if len(full_m) else solar_core.CLIMATE_DAILY[now_tw.month]
        self_rate = 1 - m["buy"].sum() / m["load"].sum() if m["load"].sum() > 0 else float("nan")
        # 預測的是板子「發得出來」的量：電池滿了、家裡用不完被限發的部分也算進去再比，才不會把限發當成預測誤差
        fc_join = fc_log.merge(d[["date", "pv", "lost", "points"]], on="date", suffixes=("_fc", "")) if not fc_log.empty else pd.DataFrame()
        fc_join = fc_join[fc_join["points"] >= 270] if not fc_join.empty else fc_join
        fc_err = (((fc_join["pv"] + fc_join["lost"].fillna(0)) / fc_join["pv_fc"] - 1).abs().tail(30).mean()
                  if len(fc_join) else float("nan"))
        # ⏱️ 運轉時間：啟用至今，累計發電 = 有完整資料的實測 + 之前的電站日報 (偏低約 3 成，x1.24 修正)
        life_kwh = d["pv"].sum() + float(daily[(daily["source"] == "plant") & (daily["date"] < d["date"].min())]["pv"].sum()) * 1.24
        # 原廠逆變器的累計總量比較準，有的話優先用
        life = solar_core.lifetime_stats(s, BAT_KWH)
        if life:
            life_kwh = life["pv"]
        units = [(_ry, "年"), (_rm, "個月"), (_rd, "天")]
        big = "".join(f'<span style="font-size:34px; font-weight:800; color:#F8FAFC;">{n}</span>'
                      f'<span style="font-size:15px; color:#94A3B8; margin:0 14px 0 4px;">{u}</span>' for n, u in units if n or u == "天")
        st.markdown(f"""<div class="card" style="margin-top:6px; display:flex; flex-wrap:wrap; align-items:center; gap:10px 32px; border-left:4px solid #FDE68A;">
          <div><div class="kpi-label">⏱️ 系統已運轉</div><div style="margin-top:2px;">{big}</div>
            <div class="kpi-sub">{solar_core.INSTALL_DATE:%Y/%m/%d} 開始發電 · 共 {run_days:,} 天</div></div>
          <div style="color:#CBD5E1; font-size:14px; line-height:1.9;">
            ☀️ 累計發電約 <b>{life_kwh:,.0f} 度</b>（平均每天 {life_kwh / max(run_days, 1):.1f} 度）<br>
            🌳 減少碳排約 <b>{life_kwh * 0.474 / 1000:,.1f} 公噸</b> CO₂（台電 2024 年電力排碳係數 0.474 kg/度）</div>
        </div>""", unsafe_allow_html=True)
        if life:
            # 安裝至今的累計 (逆變器內部計數)：自給率、電池循環、充放電來回效率
            cells = [
                ("🏠 安裝至今自給率", f"{life['self_rate'] * 100:.1f}%", f"用電 {life['load']:,.0f} 度，台電只占 {life['buy']:,.0f} 度"),
                ("🔁 電池等效循環", f"{life['cycles']:,.0f} 次", f"累計放電 {life['discharge']:,.0f} 度 ÷ {BAT_KWH:.0f} 度；LF314 標稱 8,000 次以上"),
                ("🔋 電池組", f"{BAT_KWH:.0f} 度", f"{solar_core.BATT_PACKS} 組 × {solar_core.BATT_AH} Ah（EVE LF314 16 串，BMS 實測容量設定）"),
                ("📤 賣回台電", f"{life['sell']:,.1f} 度", "電幾乎都自己用掉"),
            ]
            st.markdown('<div class="grid3" style="display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:10px; margin-top:10px;">'
                        + "".join(f'<div class="card" style="margin:0;"><div class="kpi-label">{a}</div>'
                                  f'<div style="font-size:26px; font-weight:800; color:#F8FAFC; margin:2px 0;">{b}</div>'
                                  f'<div class="kpi-sub">{c}</div></div>' for a, b, c in cells)
                        + f'</div><div style="color:#64748B; font-size:12px; margin-top:6px;">逆變器內部累計（{solar_core.INSTALL_DATE:%Y/%m/%d} 至今）。'
                        '逆變器只讀得到主機那一組電池的充電電流，充放電計數不準，所以不再顯示來回效率</div>',
                        unsafe_allow_html=True)
        st.markdown('<div class="section-title" style="margin-top:22px;">⚡ 本月概況</div>', unsafe_allow_html=True)
        k1, k2, k3, k4 = st.columns(4)
        k1.markdown(kpi("本月發電", f"{m['pv'].sum():.0f}", "kWh", C_PV, f"{len(m)} 天（含今天）"), unsafe_allow_html=True)
        k2.markdown(kpi("本月平均每天", f"{avg:.1f}" if avg == avg else "—", "kWh", C_PV,
                        f"正常年約 {normal:.0f} kWh（{avg / normal * 100 - 100:+.0f}%）" if avg == avg else f"正常年約 {normal:.0f} kWh"), unsafe_allow_html=True)
        k3.markdown(kpi("本月自給率", f"{self_rate * 100:.0f}" if self_rate == self_rate else "—", "%", C_BAT,
                        f"台電 {m['buy'].sum():.1f} / 用電 {m['load'].sum():.0f} kWh"), unsafe_allow_html=True)
        k4.markdown(kpi("預測誤差", f"{fc_err * 100:.0f}" if fc_err == fc_err else "—", "%", "#FDE68A",
                        f"近 {min(len(fc_join), 30)} 天平均" if len(fc_join) else "存檔累積幾天後顯示"), unsafe_allow_html=True)

        # 省下的電費 (台電表燈累進電價；沒有太陽能時全部向台電買 − 實際向台電買)
        mm = d.assign(month=d["date"].dt.to_period("M")).groupby("month").agg(
            days=("pv", "size"), pv=("pv", "sum"), load=("load", "sum"), buy=("buy", "sum"), lost=("lost", "sum"),
            normal=("normal", "mean")).reset_index()
        mm["avg"] = mm["pv"] / mm["days"]
        mm[["saved", "without", "bill"]] = [solar_core.monthly_savings(r.load, r.buy, r.month.month, r.days, r.month.days_in_month)
                                            for r in mm.itertuples()]
        measured_saved = mm["saved"].sum()
        # 安裝 (2024/11/19) 到有完整資料前：只有 Growatt 電站日報 (偏低約 3 成，取不修正與修正後的中間值 x1.24)，
        # 乘上有完整資料期間「每發 1 度省下的錢」推估
        early = daily[(daily["source"] == "plant") & (daily["date"] < d["date"].min())]
        early_kwh = float(early["pv"].sum()) * 1.24
        early_saved = early_kwh * measured_saved / d["pv"].sum() if d["pv"].sum() else 0.0
        total_saved = measured_saved + early_saved
        this_m = mm.iloc[-1]
        try:
            cost_default = int(st.query_params.get("cost", 200_000))
        except ValueError:
            cost_default = 200_000
        # 💰 省電與回本：三張卡片 (本月省下 / 累計省下 / 還差) + 進度條；總花費放在可收合的設定裡
        box = st.container()   # 卡片與進度條先佔位，設定總花費的欄位放在下面
        with st.expander("⚙️ 修改系統總花費"):
            cost = st.number_input("系統總花費（元）", 0, 5_000_000, cost_default, step=10_000, key="sys_cost",
                                   help="板子、逆變器、電池、配電、施工全部加總；用來計算回收進度")
            if cost != cost_default:
                st.query_params["cost"] = str(cost)
        per_day = measured_saved / len(d)
        remain = max(cost - total_saved, 0)
        box.markdown(f"""<div class="section-title" style="margin-top:26px;">💰 省電與回本</div>
        <div class="grid3">
          {kpi("本月省下電費", f"{this_m.saved:,.0f}", "元", "#34D399", f"沒有太陽能約 {this_m.without:,.0f} 元 · 實際約 {this_m.bill:,.0f} 元")}
          {kpi("安裝至今累計省下", f"{total_saved:,.0f}", "元", "#34D399", f"實測 {measured_saved:,.0f} + 推估 {early_saved:,.0f}")}
          {kpi("離回本還差", f"{remain:,.0f}", "元", "#F59E0B",
               f"總花費 {cost:,.0f} 元 · 約 {remain / per_day / 365:.1f} 年" if cost and per_day > 0 else "請在下方設定總花費")}
        </div>""", unsafe_allow_html=True)
        if cost > 0:
            done = total_saved / cost
            box.markdown(f"""<div class="card" style="margin-top:12px; margin-bottom:8px;">
              <div style="display:flex; justify-content:space-between; color:#E2E8F0; font-size:14px;">
                <span>💰 已回收 <b>{done * 100:.1f}%</b></span><span style="color:#94A3B8;">{total_saved:,.0f} / {cost:,.0f} 元</span></div>
              <div style="background:#0F172A; border-radius:8px; height:16px; margin:10px 0; overflow:hidden;">
                <div style="width:{min(done, 1) * 100:.1f}%; height:100%; background:linear-gradient(90deg,#10B981,#34D399);"></div></div>
              <div style="color:#94A3B8; font-size:13px;">目前每天平均省 {per_day:,.0f} 元，一年約 {per_day * 365:,.0f} 元</div>
              <div style="color:#64748B; font-size:12px; margin-top:6px; line-height:1.6;">{d['date'].min():%Y/%m/%d} 以前沒有完整資料，依 Growatt 電站日報（修正少算的部分）推估約 {early_saved:,.0f} 元。
                夏天電價較高、冬天發電較少，每天平均省多少會隨季節變動，累積滿一年後會更準。</div>
            </div>""", unsafe_allow_html=True)

        # 每月報告：上個月 (完整) 與本月至今
        def month_report(r, label):
            vs = r.avg / r.normal * 100 - 100
            self_r = (1 - r.buy / r.load) * 100 if r.load else 0
            return (f"<b>{label}</b>：發電 <b>{r.pv:,.0f} 度</b>（平均每天 {r.avg:.1f} 度，比正常年{'好' if vs >= 0 else '少'} {abs(vs):.0f}%），"
                    f"用電 {r.load:,.0f} 度，自給率 <b>{self_r:.0f}%</b>，向台電買 {r.buy:.0f} 度，省下約 <b>{r.saved:,.0f} 元</b>")
        lines = [month_report(this_m, f"{this_m.month.month} 月至今（{this_m.days} 天）")]
        if len(mm) > 1:
            last = mm.iloc[-2]
            lines.append(month_report(last, f"{last.month.month} 月" + ("" if last.days >= last.month.days_in_month - 1 else f"（{last.days} 天）")))
        st.markdown('<div class="section-title" style="margin-top:26px;">📋 每月報告</div>'
                    '<div class="card" style="color:#CBD5E1; font-size:14px; line-height:1.9;">📋 '
                    + "<br>📋 ".join(lines) + "</div>", unsafe_allow_html=True)

        # 系統健康：東西兩串比例、實測 ÷ 預測 (系統效率) 每月追蹤
        alerts = solar_core.string_ratio_alerts(d, fc_log)
        ok = d[(d["points"] >= 270) & (d["lost"].fillna(0) < 0.5)].merge(fc_log[["date", "pv"]], on="date", suffixes=("", "_fc")) \
            if not fc_log.empty else pd.DataFrame()
        if len(ok):
            pr = ok.assign(month=ok["date"].dt.to_period("M")).groupby("month").agg(a=("pv", "sum"), f=("pv_fc", "sum"), n=("pv", "size"))
            pr_txt = "　".join(f"{m_.month} 月 <b>{r.a / r.f * 100:.0f}%</b><span style='color:#64748B'>（{r.n} 天）</span>" for m_, r in pr.iterrows())
        else:
            pr_txt = "<span style='color:#64748B'>每天存檔預測後開始累積</span>"
        recent = alerts[alerts["date"] >= d["date"].max() - pd.Timedelta(days=7)]
        if len(recent):
            hl = "、".join(f"{r.date:%m/%d}（西/東 {r.ratio:.2f} 倍）" for r in recent.itertuples())
            health = f"<span style='color:#F59E0B;'>⚠️ 近 7 天東西兩串比例跟預測差超過 15%：{hl}，請確認是否有遮蔭、髒污或接頭鬆脫</span>"
        else:
            health = "<span style='color:#34D399;'>✅ 近 7 天東西兩串比例正常</span>"
        # 每串板子檢查：中午兩串工作電壓比對 (近似 I-V 檢測)、清晨開路電壓、最高電壓
        sh = d.dropna(subset=["vmp_diff"]).sort_values("date").tail(7) if "vmp_diff" in d else pd.DataFrame()
        if len(sh):
            r = sh.iloc[-1]
            per = solar_core.PANEL["n"]
            _v = lambda x: f"{x:.0f}" if x == x else "—"
            ok_v = abs(r.vmp_diff) <= 5
            vmax_all = float(d["vmax"].max())
            panel_txt = (f"<span style='color:{'#34D399' if ok_v else '#F59E0B'};'>{'✅' if ok_v else '⚠️'} 板子檢查（{r.date:%m/%d} 中午工作電壓）："
                         f"西 {r.vmp1:.0f} V / 東 {r.vmp3:.0f} V，每片 {r.vmp1 / per:.1f} / {r.vmp3 / per:.1f} V，差 {r.vmp_diff:+.1f}%</span>"
                         f"<br><span style='color:#94A3B8;'>近 7 天差異：" + "　".join(f"{x.date:%m/%d} {x.vmp_diff:+.1f}%" for x in sh.itertuples())
                         + f"<br>清晨開路電壓 西 {_v(r.voc1)} / 東 {_v(r.voc3)} V · 最高電壓 {vmax_all:.0f} V（逆變器上限 {solar_core.INV_MAX_DC_V} V）</span>")
        else:
            panel_txt = "<span style='color:#64748B'>板子檢查：每天存檔後開始累積</span>"
        bc = solar_core.BMS_CHECK
        bms_txt = (f"<span style='color:#34D399;'>✅ 電池 BMS 檢查（{bc['date'][5:].replace('-', '/')} 人工旁聽）：{bc['packs']} 組 {bc['cells']} 顆電芯"
                   f"壓差最大 {bc['delta_mv_max']} mV、溫度 {bc['temp_range'][0]:.0f}–{bc['temp_range'][1]:.0f}°C、SOH {bc['soh']}%，"
                   f"充電時各組電流 {bc['charge_a'][0]:.0f}–{bc['charge_a'][1]:.0f} A 很平均</span>"
                   f"<br><span style='color:#94A3B8;'>BMS 設定 {bc['settings']}</span>")
        faults = solar_core.fault_codes(s)
        fault_txt = ("<span style='color:#EF4444;'>🚨 逆變器回報：" + "、".join(f"{n} = {v}" for _, n, v in faults)
                     + "，請到 ShinePhone App 查看代碼說明</span>") if faults else "<span style='color:#34D399;'>✅ 逆變器沒有故障或警告碼</span>"
        st.markdown(f"""<div class="section-title" style="margin-top:26px;">🩺 系統健康</div>
        <div class="card" style="color:#CBD5E1; font-size:14px; line-height:1.9;">{fault_txt}<br>{health}<br>{panel_txt}<br>{bms_txt}<br>實測 ÷ 預測（每月，只算沒限發的完整日子）：{pr_txt}
          <div style="color:#64748B; font-size:12px;">這個比例幾個月下來持續往下掉 5% 以上，代表板子可能髒了或開始衰退，可以考慮清洗。<br>
          板子檢查：兩串都是 12 片，中午溫度接近，工作電壓應該幾乎一樣；一顆旁路二極體導通少約 2.8%、整片沒作用少約 8%，連續兩天差超過 5% 會通知</div>
        </div>""", unsafe_allow_html=True)

        # 每日發電：兩組堆疊 + 正常年 + 預測
        fd_ = go.Figure()
        for col, name, color in (("pv1", "PV1 西坡", "#3B82F6"), ("pv3", "PV3 東坡", "#F59E0B"), ("pv2", "PV2（改線前混串）", "#64748B")):
            if v[col].fillna(0).sum() > 0:
                fd_.add_trace(go.Bar(x=v["date"], y=v[col].where(v[col] > 0), name=name, marker_color=color))   # 0 的不顯示在提示框
        # 電池充滿、家裡也用不完而被限發的太陽能 (晴天推估)：疊在發電量上面，用斜線表示「本來可以發、但浪費掉」
        if v["lost"].fillna(0).sum() > 0:
            # 明確指定從當天總發電量往上疊 (前面有整欄空值的 PV2 時，Plotly 的自動堆疊會把它畫回 0)
            fd_.add_trace(go.Bar(x=v["date"], y=v["lost"].where(v["lost"] >= 0.1), base=v["pv"], name="浪費掉（電池滿、限發）",
                                 marker=dict(color="rgba(148,163,184,0.12)", line=dict(color="#94A3B8", width=1),
                                             pattern=dict(shape="/", fgcolor="#94A3B8", size=6)),
                                 hovertemplate="浪費約 %{y:.1f} kWh<extra></extra>"))
        # 當天實際總發電：放在長條頂端的白色短線，提示框裡可以直接跟預測比
        fd_.add_trace(go.Scatter(x=v["date"], y=v["pv"], name="當天實際", mode="markers",
                                 marker=dict(color="#F8FAFC", size=14, symbol="line-ew-open", line=dict(width=2, color="#F8FAFC"))))
        fd_.add_trace(go.Scatter(x=v["date"], y=v["normal"], name="正常年平均", mode="lines",
                                 line=dict(color="#94A3B8", width=1.5, dash="dot", shape="hv")))
        if not fc_log.empty:
            fv = fc_log[fc_log["date"].between(v["date"].min(), v["date"].max())]
            fd_.add_trace(go.Scatter(x=fv["date"], y=fv["pv"], name="當天預測", mode="markers",
                                     marker=dict(color="#FDE68A", size=7, symbol="diamond")))
        # 今天還沒結束：長條只到現在，跟「整天」的預測比會看起來差很多，標註清楚
        _today = v[v["source"] == "today"]
        if len(_today):
            _r = _today.iloc[-1]
            fd_.add_annotation(x=_r["date"], y=_r["pv"], text=f"今天<br>到 {now_tw:%H:%M}", showarrow=False,
                               yanchor="bottom", yshift=14, font=dict(color="#FDE68A", size=10))
        rewire = pd.Timestamp("2026-10-22")
        if v["date"].min() <= rewire <= v["date"].max():
            fd_.add_vline(x=rewire, line=dict(color="#E2E8F0", width=1, dash="dot"))
            fd_.add_annotation(x=rewire, y=1, yref="paper", text="改線", showarrow=False, xanchor="left", yanchor="top",
                               font=dict(color="#E2E8F0", size=11))
        fd_.update_layout(**{**chart_layout, "height": 320}, barmode="stack", bargap=0.15,
                          xaxis=dict(showgrid=False), yaxis=dict(gridcolor="#334155", title="每天 kWh", rangemode="tozero"))
        st.plotly_chart(fd_, width="stretch", theme=None)

        # 每月摘要
        rows_html = "".join(
            f"<tr><td>{r.month}</td><td>{r.days}</td><td><b>{r.pv:.0f}</b></td><td>{r.avg:.1f}"
            f"<span style='color:#64748B'>（正常 {r.normal:.0f}，{r.avg / r.normal * 100 - 100:+.0f}%）</span></td>"
            f"<td>{r.load:.0f}</td><td>{r.buy:.1f}</td><td>{(1 - r.buy / r.load) * 100 if r.load else 0:.0f}%</td><td>{r.lost:.0f}</td><td>{r.saved:,.0f}</td></tr>"
            for r in mm.iloc[::-1].itertuples())
        st.markdown(f"""<div class="card" style="overflow-x:auto;"><table style="width:100%; color:#CBD5E1; font-size:13px; border-collapse:collapse;">
          <tr style="color:#94A3B8; text-align:left;"><th>月份</th><th>天數</th><th>發電 kWh</th><th>平均每天</th><th>用電</th><th>台電</th><th>自給率</th><th>限發估計</th><th>省下元</th></tr>
          {rows_html}</table></div>""", unsafe_allow_html=True)
        st.markdown('<div style="color:#94A3B8; font-size:13px; margin-top:6px;">'
                    "每天凌晨自動存檔前一天的總量（只存每日總量，不存 5 分鐘明細）。從 2026/7/28 起以逆變器 5 分鐘資料計算；"
                    "Growatt 電站日報偏低約 3 成且每天誤差很大，所以更早的資料不列入比較。"
                    "「正常年」是過去 10 年天氣套用本系統配置推算的平均（改線前扣掉混串損失 6%），沒有扣掉電池充滿後的限發，所以限發多的月份會偏低；白色短線是當天實際總發電、黃色菱形是當天凌晨的發電預測（整天）。最右邊的「今天」只算到現在，太陽下山後才能跟預測比。"
                    "省下的電費依台電表燈累進電價（6–9 月夏月）計算：沒有太陽能時這個月全部向台電買的電費，減去實際向台電買的電費（每期最低 200 元）。</div>", unsafe_allow_html=True)

st.markdown("<div style='height: 40px;'></div>", unsafe_allow_html=True)

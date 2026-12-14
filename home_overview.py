"""🏡 家庭總覽：暗色玻璃風的一頁總覽 (參考 Home Assistant 社群的儀表板樣式)。

左邊：天氣與家中狀態摘要；上方：電池 / 太陽能 / 台電 / 用電四張卡；中間：房子圖疊上即時數字；
下方：今天每小時發電與用電、各處溫度。所有數字都由 app.py 算好傳進來 (跟其他分頁同一套口徑)，這裡只負責排版。

房子圖：assets/house_render.jpg (5090 工作站用 Blender 依外觀照片算出的擬真圖) 存在時用它，
否則先用下面的向量示意圖 (4 層透天、人字屋頂、東西兩坡太陽能板)。
callout 位置用圖片寬高的百分比，換成擬真圖時只要改 CALLOUT_POS。
"""
import base64
import html
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
RENDER_PATH = os.path.join(HERE, "assets", "house_render.jpg")
RENDER_NIGHT_PATH = os.path.join(HERE, "assets", "house_render_night.jpg")

# 標籤指到房子哪裡 (left %, top %)；擬真圖換上後依圖調整
# 擬真渲染圖（render/build_house.py 的固定機位，16:10）上的位置
CALLOUT_POS_RENDER = {   # v9 主鏡頭 (W/2-6, -19.5, 16.5)
    "pv": (42, 6),        # 4F 屋頂太陽能板（標籤在左側）
    "batt": (46, 18),     # 4F 露台後太陽能機房
    "heater": (53, 57),   # 2F 前陽台電熱水器
    "grid": (63, 86),     # 1F 車棚右柱電表
    "load": (47, 40),     # 屋內用電 (3F)
}
CALLOUT_LEFT_RENDER = {"pv"}   # 這些標籤畫在點的左邊 (屋頂太靠圖片上緣)
CALLOUT_POS = {
    "pv": (52, 16),       # 4F 鐵皮屋人字屋頂兩坡太陽能板
    "batt": (59, 27),     # 4F 太陽能機房 (逆變器、電池)
    "heater": (42, 58),   # 2F 前陽台熱水器
    "grid": (68, 78),     # 1F 右側柱子台電電表
    "load": (52, 42),     # 屋內用電
}

C_PV, C_BAT, C_GRID, C_LOAD = "#F3CF8E", "#7FD99A", "#93C5FD", "#F9A8D4"

_CSS = """
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:transparent;font-family:"Noto Sans TC","PingFang TC","Microsoft JhengHei",system-ui,sans-serif;color:#E5E7EB}
.bg{position:relative;border-radius:18px;overflow:hidden;padding:12px;
  background:radial-gradient(1200px 700px at 70% -10%,#1f3a2a 0%,#0e1c15 55%,#0b1410 100%);}
.bg:before{content:"";position:absolute;inset:0;pointer-events:none;opacity:.55;
  background:radial-gradient(40% 30% at 15% 80%,rgba(52,211,153,.18),transparent 70%),
             radial-gradient(35% 25% at 85% 20%,rgba(251,191,36,.10),transparent 70%);}
.layout{position:relative;display:grid;grid-template-columns:200px 1fr;gap:12px}
.glass{background:rgba(20,38,28,.70);border:1px solid rgba(214,232,220,.14);border-radius:14px;
  backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);box-shadow:0 8px 30px rgba(0,0,0,.35)}
.side{padding:12px;display:flex;flex-direction:column;gap:10px}
.wx{display:flex;align-items:flex-end;gap:8px}
.wx .t{font-size:38px;font-weight:300;line-height:1}
.wx .t small{font-size:16px;color:#9CA3AF}
.wx .ic{font-size:26px}
.mini{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.mini div{background:rgba(255,255,255,.05);border-radius:9px;padding:6px 8px}
.mini b{display:block;font-size:15px;font-weight:600}
.mini span{font-size:10px;color:#9CA3AF;letter-spacing:.5px}
.nav{display:flex;flex-direction:column;gap:2px;margin-top:4px}
.nav div{display:flex;justify-content:space-between;align-items:center;padding:7px 9px;border-radius:9px;font-size:12px;color:#D1D5DB}
.nav div.act{background:rgba(52,211,153,.14);color:#F9FAFB}
.nav em{font-style:normal;font-size:11px;color:#9CA3AF}
.nav em.on{color:#FDE68A}
.main{display:flex;flex-direction:column;gap:12px;min-width:0}
.top{display:flex;justify-content:space-between;align-items:center;padding:8px 14px}
.top h1{margin:0;font-size:17px;font-weight:600}
.chips{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.chip{font-size:11px;padding:3px 9px;border-radius:999px;background:rgba(255,255,255,.07);color:#D1D5DB;white-space:nowrap}
.chip.ok{color:#6EE7B7;background:rgba(16,185,129,.15)} .chip.warn{color:#FCD34D;background:rgba(245,158,11,.15)}
.ps{padding:12px 14px}
.lbl{font-size:10px;letter-spacing:1.5px;color:#9CA3AF;text-transform:uppercase}
.ps .say{font-size:12px;color:#A7F3D0;margin:4px 0 10px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}
.num,.v,.wx .t,.kv b,.mini b{font-family:"Space Grotesk","Noto Sans TC",sans-serif;font-variant-numeric:tabular-nums}
.card{background:rgba(255,255,255,.045);border:1px solid rgba(255,255,255,.07);border-radius:11px;padding:10px 12px;min-width:0}
.card .v{font-size:24px;font-weight:500;line-height:1.15}
.card .v small{font-size:13px;color:#9CA3AF;margin-left:3px}
.card .s{font-size:10px;letter-spacing:1px;color:#9CA3AF;margin-top:3px}
.seg{display:flex;gap:3px;margin-top:8px}
.seg i{flex:1;height:9px;border-radius:2px;background:rgba(255,255,255,.1)}
.mid{display:grid;grid-template-columns:1.6fr 1fr;gap:12px}
.house{position:relative;min-height:330px;overflow:hidden;padding:0;background:linear-gradient(#0b1420,#102a24)}
.house img,.house svg.art{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.house.r{container-type:size;height:420px}
.house .stage{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:min(100cqw,160cqh);height:min(100cqh,62.5cqw)}
.co{position:absolute;transform:translate(-50%,-100%);text-align:center;pointer-events:none}
.co .b{font-size:13px;font-weight:600;padding:3px 9px;border-radius:8px;background:rgba(6,12,10,.72);
  border:1px solid rgba(255,255,255,.14);white-space:nowrap;backdrop-filter:blur(6px)}
.co .b small{display:block;font-size:9px;font-weight:400;letter-spacing:1px;color:#9CA3AF}
.co .ln{width:1px;height:22px;margin:0 auto;background:linear-gradient(rgba(255,255,255,.55),rgba(255,255,255,0))}
.co .dot{width:7px;height:7px;border-radius:50%;margin:-2px auto 0;box-shadow:0 0 10px currentColor}
.co.lf{display:flex;align-items:center;transform:translate(calc(-100% + 4px),-50%)}
.co.lf .ln{width:22px;height:1px;margin:0;background:linear-gradient(90deg,rgba(255,255,255,0),rgba(255,255,255,.55))}
.co.lf .dot{margin:0 0 0 -2px;flex:none}
.hnote{position:absolute;left:12px;bottom:10px;right:12px;display:flex;justify-content:center}
.hnote span{font-size:11px;color:#D1D5DB;background:rgba(6,12,10,.7);padding:5px 12px;border-radius:999px;border:1px solid rgba(255,255,255,.1)}
.today{padding:12px 14px;display:flex;flex-direction:column;gap:10px}
.kv{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.kv div{background:rgba(255,255,255,.04);border-radius:10px;padding:8px 10px}
.kv b{display:block;font-size:20px;font-weight:500}
.kv b small{font-size:11px;color:#9CA3AF;margin-left:2px}
.kv span{font-size:10px;color:#9CA3AF}
.bars{display:flex;align-items:flex-end;gap:2px;height:84px;padding-top:4px}
.bars .h{flex:1;display:flex;flex-direction:column;justify-content:flex-end;gap:1px;height:100%;position:relative}
.bars .h i{display:block;border-radius:2px 2px 0 0}
.bars .h.now:after{content:"";position:absolute;left:-1px;right:-1px;top:0;bottom:0;border:1px solid rgba(255,255,255,.35);border-radius:3px}
.axis{display:flex;justify-content:space-between;font-size:9px;color:#6B7280}
.legend{display:flex;gap:10px;font-size:10px;color:#9CA3AF}
.legend i{display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:4px;vertical-align:middle}
.temps{padding:12px 14px}
.trow{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:8px}
.trow .card .v{font-size:22px}
.foot{font-size:10px;color:#6B7280;text-align:right;padding:0 4px}
@media (max-width:760px){
  .layout{grid-template-columns:1fr}
  .side{display:grid;grid-template-columns:1fr 1fr;gap:8px}
  .nav{grid-column:1/-1}
  .mid{grid-template-columns:1fr}
  .trow{grid-template-columns:1fr 1fr}
  .house{min-height:300px}
  .house.r{height:62vw;min-height:0}
  .co .b small{display:none}
  .co .b{font-size:12px}
}
"""


def _e(x):
    return html.escape(str(x))


def _kw(w):
    """W → 顯示字串：1 kW 以下用 W，以上用 kW (小數 2 位)。"""
    if w is None:
        return "—", ""
    return (f"{w * 1000:,.0f}", "W") if abs(w) < 1 else (f"{w:,.2f}", "kW")


def _house_svg(night):
    """澔宸小窩正面示意圖 (依 2026-12 外觀照片重畫)：1F 不鏽鋼車棚與側門、2F 白色鐵窗、
    2F/3F 之間白色寶瓶欄杆、3F 拱形鐵窗、頂樓女兒牆、4F 退縮鐵皮屋 (人字屋頂兩坡太陽能板)、
    右側柱子上的台電電表。白色小方磚外牆。換成 Blender 擬真圖後就不會用到。"""
    glow = "#FCD9A0" if night else "#9FB3C8"
    gop = 0.75 if night else 0.35
    sky = ("#0b1420", "#13261f") if night else ("#4d7a96", "#9cc0d6")
    wall, wall2 = ("#cfd6dc", "#aeb7bf") if night else ("#eef1f3", "#d5dbe0")
    shed = "#b9ae86" if night else "#e9e0b8"
    tiles = "".join(f'<line x1="{x}" y1="82" x2="{x}" y2="330" stroke="{wall2}" stroke-width=".5" opacity=".55"/>' for x in range(296, 548, 9))
    tiles += "".join(f'<line x1="290" y1="{y}" x2="550" y2="{y}" stroke="{wall2}" stroke-width=".5" opacity=".55"/>' for y in range(90, 330, 9))
    bars2 = "".join(f'<line x1="{x}" y1="186" x2="{x}" y2="244" stroke="#f8fafc" stroke-width="2"/>' for x in range(312, 534, 11))
    bars3 = "".join(f'<line x1="{x}" y1="104" x2="{x}" y2="156" stroke="#f8fafc" stroke-width="2"/>' for x in range(322, 520, 11))
    balu = "".join(f'<path d="M{x} 164 q-3 6 0 9 q3 3 0 9" stroke="#f8fafc" stroke-width="3" fill="none"/>' for x in range(338, 516, 12))
    pan_l = "".join(f'<polygon points="{326 + i * 16},{28 - i * 6.2} {340 + i * 16},{22.6 - i * 6.2} {340 + i * 16},{26.6 - i * 6.2} {326 + i * 16},{32 - i * 6.2}" '
                    f'fill="#1d3557" stroke="#5b8fd6" stroke-width=".6"/>' for i in range(6))
    pan_r = "".join(f'<polygon points="{514 - i * 16},{28 - i * 6.2} {500 - i * 16},{22.6 - i * 6.2} {500 - i * 16},{26.6 - i * 6.2} {514 - i * 16},{32 - i * 6.2}" '
                    f'fill="#1d3557" stroke="#5b8fd6" stroke-width=".6"/>' for i in range(6))
    return f"""<svg class="art" viewBox="0 -60 800 460" preserveAspectRatio="xMidYMid meet" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
<defs><linearGradient id="sk" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{sky[0]}"/><stop offset="1" stop-color="{sky[1]}"/></linearGradient>
<radialGradient id="lg" cx=".5" cy=".9" r=".6"><stop offset="0" stop-color="#FCD9A0" stop-opacity="{.3 if night else .05}"/><stop offset="1" stop-color="#FCD9A0" stop-opacity="0"/></radialGradient></defs>
<rect x="-400" y="-60" width="1600" height="460" fill="url(#sk)"/>
<rect x="-400" y="70" width="690" height="260" fill="{wall2}" opacity=".22"/>
<rect x="550" y="40" width="650" height="290" fill="{wall2}" opacity=".22"/>
<rect x="-400" y="330" width="1600" height="70" fill="#0c1512"/>
<ellipse cx="420" cy="342" rx="240" ry="34" fill="url(#lg)"/>
<!-- 4F 退縮鐵皮屋 + 人字屋頂太陽能 -->
<rect x="334" y="30" width="172" height="54" fill="{shed}"/>
<g stroke="#00000022">{''.join(f'<line x1="{x}" y1="30" x2="{x}" y2="84"/>' for x in range(338, 506, 7))}</g>
<polygon points="318,32 420,-10 522,32" fill="#cfcabb"/>
<polygon points="318,32 420,-10 420,-4 326,34" fill="#9a9686"/>
{pan_l}{pan_r}
<rect x="417" y="-12" width="6" height="8" fill="#b4473f"/>
<!-- 頂樓女兒牆與欄杆 -->
<rect x="290" y="82" width="260" height="248" fill="{wall}"/>
{tiles}
<rect x="286" y="80" width="268" height="7" fill="#9aa4ad"/>
<line x1="290" y1="74" x2="550" y2="74" stroke="#cbd5e1" stroke-width="1.5"/>
<!-- 3F 拱形鐵窗 -->
<path d="M316 158 V112 H330 L340 104 Q420 92 500 104 L510 112 H524 V158 Z" fill="{glow}" opacity="{gop}"/>
<path d="M316 158 V112 H330 L340 104 Q420 92 500 104 L510 112 H524 V158 Z" fill="none" stroke="#f8fafc" stroke-width="2.5"/>
{bars3}
<line x1="316" y1="130" x2="524" y2="130" stroke="#f8fafc" stroke-width="1.5"/>
<!-- 2F/3F 白色寶瓶欄杆 -->
<rect x="328" y="160" width="194" height="4" fill="#f1f5f9"/>
{balu}
<rect x="328" y="182" width="194" height="3" fill="#f1f5f9"/>
<!-- 2F 鐵窗 -->
<rect x="306" y="186" width="228" height="58" fill="{glow}" opacity="{gop}"/>
<rect x="306" y="186" width="228" height="58" fill="none" stroke="#f8fafc" stroke-width="2.5"/>
{bars2}
<line x1="306" y1="214" x2="534" y2="214" stroke="#f8fafc" stroke-width="1.5"/>
<rect x="318" y="240" width="26" height="12" rx="1" fill="#e2e8f0" stroke="#94a3b8"/>
<rect x="482" y="240" width="26" height="12" rx="1" fill="#e2e8f0" stroke="#94a3b8"/>
<!-- 1F 不鏽鋼車棚、車庫、側門 -->
<rect x="270" y="252" width="300" height="12" fill="#b8c0c8"/>
<rect x="270" y="264" width="300" height="3" fill="#7b858f"/>
<rect x="300" y="267" width="166" height="63" fill="{'#3a3226' if night else '#4b5563'}"/>
<rect x="300" y="267" width="166" height="63" fill="url(#lg)"/>
<circle cx="383" cy="276" r="3" fill="{'#FDE68A' if night else '#e5e7eb'}"/>
<rect x="290" y="264" width="10" height="66" fill="#c7cdd3"/>
<rect x="466" y="264" width="10" height="66" fill="#c7cdd3"/>
<rect x="478" y="270" width="52" height="60" fill="#c9ced3" stroke="#8b949c"/>
<g stroke="#8b949c">{''.join(f'<line x1="{x}" y1="276" x2="{x}" y2="300"/>' for x in range(484, 528, 6))}</g>
<rect x="534" y="264" width="14" height="66" fill="#c7cdd3"/>
<rect x="536" y="282" width="10" height="9" rx="1" fill="#e2e8f0" stroke="#64748b"/>
<rect x="536" y="294" width="10" height="9" rx="1" fill="#e2e8f0" stroke="#64748b"/>
</svg>"""


def _callout(key, value, label, color, pos=None):
    x, y = (pos or CALLOUT_POS)[key]
    side = " lf" if pos is CALLOUT_POS_RENDER and key in CALLOUT_LEFT_RENDER else ""   # 太靠上的標籤改放左邊，免得被切掉
    return (f'<div class="co{side}" style="left:{x}%;top:{y}%"><div class="b" style="color:{color}">{value}<small>{_e(label)}</small></div>'
            f'<div class="ln"></div><div class="dot" style="background:{color};color:{color}"></div></div>')


def _hour_bars(hourly, now_h):
    """hourly：24 個 (發電 kWh, 用電 kWh)；用電畫在後面、發電疊在前面。"""
    if not hourly:
        return '<div class="s" style="color:#6B7280;font-size:11px">今天的逐時資料還沒有</div>'
    top = max(max(p, l) for p, l in hourly) or 1
    cols = []
    for h, (p, l) in enumerate(hourly):
        cols.append(f'<div class="h{" now" if h == now_h else ""}" title="{h}時 發電 {p:.2f} / 用電 {l:.2f} kWh">'
                    f'<i style="height:{p / top * 100:.0f}%;background:{C_PV};opacity:.9"></i>'
                    f'<i style="height:{l / top * 100:.0f}%;background:{C_LOAD};opacity:.55"></i></div>')
    return (f'<div class="bars">{"".join(cols)}</div>'
            '<div class="axis"><span>0</span><span>6</span><span>12</span><span>18</span><span>23時</span></div>')


def render(d):
    """d：app.py 組好的字典，欄位見 app.py「家庭總覽」那段。缺的欄位顯示「—」。"""
    now = d.get("now") or datetime.now()
    soc = d.get("soc")
    seg_on = round((soc or 0) / 10)
    seg = "".join(f'<i style="background:{C_BAT if i < seg_on else "rgba(255,255,255,.1)"}"></i>' for i in range(10))
    pv_v, pv_u = _kw(d.get("pv_kw"))
    gr = (d.get("buy_kw") or 0) - (d.get("sell_kw") or 0)
    gr_v, gr_u = _kw(gr)
    ld_v, ld_u = _kw(d.get("load_kw"))
    bt = (d.get("charge_kw") or 0) - (d.get("discharge_kw") or 0)
    bt_v, bt_u = _kw(abs(bt))
    ch_v, ch_u = _kw(max(d.get("charge_kw") or 0, 0))
    bt_word = "充電" if bt > 0.05 else "放電" if bt < -0.05 else "待機"

    # 左側
    wx = d.get("weather") or {}
    t_out = d.get("t_out")
    icon = {"sunny": "☀️", "cloudy": "⛅", "overcast": "☁️", "rain": "🌧️"}.get(wx.get("kind"), "🌙" if d.get("night") else "⛅")
    hum = d.get("h_out")
    hm = d.get("home") or {}
    lights_on, ac_on, dev_total = hm.get("lights_on"), hm.get("ac_on"), hm.get("total")
    heater = d.get("heater_txt")
    pi_ok = d.get("pi_ok")

    def nav(name, val, on=False, act=False):
        return f'<div class="{"act" if act else ""}"><span>{name}</span><em class="{"on" if on else ""}">{_e(val)}</em></div>'

    side = f"""<div class="glass side">
  <div><div class="wx"><span class="ic">{icon}</span><span class="t">{f"{t_out:.0f}" if t_out is not None else "—"}<small>°C</small></span></div>
    <div style="font-size:11px;color:#9CA3AF;margin-top:4px">南投 · 戶外（車庫）</div></div>
  <div class="mini">
    <div><b>{f"{hum:.0f}%" if hum is not None else "—"}</b><span>濕度</span></div>
    <div><b>{wx.get("cloud", "—")}%</b><span>雲量</span></div>
    <div><b>{f"{d['fc_hi']:.0f}°/{d['fc_lo']:.0f}°" if d.get("fc_hi") is not None else "—"}</b><span>今日高低溫</span></div>
    <div><b>{f"{d['fc_rain']:.1f}" if d.get("fc_rain") is not None else "—"}</b><span>今日雨量 mm</span></div>
  </div>
  <div class="nav">
    {nav("🏡 總覽", now.strftime("%H:%M"), act=True)}
    {nav("⚡ 能源", f"自給 {d['self_rate']:.0f}%" if d.get("self_rate") is not None else "—")}
    {nav("💡 燈光", f"{lights_on} 盞開著" if lights_on is not None else "—", on=bool(lights_on))}
    {nav("❄️ 冷氣", f"{ac_on} 台運轉" if ac_on is not None else "—", on=bool(ac_on))}
    {nav("♨️ 熱水器", heater or "—", on=(heater == "加熱中"))}
    {nav("🍓 樹莓派", "正常" if pi_ok else "離線" if pi_ok is False else "—")}
    {nav("📱 裝置", "小米需登入" if d.get("mi_login") == "need" else f"{dev_total} 個" if dev_total is not None else "—")}
  </div>
</div>"""

    stale = d.get("stale")
    chips = (f'<span class="chip {"warn" if stale else "ok"}">● {"資料延遲" if stale else "LIVE"}</span>'
             f'<span class="chip">資料 {_e(d.get("data_time", "—"))}</span>'
             + (f'<span class="chip">今天省 {d["saved_today"]:,.0f} 元</span>' if d.get("saved_today") is not None else ""))

    top = f"""<div class="glass top"><h1>澔宸小窩 · 南投的家</h1><div class="chips">{chips}</div></div>"""

    ps = f"""<div class="glass ps"><div class="lbl">Power Systems · 電力系統</div>
  <div class="say">{_e(d.get("status", ""))}</div>
  <div class="cards">
    <div class="card"><div style="display:flex;justify-content:space-between"><span class="s" style="margin:0">電池 · {bt_word}{f" {bt_v} {bt_u}" if bt_word != "待機" else ""}</span>
      <span class="v" style="font-size:20px">{soc if soc is not None else "—"}<small>%</small></span></div><div class="seg">{seg}</div></div>
    <div class="card"><div class="v" style="color:{C_PV}">{pv_v}<small>{pv_u}</small></div><div class="s">太陽能發電</div></div>
    <div class="card"><div class="v" style="color:{C_GRID}">{gr_v}<small>{gr_u}</small></div><div class="s">台電{"買電" if gr > 0.005 else "（未買電）" if abs(gr) <= 0.005 else "送出"}</div></div>
    <div class="card"><div class="v" style="color:{C_LOAD}">{ld_v}<small>{ld_u}</small></div><div class="s">全屋用電</div></div>
    <div class="card"><div class="v" style="color:{C_BAT}">{ch_v}<small>{ch_u}</small></div><div class="s">多餘的電 · 充電池</div></div>
  </div></div>"""

    # 房子
    night = d.get("night", False)
    local = RENDER_NIGHT_PATH if night and os.path.exists(RENDER_NIGHT_PATH) else RENDER_PATH
    has_render = bool(d.get("house_img_b64")) or os.path.exists(local)
    if os.path.exists(local):           # repo assets/ 的最新渲染圖優先（Cliff 12/13 同意公開）
        with open(local, "rb") as fh:
            art = f'<img src="data:image/jpeg;base64,{base64.b64encode(fh.read()).decode()}" alt="">'
    elif d.get("house_img_b64"):        # 舊路線：私人 Gist 的圖（assets 沒有圖時才用）
        art = f'<img src="data:image/jpeg;base64,{d["house_img_b64"]}" alt="">'
    else:
        art = _house_svg(d.get("night", False))
    P = CALLOUT_POS_RENDER if has_render else None
    co = (_callout("pv", f"{pv_v} {pv_u}", f"屋頂太陽能 {d['kwp']:g} kWp" if d.get("kwp") else "屋頂太陽能", C_PV, P)
          + _callout("batt", f"{soc if soc is not None else '—'}%", f"4F 電池 · {bt_word}", C_BAT, P)
          + (_callout("heater", heater if heater in ("加熱中", "保溫中") else "關閉", "2F 儲熱熱水器", "#FB923C", P) if heater else "")
          + _callout("grid", f"{gr_v} {gr_u}", "台電", C_GRID, P)
          + _callout("load", f"{ld_v} {ld_u}", "全屋用電", C_LOAD, P))
    note = d.get("house_note") or ("" if has_render else "示意圖")
    house = ((f'<div class="glass house r"><div class="stage">{art}{co}</div>' if has_render
              else f'<div class="glass house">{art}{co}')
             + (f'<div class="hnote"><span>{_e(note)}</span></div>' if note else "") + "</div>")

    def kv(val, unit, label, color="#F9FAFB"):
        return f'<div><b style="color:{color}">{val}<small>{unit}</small></b><span>{_e(label)}</span></div>'

    f1 = lambda x: f"{x:.1f}" if x is not None else "—"
    today = f"""<div class="glass today"><div class="lbl">{_e(d.get("day_word", "今日"))} · Today</div>
  <div class="kv">
    {kv(f1(d.get("pv_today")), "kWh", "發電", C_PV)}
    {kv(f1(d.get("load_today")), "kWh", "用電", C_LOAD)}
    {kv(f1(d.get("buy_today")), "kWh", "向台電買", C_GRID)}
    {kv(f"{d['self_rate']:.0f}" if d.get("self_rate") is not None else "—", "%", "自給率", C_BAT)}
  </div>
  {_hour_bars(d.get("hourly"), now.hour)}
  <div class="legend"><span><i style="background:{C_PV}"></i>發電</span><span><i style="background:{C_LOAD};opacity:.6"></i>用電</span></div>
</div>"""

    def tcard(title, v, sub, color="#F9FAFB"):
        return (f'<div class="card"><div class="v" style="color:{color}">{f"{v:.1f}" if v is not None else "—"}<small>°C</small></div>'
                f'<div class="s">{_e(title)}</div><div style="font-size:10px;color:#6B7280;margin-top:2px">{_e(sub)}</div></div>')

    cell = d.get("t_cell")
    temps = f"""<div class="glass temps"><div class="lbl">Climate · 溫度</div><div class="trow">
    {tcard("儲能室", d.get("t_room"), d.get("ac_txt") or "")}
    {tcard("戶外（車庫）", t_out, f"濕度 {hum:.0f}%" if hum is not None else "")}
    {tcard("電池最高溫", cell, "35°C 以上強制開冷氣", "#34D399" if cell is None or cell < 35 else "#F59E0B" if cell < 45 else "#EF4444")}
    {tcard("逆變器", d.get("t_inv"), "")}
  </div></div>"""

    foot = (f'<div class="foot">口徑：即時值為樹莓派 RS485 / Growatt 雲端；今日用電 = 逆變器輸出 + 台電購電；'
            f'網頁 {now:%m/%d %H:%M:%S}</div>')

    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+TC:wght@400;500;700&family=Space+Grotesk:wght@400;500;600&display=swap" rel="stylesheet">'
            f'<style>{_CSS}</style></head><body><div class="bg"><div class="layout">{side}'
            f'<div class="main">{top}{ps}<div class="mid">{house}{today}</div>{temps}{foot}</div></div></div></body></html>')

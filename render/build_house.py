# -*- coding: utf-8 -*-
"""澔宸小窩 南投家 — 數位孿生級外觀渲染（Blender 4.x / 5.x，Cycles）

全部程序化建模與材質，不讀任何照片，所以輸出不會有車牌、門牌或人物。
鄰居只畫成半透明的「幽靈量體」，不畫細節。

用法（工作站）：
  blender -b -P build_house.py -- --variant day   --res 4k  --samples 1024 --out D:\\AI作品\\（家庭）南投家外觀渲染
  blender -b -P build_house.py -- --variant night --res 4k  --samples 1024 --out ...
  blender -b -P build_house.py -- --variant turntable --res 1080 --samples 256 --out ... [--frames 240]
  blender -b -P build_house.py -- --variant day --res test --samples 32 --out ...   (1 格試算)
  加 --save-blend 會另存 house.blend 方便手動微調。
"""
import bpy, bmesh, math, os, sys, time, argparse
from mathutils import Vector

# ---------------------------------------------------------------- args
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--variant", default="day", choices=["day", "night", "turntable"])
ap.add_argument("--res", default="test", choices=["tiny", "test", "1080", "web", "4k"])
ap.add_argument("--samples", type=int, default=64)
ap.add_argument("--frames", type=int, default=240)
ap.add_argument("--out", default=os.path.join(os.getcwd(), "out"))
ap.add_argument("--cpu", action="store_true", help="force CPU (testing only)")
ap.add_argument("--save-blend", action="store_true")
ap.add_argument("--car-model", default=os.environ.get("HOUSE_CAR_MODEL", r"D:\AI\home_render\car\car.glb"),
                help="現成車子模型 (.glb/.gltf/.fbx/.obj)；存在就用它取代程式車")
ap.add_argument("--cam", default="main", choices=["main", "car", "street", "aerial", "photo", "front", "nadir", "terrace", "door"],
                help="car = 車子近景；street = 路人視角；photo/front/aerial/nadir/terrace/door = 對照照片 IMG_8630 / 03 / 41 / 40 / IMG_6169 / IMG_6137 的鏡頭")
A = ap.parse_args(argv)
os.makedirs(A.out, exist_ok=True)
NIGHT = A.variant == "night"

# ---------------------------------------------------------------- dims (m)
# 由照片推估：面寬 ~5.0 m（屋頂 4 片直立板 1.134 m + 中間走道 ~0.4 m）
W = 5.0          # 面寬 (x)
D = 14.0         # 主體深度 (y，正值往後)
F1, F2, F3 = 3.4, 3.2, 3.2
Z2, Z3, ZR = F1, F1 + F2, F1 + F2 + F3      # 2F/3F 樓板、屋頂板 z
PARA = 0.9       # 女兒牆
SB = 3.6         # 4F 前露台深度（照片 IMG_6168/6169）
EAVE = 3.0       # 鐵皮屋前後簷高（照片 03：窗上方還有一段鐵皮牆）
RISE = 0.90      # 屋脊比簷高出（屋脊與馬路平行）
PV_W, PV_L, PV_T = 1.134, 1.722, 0.035      # TSEC TS60-BMH-445 H1 尺寸
CAN_D = 5.4      # 1F 前院車棚深度（照片 04/35）

# ---------------------------------------------------------------- reset
bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene
col = bpy.data.collections.new("House"); scn.collection.children.link(col)

def link(o):
    col.objects.link(o); return o

def box(name, x0, y0, z0, x1, y1, z1, mat=None, bevel=0.006):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x = x0 + (v.co.x + .5) * (x1 - x0)
        v.co.y = y0 + (v.co.y + .5) * (y1 - y0)
        v.co.z = z0 + (v.co.z + .5) * (z1 - z0)
    bm.to_mesh(me); bm.free()
    o = link(bpy.data.objects.new(name, me))
    if mat: me.materials.append(mat)
    if bevel:
        m = o.modifiers.new("bev", "BEVEL"); m.width = bevel; m.segments = 2
        m.limit_method = "ANGLE"
    return o

def cyl(name, x, y, z0, z1, r, mat, verts=16, axis="Z"):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=abs(z1 - z0))
    o = bpy.context.active_object
    for c in o.users_collection: c.objects.unlink(o)
    link(o); o.name = name
    if axis == "Z":
        o.location = (x, y, (z0 + z1) / 2)
    elif axis == "X":
        o.rotation_euler = (0, math.pi / 2, 0); o.location = ((z0 + z1) / 2, y, x)
    o.data.materials.append(mat)
    return o

def poly(name, verts, faces, mat, solid=0.0):
    me = bpy.data.meshes.new(name); me.from_pydata(verts, [], faces); me.update()
    o = link(bpy.data.objects.new(name, me)); me.materials.append(mat)
    if solid:
        m = o.modifiers.new("sol", "SOLIDIFY"); m.thickness = solid
    return o

# ---------------------------------------------------------------- materials
def mat_new(name):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; bsdf = nt.nodes.get("Principled BSDF")
    return m, nt, bsdf

def setin(b, key, val):
    for k in ([key] if isinstance(key, str) else key):
        if k in b.inputs:
            b.inputs[k].default_value = val; return

def M_tile(name="外牆磁磚", color=(0.88, 0.86, 0.81, 1), grout=(0.36, 0.37, 0.37, 1), size=0.10):
    m, nt, b = mat_new(name)
    tc = nt.nodes.new("ShaderNodeTexCoord"); br = nt.nodes.new("ShaderNodeTexBrick")
    br.offset = 0.0; br.squash = 1.0
    br.inputs["Scale"].default_value = 1.0 / size
    br.inputs["Mortar Size"].default_value = 0.05
    br.inputs["Brick Width"].default_value = 1.0; br.inputs["Row Height"].default_value = 1.0
    br.inputs["Color1"].default_value = color
    br.inputs["Color2"].default_value = tuple(c * 0.96 for c in color[:3]) + (1,)
    br.inputs["Mortar"].default_value = grout
    # 三向投影：用 Object 座標 + box 投影
    mp = nt.nodes.new("ShaderNodeMapping")
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    # x-z 與 y-z 面都要格線：混合兩個方向
    sep = nt.nodes.new("ShaderNodeSeparateXYZ"); nt.links.new(mp.outputs[0], sep.inputs[0])
    cxz = nt.nodes.new("ShaderNodeCombineXYZ"); cyz = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(sep.outputs[0], cxz.inputs[0]); nt.links.new(sep.outputs[2], cxz.inputs[1])
    nt.links.new(sep.outputs[1], cyz.inputs[0]); nt.links.new(sep.outputs[2], cyz.inputs[1])
    br2 = nt.nodes.new("ShaderNodeTexBrick")
    for k in ("Scale", "Mortar Size", "Brick Width", "Row Height", "Color1", "Color2", "Mortar"):
        br2.inputs[k].default_value = br.inputs[k].default_value
    br2.offset = 0.0; br2.squash = 1.0
    nt.links.new(cxz.outputs[0], br.inputs["Vector"]); nt.links.new(cyz.outputs[0], br2.inputs["Vector"])
    geo = nt.nodes.new("ShaderNodeNewGeometry"); sn = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geo.outputs["Normal"], sn.inputs[0])
    ab = nt.nodes.new("ShaderNodeMath"); ab.operation = "ABSOLUTE"; nt.links.new(sn.outputs[0], ab.inputs[0])
    gt = nt.nodes.new("ShaderNodeMath"); gt.operation = "GREATER_THAN"; gt.inputs[1].default_value = 0.5
    nt.links.new(ab.outputs[0], gt.inputs[0])
    mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "RGBA"
    nt.links.new(gt.outputs[0], mix.inputs["Factor"])
    nt.links.new(br.outputs["Color"], mix.inputs[6]); nt.links.new(br2.outputs["Color"], mix.inputs[7])
    # v10：水平面（地板、屋頂）改用 x-y 投影，才會是方格磚而不是一條條（露台照片 IMG_6169）
    cxy = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(sep.outputs[0], cxy.inputs[0]); nt.links.new(sep.outputs[1], cxy.inputs[1])
    br3 = nt.nodes.new("ShaderNodeTexBrick")
    for k in ("Scale", "Mortar Size", "Brick Width", "Row Height", "Color1", "Color2", "Mortar"):
        br3.inputs[k].default_value = br.inputs[k].default_value
    br3.offset = 0.0; br3.squash = 1.0
    nt.links.new(cxy.outputs[0], br3.inputs["Vector"])
    abz = nt.nodes.new("ShaderNodeMath"); abz.operation = "ABSOLUTE"; nt.links.new(sn.outputs[2], abz.inputs[0])
    gz = nt.nodes.new("ShaderNodeMath"); gz.operation = "GREATER_THAN"; gz.inputs[1].default_value = 0.5
    nt.links.new(abz.outputs[0], gz.inputs[0])
    mix2 = nt.nodes.new("ShaderNodeMix"); mix2.data_type = "RGBA"
    nt.links.new(gz.outputs[0], mix2.inputs["Factor"])
    nt.links.new(mix.outputs[2], mix2.inputs[6]); nt.links.new(br3.outputs["Color"], mix2.inputs[7])
    # 髒污：雨痕（垂直拉長雜訊）+ 牆腳變暗
    gn = nt.nodes.new("ShaderNodeTexNoise"); gn.inputs["Scale"].default_value = 2.5
    gn.inputs["Detail"].default_value = 10.0
    gm = nt.nodes.new("ShaderNodeMapping"); gm.inputs["Scale"].default_value = (3.0, 3.0, 0.8)
    nt.links.new(tc.outputs["Object"], gm.inputs["Vector"]); nt.links.new(gm.outputs[0], gn.inputs["Vector"])
    gr = nt.nodes.new("ShaderNodeMapRange"); gr.inputs["From Min"].default_value = 0.45; gr.inputs["From Max"].default_value = 0.75
    nt.links.new(gn.outputs["Fac"], gr.inputs["Value"])
    zz = nt.nodes.new("ShaderNodeMapRange"); zz.inputs["From Min"].default_value = 0.0; zz.inputs["From Max"].default_value = 1.2
    zz.inputs["To Min"].default_value = 0.55; zz.inputs["To Max"].default_value = 0.0
    nt.links.new(sep.outputs[2], zz.inputs["Value"])
    gsum = nt.nodes.new("ShaderNodeMath"); gsum.operation = "ADD"; gsum.use_clamp = True
    nt.links.new(gr.outputs["Result"], gsum.inputs[0]); nt.links.new(zz.outputs["Result"], gsum.inputs[1])
    gk = nt.nodes.new("ShaderNodeMath"); gk.operation = "MULTIPLY"; gk.inputs[1].default_value = 0.5
    nt.links.new(gsum.outputs[0], gk.inputs[0])
    dirt = nt.nodes.new("ShaderNodeMix"); dirt.data_type = "RGBA"
    dirt.inputs[7].default_value = (0.30, 0.29, 0.26, 1)
    nt.links.new(gk.outputs[0], dirt.inputs["Factor"]); nt.links.new(mix2.outputs[2], dirt.inputs[6])
    nt.links.new(dirt.outputs[2], b.inputs["Base Color"])
    rr = nt.nodes.new("ShaderNodeMapRange"); rr.inputs["To Min"].default_value = 0.16; rr.inputs["To Max"].default_value = 0.55
    nt.links.new(gk.outputs[0], rr.inputs["Value"]); rr.inputs["From Max"].default_value = 0.35
    nt.links.new(rr.outputs["Result"], b.inputs["Roughness"])
    mixf = nt.nodes.new("ShaderNodeMix"); mixf.data_type = "FLOAT"
    nt.links.new(gt.outputs[0], mixf.inputs["Factor"])
    nt.links.new(br.outputs["Fac"], mixf.inputs[2]); nt.links.new(br2.outputs["Fac"], mixf.inputs[3])
    mixf2 = nt.nodes.new("ShaderNodeMix"); mixf2.data_type = "FLOAT"
    nt.links.new(gz.outputs[0], mixf2.inputs["Factor"])
    nt.links.new(mixf.outputs[0], mixf2.inputs[2]); nt.links.new(br3.outputs["Fac"], mixf2.inputs[3])
    bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.004
    inv = nt.nodes.new("ShaderNodeMath"); inv.operation = "SUBTRACT"; inv.inputs[0].default_value = 1.0
    nt.links.new(mixf2.outputs[0], inv.inputs[1]); nt.links.new(inv.outputs[0], bump.inputs["Height"])
    nt.links.new(bump.outputs[0], b.inputs["Normal"])
    setin(b, ["Coat Weight", "Clearcoat"], 0.15)
    return m

def M_corrugated(name, color, axis=0, pitch=0.076, rough=0.38, metal=0.55):
    m, nt, b = mat_new(name)
    tc = nt.nodes.new("ShaderNodeTexCoord"); sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs[0])
    mul = nt.nodes.new("ShaderNodeMath"); mul.operation = "MULTIPLY"; mul.inputs[1].default_value = 2 * math.pi / pitch
    nt.links.new(sep.outputs[axis], mul.inputs[0])
    s = nt.nodes.new("ShaderNodeMath"); s.operation = "SINE"; nt.links.new(mul.outputs[0], s.inputs[0])
    bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.6
    bump.inputs["Distance"].default_value = 0.012
    nt.links.new(s.outputs[0], bump.inputs["Height"]); nt.links.new(bump.outputs[0], b.inputs["Normal"])
    # 輕微髒污
    n = nt.nodes.new("ShaderNodeTexNoise"); n.inputs["Scale"].default_value = 3.0
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = tuple(c * 0.86 for c in color[:3]) + (1,)
    ramp.color_ramp.elements[1].color = color
    nt.links.new(n.outputs["Fac"], ramp.inputs[0]); nt.links.new(ramp.outputs[0], b.inputs["Base Color"])
    setin(b, "Metallic", metal); setin(b, "Roughness", rough)
    return m

def M_simple(name, color, rough=0.5, metal=0.0, alpha=1.0, emit=None, emit_str=0.0, trans=0.0, ior=1.45):
    m, nt, b = mat_new(name)
    b.inputs["Base Color"].default_value = color
    setin(b, "Roughness", rough); setin(b, "Metallic", metal)
    if trans: setin(b, ["Transmission Weight", "Transmission"], trans); setin(b, "IOR", ior)
    if alpha < 1.0:
        setin(b, "Alpha", alpha)
        try: m.blend_method = "BLEND"
        except Exception: pass
    if emit is not None:
        setin(b, ["Emission Color", "Emission"], emit); setin(b, "Emission Strength", emit_str)
    return m

def M_pv(name="太陽能板"):
    """單晶 half-cut：深藍黑電池片 + 白色細格線 + 玻璃高反光。Object 座標以板中心為原點。"""
    m, nt, b = mat_new(name)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    br = nt.nodes.new("ShaderNodeTexBrick"); br.offset = 0.0; br.squash = 1.0
    br.inputs["Scale"].default_value = 1.0
    br.inputs["Brick Width"].default_value = PV_W / 6.0     # 6 欄
    br.inputs["Row Height"].default_value = PV_L / 18.0     # 18 列(半片)
    br.inputs["Mortar Size"].default_value = 0.0035
    br.inputs["Color1"].default_value = (0.012, 0.016, 0.035, 1)
    br.inputs["Color2"].default_value = (0.016, 0.022, 0.045, 1)
    br.inputs["Mortar"].default_value = (0.55, 0.58, 0.62, 1)
    nt.links.new(tc.outputs["Object"], br.inputs["Vector"])
    # 主柵線（細）
    wv = nt.nodes.new("ShaderNodeTexWave"); wv.wave_type = "BANDS"; wv.bands_direction = "X"
    wv.inputs["Scale"].default_value = 60.0; wv.inputs["Distortion"].default_value = 0.0
    nt.links.new(tc.outputs["Object"], wv.inputs["Vector"])
    gt = nt.nodes.new("ShaderNodeMath"); gt.operation = "GREATER_THAN"; gt.inputs[1].default_value = 0.985
    nt.links.new(wv.outputs["Fac"], gt.inputs[0])
    mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "RGBA"
    mix.inputs[7].default_value = (0.25, 0.27, 0.30, 1)
    nt.links.new(gt.outputs[0], mix.inputs["Factor"]); nt.links.new(br.outputs["Color"], mix.inputs[6])
    nt.links.new(mix.outputs[2], b.inputs["Base Color"])
    setin(b, "Roughness", 0.06); setin(b, ["Coat Weight", "Clearcoat"], 1.0)
    setin(b, ["Coat Roughness", "Clearcoat Roughness"], 0.02); setin(b, "IOR", 1.52)
    setin(b, ["Specular IOR Level", "Specular"], 0.6)
    if NIGHT:  # HUD 微光：電池片邊緣淡青
        setin(b, ["Emission Color", "Emission"], (0.15, 0.75, 1.0, 1)); setin(b, "Emission Strength", 0.05)
    return m

def M_ground():
    m, nt, b = mat_new("地面")
    n = nt.nodes.new("ShaderNodeTexNoise"); n.inputs["Scale"].default_value = 40.0
    n.inputs["Detail"].default_value = 8.0
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.05, 0.055, 0.06, 1)
    ramp.color_ramp.elements[1].color = (0.11, 0.115, 0.12, 1)
    nt.links.new(n.outputs["Fac"], ramp.inputs[0]); nt.links.new(ramp.outputs[0], b.inputs["Base Color"])
    setin(b, "Roughness", 0.8)
    # 數位孿生格線
    tc = nt.nodes.new("ShaderNodeTexCoord")
    br = nt.nodes.new("ShaderNodeTexBrick"); br.offset = 0; br.squash = 1
    br.inputs["Scale"].default_value = 1.0; br.inputs["Brick Width"].default_value = 1.0
    br.inputs["Row Height"].default_value = 1.0; br.inputs["Mortar Size"].default_value = 0.012
    nt.links.new(tc.outputs["Object"], br.inputs["Vector"])
    inv = nt.nodes.new("ShaderNodeMath"); inv.operation = "SUBTRACT"; inv.inputs[0].default_value = 1
    nt.links.new(br.outputs["Fac"], inv.inputs[1])
    # 離房子越遠越淡
    geo = nt.nodes.new("ShaderNodeTexCoord"); ln = nt.nodes.new("ShaderNodeVectorMath"); ln.operation = "LENGTH"
    nt.links.new(geo.outputs["Object"], ln.inputs[0])
    fall = nt.nodes.new("ShaderNodeMapRange"); fall.inputs["From Min"].default_value = 4
    fall.inputs["From Max"].default_value = 26; fall.inputs["To Min"].default_value = 1; fall.inputs["To Max"].default_value = 0
    nt.links.new(ln.outputs["Value"], fall.inputs["Value"])
    mul = nt.nodes.new("ShaderNodeMath"); mul.operation = "MULTIPLY"
    nt.links.new(inv.outputs[0], mul.inputs[0]); nt.links.new(fall.outputs["Result"], mul.inputs[1])
    s = nt.nodes.new("ShaderNodeMath"); s.operation = "MULTIPLY"; s.inputs[1].default_value = 0.35 if NIGHT else 0.06
    nt.links.new(mul.outputs[0], s.inputs[0])
    setin(b, ["Emission Color", "Emission"], (0.2, 0.85, 0.55, 1))
    nt.links.new(s.outputs[0], b.inputs["Emission Strength"])
    return m

tile    = M_tile()
tile_dk = M_tile("鄰牆磁磚", color=(0.78, 0.78, 0.76, 1))
cream   = M_corrugated("鐵皮米白", (0.80, 0.74, 0.58, 1), axis=0)
roofm   = M_corrugated("屋頂浪板", (0.78, 0.70, 0.50, 1), axis=0, pitch=0.2)
ridge   = M_simple("紅色屋脊", (0.42, 0.06, 0.05, 1), rough=0.45, metal=0.3)
alu     = M_simple("鋁框", (0.80, 0.81, 0.83, 1), rough=0.25, metal=1.0)
steel   = M_simple("不鏽鋼", (0.72, 0.73, 0.75, 1), rough=0.18, metal=1.0)
white   = M_simple("白色烤漆", (0.90, 0.90, 0.88, 1), rough=0.35)
grille  = M_simple("白鐵窗", (0.92, 0.92, 0.92, 1), rough=0.3, metal=0.6)
glass_e = (1.0, 0.72, 0.42, 1)
glass   = M_simple("窗玻璃", (0.80, 0.86, 0.88, 1), rough=0.02, metal=0.0, trans=1.0, ior=1.5)
room_w  = M_simple("室內牆", (0.80, 0.74, 0.64, 1), rough=0.8,
                   emit=glass_e if NIGHT else None, emit_str=0.9 if NIGHT else 0.0)
room_f  = M_simple("室內木地板", (0.32, 0.20, 0.11, 1), rough=0.45)
curtain = M_simple("窗簾", (0.78, 0.76, 0.70, 1), rough=0.9, trans=0.0,
                   emit=glass_e if NIGHT else None, emit_str=1.4 if NIGHT else 0.0)
leaf    = M_simple("植栽", (0.06, 0.20, 0.05, 1), rough=0.6)
pot     = M_simple("紅色花盆", (0.45, 0.05, 0.03, 1), rough=0.4)
asph    = M_simple("柏油路", (0.06, 0.06, 0.065, 1), rough=0.85)
dark    = M_simple("室內暗面", (0.03, 0.03, 0.035, 1), rough=0.9,
                   emit=glass_e if NIGHT else None, emit_str=0.6 if NIGHT else 0.0)
shutter = M_corrugated("鐵捲門", (0.55, 0.56, 0.57, 1), axis=2, pitch=0.08, rough=0.35, metal=0.8)
canroof = M_simple("車棚頂板", (0.85, 0.88, 0.90, 1), rough=0.15, trans=0.6, alpha=0.9)
acm     = M_simple("冷氣室外機", (0.88, 0.88, 0.86, 1), rough=0.4)
floor_t = M_tile("露台地磚", color=(0.78, 0.77, 0.74, 1), grout=(0.38, 0.38, 0.37, 1), size=0.30)   # 照片 IMG_6169：淺灰白方磚、深色磚縫
pvm     = M_pv()
ghost   = M_simple("鄰房量體", (0.55, 0.62, 0.60, 1), rough=0.6, alpha=0.18)
hud     = M_simple("HUD 線", (0.1, 0.9, 1.0, 1), emit=(0.15, 0.85, 1.0, 1), emit_str=8.0 if NIGHT else 0.0)

# ---------------------------------------------------------------- v4 追加材質（程序化；工作站有 CC0 貼圖時自動換成貼圖）
TEX_DIR = os.environ.get("HOUSE_TEX_DIR", r"D:\AI\home_render\tex")

def M_pbr(name, folder, scale=1.0, fallback=None):
    """CC0 PBR 貼圖組（ambientCG / Poly Haven 命名皆可：*Color*/*diff*、*Rough*、*Normal*/*nor_gl*）。找不到就用 fallback。"""
    d = os.path.join(TEX_DIR, folder)
    if not os.path.isdir(d):
        return fallback
    fs = os.listdir(d)
    def pick(*keys):
        for f in fs:
            fl = f.lower()
            if any(k in fl for k in keys) and fl.endswith((".jpg", ".png", ".exr", ".tif")):
                return os.path.join(d, f)
    col_, rgh, nor = pick("color", "diff", "albedo"), pick("rough"), pick("normalgl", "nor_gl", "normal")
    if not col_:
        return fallback
    m, nt, b = mat_new(name)
    tc = nt.nodes.new("ShaderNodeTexCoord"); mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (scale, scale, scale)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    def img(path, noncolor=False):
        t = nt.nodes.new("ShaderNodeTexImage"); t.image = bpy.data.images.load(path)
        t.projection = "BOX"; t.projection_blend = 0.2
        if noncolor: t.image.colorspace_settings.name = "Non-Color"
        nt.links.new(mp.outputs[0], t.inputs["Vector"]); return t
    nt.links.new(img(col_).outputs["Color"], b.inputs["Base Color"])
    if rgh: nt.links.new(img(rgh, True).outputs["Color"], b.inputs["Roughness"])
    if nor:
        nm = nt.nodes.new("ShaderNodeNormalMap"); nt.links.new(img(nor, True).outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs[0], b.inputs["Normal"])
    print(f"[house] PBR {name} <- {folder}")
    return m

def M_noise(name, c0, c1, scale=6.0, rough=(0.6, 0.9), bump=0.2, detail=8.0, metal=0.0):
    """雜訊混色 + 粗糙度變化 + 微凹凸：混凝土、柏油、木頭等。"""
    m, nt, b = mat_new(name)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    n = nt.nodes.new("ShaderNodeTexNoise"); n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail; nt.links.new(tc.outputs["Object"], n.inputs["Vector"])
    v = nt.nodes.new("ShaderNodeTexVoronoi"); v.inputs["Scale"].default_value = scale * 7
    nt.links.new(tc.outputs["Object"], v.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = c0; ramp.color_ramp.elements[1].color = c1
    nt.links.new(n.outputs["Fac"], ramp.inputs[0]); nt.links.new(ramp.outputs[0], b.inputs["Base Color"])
    rr = nt.nodes.new("ShaderNodeMapRange"); rr.inputs["To Min"].default_value = rough[0]
    rr.inputs["To Max"].default_value = rough[1]
    nt.links.new(n.outputs["Fac"], rr.inputs["Value"]); nt.links.new(rr.outputs["Result"], b.inputs["Roughness"])
    bp = nt.nodes.new("ShaderNodeBump"); bp.inputs["Strength"].default_value = bump
    bp.inputs["Distance"].default_value = 0.01
    nt.links.new(v.outputs["Distance"], bp.inputs["Height"]); nt.links.new(bp.outputs[0], b.inputs["Normal"])
    setin(b, "Metallic", metal)
    return m

def M_asphalt():
    m = M_noise("柏油路面", (0.035, 0.036, 0.038, 1), (0.10, 0.10, 0.10, 1), scale=3.0, rough=(0.55, 0.95), bump=0.45)
    return M_pbr("柏油路面", "asphalt", 0.5, m)

def M_leaf(name, base=(0.05, 0.16, 0.035, 1)):
    """葉片：每片隨機色差 + 透光。Object Info Random 對粒子實例也有效。"""
    m, nt, b = mat_new(name)
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = tuple(c * 0.55 for c in base[:3]) + (1,)
    ramp.color_ramp.elements[1].color = (base[0] * 2.2, base[1] * 1.6, base[2] * 1.2, 1)
    nt.links.new(oi.outputs["Random"], ramp.inputs[0]); nt.links.new(ramp.outputs[0], b.inputs["Base Color"])
    setin(b, "Roughness", 0.45)
    setin(b, ["Subsurface Weight", "Subsurface"], 0.0)
    setin(b, ["Transmission Weight", "Transmission"], 0.0)
    # 透光：Translucent 混合
    tr = nt.nodes.new("ShaderNodeBsdfTranslucent"); nt.links.new(ramp.outputs[0], tr.inputs["Color"])
    mx = nt.nodes.new("ShaderNodeMixShader"); mx.inputs[0].default_value = 0.25
    out = nt.nodes.get("Material Output")
    nt.links.new(b.outputs[0], mx.inputs[1]); nt.links.new(tr.outputs[0], mx.inputs[2])
    nt.links.new(mx.outputs[0], out.inputs["Surface"])
    return m

asph2    = M_asphalt()
rain_m   = M_simple("雨水管白", (0.85, 0.85, 0.83, 1), rough=0.4)
deck_m   = M_tile("屋頂白磁磚", (0.80, 0.80, 0.78, 1), (0.40, 0.40, 0.40, 1), size=0.30)
white_wall = M_noise("白牆", (0.80, 0.80, 0.78, 1), (0.88, 0.88, 0.86, 1), scale=3, rough=(0.6, 0.85), bump=0.05)
roof_conc = M_noise("屋頂防水", (0.16, 0.16, 0.155, 1), (0.34, 0.33, 0.31, 1), scale=1.2, rough=(0.6, 0.95), bump=0.2)
concrete = M_pbr("混凝土", "concrete", 0.6, M_noise("混凝土", (0.40, 0.39, 0.37, 1), (0.58, 0.57, 0.54, 1), scale=2.5, bump=0.15))
wood     = M_noise("木格柵", (0.16, 0.08, 0.04, 1), (0.28, 0.15, 0.08, 1), scale=1.5, rough=(0.5, 0.75), bump=0.1)
yellow_w = M_noise("米黃牆", (0.78, 0.66, 0.42, 1), (0.86, 0.75, 0.50, 1), scale=4.0, rough=(0.7, 0.9), bump=0.05)
darksteel= M_simple("深灰鋼樑", (0.06, 0.065, 0.07, 1), rough=0.45, metal=0.7)
blackroof= M_corrugated("深灰頂板", (0.10, 0.105, 0.11, 1), axis=0, pitch=0.25, rough=0.6, metal=0.2)
door_m   = M_noise("深灰鋁門", (0.08, 0.085, 0.09, 1), (0.12, 0.125, 0.13, 1), scale=30, rough=(0.3, 0.45), metal=0.6)
pole_m   = M_noise("電線桿", (0.42, 0.42, 0.40, 1), (0.60, 0.60, 0.57, 1), scale=3, bump=0.25)
cable_m  = M_simple("電線", (0.01, 0.01, 0.01, 1), rough=0.5)
paint_w  = M_simple("白色標線", (0.80, 0.80, 0.76, 1), rough=0.7)
tank_m   = M_simple("不鏽鋼水塔", (0.75, 0.76, 0.78, 1), rough=0.22, metal=1.0)
leafA    = M_leaf("樹葉A")
leafB    = M_leaf("樹葉B", (0.07, 0.15, 0.03, 1))
banana_m = M_leaf("香蕉葉", (0.10, 0.22, 0.04, 1))
bark     = M_noise("樹皮", (0.07, 0.05, 0.035, 1), (0.16, 0.12, 0.08, 1), scale=8, bump=0.6)
grass_m  = M_noise("草地", (0.05, 0.10, 0.02, 1), (0.12, 0.20, 0.05, 1), scale=12, rough=(0.7, 0.95), bump=0.3)
hill_m   = M_noise("遠山", (0.05, 0.10, 0.05, 1), (0.10, 0.16, 0.09, 1), scale=0.02, bump=0.0)   # v12：照片山是綠的   # v11：帶霧氣的深綠
field_m  = M_noise("農田", (0.09, 0.16, 0.04, 1), (0.20, 0.27, 0.08, 1), scale=0.05, bump=0.0)
polyc_m  = M_simple("採光罩", (0.82, 0.84, 0.86, 1), rough=0.25, metal=0.3)
polyg_m  = M_simple("綠色採光罩", (0.10, 0.28, 0.20, 1), rough=0.3, metal=0.2)
nb_tiles = [M_tile("鄰牆磁磚1", (0.84, 0.84, 0.82, 1)), M_tile("鄰牆磁磚2", (0.80, 0.77, 0.70, 1), size=0.06),
            M_tile("鄰牆磁磚3", (0.86, 0.85, 0.80, 1), size=0.20), M_tile("鄰牆磁磚4", (0.72, 0.70, 0.66, 1), size=0.10)]
nb_roofs = [M_corrugated("鄰屋鐵皮淺綠", (0.48, 0.66, 0.66, 1), axis=1, pitch=0.2),
            M_corrugated("鄰屋鐵皮灰", (0.55, 0.57, 0.58, 1), axis=1, pitch=0.2),
            M_corrugated("鄰屋鐵皮白", (0.82, 0.80, 0.72, 1), axis=1, pitch=0.2),
            M_corrugated("鄰屋鐵皮灰綠", (0.40, 0.55, 0.55, 1), axis=1, pitch=0.2)]
orange_tile = M_corrugated("橘色瓦", (0.62, 0.22, 0.10, 1), axis=1, pitch=0.25, rough=0.6, metal=0.0)
dark_tile = M_corrugated("黑瓦", (0.10, 0.11, 0.12, 1), axis=1, pitch=0.25, rough=0.6, metal=0.0)

# ---------------------------------------------------------------- body（v4：依 Cliff 外觀照片 03/04/35 重做）
# 座標：x = 面寬 0..W，y 負值朝街道（房子正面在 y=0），z 向上。1F 前院加蓋車棚 y = -CAN_D..0。
T = 0.20  # 牆厚
box("左牆", -T, 0, 0, 0, D, ZR + PARA, tile)
box("右牆", W, 0, 0, W + T, D, ZR + PARA, tile)
box("後牆", -T, D, 0, W + T, D + T, ZR + PARA, tile)
for i, z in enumerate((Z2, Z3, ZR)):
    box(f"樓板{i+2}", 0, 0.2, z - 0.18, W, D, z + 0.12, white)
# 正面兩側磁磚壁柱（貫通 2F–屋頂）+ 每層樓板飾帶
box("壁柱左", -T, -0.12, Z2 - 0.3, 0.30, 0.2, ZR + PARA, tile)
box("壁柱右", W - 0.30, -0.12, Z2 - 0.3, W + T, 0.2, ZR + PARA, tile)
box("女兒牆", 0.30, -0.12, ZR + 0.15, W - 0.30, 0.15, ZR + PARA, tile)
box("壓頂", -T - 0.06, -0.20, ZR + PARA, W + T + 0.06, 0.25, ZR + PARA + 0.07, white, bevel=0.012)
box("屋頂飾帶", -T - 0.03, -0.17, ZR - 0.05, W + T + 0.03, 0.2, ZR + 0.15, white, bevel=0.01)
box("露台地坪", 0, 0.15, ZR + 0.12, W, SB, ZR + 0.14, floor_t)

# ---- 1F 正面牆（門 + 白鐵窗）
box("1F 正面牆左", 0, 0, 0, 0.75, 0.2, F1, tile)
box("1F 正面牆中", 2.65, 0, 0, 3.2, 0.2, F1, tile)
box("1F 正面牆右", 4.35, 0, 0, W, 0.2, F1, tile)
box("1F 窗下牆", 0.75, 0, 0, 2.65, 0.2, 0.85, tile)
box("1F 窗上牆", 0.75, 0, 2.45, 2.65, 0.2, F1, tile)
box("1F 門上牆", 3.2, 0, 2.75, 4.35, 0.2, F1, tile)
box("1F 窗玻璃", 0.8, 0.12, 0.85, 2.6, 0.14, 2.45, glass)
for k in range(1, 13):
    x = 0.75 + k * 1.9 / 13
    box(f"1F 窗直格{k}", x - 0.01, -0.06, 0.88, x + 0.01, -0.04, 2.42, grille, bevel=0)
for z in (0.88, 1.45, 2.0, 2.42):
    box(f"1F 窗橫格{z}", 0.75, -0.07, z - 0.015, 2.65, -0.03, z + 0.015, grille, bevel=0)
box("大門", 3.22, 0.06, 0.02, 4.33, 0.12, 2.2, door_m, bevel=0.004)
for k in range(9):  # 門板波浪壓紋（用細條近似）
    x = 3.4 + k * 0.1
    box(f"門紋{k}", x, 0.045, 0.3, x + 0.02, 0.06, 2.0, darksteel, bevel=0)
box("門楣窗", 3.22, 0.06, 2.24, 4.33, 0.10, 2.72, glass)
for x in (3.5, 3.78, 4.06):
    box(f"門楣格{x}", x, 0.03, 2.24, x + 0.02, 0.06, 2.72, darksteel, bevel=0)
box("門框", 3.18, 0.02, 0.0, 4.37, 0.06, 2.76, darksteel, bevel=0.003)
box("門把", 3.32, 0.0, 1.0, 3.36, 0.06, 1.3, steel, bevel=0)
box("紅春聯左", 3.0, -0.005, 1.2, 3.15, 0.0, 2.35, M_simple("春聯紅", (0.55, 0.03, 0.02, 1), rough=0.6), bevel=0)
box("紅春聯橫", 3.2, -0.005, 2.78, 4.35, 0.0, 2.95, bpy.data.materials["春聯紅"], bevel=0)
cyl("1F 頂燈", W / 2, -2.6, 2.98, 3.02, 0.16, M_simple("吸頂燈", (1, 1, 1, 1), emit=(1, 0.95, 0.85, 1),
    emit_str=8.0 if NIGHT else 0.3), verts=24)

# ---- 1F 前院車棚：兩側米黃矮牆 + 木格柵、深灰鋼樑、黑色頂板、不鏽鋼前框、右側不鏽鋼門
box("車庫地坪", 0, -CAN_D, 0, W, 0.0, 0.05, M_tile("車庫地磚", (0.32, 0.30, 0.29, 1), (0.16, 0.16, 0.16, 1), 0.30))
for side, x0, x1 in (("左", 0.0, 0.12), ("右", W - 0.12, W)):
    box(f"車棚矮牆{side}", x0, -CAN_D + 0.3, 0, x1, 0, 1.15, yellow_w, bevel=0.005)
    for k in range(11):
        z = 1.2 + k * 0.16
        box(f"木格柵{side}{k}", x0 + (0.0 if side == "左" else 0.0), -CAN_D + 0.35, z, x1, -0.15, z + 0.125, wood, bevel=0.004)
zc_ = 3.0
# 前緣：米色封板橫樑（內有崁燈）＋左側磁磚柱（照片 IMG_8630/8631）
fascia_m = M_simple("車棚封板米", (0.80, 0.77, 0.68, 1), rough=0.5)
box("前框橫樑", -0.05, -CAN_D - 0.02, zc_ - 0.45, W, -CAN_D + 0.30, zc_ + 0.12, fascia_m, bevel=0.01)
box("前框天花", 0.0, -CAN_D + 0.30, zc_ - 0.30, W, -CAN_D + 1.0, zc_ - 0.26, fascia_m, bevel=0)
cyl("前框崁燈", W / 2, -CAN_D + 0.6, zc_ - 0.31, zc_ - 0.30, 0.06, M_simple("崁燈", (1, 1, 1, 1), emit=(1.0, 0.9, 0.75, 1), emit_str=(15.0 if NIGHT else 0.5)), verts=16)
box("前框左柱", 0.0, -CAN_D, 0, 0.36, -CAN_D + 0.36, zc_ - 0.45, tile, bevel=0.005)
box("左柱電表箱", 0.04, -CAN_D - 0.08, 1.25, 0.32, -CAN_D, 1.65, M_simple("電表灰箱", (0.55, 0.56, 0.55, 1), rough=0.45), bevel=0.01)
box("左柱電表", 0.08, -CAN_D - 0.10, 0.75, 0.28, -CAN_D, 1.05, M_simple("白電表", (0.88, 0.88, 0.86, 1), rough=0.4), bevel=0.01)
cyl("左柱落水管", -0.05, -CAN_D + 0.1, 0.0, zc_ - 0.1, 0.035, steel, verts=12)
box("前框左不鏽鋼柱", 0.38, -CAN_D + 0.05, 0, 0.46, -CAN_D + 0.13, zc_ - 0.45, steel, bevel=0.004)
box("前框右柱", W - 0.22, -CAN_D, 0, W, -CAN_D + 0.22, zc_, tile)
# 右側不鏽鋼門（上段格窗、中段直條、下段實心板）
gx0, gx1 = 3.55, W - 0.22
box("不鏽鋼門框", gx0, -CAN_D + 0.02, 0.03, gx1, -CAN_D + 0.08, zc_ - 0.45, steel, bevel=0.004)
box("門下板", gx0 + 0.05, -CAN_D, 0.08, gx1 - 0.05, -CAN_D + 0.03, 1.15, M_noise("髮絲紋不鏽鋼",
    (0.55, 0.56, 0.57, 1), (0.70, 0.71, 0.72, 1), scale=60, rough=(0.25, 0.4), metal=1.0), bevel=0.003)
# 中段：橫向百葉條（約 11 條）＋左右與中間直框（照片 03 近看）
for k in range(11):
    z = 1.22 + k * (2.0 - 1.22) / 10
    box(f"門橫百葉{k}", gx0 + 0.06, -CAN_D - 0.01, z - 0.018, gx1 - 0.06, -CAN_D + 0.02, z + 0.018, steel, bevel=0.002)
for x in (gx0 + 0.06, (gx0 + gx1) / 2 - 0.015, gx1 - 0.09):
    box(f"門直框{x:.2f}", x, -CAN_D - 0.02, 1.15, x + 0.03, -CAN_D + 0.02, 2.05, steel, bevel=0)
for z in (1.15, 2.05, 2.12):
    box(f"門橫條{z}", gx0 + 0.05, -CAN_D - 0.015, z - 0.015, gx1 - 0.05, -CAN_D + 0.02, z + 0.015, steel, bevel=0)
# 上段：4 × 2 方格窗
for k in range(5):
    x = gx0 + 0.05 + k * (gx1 - gx0 - 0.1) / 4
    box(f"門上格{k}", x - 0.014, -CAN_D - 0.01, 2.12, x + 0.014, -CAN_D + 0.02, zc_ - 0.45, steel, bevel=0)
box("門上格中橫", gx0 + 0.05, -CAN_D - 0.01, (2.12 + zc_ - 0.45) / 2 - 0.014, gx1 - 0.05, -CAN_D + 0.02, (2.12 + zc_ - 0.45) / 2 + 0.014, steel, bevel=0)
# 下段實心板上的竹子蝕刻（淡色線條）
etch = M_simple("蝕刻竹", (0.42, 0.40, 0.33, 1), rough=0.5, metal=0.6)
for k, (ex, h_) in enumerate(((0.35, 0.75), (0.45, 0.9), (0.55, 0.65))):
    box(f"竹桿{k}", gx0 + ex, -CAN_D - 0.003, 0.25, gx0 + ex + 0.012, -CAN_D, 0.25 + h_, etch, bevel=0)
    for j in range(3):
        lf = box(f"竹葉{k}{j}", gx0 + ex - 0.08, -CAN_D - 0.003, 0.45 + j * 0.2 + k * 0.05, gx0 + ex + 0.08, -CAN_D, 0.47 + j * 0.2 + k * 0.05, etch, bevel=0)
        lf.rotation_euler = (0, math.radians(25 if j % 2 else -25), 0)
box("門把手", gx0 + 0.12, -CAN_D - 0.06, 0.95, gx0 + 0.15, -CAN_D, 1.3, steel, bevel=0.01)
box("信箱", gx0 + 0.3, -CAN_D - 0.08, 1.30, gx0 + 0.6, -CAN_D, 1.62, steel, bevel=0.01)
# 電表（右柱外側）、左柱信箱
for k, z in enumerate((1.80, 1.42)):
    box(f"電表{k}", W - 0.21, -CAN_D - 0.12, z, W + 0.03, -CAN_D, z + 0.34, M_simple("電表殼", (0.30, 0.38, 0.50, 1), rough=0.4), bevel=0.01)
    box(f"電表窗{k}", W - 0.17, -CAN_D - 0.135, z + 0.09, W - 0.01, -CAN_D - 0.12, z + 0.27, M_simple("電表玻璃", (0.82, 0.85, 0.86, 1), rough=0.1), bevel=0.01)
box("水表", W - 0.18, -CAN_D - 0.10, 0.85, W + 0.0, -CAN_D, 1.05, M_simple("水表灰", (0.75, 0.76, 0.76, 1), rough=0.4), bevel=0.01)
cyl("電表管", W - 0.10, -CAN_D - 0.06, 0.2, 1.35, 0.022, M_simple("灰色PVC", (0.55, 0.56, 0.55, 1), rough=0.5), verts=10)
# 頂：深灰鋼格樑 + 黑頂板 + 白色壓條
for k in range(9):
    y = -CAN_D + 0.2 + k * (CAN_D - 0.3) / 8
    box(f"鋼樑{k}", 0.05, y - 0.04, zc_ - 0.14, W - 0.05, y + 0.04, zc_ + 0.02, darksteel, bevel=0.003)
for x in (0.1, 1.3, 2.5, 3.7, W - 0.1):
    box(f"縱樑{x}", x - 0.05, -CAN_D + 0.1, zc_ - 0.2, x + 0.05, 0.0, zc_ - 0.1, darksteel, bevel=0.003)
box("車棚頂板", 0.0, -CAN_D, zc_ + 0.02, W, 0.15, zc_ + 0.07, blackroof, bevel=0)
for x in (0.04, 1.3, 2.5, 3.7, W - 0.04):
    box(f"白壓條縱{x}", x - 0.015, -CAN_D, zc_ + 0.07, x + 0.015, 0.15, zc_ + 0.08, white, bevel=0)
for y in (-CAN_D + 0.02, -CAN_D * 0.75, -CAN_D * 0.5, -CAN_D * 0.25, 0.1):
    box(f"白壓條橫{y:.2f}", 0.0, y - 0.025, zc_ + 0.07, W, y + 0.025, zc_ + 0.082, white, bevel=0)
cyl("車棚落水管", 0.30, -CAN_D + 0.20, 0.0, zc_ - 0.05, 0.04, M_simple("灰色PVC2", (0.6, 0.6, 0.58, 1), rough=0.5), verts=12)
box("前院門口斜坡", 0, -CAN_D - 0.55, 0, W, -CAN_D, 0.04, concrete, bevel=0.01)

# 車棚頂上的冷氣室外機（照片：2F 鐵窗前）
def ac_unit(name, x, y, z, w=0.80, d=0.30, h=0.55, face=-1):
    box(name, x, y, z, x + w, y + d, z + h, acm, bevel=0.015)
    g = cyl(name + "_格柵", 0, 0, 0, 0.02, h * 0.40, M_simple("風扇格柵", (0.12, 0.12, 0.12, 1), rough=0.5), verts=28)
    g.rotation_euler = (math.pi / 2, 0, 0); g.location = (x + w * 0.36, y - 0.005 if face < 0 else y + d + 0.005, z + h / 2)
    for k in range(4):
        box(f"{name}_腳{k}", x + 0.05 + (k % 2) * (w - 0.15), y + 0.02 + (k // 2) * (d - 0.08), z - 0.08,
            x + 0.10 + (k % 2) * (w - 0.15), y + 0.06 + (k // 2) * (d - 0.08), z, darksteel, bevel=0)
    cyl(name + "_冷媒管", x + w + 0.05, y + d / 2, z + 0.1, z + h + 0.4, 0.025, M_simple("保溫管", (0.85, 0.84, 0.80, 1), rough=0.7), verts=10)
ac_unit("冷氣機1", 0.45, -0.95, zc_ + 0.17)
ac_unit("冷氣機2", 3.55, -0.95, zc_ + 0.17)

# ---- 2F：整面白鐵窗（方格）罩住推拉窗；鐵窗外凸 0.55 m
box("2F 窗台牆", 0.30, -0.02, Z2 - 0.18, W - 0.30, 0.2, Z2 + 0.15, tile)
box("2F 窗楣", 0.30, -0.02, Z3 - 0.35, W - 0.30, 0.2, Z3 - 0.18, tile)
gy = -0.55
gz0, gz1 = zc_ + 0.12, Z3 - 0.2
box("2F 鐵窗底框", 0.30, gy, gz0, W - 0.30, 0.0, gz0 + 0.05, grille, bevel=0.004)
box("2F 鐵窗頂", 0.30, gy - 0.03, gz1 - 0.06, W - 0.30, 0.0, gz1, grille, bevel=0.004)
for side_x in (0.30, W - 0.34):
    box(f"2F 鐵窗側{side_x}", side_x, gy, gz0, side_x + 0.04, 0.0, gz1, grille, bevel=0)
nx, nz = 22, 7
for k in range(1, nx):
    x = 0.30 + k * (W - 0.60) / nx
    box(f"2F 直{k}", x - 0.009, gy - 0.01, gz0, x + 0.009, gy + 0.01, gz1, grille, bevel=0)
for k in range(1, nz):
    z = gz0 + k * (gz1 - gz0) / nz
    box(f"2F 橫{k}", 0.30, gy - 0.012, z - 0.009, W - 0.30, gy + 0.008, z + 0.009, grille, bevel=0)
    for side_x in (0.30, W - 0.32):  # 側面也有格
        box(f"2F 側橫{k}{side_x}", side_x, gy, z - 0.008, side_x + 0.02, 0.0, z + 0.008, grille, bevel=0)
# 鐵窗內的逃生門（開一扇）
def gate_frame(tag, xa, xb, za, zb, y):
    for (p0, p1) in (((xa, za), (xb, za + 0.035)), ((xa, zb - 0.035), (xb, zb)), ((xa, za), (xa + 0.035, zb)), ((xb - 0.035, za), (xb, zb))):
        box(f"{tag}{p0[0]:.2f}{p0[1]:.2f}", p0[0], y - 0.03, p0[1], p1[0], y - 0.005, p1[1], grille, bevel=0)
gate_frame("2F逃生門", W / 2 + 0.25, W / 2 + 1.45, gz0 + 0.35, gz0 + 1.75, gy)

# ---- 3F：外凸陽台板 + 寶瓶欄杆 + 拱形白鐵窗
box("3F 陽台板", 0.30, -0.65, Z3 - 0.08, W - 0.30, 0.1, Z3 + 0.12, white, bevel=0.01)
box("欄杆扶手", 0.30, -0.70, Z3 + 0.92, W - 0.30, -0.36, Z3 + 1.08, tile, bevel=0.012)
for (a_, b_) in ((0.30, 0.95), (W - 0.95, W - 0.30)):   # 欄杆兩端實心磁磚墩（照片正面）
    box(f"欄杆端墩{a_:.1f}", a_, -0.70, Z3 + 0.30, b_, -0.36, Z3 + 0.92, tile, bevel=0.005)
for a_ in (0.30, W - 0.36):                              # 陽台側面磁磚回牆
    box(f"欄杆側回{a_:.1f}", a_, -0.70, Z3 + 0.12, a_ + 0.06, 0.0, Z3 + 1.08, tile, bevel=0)
box("欄杆底座", 0.30, -0.70, Z3 - 0.20, W - 0.30, -0.36, Z3 + 0.30, tile, bevel=0.01)
n_bal = 11
for k in range(n_bal):
    x = 1.08 + k * (W - 2.16) / (n_bal - 1)
    # 寶瓶：上下細、中間胖（以多段圓柱近似車床輪廓）
    prof = [(0.00, 0.055), (0.05, 0.055), (0.08, 0.036), (0.20, 0.070), (0.34, 0.078), (0.46, 0.052), (0.55, 0.034), (0.60, 0.050), (0.64, 0.055)]
    bm = bmesh.new(); rings = []
    for (h, r) in prof:
        rings.append([bm.verts.new((x + r * math.cos(a), -0.53 + r * math.sin(a), Z3 + 0.30 + h * 0.96))
                      for a in [2 * math.pi * i / 14 for i in range(14)]])
    for r0, r1 in zip(rings, rings[1:]):
        for i in range(14):
            bm.faces.new([r0[i], r0[(i + 1) % 14], r1[(i + 1) % 14], r1[i]])
    me = bpy.data.meshes.new(f"寶瓶{k}"); bm.to_mesh(me); bm.free()
    o = link(bpy.data.objects.new(f"寶瓶{k}", me)); me.materials.append(white)
    for pg in me.polygons: pg.use_smooth = True
# 拱形鐵窗：兩肩水平、中央弧拱（照片）
ay = -0.50
az0 = Z3 + 1.08; shoulder = ZR - 0.75; crown = ZR - 0.18
ax0, ax1 = 0.35, W - 0.35; acx = W / 2; arw = (ax1 - ax0) / 2 - 0.25
def arch_top(x):
    dx = (x - acx) / arw
    if abs(dx) >= 1: return shoulder
    return shoulder + (crown - shoulder) * math.sqrt(1 - dx * dx)
bm = bmesh.new(); pts = []
N = 48
for i in range(N + 1):
    x = ax0 + (ax1 - ax0) * i / N
    pts.append((x, arch_top(x)))
for (x0_, z0_), (x1_, z1_) in zip(pts, pts[1:]):
    v = [bm.verts.new((x0_, ay, z0_)), bm.verts.new((x1_, ay, z1_)),
         bm.verts.new((x1_, ay, z1_ + 0.05)), bm.verts.new((x0_, ay, z0_ + 0.05))]
    bm.faces.new(v)
me = bpy.data.meshes.new("拱框"); bm.to_mesh(me); bm.free()
o = link(bpy.data.objects.new("拱框", me)); me.materials.append(grille)
o.modifiers.new("s", "SOLIDIFY").thickness = 0.05
for k in range(1, 26):
    x = ax0 + k * (ax1 - ax0) / 26
    box(f"3F 直格{k}", x - 0.009, ay - 0.01, az0, x + 0.009, ay + 0.01, arch_top(x), grille, bevel=0)
for k in range(1, 7):
    z = az0 + k * 0.27
    xs = [x for x, zz in pts if zz >= z]
    if xs:
        box(f"3F 橫格{k}", xs[0], ay - 0.012, z - 0.009, xs[-1], ay + 0.008, z + 0.009, grille, bevel=0)
gate_frame("3F逃生門", W / 2 + 0.15, W / 2 + 1.35, az0 + 0.6, az0 + 1.5, ay)
box("3F 拱上牆", 0.30, -0.02, Z3 + 0.12, W - 0.30, 0.2, Z3 + 0.25, tile)
box("3F 拱楣牆", 0.30, -0.02, ZR - 0.3, W - 0.30, 0.2, ZR - 0.05, tile)
for side_x in (ax0, ax1 - 0.04):  # 鐵窗側邊回到牆
    box(f"3F 鐵窗側{side_x}", side_x, ay, az0, side_x + 0.04, 0.0, shoulder + 0.05, grille, bevel=0)
box("3F 鐵窗頂蓋", ax0, ay - 0.02, crown + 0.05, ax1, 0.0, crown + 0.08, M_simple("鐵窗頂浪板", (0.85, 0.85, 0.83, 1), rough=0.4), bevel=0)

# ---------------------------------------------------------------- 4F（v7：依 Cliff 12/14 照片 IMG_6168/6169/6137）
# 前面整片露台（米黃女兒牆、白磚地），後面米黃色牆＋咖啡色四扇落地拉門（中間兩扇菱形紗門）＋上方三格氣窗，
# 左段牆掛 Panasonic 冷氣，屋簷出挑約 1.3 m、白色天花板＋吸頂燈。右邊那面米白鐵皮牆＋方格窗是右鄰的四樓。
# 屋頂：屋脊與馬路平行（沿 x），前坡、後坡各 12 片（每坡 4 片橫排、中間走道 × 3 片順坡，長邊順坡）。
z0 = ZR + 0.12
y0, y1 = SB, D                 # 4F 前牆（門牆）、後牆
ze = z0 + EAVE                 # 簷高
ym = (y0 + y1) / 2             # 屋脊
zr = ze + RISE
box("4F 門牆", 0.0, y0, z0, W, y0 + 0.18, ze, yellow_w)
brown = M_simple("咖啡鋁框", (0.20, 0.12, 0.05, 1), rough=0.35, metal=0.6)
dx0, dx1, dz1, tz1 = 1.35, 4.25, z0 + 2.15, z0 + 2.75
box("4F 拉門玻璃", dx0, y0 - 0.030, z0 + 0.06, dx1, y0 - 0.026, tz1, glass, bevel=0)
box("4F 門後簾", dx0, y0 + 0.08, z0 + 0.1, dx1, y0 + 0.11, tz1 - 0.05, curtain, bevel=0)
# 照片 IMG_6137：外側兩扇與上方氣窗後面是白色百褶窗簾
sheer = M_simple("白窗簾", (0.92, 0.92, 0.90, 1), rough=0.8, alpha=0.92)
for k, (xa, xb) in enumerate(((dx0 + 0.03, dx0 + (dx1 - dx0) / 4 - 0.03), (dx1 - (dx1 - dx0) / 4 + 0.03, dx1 - 0.03))):
    for j in range(7):
        xx = xa + j * (xb - xa) / 7
        box(f"4F 窗簾褶{k}{j}", xx, y0 - 0.022 + (j % 2) * 0.008, z0 + 0.12, xx + (xb - xa) / 7, y0 - 0.012 + (j % 2) * 0.008, z0 + 2.08, sheer, bevel=0)
for j in range(12):
    xx = dx0 + 0.03 + j * (dx1 - dx0 - 0.06) / 12
    box(f"4F 氣窗簾{j}", xx, y0 - 0.022 + (j % 2) * 0.008, z0 + 2.22, xx + (dx1 - dx0 - 0.06) / 12, y0 - 0.012 + (j % 2) * 0.008, tz1 - 0.08, sheer, bevel=0)
pw = (dx1 - dx0) / 4
for k in range(5):   # 直框
    x = dx0 + k * pw
    box(f"4F 拉門直框{k}", x - 0.025, y0 - 0.06, z0 + 0.04, x + 0.025, y0 + 0.0, tz1, brown, bevel=0)
for z in (z0 + 0.04, z0 + 1.1, dz1, tz1 - 0.03):
    box(f"4F 拉門橫框{z:.2f}", dx0 - 0.03, y0 - 0.06, z - 0.025, dx1 + 0.03, y0 + 0.0, z + 0.025, brown, bevel=0)
box("4F 門內暗", dx0 + (dx1 - dx0) / 4, y0 - 0.022, z0 + 0.1, dx1 - (dx1 - dx0) / 4, y0 - 0.02, dz1 - 0.05, M_simple("門內暗", (0.05, 0.045, 0.04, 1), rough=0.9), bevel=0)
for k in (1, 2):    # 中間兩扇菱形紗門
    xa = dx0 + k * pw + 0.04; xb = xa + pw - 0.08
    box(f"4F 紗門{k}", xa, y0 - 0.05, z0 + 0.1, xb, y0 - 0.04, dz1 - 0.05,
        M_simple("菱形紗網", (0.25, 0.20, 0.14, 1), rough=0.5, metal=0.4, alpha=0.55), bevel=0)
    za_, zb_ = z0 + 0.1, dz1 - 0.05
    for sgn in (1, -1):      # 菱形格：兩向斜條，裁切在門扇範圍內
        kk = sgn * math.tan(math.radians(30))
        cmin = min(xa - kk * za_, xa - kk * zb_, xb - kk * za_, xb - kk * zb_)
        cmax = max(xa - kk * za_, xa - kk * zb_, xb - kk * za_, xb - kk * zb_)
        nst = int((cmax - cmin) / 0.15)
        for j in range(1, nst):
            c = cmin + j * (cmax - cmin) / nst
            pts = []
            for zz_ in (za_, zb_):
                xx_ = c + kk * zz_
                if xa <= xx_ <= xb: pts.append((xx_, zz_))
            for xx_ in (xa, xb):
                zz_ = (xx_ - c) / kk
                if za_ <= zz_ <= zb_: pts.append((xx_, zz_))
            if len(pts) < 2: continue
            (ax_, az_), (bx_, bz_) = pts[0], pts[1]
            L = math.hypot(bx_ - ax_, bz_ - az_)
            if L < 0.03: continue
            bar = box(f"4F 菱格{k}{sgn}{j}", -0.007, -0.004, -L / 2, 0.007, 0.004, L / 2, brown, bevel=0)
            bar.location = ((ax_ + bx_) / 2, y0 - 0.055, (az_ + bz_) / 2)
            bar.rotation_euler = (0, math.atan2(bx_ - ax_, bz_ - az_), 0)
for k in (1, 2):
    cyl(f"4F 門把{k}", dx0 + k * pw + (0.06 if k == 1 else pw - 0.06), y0 - 0.08, z0 + 1.0, z0 + 1.2, 0.012, brown, verts=8)
box("4F 門檻", dx0 - 0.1, y0 - 0.25, z0, dx1 + 0.1, y0, z0 + 0.06, M_simple("磨石門檻", (0.35, 0.33, 0.30, 1), rough=0.5), bevel=0.005)
ac_unit("4F 冷氣", 0.25, y0 - 0.34, z0 + 1.65, w=0.80, d=0.30, h=0.55)
for k in range(2):
    box(f"4F 冷氣架{k}", 0.35 + k * 0.55, y0 - 0.40, z0 + 1.45, 0.38 + k * 0.55, y0, z0 + 1.65, M_simple("鍍鋅架", (0.55, 0.56, 0.57, 1), rough=0.4, metal=0.8), bevel=0)
# 靠右鄰鐵皮牆斜放的鐵窗架（照片 IMG_6169 左下、IMG_6137 右下）
rack = M_simple("舊鐵窗架", (0.40, 0.41, 0.42, 1), rough=0.5, metal=0.7)
rk = bpy.data.objects.new("4F 鐵窗架", None); scn.collection.objects.link(rk)
for k in range(6):
    b_ = box(f"4F 鐵窗架直{k}", -0.015, k * 0.26, 0.0, 0.015, k * 0.26 + 0.03, 1.35, rack, bevel=0); b_.parent = rk
for k in range(5):
    b_ = box(f"4F 鐵窗架橫{k}", -0.015, 0.0, 0.05 + k * 0.32, 0.015, 1.33, 0.08 + k * 0.32, rack, bevel=0); b_.parent = rk
rk.location = (W - 0.62, SB - 1.75, ZR + 0.14); rk.rotation_euler = (0, math.radians(22), 0)
box("4F 水槽盆", 0.32, y0 - 1.55, z0 + 0.72, 0.80, y0 - 1.05, z0 + 0.86, steel, bevel=0.01)
box("4F 水槽盆內", 0.36, y0 - 1.51, z0 + 0.78, 0.76, y0 - 1.09, z0 + 0.861, M_simple("盆內暗", (0.25, 0.25, 0.26, 1), rough=0.3, metal=0.8), bevel=0)
for (lx, ly) in ((0.34, y0 - 1.53), (0.76, y0 - 1.53), (0.34, y0 - 1.09), (0.76, y0 - 1.09)):
    cyl(f"4F 水槽腳{lx:.2f}{ly:.2f}", lx, ly, z0, z0 + 0.72, 0.015, steel, verts=8)
box("4F 水槽層板", 0.34, y0 - 1.53, z0 + 0.25, 0.78, y0 - 1.07, z0 + 0.27, steel, bevel=0)
cyl("4F 女兒牆扶手", ZR + PARA + 0.12, 0.25, 0.25, y0 - 0.3, 0.03, steel, verts=12, axis="X")
bpy.data.objects["4F 女兒牆扶手"].rotation_euler = (0, math.pi / 2, math.pi / 2)
bpy.data.objects["4F 女兒牆扶手"].location = (0.22, (0.25 + y0 - 0.3) / 2, ZR + PARA + 0.12)
# 兩側山牆（米白鐵皮）＋ 後牆
for xx, nm in ((0.0, "左"), (W - 0.08, "右")):
    poly(f"4F {nm}山牆", [(xx, y0, z0), (xx, y1, z0), (xx, y1, ze), (xx, ym, zr), (xx, y0, ze)],
         [(0, 1, 2, 3, 4)] if nm == "右" else [(4, 3, 2, 1, 0)], cream, 0.08)
box("4F 後牆", 0, y1 - 0.08, z0, W, y1, ze, cream)
# 屋面：前坡出簷 1.3 m 蓋住門前、後坡出簷 0.45
ov = 1.3
sl = RISE / (ym - y0)
ezf = ze - ov * sl
ezb = ze - 0.45 * sl
poly("前屋面", [(-0.12, y0 - ov, ezf), (W + 0.12, y0 - ov, ezf), (W + 0.12, ym, zr), (-0.12, ym, zr)], [(0, 1, 2, 3)], roofm, 0.05)
poly("後屋面", [(-0.12, ym, zr), (W + 0.12, ym, zr), (W + 0.12, y1 + 0.45, ezb), (-0.12, y1 + 0.45, ezb)], [(0, 1, 2, 3)], roofm, 0.05)
box("屋脊蓋", -0.12, ym - 0.30, zr - 0.02, W + 0.12, ym + 0.30, zr + 0.06, ridge)
box("前簷封板", -0.14, y0 - ov - 0.02, ezf - 0.22, W + 0.14, y0 - ov + 0.02, ezf + 0.02, white)
box("簷槽", -0.14, y0 - ov - 0.16, ezf - 0.20, W + 0.14, y0 - ov - 0.02, ezf - 0.06, steel)
box("簷下天花", 0.0, y0 - ov, ezf - 0.24, W, y0, ezf - 0.20, M_corrugated("白色天花板", (0.88, 0.88, 0.85, 1), axis=1, pitch=0.3, rough=0.5, metal=0.1), bevel=0)
cyl("簷下吸頂燈", 2.8, y0 - 0.55, ezf - 0.32, ezf - 0.24, 0.13, bpy.data.materials["吸頂燈"], verts=20)
cyl("4F 落水管直", 0.0, y0 - ov - 0.1, ZR + 0.14, ezf - 0.15, 0.045, rain_m, verts=12)
bpy.data.objects["4F 落水管直"].location.x = -0.05
for k in range(2):   # 斜撐鐵條（照片）
    poly(f"4F 斜撐{k}", [(0.05 + k * (W - 0.15), y0, z0 + 2.2), (0.05 + k * (W - 0.15), y0 - ov + 0.2, ezf - 0.25),
                       (0.10 + k * (W - 0.15), y0 - ov + 0.2, ezf - 0.25), (0.10 + k * (W - 0.15), y0, z0 + 2.2)], [(0, 1, 2, 3)], darksteel, 0.02)


slope_front = math.atan2(RISE, ym - y0)
def pv_panel(name, xc, s, side):
    """xc：板中心 x；s：沿坡距離（由屋脊往下，板中心）；side：+1 前坡 / -1 後坡。長邊順坡。"""
    ang = slope_front
    yc = ym - side * s * math.cos(ang); zc = zr - s * math.sin(ang) + 0.12
    me = bpy.data.meshes.new(name); bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(PV_W - 0.02, PV_L - 0.02, PV_T), verts=bm.verts)
    bm.to_mesh(me); bm.free()
    o = link(bpy.data.objects.new(name, me)); me.materials.append(pvm)
    fr = box(name + "_框", -PV_W / 2, -PV_L / 2, -PV_T / 2 - 0.005, PV_W / 2, PV_L / 2, PV_T / 2 - 0.004, alu)
    fr.parent = o
    o.location = (xc, yc, zc); o.rotation_euler = (side * ang, 0, 0)
    if NIGHT:
        h = box(name + "_hud", -PV_W / 2, -PV_L / 2, PV_T / 2, PV_W / 2, -PV_L / 2 + 0.012, PV_T / 2 + 0.004, hud)
        h.parent = o
    return o

GAP = 0.28   # 中間走道
cols = [W / 2 - GAP / 2 - PV_W * 1.5, W / 2 - GAP / 2 - PV_W * 0.5, W / 2 + GAP / 2 + PV_W * 0.5, W / 2 + GAP / 2 + PV_W * 1.5]
n = 0
for side in (+1, -1):
    for r in range(3):
        s = 0.40 + PV_L * (r + 0.5)
        for xc in cols:
            n += 1; pv_panel(f"PV{n:02d}", xc, s, side)
assert n == 24, n
for side in (+1, -1):   # 走道裡的鋁軌、線槽
    for r in range(9):
        s = 0.35 + r * 0.6; yy = ym - side * s * math.cos(slope_front); zz = zr - s * math.sin(slope_front) + 0.04
        box(f"支架{side}{r}", W / 2 - 0.14, yy - 0.03, zz, W / 2 + 0.14, yy + 0.03, zz + 0.05, alu)

# 前露台：米黃內牆、排氣管
box("露台內牆", 0.30, 0.15, ZR + 0.14, W - 0.30, 0.18, ZR + PARA - 0.02, yellow_w, bevel=0)
for (a_, b_) in ((0.0, 0.18), (W - 0.18, W)):   # 兩側女兒牆（露台內側米黃）
    box(f"露台側女兒牆{a_:.1f}", a_, 0.15, ZR + 0.14, b_, SB, ZR + PARA, yellow_w, bevel=0.005)
    box(f"露台側壓頂{a_:.1f}", a_ - 0.02, 0.15, ZR + PARA, b_ + 0.02, SB, ZR + PARA + 0.05, M_simple("米黃壓頂", (0.86, 0.80, 0.62, 1), rough=0.6), bevel=0.005)
# v10：前女兒牆上沒有扶手（照片 IMG_6169）；照片 03 屋頂那條細線是 4F 門口屋簷的不鏽鋼水槽

# ---------------------------------------------------------------- 窗後室內（讓玻璃看得到深度）
def room(tag, x0, x1, z0, z1, ydepth=3.0, y_glass=0.16):
    box(f"{tag}_後牆", x0, y_glass + ydepth, z0, x1, y_glass + ydepth + 0.05, z1, room_w)
    box(f"{tag}_天花", x0, y_glass, z1 - 0.02, x1, y_glass + ydepth, z1, room_w)
    box(f"{tag}_地板", x0, y_glass, z0, x1, y_glass + ydepth, z0 + 0.02, room_f)
    box(f"{tag}_左", x0, y_glass, z0, x0 + 0.05, y_glass + ydepth, z1, room_w)
    box(f"{tag}_右", x1 - 0.05, y_glass, z0, x1, y_glass + ydepth, z1, room_w)
    box(f"{tag}_簾", x0 + 0.05, y_glass + 0.25, z0 + 0.1, x0 + (x1 - x0) * 0.32, y_glass + 0.32, z1 - 0.1, curtain)
    box(f"{tag}_櫃", x1 - 1.4, y_glass + ydepth - 0.6, z0, x1 - 0.2, y_glass + ydepth, z0 + 0.9, room_f)
    if NIGHT:
        L = bpy.data.lights.new(f"{tag}_燈", "POINT"); L.energy = 60; L.color = (1.0, 0.75, 0.5); L.shadow_soft_size = 0.3
        lo = bpy.data.objects.new(L.name, L); scn.collection.objects.link(lo)
        lo.location = ((x0 + x1) / 2, y_glass + ydepth * 0.6, z1 - 0.4)
room("1F室內", 0.8, 2.6, 0.05, 2.7, ydepth=3.5, y_glass=0.2)
room("4F室內", 0.2, W - 0.2, z0, ze - 0.05, ydepth=3.5, y_glass=y0 + 0.18)

# ---- 2F / 3F 前陽台（照片 15/16/25：約 1.2 m 深開放陽台，木紋地磚、磁磚側牆，
#      前緣寶瓶欄杆＋磁磚扶手，外面罩白鐵窗；後面是白色鋁拉門進房間。
#      2F 右側電熱水器桶＋牆上熱水器＋曬衣桿衣服；3F 右側木層架。）
YB = 1.2
balc_floor = M_noise("陽台木紋磚", (0.24, 0.15, 0.09, 1), (0.36, 0.24, 0.15, 1), scale=4, bump=0.1)
def baluster_row(tag, zb, yc, n, x0=0.55, x1=W - 0.55):
    prof = [(0.00, 0.055), (0.05, 0.055), (0.08, 0.036), (0.20, 0.070), (0.34, 0.078), (0.46, 0.052), (0.55, 0.034), (0.60, 0.050), (0.64, 0.055)]
    for k in range(n):
        x = x0 + k * (x1 - x0) / (n - 1)
        bm = bmesh.new(); rings = []
        for (h, r) in prof:
            rings.append([bm.verts.new((x + r * math.cos(a), yc + r * math.sin(a), zb + h)) for a in [2 * math.pi * i / 14 for i in range(14)]])
        for r0, r1 in zip(rings, rings[1:]):
            for i in range(14): bm.faces.new([r0[i], r0[(i + 1) % 14], r1[(i + 1) % 14], r1[i]])
        me = bpy.data.meshes.new(f"{tag}寶瓶{k}"); bm.to_mesh(me); bm.free()
        o = link(bpy.data.objects.new(f"{tag}寶瓶{k}", me)); me.materials.append(white)
        for pg in me.polygons: pg.use_smooth = True
def balcony(tag, zf, zc):
    box(f"{tag}陽台地", 0.30, -0.40, zf + 0.12, W - 0.30, YB, zf + 0.14, balc_floor, bevel=0)
    for (a, b) in ((0.0, 0.30), (W - 0.30, W)):
        box(f"{tag}陽台側牆{a:.1f}", a, 0.2, zf + 0.12, b, YB, zc, tile, bevel=0)
    box(f"{tag}陽台天花", 0.30, 0.0, zc - 0.03, W - 0.30, YB, zc, white, bevel=0)
    # 後牆＋白色鋁拉門
    dx0, dx1, dz1 = 0.55, W - 0.55, zf + 2.35
    box(f"{tag}後牆左", 0.30, YB, zf + 0.12, dx0, YB + 0.2, zc, tile, bevel=0)
    box(f"{tag}後牆右", dx1, YB, zf + 0.12, W - 0.30, YB + 0.2, zc, tile, bevel=0)
    box(f"{tag}後牆上", dx0, YB, dz1, dx1, YB + 0.2, zc, tile, bevel=0)
    box(f"{tag}拉門玻璃", dx0, YB + 0.10, zf + 0.14, dx1, YB + 0.12, dz1, glass, bevel=0)
    alw = M_simple("白鋁框", (0.90, 0.90, 0.89, 1), rough=0.3, metal=0.3)
    for x in (dx0, dx0 + (dx1 - dx0) / 4, (dx0 + dx1) / 2, dx0 + 3 * (dx1 - dx0) / 4, dx1 - 0.05):
        box(f"{tag}拉門框{x:.2f}", x, YB + 0.06, zf + 0.14, x + 0.05, YB + 0.16, dz1, alw, bevel=0)
    for z in (zf + 0.14, dz1 - 0.05):
        box(f"{tag}拉門橫框{z:.2f}", dx0, YB + 0.06, z, dx1, YB + 0.16, z + 0.05, alw, bevel=0)
    # 門後房間（暗、只看到窗簾和牆）
    sheer = M_simple("紗簾", (0.92, 0.92, 0.90, 1), rough=0.9, alpha=0.55)
    for k in range(14):   # 薄紗簾（皺褶），不是實心塊
        xk = dx0 + 0.05 + k * 0.11
        box(f"{tag}紗簾{k}", xk, YB + 0.30 + 0.03 * (k % 2), zf + 0.15, xk + 0.10, YB + 0.31 + 0.03 * (k % 2), dz1 - 0.05, sheer, bevel=0)
    box(f"{tag}房內牆", 0.3, YB + 4.0, zf + 0.12, W - 0.3, YB + 4.05, zc, room_w, bevel=0)
    box(f"{tag}房內地", 0.3, YB + 0.2, zf + 0.12, W - 0.3, YB + 4.0, zf + 0.14, room_f, bevel=0)
    box(f"{tag}房內天花", 0.3, YB + 0.2, zc - 0.03, W - 0.3, YB + 4.0, zc, room_w, bevel=0)
    if NIGHT:
        L = bpy.data.lights.new(f"{tag}房燈", "POINT"); L.energy = 18; L.color = (1.0, 0.82, 0.6); L.shadow_soft_size = 0.3
        lo = bpy.data.objects.new(L.name, L); scn.collection.objects.link(lo); lo.location = (W / 2, YB + 2.2, zc - 0.4)
        L = bpy.data.lights.new(f"{tag}陽台燈", "POINT"); L.energy = 8; L.color = (1.0, 0.9, 0.75); L.shadow_soft_size = 0.1
        lo = bpy.data.objects.new(L.name, L); scn.collection.objects.link(lo); lo.location = (W / 2, 0.5, zc - 0.15)
balcony("2F", Z2, Z3 - 0.18)
balcony("3F", Z3, ZR - 0.18)
# 2F 欄杆（在鐵窗內側）
box("2F欄杆底座", 0.30, -0.45, Z2 + 0.12, W - 0.30, -0.20, Z2 + 0.24, tile, bevel=0.01)
box("2F欄杆扶手", 0.30, -0.47, Z2 + 0.88, W - 0.30, -0.18, Z2 + 1.00, tile, bevel=0.012)
baluster_row("2F", Z2 + 0.24, -0.33, 13)
# 2F 電熱水器（不鏽鋼桶）＋牆上熱水器＋給水管
cyl("2F電熱水器", W - 0.72, YB - 0.38, Z2 + 0.14, Z2 + 1.10, 0.26, steel, verts=32)
cyl("2F電熱水器蓋", W - 0.72, YB - 0.38, Z2 + 1.10, Z2 + 1.14, 0.27, M_simple("熱水器蓋", (0.75, 0.76, 0.78, 1), rough=0.3, metal=0.8), verts=32)

box("2F熱水器本體", W - 0.48, YB - 0.62, Z2 + 1.45, W - 0.30, YB - 0.28, Z2 + 2.0, white, bevel=0.015)
cyl("2F水管", W - 0.36, YB - 0.45, Z2 + 1.1, Z2 + 1.45, 0.015, steel, verts=8)
# 2F 曬衣桿＋衣服
cyl("2F曬衣桿", 0, 0, 0, W - 0.7, 0.015, steel, verts=8, axis="X").location = (0.35, -0.05, Z2 + 2.2)
import random
rc = random.Random(77)
cloth_cols = [(0.70, 0.85, 0.65, 1), (0.10, 0.20, 0.55, 1), (0.08, 0.08, 0.09, 1), (0.85, 0.85, 0.85, 1), (0.30, 0.30, 0.33, 1), (0.75, 0.80, 0.70, 1)]
cx = 0.7
for i in range(9):
    w_ = rc.uniform(0.32, 0.5); h_ = rc.uniform(0.55, 0.95)
    m = M_simple(f"衣服{i}", cloth_cols[i % len(cloth_cols)], rough=0.95)
    box(f"2F衣服{i}", cx, -0.10 + rc.uniform(-0.03, 0.03), Z2 + 2.18 - h_, cx + w_, -0.02, Z2 + 2.18, m, bevel=0.02)
    cx += w_ + rc.uniform(0.02, 0.12)
    if cx > W - 1.4: break
# 3F 右側木層架
box("3F層架", W - 0.95, YB - 0.45, Z3 + 0.14, W - 0.32, YB - 0.05, Z3 + 1.25, M_noise("層架木", (0.55, 0.38, 0.22, 1), (0.65, 0.47, 0.30, 1), scale=3), bevel=0.01)

cyl("雨水管", W + 0.05, -0.18, zc_ + 0.1, ZR + PARA - 0.15, 0.045, rain_m, verts=14)   # v12：只到露台女兒牆（4F 鐵皮屋在露台後方，前緣沒有屋簷可接；照片 IMG_6169 沒有立管）
# ---------------------------------------------------------------- 白色小車（通用掀背車造型；不畫車牌、不畫廠牌標誌）
paint = M_simple("白色車漆", (0.88, 0.89, 0.90, 1), rough=0.25)
setin(paint.node_tree.nodes.get("Principled BSDF"), ["Coat Weight", "Clearcoat"], 1.0)
setin(paint.node_tree.nodes.get("Principled BSDF"), ["Coat Roughness", "Clearcoat Roughness"], 0.03)
cglass = M_simple("車窗", (0.02, 0.025, 0.03, 1), rough=0.03)
setin(cglass.node_tree.nodes.get("Principled BSDF"), ["Coat Weight", "Clearcoat"], 1.0)
tire = M_simple("輪胎", (0.02, 0.02, 0.02, 1), rough=0.8)
rim = M_simple("輪框", (0.6, 0.62, 0.65, 1), rough=0.25, metal=1.0)
blk = M_simple("黑色飾條", (0.015, 0.015, 0.015, 1), rough=0.5)
hl = M_simple("頭燈", (0.9, 0.9, 0.95, 1), rough=0.05,
              emit=(1.0, 0.97, 0.9, 1) if NIGHT else None, emit_str=3.0 if NIGHT else 0.0)
tl = M_simple("尾燈", (0.5, 0.02, 0.02, 1), rough=0.1)

def car(cx, yf):
    """白色小掀背車，比例與特徵參考第 4 代 Swift：黑色 A/B/C 柱＋白色懸浮車頂、寬大黑色橫格柵、
    掃掠式頭燈與 LED 日行燈、圓形霧燈座、後輪拱外擴、直立式尾燈、雙色鋁圈。不畫車牌、不畫廠牌標誌。
    車長 3.84 m、寬 1.735 m、高 1.495 m，車頭朝 -y。"""
    def loft(name, rings_pts, mat, sub=0, bev=0.0, seg=3):
        bm = bmesh.new(); rings = [[bm.verts.new(p) for p in r] for r in rings_pts]; n = len(rings[0])
        for r0, r1 in zip(rings, rings[1:]):
            for i in range(n):
                bm.faces.new([r0[i], r0[(i + 1) % n], r1[(i + 1) % n], r1[i]])
        bm.faces.new(list(reversed(rings[0]))); bm.faces.new(rings[-1])
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
        o = link(bpy.data.objects.new(name, me)); me.materials.append(mat)
        if bev:
            m = o.modifiers.new("bev", "BEVEL"); m.width = bev; m.segments = seg; m.limit_method = "ANGLE"
        if sub:
            m = o.modifiers.new("sub", "SUBSURF"); m.levels = sub; m.render_levels = sub
        for pg in me.polygons: pg.use_smooth = True
        return o

    # ---- 下車身（到腰線）：superellipse 斷面，後輪拱外擴
    BODY = [(0.00, 0.70, 0.36, 0.62), (0.10, 0.81, 0.27, 0.75), (0.45, 0.86, 0.22, 0.85), (0.95, 0.862, 0.21, 0.95),
            (1.60, 0.855, 0.21, 0.96), (2.40, 0.852, 0.21, 0.97), (3.05, 0.872, 0.21, 0.99), (3.50, 0.85, 0.23, 1.00),
            (3.76, 0.79, 0.30, 0.99), (3.84, 0.72, 0.38, 0.95)]
    N = 48; ex = 2 / 5.0
    rings = []
    for y, hw, zb, zt in BODY:
        r = []
        for i in range(N):
            t = 2 * math.pi * i / N; c, s_ = math.cos(t), math.sin(t)
            r.append((cx + hw * math.copysign(abs(c) ** ex, c), yf + y,
                      (zb + zt) / 2 + (zt - zb) / 2 * math.copysign(abs(s_) ** ex, s_)))
        rings.append(r)
    body = loft("車身", rings, paint, sub=1)
    for wy in (0.64, 3.22):
        cutter = cyl("輪拱", 0, 0, 0, 2.2, 0.36, blk, verts=40)
        cutter.rotation_euler = (0, math.pi / 2, 0); cutter.location = (cx, yf + wy, 0.31)
        cutter.hide_render = True; cutter.display_type = "WIRE"
        bo = body.modifiers.new("arch", "BOOLEAN"); bo.object = cutter; bo.operation = "DIFFERENCE"
        body.modifiers.move(len(body.modifiers) - 1, 0)
        # 黑色輪拱飾條
        ring_ = cyl("輪拱飾條", 0, 0, 0, 1.76, 0.365, blk, verts=40)
        ring_.rotation_euler = (0, math.pi / 2, 0); ring_.location = (cx, yf + wy, 0.31)
        so = ring_.modifiers.new("sol", "SOLIDIFY"); so.thickness = 0.02
        bpy.ops.object.select_all(action="DESELECT")
        ring_.scale = (1, 1, 1)
        # 只留上半圈：用 boolean 交集一個盒子
        clip = box("飾條裁切", cx - 1.0, yf + wy - 0.5, 0.31, cx + 1.0, yf + wy + 0.5, 0.80, blk, bevel=0)
        clip.hide_render = True; clip.display_type = "WIRE"
        bi = ring_.modifiers.new("clip", "BOOLEAN"); bi.object = clip; bi.operation = "INTERSECT"
    box("下飾條L", cx - 0.875, yf + 0.98, 0.22, cx - 0.85, yf + 2.88, 0.30, blk, bevel=0.01)
    box("下飾條R", cx + 0.85, yf + 0.98, 0.22, cx + 0.875, yf + 2.88, 0.30, blk, bevel=0.01)

    # ---- 車窗區（黑色玻璃＋黑色柱，整圈黑）：梯形斷面、上窄下寬
    GH = [(0.95, 0.80, 0.70, 0.952, 0.975), (1.75, 0.81, 0.72, 0.958, 1.44), (2.40, 0.81, 0.72, 0.968, 1.475),
          (3.15, 0.82, 0.71, 0.985, 1.46), (3.52, 0.79, 0.68, 0.995, 1.32), (3.74, 0.74, 0.64, 0.99, 1.07)]
    rings = [[(cx - wb, yf + y, zb), (cx + wb, yf + y, zb), (cx + wt, yf + y, zt), (cx - wt, yf + y, zt)]
             for y, wb, wt, zb, zt in GH]
    loft("車窗", rings, cglass, sub=0, bev=0.05, seg=4)
    # ---- 白色懸浮車頂
    RF = [(1.80, 0.70, 1.445), (2.40, 0.725, 1.478), (3.15, 0.715, 1.463), (3.42, 0.69, 1.40)]
    rings = [[(cx - w, yf + y, z - 0.01), (cx + w, yf + y, z - 0.01), (cx + w - 0.03, yf + y, z + 0.025),
              (cx - w + 0.03, yf + y, z + 0.025)] for y, w, z in RF]
    loft("車頂", rings, paint, sub=0, bev=0.012, seg=3)
    # 後擾流
    box("尾翼", cx - 0.62, yf + 3.36, 1.42, cx + 0.62, yf + 3.50, 1.47, paint, bevel=0.02)

    # ---- 車頭：寬大黑色橫格柵（無標誌）、霧燈座、掃掠頭燈＋LED 日行燈
    gr = poly("水箱罩", [(cx - 0.52, yf - 0.025, 0.39), (cx + 0.52, yf - 0.025, 0.39), (cx + 0.58, yf + 0.0, 0.63),
                         (cx - 0.58, yf + 0.0, 0.63)], [(0, 1, 2, 3)], blk, 0.05)
    for k in range(6):
        z = 0.43 + k * 0.034
        box(f"格柵{k}", cx - 0.51 - k * 0.008, yf - 0.045 + k * 0.004, z, cx + 0.51 + k * 0.008, yf - 0.02 + k * 0.004, z + 0.010, blk, bevel=0)
    drl = M_simple("LED 日行燈", (0.95, 0.97, 1.0, 1), rough=0.1, emit=(0.9, 0.95, 1.0, 1), emit_str=4.0)
    hous = M_simple("燈殼", (0.05, 0.055, 0.06, 1), rough=0.05, metal=0.6)
    for sg in (-1, 1):
        # 頭燈：沿車角斜切，往後往上掃
        hx0, hx1 = cx + sg * 0.42, cx + sg * 0.80
        pts = [(hx0, yf + 0.0, 0.64), (hx1 + sg * 0.02, yf + 0.14, 0.68), (hx1, yf + 0.40, 0.84), (hx0 + sg * 0.05, yf + 0.06, 0.77)]
        h = poly("頭燈", pts if sg > 0 else list(reversed(pts)), [(0, 1, 2, 3)], hous, 0.03)
        dp = [(hx0 + sg * 0.02, yf - 0.012, 0.635), (hx1 + sg * 0.01, yf + 0.125, 0.672),
              (hx1 + sg * 0.01, yf + 0.15, 0.69), (hx0 + sg * 0.02, yf + 0.0, 0.655)]
        poly("日行燈", dp if sg > 0 else list(reversed(dp)),
             [(0, 1, 2, 3)], drl, 0.006)
        fo = cyl("霧燈座", 0, 0, 0, 0.04, 0.075, blk, verts=24)
        fo.rotation_euler = (math.pi / 2, 0, 0); fo.location = (cx + sg * 0.66, yf + 0.10, 0.42)
        fl = cyl("霧燈", 0, 0, 0, 0.01, 0.04, hl, verts=20)
        fl.rotation_euler = (math.pi / 2, 0, 0); fl.location = (cx + sg * 0.66, yf + 0.075, 0.42)
        # 尾燈：直立、包覆後角
        tl_pts = [(cx + sg * 0.60, yf + 3.835, 0.80), (cx + sg * 0.78, yf + 3.78, 0.78), (cx + sg * 0.80, yf + 3.70, 1.12),
                  (cx + sg * 0.66, yf + 3.78, 1.10)]
        poly("尾燈", tl_pts if sg > 0 else list(reversed(tl_pts)), [(0, 1, 2, 3)], tl, 0.03)
        # 後照鏡（白色）、前門把；後門把藏在 C 柱（第 4 代特徵）
        mr = box("後照鏡", -0.09, -0.07, -0.06, 0.09, 0.07, 0.06, paint, bevel=0.03)
        mr.location = (cx + sg * 0.90, yf + 1.50, 1.03)
        box("門把", cx + sg * 0.862 - 0.012, yf + 1.95, 0.93, cx + sg * 0.862 + 0.012, yf + 2.10, 0.955, blk, bevel=0.005)
        box("後門把", cx + sg * 0.735 - 0.01, yf + 3.02, 1.20, cx + sg * 0.735 + 0.01, yf + 3.10, 1.26, blk, bevel=0.004)

    # ---- 車輪：16 吋雙色鋁圈（亮銀切削面＋深灰底）
    rim_dk = M_simple("輪框深灰", (0.08, 0.085, 0.09, 1), rough=0.35, metal=0.8)
    for wy in (0.64, 3.22):
        for sg in (-1, 1):
            wx = cx + sg * 0.76
            t_ = cyl("輪胎", 0, 0, 0, 0.19, 0.31, tire, verts=48)
            t_.rotation_euler = (0, math.pi / 2, 0); t_.location = (wx, yf + wy, 0.31)
            bv = t_.modifiers.new("b", "BEVEL"); bv.width = 0.05; bv.segments = 4
            d = cyl("輪框底", 0, 0, 0, 0.012, 0.205, rim_dk, verts=40)
            d.rotation_euler = (0, math.pi / 2, 0); d.location = (wx + sg * 0.092, yf + wy, 0.31)
            for k in range(10):   # 10 支亮面輻條
                a = 2 * math.pi * k / 10
                sp = box("輻條", -0.006, -0.016, 0.03, 0.006, 0.016, 0.20, rim, bevel=0.004)
                sp.location = (wx + sg * 0.10, yf + wy, 0.31); sp.rotation_euler = (a, 0, 0)
            hub = cyl("輪轂", 0, 0, 0, 0.02, 0.045, rim, verts=20)
            hub.rotation_euler = (0, math.pi / 2, 0); hub.location = (wx + sg * 0.10, yf + wy, 0.31)


def import_car(path, cx, yf, L=3.84):
    """匯入現成車模型：自動縮放到車長 L、車頭朝 -y、輪胎貼地；含 plate/badge/logo/emblem 名稱的物件一律隱藏。"""
    before = set(bpy.data.objects)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".glb", ".gltf"): bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".fbx": bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".obj": bpy.ops.wm.obj_import(filepath=path)
    else: raise RuntimeError("不支援的車模型格式：" + ext)
    new = [o for o in bpy.data.objects if o not in before]
    root = bpy.data.objects.new("車", None); scn.collection.objects.link(root)
    for o in new:
        if o.parent is None: o.parent = root
        if any(k in o.name.lower() for k in ("plate", "badge", "logo", "emblem", "licen")):
            o.hide_render = True; o.hide_viewport = True
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in new if o.type == "MESH" and not o.hide_render for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    ext_ = mx - mn
    along_x = ext_.x > ext_.y
    sc = L / max(ext_.x, ext_.y)
    root.scale = (sc, sc, sc)
    if along_x: root.rotation_euler = (0, 0, math.pi / 2)   # 長邊轉到 y；車頭方向若反了用 HOUSE_CAR_FLIP=1
    if os.environ.get("HOUSE_CAR_FLIP"): root.rotation_euler.z += math.pi
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in new if o.type == "MESH" and not o.hide_render for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    root.location += Vector((cx - (mn.x + mx.x) / 2, yf - mn.y, -mn.z))
    print(f"[house] car model {os.path.basename(path)} scale={sc:.4f} objects={len(new)}")


CAR_YF = -CAN_D + 0.55
if A.car_model and os.path.exists(A.car_model):
    import_car(A.car_model, 1.95, CAR_YF)
else:
    car(1.95, CAR_YF)   # 照片：車停在前院車棚下、車頭朝外

# ---------------------------------------------------------------- 街廓（v4：實體鄰房取代半透明量體）
import random
def row_house(x0, w, floors, seed, style="grille", canopy="flat", shed=None, tank=True, depth=D, fullroof=None, deck_tile=False, stair=False, grid4f=False):
    """一般透天厝：磁磚外牆、每層窗＋鐵窗或陽台、1F 車棚。細節少於主屋，但材質與比例真實。"""
    rnd = random.Random(seed)
    tm = nb_tiles[seed % len(nb_tiles)]
    H = 3.4 + 3.2 * (floors - 1)
    x1 = x0 + w
    box(f"鄰{seed}_量體", x0, 0.2, 0, x1, depth, H + 0.12, tm)
    for (a0, b0, a1, b1) in ((x0, 0.15, x1, 0.4), (x0, depth - 0.2, x1, depth), (x0, 0.15, x0 + 0.2, depth), (x1 - 0.2, 0.15, x1, depth)):
        box(f"鄰{seed}_女兒牆{a0:.1f}{b0:.1f}", a0, b0, H + 0.12, a1, b1, H + 0.9, tm, bevel=0.005)
    for (a0, b0, a1, b1) in ((x0 - 0.03, 0.12, x1 + 0.03, 0.43), (x0 - 0.03, 0.12, x0 + 0.23, depth), (x1 - 0.23, 0.12, x1 + 0.03, depth)):
        box(f"鄰{seed}_壓頂{a0:.1f}{b1:.1f}", a0, b0, H + 0.9, a1, b1, H + 0.97, white, bevel=0.01)
    box(f"鄰{seed}_屋頂", x0 + 0.2, 0.4, H + 0.12, x1 - 0.2, depth - 0.2, H + 0.16, deck_m if deck_tile else roof_conc, bevel=0)
    for f in range(1, floors):
        zf = 3.4 + 3.2 * (f - 1)
        box(f"鄰{seed}_樓板{f}", x0 + 0.05, -0.15 if style != "flush" else 0.1, zf - 0.15, x1 - 0.05, 0.25, zf + 0.12, white, bevel=0.01)
        gx0, gx1 = x0 + 0.45, x1 - 0.45
        z0_, z1_ = zf + 0.35, zf + 2.75
        st = style if style != "mixed" else rnd.choice(["grille", "balcony", "arch"])
        if st != "windows":
            box(f"鄰{seed}_窗{f}", gx0, 0.12, z0_, gx1, 0.16, z1_, glass)
            box(f"鄰{seed}_窗內{f}", gx0, 1.4, z0_, gx1, 1.45, z1_, room_w)
            box(f"鄰{seed}_簾{f}", gx0 + rnd.uniform(0, 1.5), 0.3, z0_, gx0 + rnd.uniform(1.6, 3.2), 0.34, z1_, curtain)
        if st == "ourlike":   # 右鄰 1（照片 IMG_8630）：3F 寶瓶欄杆＋上方平頂鐵窗，2F 整面鐵窗
            gy_ = -0.55
            if f == floors - 1:
                box(f"鄰{seed}_欄杆座", x0 + 0.3, -0.65, zf - 0.2, x1 - 0.3, -0.35, zf + 0.30, tm, bevel=0.005)
                box(f"鄰{seed}_欄杆扶手", x0 + 0.3, -0.65, zf + 0.92, x1 - 0.3, -0.35, zf + 1.06, tm, bevel=0.008)
                for (a_, b_) in ((x0 + 0.3, x0 + 0.85), (x1 - 0.85, x1 - 0.3)):
                    box(f"鄰{seed}_欄杆墩{a_:.1f}", a_, -0.65, zf + 0.30, b_, -0.35, zf + 0.92, tm, bevel=0.005)
                for k in range(10):
                    x = x0 + 1.0 + k * (w - 2.0) / 9
                    cyl(f"鄰{seed}_寶瓶{k}", x, -0.5, zf + 0.30, zf + 0.92, 0.05, white, verts=12)
                ga, gb = zf + 1.06, zf + 2.85
            else:
                ga, gb = zf - 0.1, zf + 2.95
            for k in range(1, 22):
                x = gx0 - 0.15 + k * (gx1 - gx0 + 0.3) / 22
                box(f"鄰{seed}_{f}直{k}", x - 0.009, gy_, ga, x + 0.009, gy_ + 0.02, gb, grille, bevel=0)
            for k in range(7):
                z = ga + k * (gb - ga) / 6
                box(f"鄰{seed}_{f}橫{k}", gx0 - 0.15, gy_ - 0.01, z - 0.012, gx1 + 0.15, 0.0, z + 0.012, grille, bevel=0)
            box(f"鄰{seed}_{f}鐵窗頂", gx0 - 0.2, gy_ - 0.05, gb, gx1 + 0.2, 0.0, gb + 0.06, grille, bevel=0)
            for sx in (gx0 - 0.2, gx1 + 0.15):
                box(f"鄰{seed}_{f}鐵窗側{sx:.1f}", sx, gy_, ga, sx + 0.05, 0.0, gb, grille, bevel=0)
        elif st == "grille":
            gy_ = -0.45
            for k in range(1, 18):
                x = gx0 + k * (gx1 - gx0) / 18
                box(f"鄰{seed}_{f}直{k}", x - 0.009, gy_, z0_ - 0.2, x + 0.009, gy_ + 0.02, z1_, grille, bevel=0)
            box(f"鄰{seed}_{f}鐵窗頂", gx0 - 0.05, gy_ - 0.05, z1_, gx1 + 0.05, 0.0, z1_ + 0.06, grille, bevel=0)
            for sx in (gx0 - 0.05, gx1):
                box(f"鄰{seed}_{f}鐵窗側{sx:.1f}", sx, gy_, z0_ - 0.2, sx + 0.05, 0.0, z1_, grille, bevel=0)
            for k in range(6):
                z = z0_ - 0.2 + k * (z1_ - z0_ + 0.2) / 5
                box(f"鄰{seed}_{f}橫{k}", gx0, gy_ - 0.01, z - 0.012, gx1, 0.0, z + 0.012, grille, bevel=0)
        elif st == "balcony":
            box(f"鄰{seed}_{f}陽台", x0 + 0.3, -0.9, zf - 0.05, x1 - 0.3, 0.1, zf + 0.12, white, bevel=0.01)
            box(f"鄰{seed}_{f}欄杆", x0 + 0.3, -0.9, zf + 0.12, x1 - 0.3, -0.8, zf + 1.0,
                M_simple(f"欄杆{seed}", (0.88, 0.88, 0.86, 1), rough=0.4), bevel=0.01)
            for k in range(12):
                x = x0 + 0.5 + k * (w - 1.0) / 11
                cyl(f"鄰{seed}_{f}瓶{k}", x, -0.85, zf + 0.15, zf + 0.9, 0.035, white, verts=10)
            box(f"鄰{seed}_{f}雨遮", x0 + 0.3, -0.95, z1_ + 0.05, x1 - 0.3, 0.1, z1_ + 0.10,
                M_simple(f"雨遮{seed}", (0.75, 0.77, 0.78, 1), rough=0.3, metal=0.5), bevel=0)
        elif st == "windows":  # 白牆、每層兩扇方窗＋外凸鐵窗（左鄰，空拍照 41）
            wins = ((x0 + 0.6, 1.6), (x1 - 2.2, 1.6)) if w < 7 else ((x0 + w * 0.38, 1.3), (x0 + w * 0.62, 1.3))
            if w >= 7 and f == floors - 1:   # 頂樓兩扇拱窗（照片 03、41）
                for (wx, ww) in wins:
                    r_ = ww / 2; cxw = wx + r_; ztop = zf + 2.0
                    box(f"鄰{seed}_拱窗玻璃{wx:.1f}", wx, -0.02, zf + 0.6, wx + ww, 0.02, ztop, glass, bevel=0)
                    vv = [(cxw - r_ * math.cos(math.pi * i / 16), -0.02, ztop + r_ * math.sin(math.pi * i / 16)) for i in range(17)]
                    poly(f"鄰{seed}_拱頂玻璃{wx:.1f}", vv + [(cxw, -0.02, ztop)], [tuple(range(17))], glass, 0.02)
                    vo = [(cxw - (r_ + 0.12) * math.cos(math.pi * i / 16), -0.06, ztop + (r_ + 0.12) * math.sin(math.pi * i / 16)) for i in range(17)]
                    vi = [(cxw - r_ * math.cos(math.pi * i / 16), -0.06, ztop + r_ * math.sin(math.pi * i / 16)) for i in range(17)]
                    poly(f"鄰{seed}_拱框{wx:.1f}", vo + vi, [(i, i + 1, 17 + i + 1, 17 + i) for i in range(16)], white, 0.06)
                    for k in range(1, 5):
                        x = wx + k * ww / 5
                        box(f"鄰{seed}_拱格{wx:.1f}{k}", x - 0.01, -0.08, zf + 0.6, x + 0.01, -0.06, ztop, grille, bevel=0)
                    for z in (zf + 1.1, zf + 1.6):
                        box(f"鄰{seed}_拱橫{wx:.1f}{z:.1f}", wx, -0.08, z - 0.01, wx + ww, -0.06, z + 0.01, grille, bevel=0)
                wins = ()
            for (wx, ww) in wins:
                box(f"鄰{seed}_{f}方窗{wx:.1f}", wx, -0.02, zf + 0.9, wx + ww, 0.02, zf + 2.3, glass, bevel=0)
                box(f"鄰{seed}_{f}窗台{wx:.1f}", wx - 0.1, -0.35, zf + 0.82, wx + ww + 0.1, 0.0, zf + 0.9, white, bevel=0.005)
                for k in range(1, 9):
                    x = wx + k * ww / 9
                    box(f"鄰{seed}_{f}方格{wx:.1f}{k}", x - 0.01, -0.32, zf + 0.9, x + 0.01, -0.30, zf + 2.3, grille, bevel=0)
                for z in (zf + 1.37, zf + 1.84, zf + 2.3):
                    box(f"鄰{seed}_{f}方橫{wx:.1f}{z:.1f}", wx, -0.33, z - 0.012, wx + ww, 0.0, z + 0.012, grille, bevel=0)
                box(f"鄰{seed}_{f}雨遮{wx:.1f}", wx - 0.15, -0.5, zf + 2.4, wx + ww + 0.15, 0.0, zf + 2.46,
                    M_simple("白鐵雨遮", (0.80, 0.81, 0.82, 1), rough=0.3, metal=0.6), bevel=0)
        else:  # arch：兩扇拱窗（磁磚框）
            for (ax, aw) in ((x0 + 0.6, 1.4), (x1 - 2.0, 1.4)):
                box(f"鄰{seed}_{f}拱窗{ax:.1f}", ax, 0.10, z0_, ax + aw, 0.14, z1_ - 0.4, glass)
                for k in range(1, 6):
                    x = ax + k * aw / 6
                    box(f"鄰{seed}_{f}拱格{ax:.1f}{k}", x - 0.01, 0.0, z0_, x + 0.01, 0.03, z1_ - 0.4, grille, bevel=0)
                for k in range(1, 7):
                    z = z0_ + k * (z1_ - 0.4 - z0_) / 7
                    box(f"鄰{seed}_{f}拱橫{ax:.1f}{k}", ax, -0.01, z - 0.01, ax + aw, 0.03, z + 0.01, grille, bevel=0)
    # 冷氣室外機（隨機）
    for k in range(rnd.randint(1, 3)):
        f = rnd.randint(1, floors - 1); zf = 3.4 + 3.2 * (f - 1)
        ac_unit(f"鄰{seed}_冷氣{k}", x0 + rnd.uniform(0.4, w - 1.3), -0.95 if style == "balcony" else -0.75, zf + 0.15)
    # 1F 車棚
    cz = 3.0
    if canopy == "flat":
        cx0 = x0 if w < 7 else x0 + w * 0.42
        box(f"鄰{seed}_車棚頂", cx0, -CAN_D, cz, x1, 0.2, cz + 0.08, M_noise(f"木紋頂{seed}", (0.18, 0.10, 0.05, 1), (0.26, 0.15, 0.08, 1), scale=2), bevel=0.005)
        for k in range(8):
            y = -CAN_D + k * CAN_D / 7
            box(f"鄰{seed}_樑{k}", cx0, y - 0.04, cz - 0.15, x1, y + 0.04, cz, M_noise(f"木樑{seed}", (0.14, 0.08, 0.04, 1), (0.22, 0.13, 0.07, 1), scale=3), bevel=0.003)
        for x in (cx0 + 0.05, x1 - 0.17):
            box(f"鄰{seed}_柱{x:.1f}", x, -CAN_D, 0, x + 0.12, -CAN_D + 0.12, cz, darksteel)
    elif canopy in ("curved", "green", "dark"):
        mat = {"curved": polyc_m, "green": polyg_m}.get(canopy) or M_simple("深灰採光罩", (0.12, 0.13, 0.14, 1), rough=0.25, trans=0.3)
        bm = bmesh.new(); prof = []
        for i in range(13):
            a = math.pi * i / 12
            prof.append((x0 + w / 2 - (w / 2) * math.cos(a), cz + 0.25 + 0.9 * math.sin(a)))
        r0 = [bm.verts.new((x, -CAN_D - 0.3, z)) for x, z in prof]
        r1 = [bm.verts.new((x, 0.2, z)) for x, z in prof]
        for i in range(12): bm.faces.new([r0[i], r0[i + 1], r1[i + 1], r1[i]])
        me = bpy.data.meshes.new(f"鄰{seed}_弧棚"); bm.to_mesh(me); bm.free()
        o = link(bpy.data.objects.new(me.name, me)); me.materials.append(mat)
        o.modifiers.new("s", "SOLIDIFY").thickness = 0.02
        for pg in me.polygons: pg.use_smooth = True
        for k in range(6):  # 拱肋
            y = -CAN_D - 0.3 + k * (CAN_D + 0.5) / 5
            for (xa, za), (xb, zb) in zip(prof, prof[1:]):
                pass
            box(f"鄰{seed}_肋{k}", x0, y - 0.03, cz + 0.2, x1, y + 0.03, cz + 0.27, steel, bevel=0)
        for x in (x0 + 0.05, x1 - 0.13):
            box(f"鄰{seed}_柱{x:.1f}", x, -CAN_D - 0.2, 0, x + 0.08, -CAN_D - 0.12, cz + 0.25, steel)
    box(f"鄰{seed}_1F牆", x0, 0.0, 0, x1, 0.2, 3.4, tm)
    box(f"鄰{seed}_鐵捲門", x0 + 0.5, -0.02, 0.0, x1 - 1.6, 0.02, 2.9, shutter, bevel=0)
    box(f"鄰{seed}_側門", x1 - 1.4, -0.02, 0.0, x1 - 0.5, 0.02, 2.2, door_m, bevel=0.004)
    box(f"鄰{seed}_車庫地", x0, -CAN_D, 0, x1, 0, 0.05, concrete, bevel=0)
    # 屋頂：水塔、鐵皮屋
    if tank:
        tx = x0 + rnd.uniform(0.9, w - 0.9); ty = rnd.uniform(5, depth - 3)
        for k in range(4):
            box(f"鄰{seed}_塔腳{k}", tx - 0.5 + (k % 2) * 0.92, ty - 0.5 + (k // 2) * 0.92, H + 0.15, tx - 0.42 + (k % 2) * 0.92,
                ty - 0.42 + (k // 2) * 0.92, H + 1.3, darksteel, bevel=0)
        cyl(f"鄰{seed}_水塔", tx, ty, H + 1.3, H + 2.6, 0.55, tank_m, verts=32)
        cyl(f"鄰{seed}_塔蓋", tx, ty, H + 2.6, H + 2.75, 0.35, tank_m, verts=32)
    if shed is not None:
        sy0 = rnd.uniform(1.5, 3.5); sh = 2.6
        box(f"鄰{seed}_鐵皮屋", x0 + 0.2, sy0, H + 0.12, x1 - 0.2, depth - 0.3, H + 0.12 + sh, cream if shed == 0 else
            M_corrugated(f"鄰鐵皮牆{seed}", (0.85, 0.85, 0.82, 1), axis=0), bevel=0)
        rm = nb_roofs[shed % len(nb_roofs)]
        mid = (sy0 + depth) / 2
        poly(f"鄰{seed}_屋面前", [(x0 + 0.05, sy0 - 0.4, H + 0.12 + sh - 0.1), (x1 - 0.05, sy0 - 0.4, H + 0.12 + sh - 0.1),
             (x1 - 0.05, mid, H + 0.12 + sh + 0.7), (x0 + 0.05, mid, H + 0.12 + sh + 0.7)], [(0, 1, 2, 3)], rm, 0.04)
        poly(f"鄰{seed}_屋面後", [(x0 + 0.05, mid, H + 0.12 + sh + 0.7), (x1 - 0.05, mid, H + 0.12 + sh + 0.7),
             (x1 - 0.05, depth, H + 0.12 + sh - 0.1), (x0 + 0.05, depth, H + 0.12 + sh - 0.1)], [(0, 1, 2, 3)], rm, 0.04)
    if stair:   # 屋頂樓梯間（白牆、灰色斜頂）
        sx0, sy0 = (x0 + 1.2, 5.5) if w < 7 else (x0 + w * 0.45, 4.0)
        box(f"鄰{seed}_樓梯間", sx0, sy0, H + 0.12, sx0 + 2.4, sy0 + 3.2, H + 2.7, white_wall, bevel=0.01)
        box(f"鄰{seed}_樓梯間頂", sx0 - 0.4, sy0 - 0.4, H + 2.7, sx0 + 2.8, sy0 + 3.8, H + 2.8, M_simple("灰色頂", (0.16, 0.16, 0.17, 1), rough=0.7), bevel=0.01)
        box(f"鄰{seed}_樓梯門", sx0 + 0.7, sy0 - 0.02, H + 0.15, sx0 + 1.5, sy0, H + 2.2, door_m, bevel=0)
    if deck_tile:   # 女兒牆上不鏽鋼欄杆
        cyl(f"鄰{seed}_欄杆", H + 1.25, 0.25, x0 + 0.1, x1 - 0.1, 0.022, steel, verts=10, axis="X")
        for k in range(6):
            x = x0 + 0.15 + k * (w - 0.3) / 5
            cyl(f"鄰{seed}_欄柱{k}", x, 0.25, H + 0.97, H + 1.25, 0.018, steel, verts=8)
    if fullroof is not None:   # 整片鐵皮屋頂（右側鄰房，空拍照 41）
        rm = nb_roofs[fullroof % len(nb_roofs)]
        hz = H + 0.12 + 2.6
        box(f"鄰{seed}_鐵皮牆前", x0 + 0.1, 0.35, H + 0.12, x1 - 0.1, 0.45, hz, M_corrugated(f"鄰鐵皮牆{seed}", (0.86, 0.86, 0.83, 1), axis=0), bevel=0)
        for a, b in ((x0 + 0.1, x0 + 0.2), (x1 - 0.2, x1 - 0.1)):
            box(f"鄰{seed}_鐵皮側{a:.1f}", a, 0.35, H + 0.12, b, depth, hz, M_corrugated(f"鄰鐵皮側牆{seed}", (0.86, 0.84, 0.76, 1), axis=1), bevel=0)   # 側牆直向波浪（露台照片左邊那面）
        poly(f"鄰{seed}_鐵皮頂", [(x0 - 0.05, -0.15, hz), (x1 + 0.05, -0.15, hz), (x1 + 0.05, depth + 0.2, hz + 0.7), (x0 - 0.05, depth + 0.2, hz + 0.7)], [(0, 1, 2, 3)], rm, 0.04)
        for k in range(2):
            yy = 3 + k * 5.0
            box(f"鄰{seed}_採光{k}", x0 + w * 0.55, yy, hz + 0.05 + yy * 0.05, x0 + w * 0.55 + 0.6, yy + 0.7, hz + 0.12 + yy * 0.05, polyc_m, bevel=0)
        if grid4f:   # 右鄰四樓：米白鐵皮正面＋兩扇白色方格窗、前簷、落水管（照片 03）
            fz0 = H + 0.12
            box(f"鄰{seed}_4F正面", x0 + 0.1, 0.15, fz0, x1 - 0.1, 0.35, hz, cream, bevel=0)
            gx0_, gx1_ = x0 + 1.4, x1 - 0.6
            box(f"鄰{seed}_方格窗玻璃", gx0_, 0.12, fz0 + 1.1, gx1_, 0.15, fz0 + 2.0, glass, bevel=0)
            for k in range(13):
                x = gx0_ + k * (gx1_ - gx0_) / 12
                box(f"鄰{seed}_方格直{k}", x - 0.015, 0.06, fz0 + 1.1, x + 0.015, 0.12, fz0 + 2.0, grille, bevel=0)
            for k in range(5):
                z = fz0 + 1.1 + k * 0.9 / 4
                box(f"鄰{seed}_方格橫{k}", gx0_ - 0.03, 0.06, z - 0.015, gx1_ + 0.03, 0.12, z + 0.015, grille, bevel=0)
            box(f"鄰{seed}_前簷", x0 - 0.05, -0.35, hz - 0.05, x1 + 0.1, 0.35, hz + 0.08, white, bevel=0.01)
            box(f"鄰{seed}_簷槽", x0 - 0.05, -0.45, hz - 0.2, x1 + 0.1, -0.33, hz - 0.05, steel, bevel=0)
            cyl(f"鄰{seed}_落水管", x1 - 0.1, -0.4, fz0 + 0.5, hz - 0.15, 0.045, rain_m, verts=12)
        for k in range(0 if grid4f else 5):
            xx = x0 + 0.6 + k * (w - 1.2) / 5
            box(f"鄰{seed}_4F小窗{k}", xx + 0.05, 0.33, H + 1.2, xx + (w - 1.2) / 5 - 0.1, 0.35, H + 1.8, glass, bevel=0)
            box(f"鄰{seed}_4F小窗框{k}", xx, 0.30, H + 1.15, xx + (w - 1.2) / 5 - 0.05, 0.33, H + 1.2, white, bevel=0)
    return H

# 左：34 號（Cliff 照片 IMG_8630/8631/8632）：三樓白色馬賽克磚、兩道拱形灰框跨二三樓、
#     左側二三樓懸挑磁磚箱、一樓咖啡色木造斜頂車棚＋碎石拼花地、黃色球燈門柱、
#     門柱左側鋼板門、轉角電線桿＋反光鏡、矮磁磚牆往左延伸，牆後松樹大樹與田。
N34_W = 6.3      # 照片 no34_2 與空拍 41：34 號主屋約 6.3 m（左側懸挑箱另外約 1.8 m）；一樓木棚只有右側約 4.4 m，左邊是庭院
NX0 = -T - N34_W; NX1 = -T
N34_D = 13.6     # 正上方空拍 40：34 號屋頂平台和我們家一樣深（約 13.6 m），後面緊接深灰瓦大屋
n34_tile = M_tile("34號磁磚", (0.89, 0.87, 0.83, 1), size=0.10)
n34_frame = M_tile("34號拱框磚", (0.62, 0.63, 0.64, 1), grout=(0.45, 0.46, 0.46, 1), size=0.06)
NH = 3.4 + 3.2 * 2            # 10.0
box("34_量體", NX0, 0.2, 0, NX1, N34_D, NH + 0.12, n34_tile)
for (a0, b0, a1, b1) in ((NX0, 0.15, NX1, 0.4), (NX0, N34_D - 0.2, NX1, N34_D), (NX0, 0.15, NX0 + 0.2, N34_D)):
    box(f"34_女兒牆{a0:.1f}{b0:.1f}", a0, b0, NH + 0.12, a1, b1, NH + 0.85, n34_tile, bevel=0.005)
box("34_壓頂", NX0 - 0.03, 0.12, NH + 0.85, NX1, 0.43, NH + 0.92, white, bevel=0.01)
box("34_屋頂", NX0 + 0.2, 0.4, NH + 0.12, NX1, N34_D - 0.2, NH + 0.16, deck_m, bevel=0)
box("34_樓梯間", NX1 - 2.4, 4.5, NH + 0.12, NX1, 7.8, NH + 2.6, white_wall, bevel=0.01)
box("34_樓梯間頂", NX1 - 2.55, 4.35, NH + 2.6, NX1, 7.95, NH + 2.72, M_simple("樓梯間灰", (0.14, 0.14, 0.15, 1), rough=0.7), bevel=0.01)   # 空拍：白牆、深灰頂
# 34 號屋頂無鐵欄杆（Cliff 12/14 指正）
# 左側懸挑磁磚箱（二、三樓）
for fl, (zb, zt) in enumerate(((3.6, 5.9), (6.8, 9.3))):
    box(f"34_懸挑箱{fl}", NX0 - 1.8, 0.0, zb, NX0, 2.8, zt, n34_tile)
    box(f"34_懸挑箱底{fl}", NX0 - 1.83, -0.03, zb - 0.08, NX0, 2.83, zb, white, bevel=0.005)
    box(f"34_懸挑側窗{fl}", NX0 - 1.82, 0.7, zb + 0.7, NX0 - 1.0, 2.1, zt - 0.5, glass, bevel=0)
    for k in range(1, 7):
        y = 0.7 + k * 1.4 / 7
        box(f"34_懸挑側格{fl}{k}", NX0 - 1.90, y - 0.01, zb + 0.6, NX0 - 1.88, y + 0.01, zt - 0.4, grille, bevel=0)
# 左側懸挑箱頂上的木平台＋欄杆，下方綠色雨遮（空拍 41：34 號左邊）
wdk = M_noise("平台木", (0.20, 0.12, 0.07, 1), (0.32, 0.20, 0.11, 1), scale=6)
box("34_箱頂木平台", NX0 - 1.85, 0.0, 9.3, NX0, 2.85, 9.38, wdk, bevel=0)
for k in range(9):
    box(f"34_平台欄{k}", NX0 - 1.85 + k * 0.23, -0.02, 9.38, NX0 - 1.83 + k * 0.23, 0.0, 10.3, darksteel, bevel=0)
box("34_平台扶手", NX0 - 1.85, -0.04, 10.28, NX0, 0.02, 10.33, darksteel, bevel=0)
awn = box("34_綠雨遮", NX0 - 1.95, -0.55, 6.2, NX0, 0.0, 6.26, M_simple("綠雨遮", (0.10, 0.35, 0.22, 1), rough=0.5), bevel=0)
awn.rotation_euler = (math.radians(-12), 0, 0)
# 兩道拱形灰框（二樓底 → 接近屋頂）
def n34_arch(cx, aw=1.45):
    r = aw / 2; zb = 3.55; zs = NH - 0.2 - r     # 半圓起拱線
    box(f"34_拱內{cx:.1f}", cx - r, -0.01, zb, cx + r, 0.2, zs, n34_tile, bevel=0)
    vv = [(cx - r * math.cos(math.pi * i / 20), -0.01, zs + r * math.sin(math.pi * i / 20)) for i in range(21)]
    poly(f"34_拱頂內{cx:.1f}", vv, [tuple(range(21))], n34_tile, 0.02)
    fw = 0.14
    for sx in (cx - r - fw, cx + r):
        box(f"34_拱框側{cx:.1f}{sx:.1f}", sx, -0.10, zb - 0.1, sx + fw, 0.2, zs, n34_frame, bevel=0.01)
    box(f"34_拱框底{cx:.1f}", cx - r - fw, -0.10, zb - 0.18, cx + r + fw, 0.2, zb, n34_frame, bevel=0.01)
    vo = [(cx - (r + fw) * math.cos(math.pi * i / 20), -0.10, zs + (r + fw) * math.sin(math.pi * i / 20)) for i in range(21)]
    vi = [(cx - r * math.cos(math.pi * i / 20), -0.10, zs + r * math.sin(math.pi * i / 20)) for i in range(21)]
    poly(f"34_拱框頂{cx:.1f}", vo + vi, [(i, i + 1, 22 + i, 21 + i) for i in range(20)], n34_frame, 0.10)
    # 三樓：直條鐵窗
    z0, z1 = 7.0, 8.6
    box(f"34_3F窗{cx:.1f}", cx - r + 0.08, -0.02, z0, cx + r - 0.08, 0.0, z1, glass, bevel=0)
    box(f"34_3F窗內{cx:.1f}", cx - r + 0.08, 0.9, z0, cx + r - 0.08, 0.95, z1, room_w, bevel=0)
    for k in range(1, 9):
        x = cx - r + 0.08 + k * (aw - 0.16) / 9
        box(f"34_3F直{cx:.1f}{k}", x - 0.008, -0.12, z0 - 0.05, x + 0.008, -0.10, z1 + 0.05, grille, bevel=0)
    for z in (z0 - 0.05, z0 + 0.8, z1 + 0.05):
        box(f"34_3F橫{cx:.1f}{z:.1f}", cx - r + 0.05, -0.13, z - 0.012, cx + r - 0.05, -0.02, z + 0.012, grille, bevel=0)
    box(f"34_冷氣孔{cx:.1f}", cx - 0.12, -0.015, 6.2, cx + 0.12, 0.0, 6.35, white, bevel=0)
    # 二樓：中式格子鐵窗
    z0, z1 = 3.9, 5.4
    box(f"34_2F窗{cx:.1f}", cx - r + 0.08, -0.02, z0, cx + r - 0.08, 0.0, z1, glass, bevel=0)
    box(f"34_2F窗內{cx:.1f}", cx - r + 0.08, 0.9, z0, cx + r - 0.08, 0.95, z1, room_w, bevel=0)
    gx0, gx1 = cx - r + 0.05, cx + r - 0.05
    for sx in (gx0, gx1 - 0.04):
        box(f"34_2F框{cx:.1f}{sx:.1f}", sx, -0.14, z0 - 0.05, sx + 0.04, -0.02, z1 + 0.05, grille, bevel=0)
    for z in (z0 - 0.05, z1 + 0.01):
        box(f"34_2F框橫{cx:.1f}{z:.1f}", gx0, -0.14, z, gx1, -0.02, z + 0.04, grille, bevel=0)
    for k in range(1, 4):   # 回字格：外框內一圈 + 十字
        x = gx0 + k * (gx1 - gx0) / 4
        box(f"34_2F格直{cx:.1f}{k}", x - 0.012, -0.13, z0 + (0.25 if k != 2 else 0), x + 0.012, -0.11, z1 - (0.25 if k != 2 else 0), grille, bevel=0)
    for k in range(1, 5):
        z = z0 + k * (z1 - z0) / 5
        box(f"34_2F格橫{cx:.1f}{k}", gx0 + (0.2 if k in (1, 4) else 0), -0.13, z - 0.012, gx1 - (0.2 if k in (1, 4) else 0), -0.11, z + 0.012, grille, bevel=0)
n34_arch(NX0 + 1.5)
n34_arch(NX0 + 4.3)
box("34_落水管箱", NX1 - 0.25, -0.12, 3.4, NX1 - 0.05, 0.2, NH + 0.1, n34_tile, bevel=0.005)
# 一樓：前牆、格子窗、紅春聯
N1 = 2.1   # 1F 格子窗在右拱正下方
box("34_1F窗", NX0 + 1.6 + N1, -0.02, 1.0, NX0 + 2.8 + N1, 0.0, 2.3, glass, bevel=0)
box("34_1F窗內", NX0 + 1.6 + N1, 0.8, 1.0, NX0 + 2.8 + N1, 0.85, 2.3, room_w, bevel=0)
for k in range(0, 7):
    x = NX0 + 1.6 + N1 + k * 1.2 / 6
    box(f"34_1F格直{k}", x - 0.012, -0.10, 0.98, x + 0.012, -0.08, 2.32, darksteel, bevel=0)
for k in range(0, 7):
    z = 1.0 + k * 1.3 / 6
    box(f"34_1F格橫{k}", NX0 + 1.58 + N1, -0.10, z - 0.012, NX0 + 2.82 + N1, -0.08, z + 0.012, darksteel, bevel=0)
red = bpy.data.materials["春聯紅"]
box("34_春聯", NX0 + 3.15 + N1, -0.01, 1.3, NX0 + 3.3, 0.0, 2.1, red, bevel=0)
box("34_福字", NX0 + 3.5 + N1, -0.01, 1.8, NX0 + 3.75 + N1, 0.0, 2.05, red, bevel=0)
box("34_樓板帶", NX0, -0.12, 3.25, NX1, 0.2, 3.45, n34_tile, bevel=0.005)
# 一樓咖啡色木造斜頂車棚（前低後高）
wd = M_noise("34木", (0.06, 0.03, 0.015, 1), (0.11, 0.055, 0.028, 1), scale=3)
PX0, PX1 = NX1 - 4.4, NX1 - 0.25   # 木棚只在右側（空拍 41、照片 no34_2）
for (x, y) in ((PX0, -CAN_D + 0.5), (PX1 - 0.14, -CAN_D + 0.5), (PX0, -0.4), (PX1 - 0.14, -0.4)):
    box(f"34_木柱{x:.1f}{y:.1f}", x, y, 0, x + 0.14, y + 0.14, 3.0, wd, bevel=0.01)
box("34_前樑", PX0 - 0.1, -CAN_D + 0.45, 2.75, PX1 + 0.1, -CAN_D + 0.65, 3.0, wd, bevel=0.01)
for x in (PX0, PX1 - 0.14):
    box(f"34_側樑{x:.1f}", x, -CAN_D + 0.45, 2.85, x + 0.14, 0.2, 3.05, wd, bevel=0.01)
    s = box(f"34_斜撐{x:.1f}", x + 0.03, -CAN_D + 0.7, 2.0, x + 0.11, -CAN_D + 1.5, 2.08, wd, bevel=0)
    s.rotation_euler = (math.radians(-40), 0, 0)
bm = bmesh.new()
v = [bm.verts.new(p) for p in ((PX0 - 0.4, -CAN_D - 0.1, 3.05), (PX1 + 0.3, -CAN_D - 0.1, 3.05),
                               (PX1 + 0.3, 0.2, 3.45), (PX0 - 0.4, 0.2, 3.45))]
bm.faces.new(v); me = bpy.data.meshes.new("34_棚頂"); bm.to_mesh(me); bm.free()
o = link(bpy.data.objects.new("34_棚頂", me)); me.materials.append(wd)
o.modifiers.new("s", "SOLIDIFY").thickness = 0.06
box("34_封簷板", PX0 - 0.4, -CAN_D - 0.14, 2.92, PX1 + 0.3, -CAN_D - 0.08, 3.1, wd, bevel=0.005)
for k in range(9):
    x = PX0 + k * (PX1 - PX0) / 8
    bm = bmesh.new()   # 椽沿棚頂下緣，前 3.05 → 後 3.45
    vv = [bm.verts.new(q) for q in ((x - 0.03, -CAN_D, 2.95), (x + 0.03, -CAN_D, 2.95), (x + 0.03, 0.2, 3.35), (x - 0.03, 0.2, 3.35))]
    bm.faces.new(vv); me = bpy.data.meshes.new(f"34_椽{k}"); bm.to_mesh(me); bm.free()
    o = link(bpy.data.objects.new(f"34_椽{k}", me)); me.materials.append(wd); o.modifiers.new("s", "SOLIDIFY").thickness = 0.10
# 碎石拼花地
stone_m = M_noise("碎石拼花", (0.18, 0.18, 0.18, 1), (0.42, 0.41, 0.38, 1), scale=9, bump=0.6)
box("34_拼花地", PX0 - 0.05, -CAN_D - 0.55, 0, NX1, 0.2, 0.025, stone_m, bevel=0)
box("34_前庭草地", NX0 - 1.8, -CAN_D - 0.05, 0, PX0 - 0.05, 0.0, 0.03, M_noise("前庭草", (0.10, 0.20, 0.06, 1), (0.18, 0.30, 0.10, 1), scale=4), bevel=0)
# 門柱（黃球燈、電表）＋門柱左側鋼板門＋右側通往後院的鐵網
GY = -CAN_D - 0.05
GP = PX0 + 0.9   # v10：照片 no34_2 量測，門柱在木棚左柱右邊、站在路邊
box("34_門柱", GP - 0.15, GY - 0.35, 0, GP + 0.35, GY + 0.15, 1.95, n34_tile, bevel=0.01)
box("34_門柱帽", GP - 0.18, GY - 0.38, 1.95, GP + 0.38, GY + 0.18, 2.02, white, bevel=0.01)
lamp_m = M_simple("黃球燈", (1.0, 0.78, 0.15, 1), rough=0.3, emit=(1.0, 0.75, 0.3, 1), emit_str=(6.0 if NIGHT else 0.3))
o = bpy.ops.mesh.primitive_uv_sphere_add(radius=0.12, location=(GP + 0.1, GY - 0.1, 2.14))
bpy.context.active_object.name = "34_球燈"; bpy.context.active_object.data.materials.append(lamp_m)
box("34_電表箱", GP - 0.05, GY - 0.38, 1.2, GP + 0.25, GY - 0.35, 1.55, M_simple("電表灰", (0.55, 0.56, 0.56, 1), rough=0.5), bevel=0.01)
box("34_電表紅", GP + 0.0, GY - 0.40, 0.9, GP + 0.18, GY - 0.37, 1.1, M_simple("電表紅", (0.5, 0.08, 0.06, 1), rough=0.5), bevel=0.005)
box("34_鋼板門", GP - 1.25, GY - 0.2, 0.05, GP - 0.15, GY - 0.16, 1.55, M_simple("鋼板門", (0.55, 0.55, 0.53, 1), rough=0.35, metal=0.7), bevel=0.005)
meshf = M_simple("鐵絲網", (0.25, 0.27, 0.25, 1), rough=0.5, metal=0.6, alpha=0.35)
box("34_側網", PX0 + 0.1, GY + 0.2, 0, PX0 + 0.13, -0.6, 1.7, meshf, bevel=0)
for y in (GY + 0.2, -3.0, -0.6):
    cyl(f"34_網柱{y:.1f}", PX0 + 0.12, y, 0, 1.75, 0.03, darksteel, verts=8)
# 矮磁磚牆沿路往左 + 米色牆
box("矮磁磚牆", GP - 12.9, GY - 0.25, 0, GP - 1.45, GY + 0.0, 1.25, n34_tile, bevel=0.01)
box("矮牆壓頂", GP - 12.9, GY - 0.28, 1.25, GP - 1.45, GY + 0.03, 1.3, white, bevel=0.005)
box("米色牆", GP - 20.9, GY - 0.25, 0, GP - 12.9, GY + 0.0, 1.35, M_noise("米牆", (0.66, 0.60, 0.48, 1), (0.74, 0.68, 0.56, 1), scale=3), bevel=0.01)
# 反光鏡
cyl("反光鏡桿", PX0 - 1.7, GY - 0.55, 0, 2.6, 0.03, M_simple("鏡桿", (0.75, 0.75, 0.77, 1), rough=0.3, metal=0.8), verts=10)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.42, location=(PX0 - 1.7, GY - 0.66, 2.75), scale=(1, 0.18, 1))
mo = bpy.context.active_object; mo.name = "反光鏡"; mo.rotation_euler = (0, 0, math.radians(-30))
mo.data.materials.append(M_simple("凸面鏡", (0.9, 0.9, 0.9, 1), rough=0.03, metal=1.0))
cyl("反光鏡框", NX0 - 4.3, GY - 0.62, 2.75, 2.76, 0.45, M_simple("鏡框橘", (0.75, 0.30, 0.08, 1), rough=0.5), verts=32, axis="Y").rotation_euler = (math.radians(90), 0, math.radians(-30))
# 右：一排三樓＋整片鐵皮屋頂，弧形採光罩車棚（灰、綠、灰）
xr = W + T
row_house(xr, 5.0, 3, 2, style="ourlike", canopy="dark", tank=False, fullroof=2, grid4f=True)
row_house(xr + 5.0, 5.0, 3, 3, style="balcony", canopy="green", tank=False, fullroof=0)
row_house(xr + 10.0, 4.8, 3, 4, style="grille", canopy="curved", tank=False, fullroof=3)
row_house(xr + 14.8, 5.0, 3, 5, style="balcony", canopy="curved", tank=False, fullroof=0)
row_house(xr + 19.8, 5.0, 3, 6, style="grille", canopy="green", tank=False, fullroof=2)

# 後方與遠景：屋頂群（只看得到屋頂與上半部）
rnd = random.Random(42)
for i in range(160):
    bx = rnd.uniform(-60, 80); by = rnd.uniform(D + 3, 120)
    if -22 < bx < 32 and by < D + 2: continue
    if -16 < bx < 26 and by < D + 16: continue     # v11：這一區改放照片裡看得到的特定房子（灰瓦大屋、後排白色平頂屋）
    bw, bd, bh = rnd.uniform(5, 8), rnd.uniform(8, 14), rnd.choice([3.6, 6.8, 6.8, 10.0])
    box(f"遠屋{i}", bx, by, 0, bx + bw, by + bd, bh, nb_tiles[i % 4], bevel=0.02)
    for fl in range(int(bh // 3.3)):
        zf = 1.0 + fl * 3.3
        box(f"遠屋窗{i}_{fl}", bx + 0.8, by - 0.03, zf, bx + bw - 0.8, by, zf + 1.6, M_simple("遠窗", (0.05, 0.06, 0.07, 1), rough=0.1), bevel=0)
        box(f"遠屋窗台{i}_{fl}", bx + 0.6, by - 0.5, zf - 0.15, bx + bw - 0.6, by, zf - 0.05, white, bevel=0)
    if rnd.random() < 0.75:   # 南投常見的橘瓦、黑瓦斜屋頂（照片 44）
        tm_ = orange_tile if rnd.random() < 0.7 else dark_tile
        mx_ = bx + bw / 2
        poly(f"遠屋斜頂L{i}", [(bx - 0.4, by - 0.4, bh), (mx_, by - 0.4, bh + 2.0), (mx_, by + bd + 0.4, bh + 2.0), (bx - 0.4, by + bd + 0.4, bh)], [(0, 1, 2, 3)], tm_, 0.05)
        poly(f"遠屋斜頂R{i}", [(mx_, by - 0.4, bh + 2.0), (bx + bw + 0.4, by - 0.4, bh), (bx + bw + 0.4, by + bd + 0.4, bh), (mx_, by + bd + 0.4, bh + 2.0)], [(0, 1, 2, 3)], tm_, 0.05)
        poly(f"遠屋山牆{i}", [(bx, by, bh), (bx + bw, by, bh), (mx_, by, bh + 2.0)], [(0, 1, 2)], white, 0.05)
    elif rnd.random() < 0.6:
        rm = nb_roofs[i % 4]
        poly(f"遠屋頂{i}", [(bx - 0.2, by, bh + 2.2), (bx + bw + 0.2, by, bh + 2.2), (bx + bw + 0.2, by + bd, bh + 2.2), (bx - 0.2, by + bd, bh + 2.2)],
             [(0, 1, 2, 3)], rm, 0.05)
        box(f"遠屋鐵皮{i}", bx + 0.2, by + 0.3, bh, bx + bw - 0.2, by + bd - 0.3, bh + 2.2, cream, bevel=0)
    elif rnd.random() < 0.6:
        cyl(f"遠屋水塔{i}", bx + bw / 2, by + bd / 2, bh, bh + 1.3, 0.55, tank_m, verts=24)

# v11：右鄰後面的白色平頂三樓（空拍 41 右上、正上方空拍 40 左下）：屋頂樓梯間＋太陽能熱水器
for k_, (hx0, hx1, tm_k) in enumerate(((5.6, 12.4, white_wall), (12.8, 19.8, nb_tiles[2]), (20.2, 26.0, white_wall))):
    hy0, hy1, hh = D + 2.0, D + 12.0, 10.0
    box(f"後排白屋{k_}", hx0, hy0, 0, hx1, hy1, hh, tm_k, bevel=0.02)
    for (a0, b0, a1, b1) in ((hx0, hy0, hx1, hy0 + 0.2), (hx0, hy1 - 0.2, hx1, hy1), (hx0, hy0, hx0 + 0.2, hy1), (hx1 - 0.2, hy0, hx1, hy1)):
        box(f"後排白屋女兒牆{k_}{a0:.1f}{b0:.1f}", a0, b0, hh, a1, b1, hh + 0.9, white_wall, bevel=0)
    box(f"後排白屋頂{k_}", hx0 + 0.2, hy0 + 0.2, hh, hx1 - 0.2, hy1 - 0.2, hh + 0.04, deck_m, bevel=0)
    box(f"後排白屋樓梯間{k_}", hx0 + 2.4, hy0 + 2.0, hh, hx0 + 4.8, hy0 + 5.2, hh + 2.6, white_wall, bevel=0.01)
    box(f"後排白屋樓梯間頂{k_}", hx0 + 2.3, hy0 + 1.9, hh + 2.6, hx0 + 4.9, hy0 + 5.3, hh + 2.7, M_simple("灰色頂", (0.16, 0.16, 0.17, 1), rough=0.7), bevel=0)
    for fl in range(3):
        zf = 1.0 + fl * 3.3
        box(f"後排白屋窗{k_}_{fl}", hx0 + 0.8, hy0 - 0.03, zf, hx1 - 0.8, hy0, zf + 1.6, M_simple("遠窗", (0.05, 0.06, 0.07, 1), rough=0.1), bevel=0)
sh = box("後排太陽能熱水器板", -0.9, -0.6, -0.03, 0.9, 0.6, 0.03, pvm, bevel=0)
sh.location = (9.6, D + 9.2, 10.0 + 0.9); sh.rotation_euler = (math.radians(-35), 0, 0)
box("後排熱水器桶身", 8.7, D + 9.7, 10.0 + 1.3, 10.5, D + 10.2, 10.0 + 1.75, M_simple("熱水器桶", (0.85, 0.85, 0.84, 1), rough=0.3, metal=0.5), bevel=0.05)

# ---------------------------------------------------------------- 植物：粒子葉片樹（取代球狀樹）
leaf_proto = {}
def leaf_obj(mat, size=0.09):
    if mat.name in leaf_proto: return leaf_proto[mat.name]
    me = bpy.data.meshes.new("葉片_" + mat.name)
    s = size
    me.from_pydata([(0, -s * 0.5, 0), (s * 0.35, 0, 0.01), (0, s * 0.5, 0), (-s * 0.35, 0, 0.01)], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new(me.name, me); scn.collection.objects.link(o)
    me.materials.append(mat); o.hide_render = True; o.hide_viewport = True; o.location = (0, 0, -50)
    leaf_proto[mat.name] = o
    return o

def tree(name, x, y, h, cr, seed, mat=None, count=12000, leaf_size=0.20, squash=0.75):
    rnd = random.Random(seed)
    mat = mat or (leafA if seed % 2 else leafB)
    # 樹幹 + 主枝
    t = cyl(name + "_幹", x, y, 0, h * 0.62, 0.11 + h * 0.008, bark, verts=12)
    sd = t.modifiers.new("t", "SIMPLE_DEFORM"); sd.deform_method = "TAPER"; sd.factor = -0.5
    for k in range(5):
        a = rnd.uniform(0, 2 * math.pi); L = cr * rnd.uniform(0.6, 0.95)
        br = cyl(f"{name}_枝{k}", 0, 0, 0, L, 0.05, bark, verts=8)
        br.location = (x, y, h * rnd.uniform(0.45, 0.62))
        br.rotation_euler = (rnd.uniform(0.6, 1.0), 0, a)
        br.location = (x + math.cos(a) * L * 0.25, y + math.sin(a) * L * 0.25, br.location.z + L * 0.3)
    # 樹冠：數個橢球葉團，各自散佈葉片
    for k in range(rnd.randint(4, 6)):
        r = cr * rnd.uniform(0.45, 0.7)
        cx_ = x + rnd.uniform(-cr, cr) * 0.5; cy_ = y + rnd.uniform(-cr, cr) * 0.5
        cz_ = h - cr * 0.6 + rnd.uniform(-cr, cr) * 0.35
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=r, location=(cx_, cy_, cz_))
        e = bpy.context.active_object
        for c in e.users_collection: c.objects.unlink(e)
        link(e); e.name = f"{name}_冠{k}"; e.scale = (1, 1, squash)
        e.data.materials.append(mat)
        ps = e.modifiers.new("leaves", "PARTICLE_SYSTEM").particle_system
        st = ps.settings; st.type = "HAIR"; st.use_advanced_hair = True
        st.count = int(count / 2); st.hair_length = 1.0
        st.emit_from = "VOLUME"; st.distribution = "RAND"; st.use_emit_random = True
        st.render_type = "OBJECT"; st.instance_object = leaf_obj(mat, leaf_size)
        st.particle_size = 1.0; st.size_random = 0.5
        st.use_rotations = True; st.rotation_mode = "NOR"; st.rotation_factor_random = 1.0; st.phase_factor_random = 2.0
        ps.seed = seed * 10 + k
        e.show_instancer_for_render = False
    return t

def banana(name, x, y, h, seed):
    rnd = random.Random(seed)
    cyl(name + "_莖", x, y, 0, h * 0.7, 0.09, M_simple("香蕉莖", (0.20, 0.25, 0.10, 1), rough=0.6), verts=10)
    for k in range(7):
        a = 2 * math.pi * k / 7 + rnd.uniform(-0.3, 0.3); L = rnd.uniform(1.6, 2.2); wd = 0.42
        tilt = rnd.uniform(0.35, 0.9)
        v = []
        for i in range(7):
            t = i / 6; r = L * t; dz = -t * t * L * 0.5 + t * L * math.sin(tilt) * 0.7
            for s in (-1, 1):
                ww = wd * math.sin(math.pi * min(1, t * 1.1)) * s
                v.append((x + math.cos(a) * r - math.sin(a) * ww, y + math.sin(a) * r + math.cos(a) * ww, h * 0.7 + dz))
        faces = [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(6)]
        o = poly(f"{name}_葉{k}", v, faces, banana_m, 0.004)
        for pg in o.data.polygons: pg.use_smooth = True

def shrub(name, x, y, r, seed, mat=None, count=2500):
    mat = mat or leafB
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=r, location=(x, y, r * 0.7))
    e = bpy.context.active_object
    for c in e.users_collection: c.objects.unlink(e)
    link(e); e.name = name; e.scale = (1, 1, 0.75); e.data.materials.append(mat)
    ps = e.modifiers.new("leaves", "PARTICLE_SYSTEM").particle_system
    st = ps.settings; st.type = "HAIR"; st.use_advanced_hair = True; st.count = count; st.hair_length = 1.0
    st.emit_from = "VOLUME"; st.distribution = "RAND"; st.render_type = "OBJECT"
    st.instance_object = leaf_obj(mat, 0.12); st.size_random = 0.5
    st.use_rotations = True; st.rotation_mode = "NOR"; st.rotation_factor_random = 1.0
    ps.seed = seed; e.show_instancer_for_render = False

# 左側巷子 + 庭園（照片 35：咖啡色斜屋頂鄰居外側是巷子、圍牆與大樹、香蕉）
LX = -T - N34_W            # 34 號外牆（無巷子，牆後即庭園）
box("庭園地", LX - 30, -CAN_D + 0.1, 0, LX - 1.3, D + 25, 0.03, grass_m, bevel=0)
tree("庭園大樹1", LX - 7.0, 2.0, 8.5, 3.2, 11)
tree("庭園大樹2", LX - 11.0, 9.0, 10.0, 3.8, 12)
tree("庭園大樹3", LX - 6.5, 13.0, 7.5, 3.0, 13)
tree("庭園樹4", LX - 15.0, 0.0, 9.0, 3.4, 14)
tree("牆後大樹", PX0 - 3.0, -3.6, 10.5, 3.4, 15)   # v12：空拍 41 大樹樹冠在電線桿左邊約 1 m 外；正上方 40 樹冠伸到路上   # v11：照片 no34_1，大樹就在反光鏡後面
for i_ in range(34):   # 空拍照 41：34 號左側是一片濃密樹林
    tree(f"左林{i_}", rnd.uniform(LX - 24, LX - 2.5), rnd.uniform(-1.5, D + 12), rnd.uniform(6.0, 11.0), rnd.uniform(3.2, 4.8), 60 + i_, count=7000, leaf_size=0.26)
# 34 號後方的深灰斜屋頂兩層樓（空拍照 41 左上）
# v10：空拍 41 量測，寬約 12 m（從 34 號左緣延伸到我們家後方），屋脊左右向，前面白牆
GX0, GX1, GY0, GY1 = -T - 11.5, -T - 0.1, N34_D + 0.3, N34_D + 14.0
box("後方灰頂屋", GX0, GY0, 0, GX1, GY1, 6.6, white, bevel=0.02)
gm_ = (GY0 + GY1) / 2
poly("後方灰頂屋前坡", [(GX0 - 0.5, GY0 - 0.6, 6.5), (GX1 + 0.5, GY0 - 0.6, 6.5), (GX1 + 0.5, gm_, 9.4), (GX0 - 0.5, gm_, 9.4)], [(0, 1, 2, 3)], dark_tile, 0.06)
poly("後方灰頂屋後坡", [(GX0 - 0.5, gm_, 9.4), (GX1 + 0.5, gm_, 9.4), (GX1 + 0.5, GY1 + 0.6, 6.5), (GX0 - 0.5, GY1 + 0.6, 6.5)], [(0, 1, 2, 3)], dark_tile, 0.06)
for xx in (GX0, GX1):
    poly(f"後方灰頂屋山牆{xx:.0f}", [(xx, GY0, 6.6), (xx, GY1, 6.6), (xx, gm_, 9.4)], [(0, 1, 2)], white, 0.05)
box("後方灰頂屋側翼", -T, D + 0.4, 0, 3.8, GY1, 6.2, white, bevel=0.02)
poly("後方灰頂屋側翼頂", [(-T, D + 0.2, 6.2), (4.0, D + 0.2, 6.2), (4.0, GY1, 8.0), (-T, GY1, 8.0)], [(0, 1, 2, 3)], dark_tile, 0.06)
for k in range(4):   # 前牆窗
    wx = GX0 + 1.5 + k * 2.6
    box(f"後方灰頂屋窗{k}", wx, GY0 - 0.02, 3.8, wx + 1.4, GY0, 5.2, glass, bevel=0)          # 照片 IMG_8632：矮牆後大樹
shrub("牆後松", PX0 - 1.6, -3.4, 1.4, 33, mat=M_leaf("松葉", (0.03, 0.10, 0.04, 1)), count=5000)
# v12：34 號左邊庭園（空拍 41）是密灌木與小樹，不是空草地；路邊往左整排是密林
for k_, (xx_, yy_, rr2_) in enumerate(((NX0 - 0.6, -1.2, 1.3), (NX0 + 0.6, -2.0, 1.1), (NX0 - 1.2, -3.2, 1.4), (PX0 - 1.0, -1.0, 1.2), (NX0 + 0.2, -4.4, 1.0))):
    shrub(f"34庭園灌木{k_}", xx_, yy_, rr2_, 140 + k_, count=3500)
tree("34庭園小樹", NX0 - 0.3, -2.4, 5.5, 2.2, 151, count=6000)
rl_ = random.Random(91)
for i_ in range(9):
    tree(f"路邊密林{i_}", rl_.uniform(LX - 22, LX - 5), rl_.uniform(-5.5, -1.8), rl_.uniform(7.0, 11.0), rl_.uniform(3.4, 4.6), 160 + i_, count=7000, leaf_size=0.26)
# v12：馬路對面、停車場矮牆左邊是密林（空拍 41 左下）
box("對面林地", -60, -34, 0.0, -7.05, -13.1, 0.06, grass_m, bevel=0)
for i_ in range(10):
    tree(f"對面密林{i_}", rl_.uniform(-25, -9.0), rl_.uniform(-31, -15.0), rl_.uniform(7.0, 11.0), rl_.uniform(3.2, 4.5), 180 + i_, count=6000, leaf_size=0.27)
for i_ in range(4):
    banana(f"對面香蕉{i_}", rl_.uniform(-14, -8.2), rl_.uniform(-24, -14.5), rl_.uniform(2.6, 3.4), 190 + i_)
banana("香蕉1", LX - 4.6, -1.0, 3.0, 21); banana("香蕉2", LX - 5.4, 5.0, 3.3, 22); banana("香蕉3", LX - 4.4, 9.5, 2.8, 23)
shrub("灌木1", LX - 4.2, -2.5, 0.9, 31); shrub("灌木2", LX - 4.0, 3.0, 0.8, 32)
for i, (bx, by) in enumerate([(-20, 30), (-30, 20), (-25, 45), (-12, 40), (40, 35), (55, 30), (-45, 10)]):
    tree(f"遠樹{i}", bx, by, rnd.uniform(7, 11), rnd.uniform(3, 4.5), 40 + i, count=6000, leaf_size=0.30)
# 門口紅色盆栽（照片 03，右柱外）
cyl("紅花盆", W + 0.55, -CAN_D - 0.35, 0, 0.42, 0.24, pot, verts=28)
cyl("紅花盆土", W + 0.55, -CAN_D - 0.35, 0.40, 0.41, 0.22, M_simple("盆土", (0.08, 0.06, 0.04, 1), rough=0.9), verts=20)
for k in range(5):
    a = k * 1.3
    st_ = cyl(f"竹莖{k}", W + 0.55 + 0.05 * math.cos(a), -CAN_D - 0.35 + 0.05 * math.sin(a), 0.4, 1.7 + 0.15 * (k % 3), 0.012,
              M_simple("竹", (0.30, 0.38, 0.12, 1), rough=0.5), verts=8)
shrub("盆栽葉", W + 0.55, -CAN_D - 0.35, 0.38, 33, count=900); bpy.data.objects["盆栽葉"].location.z = 1.35

# ---------------------------------------------------------------- 街道：柏油、側溝、標線、電線桿、電線
RY0 = -CAN_D - 0.55          # 路邊（前院斜坡外緣）
RW = 6.2                     # 路寬
box("側溝", -40, RY0 - 0.45, -0.02, 60, RY0, 0.03, concrete, bevel=0.005)
for k in range(60):
    x = -40 + k * 1.0
    box(f"溝蓋{k}", x + 0.02, RY0 - 0.42, 0.03, x + 0.98, RY0 - 0.03, 0.045, M_simple("溝蓋", (0.16, 0.16, 0.15, 1), rough=0.6, metal=0.5), bevel=0.003)
box("道路", -60, RY0 - 0.45 - RW, -0.02, 80, RY0 - 0.45, 0.01, asph2, bevel=0)
# 34 號轉角對面有一條岔路往外（空拍照 41；反光鏡就是為這個路口）
LA0, LA1 = -6.8, 4.0   # v12：空拍 41/正上方 40：對面柏油區＝停車場（含停車格），左邊矮牆、牆外密林
box("對面路邊L", -60, RY0 - 0.45 - RW - 12, -0.02, LA0, RY0 - 0.45 - RW, 0.05, concrete, bevel=0)
box("對面路邊R", LA1, RY0 - 0.45 - RW - 12, -0.02, 80, RY0 - 0.45 - RW, 0.05, concrete, bevel=0)
box("岔路", LA0, RY0 - 0.45 - RW - 22, -0.02, LA1, RY0 - 0.45 - RW + 0.01, 0.01, asph2, bevel=0)
box("對面停車場矮牆", LA0 - 0.22, RY0 - 0.45 - RW - 22, 0, LA0, RY0 - 0.45 - RW - 0.3, 0.9, tile, bevel=0.01)
box("對面紅磚段", LA0 - 0.22, RY0 - 0.45 - RW - 22, 0.9, LA0, RY0 - 0.45 - RW - 19.5, 1.1, M_simple("紅磚", (0.42, 0.12, 0.07, 1), rough=0.85), bevel=0)
LOT = RY0 - 0.45 - RW - 1.4     # v10：停車格在馬路對面的空地裡（空拍 40/41），不是畫在馬路上
for k in range(4):   # 對面停車格（照片 35；v12 正上方空拍 40：格子在我們家正對面偏右，不在白屋前）
    x = -6.5 + k * 2.6
    box(f"停車格{k}", x, LOT - 5.0, 0.052, x + 0.08, LOT, 0.055, paint_w, bevel=0)
box("停車格長線", -6.5, LOT - 0.08, 0.052, 1.4, LOT, 0.055, paint_w, bevel=0)
box("補丁", 1.0, RY0 - 2.6, 0.01, 3.4, RY0 - 1.2, 0.016, M_noise("補丁柏油", (0.02, 0.02, 0.022, 1), (0.05, 0.05, 0.05, 1), scale=4), bevel=0.01)
cyl("人孔蓋", 6.5, RY0 - 3.3, 0.005, 0.02, 0.32, M_simple("人孔", (0.10, 0.09, 0.08, 1), rough=0.6, metal=0.6), verts=32)
box("黃色消防栓蓋", -1.5, RY0 - 2.0, 0.01, -1.2, RY0 - 1.7, 0.02, M_simple("黃漆", (0.7, 0.5, 0.05, 1), rough=0.6), bevel=0)

def pole(name, x, y, h=11.0, lamp=False):
    p = cyl(name, x, y, 0, h, 0.20, pole_m, verts=24)
    sd = p.modifiers.new("t", "SIMPLE_DEFORM"); sd.deform_method = "TAPER"; sd.factor = -0.35
    box(name + "_橫擔", x - 0.05, y - 0.9, h - 0.6, x + 0.05, y + 0.9, h - 0.5, darksteel, bevel=0)
    box(name + "_橫擔2", x - 0.05, y - 0.7, h - 1.6, x + 0.05, y + 0.7, h - 1.5, darksteel, bevel=0)
    if lamp:
        arm = cyl(name + "_燈臂", 0, 0, 0, 1.6, 0.04, steel, verts=10)
        arm.rotation_euler = (math.radians(70), 0, 0); arm.location = (x, y + 0.1, h - 2.8)
        box(name + "_燈頭", x - 0.15, y + 1.45, h - 2.35, x + 0.15, y + 1.95, h - 2.2, steel, bevel=0.02)
        if NIGHT:
            L = bpy.data.lights.new(name + "_路燈", "SPOT"); L.energy = 900; L.color = (1.0, 0.85, 0.6)
            L.spot_size = math.radians(110); L.shadow_soft_size = 0.2
            lo = bpy.data.objects.new(L.name, L); scn.collection.objects.link(lo); lo.location = (x, y + 1.7, h - 2.4)
    return (x, y, h)

def catenary(name, p0, p1, sag, r=0.008, n=40):
    pts = []
    for i in range(n + 1):
        t = i / n
        pts.append(Vector(p0).lerp(Vector(p1), t) + Vector((0, 0, -4 * sag * t * (1 - t))))
    cu = bpy.data.curves.new(name, "CURVE"); cu.dimensions = "3D"; cu.bevel_depth = r; cu.bevel_resolution = 2
    sp = cu.splines.new("POLY"); sp.points.add(len(pts) - 1)
    for i, p in enumerate(pts): sp.points[i].co = (p.x, p.y, p.z, 1)
    o = link(bpy.data.objects.new(name, cu)); cu.materials.append(cable_m)
    return o

PY = RY0 - 0.6
P1 = pole("電線桿1", PX0 - 0.45, GY - 0.45, 11.0, lamp=True)   # 照片 no34_1：矮牆盡頭、34 號鋼板門左邊
# 下段黑白斜紋反光包覆（照片 no34_1）
stripe = M_noise("警示斜紋", (0.05, 0.05, 0.05, 1), (0.85, 0.85, 0.82, 1), scale=14, bump=0.0)
cyl("電線桿1_警示", P1[0], P1[1], 0.05, 2.2, 0.215, stripe, verts=24)
spk = cyl("電線桿1_擴音器", 0, 0, 0, 0.45, 0.16, M_simple("擴音器", (0.08, 0.08, 0.08, 1), rough=0.5), verts=16)
spk.location = (P1[0] + 0.25, P1[1] - 0.1, 8.0); spk.rotation_euler = (0, math.radians(75), math.radians(-20))
for k, (dz, w_, h_) in enumerate(((6.4, 0.30, 0.45), (7.3, 0.22, 0.30), (9.6, 0.25, 0.25))):
    box(f"電線桿1_設備箱{k}", P1[0] - w_ / 2, P1[1] - 0.42, dz, P1[0] + w_ / 2, P1[1] - 0.20, dz + h_, M_simple(f"設備箱{k}", (0.78, 0.78, 0.76, 1), rough=0.4), bevel=0.01)
box("電線桿1_告示牌", P1[0] - 0.09, P1[1] - 0.24, 3.6, P1[0] + 0.09, P1[1] - 0.20, 4.6, M_simple("告示牌", (0.85, 0.85, 0.82, 1), rough=0.5), bevel=0)
P2 = pole("電線桿2", xr + 21.0, PY, 11.0)
P0 = (-48.0, PY, 11.0)
for k, (dz, dy, sag, r) in enumerate([(-0.55, -0.8, 0.55, 0.010), (-0.55, 0.0, 0.6, 0.010), (-0.55, 0.8, 0.55, 0.010),
                                      (-1.55, -0.6, 0.8, 0.014), (-1.55, 0.6, 0.85, 0.014), (-3.4, 0.0, 1.0, 0.018)]):
    a = (P1[0], P1[1] + dy, P1[2] + dz); b = (P2[0], P2[1] + dy, P2[2] + dz)
    catenary(f"電線{k}", a, b, sag, r)
    catenary(f"電線左{k}", (P0[0], P0[1] + dy, P0[2] + dz), a, sag * 1.1, r)
# 進屋線：從電線桿拉到右柱電表、以及到鄰房
catenary("進屋線1", (P1[0], P1[1], P1[2] - 3.4), (W - 0.1, -CAN_D - 0.1, 2.9), 0.35, 0.007)
catenary("進屋線2", (P1[0], P1[1] + 0.3, P1[2] - 3.4), (LX + 4.0, -CAN_D - 0.1, 2.9), 0.25, 0.007)
catenary("電信線", (P1[0], P1[1] - 0.3, 6.2), (P2[0], P2[1] - 0.3, 6.2), 0.9, 0.012)
# v12：空拍 41 電線從轉角電線桿沿矮牆往馬路對面（-Y）拉過去
P3 = pole("電線桿3", P1[0] - 1.6, LOT - 6.0, 10.0)
for k, (dz, dx, sag, r) in enumerate([(-0.55, -0.6, 0.5, 0.014), (-0.55, 0.6, 0.5, 0.014), (-1.55, 0.0, 0.7, 0.018), (-3.4, 0.3, 0.9, 0.02)]):
    catenary(f"電線過街{k}", (P1[0] + dx, P1[1], P1[2] + dz), (P3[0] + dx, P3[1], P3[2] + dz), sag, r)

# 地面（遠方）+ 遠山 + 農田（照片 33：南投西側田野與山）
bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 0, -0.03))
g = bpy.context.active_object
for c in g.users_collection: c.objects.unlink(g)
link(g); g.name = "地面"; g.scale = (2000, 2000, 1); g.data.materials.append(M_noise("街區地面", (0.20, 0.20, 0.19, 1), (0.34, 0.33, 0.30, 1), scale=0.15, rough=(0.7, 0.95), bump=0.05))
bm = bmesh.new(); rnd = random.Random(7)
NX, NY = 180, 6
hv = [[0.0] * (NX + 1) for _ in range(NY + 1)]
for j in range(NY + 1):
    for i in range(NX + 1):
        x = -1800 + 3600 * i / NX
        ie = i * 90 / NX   # v12：頻率不隨網格細分改變（避免尖刺）
        base = 0.6 * (90 + 70 * math.sin(ie * 0.21 + 1.3) + 45 * math.sin(ie * 0.53) + 18 * math.sin(ie * 1.7 + 0.4)) + 5 * math.sin(ie * 3.1 + 0.7)
        # v12：露台照片山體在視線右方（x<0）、主峰約仰角 4–5°；左方（x>0）只剩低丘
        mass = 1.0 + 1.1 * math.exp(-((x + 600) / 650) ** 2) + 0.4 * math.exp(-((x + 1400) / 400) ** 2)
        side = 0.35 + 0.65 / (1 + math.exp((x - 150) / 120))
        hv[j][i] = max(0, 1.25 * base * mass * side * (1 - abs(j - NY / 2) / (NY / 2)) ** 0.6) if 0 < j < NY else 0
# v11：山在馬路那一側（4F 露台照片 IMG_6169 往馬路看得到山）
vs = [[bm.verts.new((-1800 + 3600 * i / NX, -(900 + 120 * j), hv[j][i])) for i in range(NX + 1)] for j in range(NY + 1)]
for j in range(NY):
    for i in range(NX):
        bm.faces.new([vs[j][i], vs[j][i + 1], vs[j + 1][i + 1], vs[j + 1][i]])
me = bpy.data.meshes.new("遠山"); bm.to_mesh(me); bm.free()
o = link(bpy.data.objects.new("遠山", me)); me.materials.append(hill_m)
for pg in me.polygons: pg.use_smooth = True
# v11：馬路對面空地後方是田（露台照片 IMG_6169）
box("對面農田", -400, -820, -0.01, 400, RY0 - 0.45 - RW - 30, 0.02, field_m, bevel=0)
# v12：田裡的香蕉園帶（淺黃綠）與防風林帶（深綠），露台照片中景
banana_f = M_noise("香蕉園", (0.16, 0.26, 0.04, 1), (0.30, 0.40, 0.09, 1), scale=0.8, bump=0.6)
belt_m = M_noise("林帶", (0.03, 0.08, 0.02, 1), (0.07, 0.14, 0.04, 1), scale=2.5, bump=0.8)
rb_ = random.Random(77)
for k, (y0_, y1_, x0_, x1_) in enumerate(((-75, -110, -260, -20), (-150, -175, -340, 60), (-230, -270, -420, -60), (-330, -360, -500, 40))):
    box(f"香蕉園帶{k}", x0_, y1_, 0, x1_, y0_, 2.8, banana_f, bevel=0.3)
for k in range(260):
    yb_ = rb_.choice((-95, -140, -200, -300, -420, -560)) + rb_.uniform(-6, 6)
    xb_ = rb_.uniform(-520, 140)
    r_ = rb_.uniform(2.2, 3.8) * (1 + abs(yb_) / 500)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=r_, location=(xb_, yb_, r_ * 0.55))
    e_ = bpy.context.active_object; e_.scale = (1.3, 1.0, 0.75)
    for c_ in e_.users_collection: c_.objects.unlink(e_)
    link(e_); e_.name = f"林帶{k}"; e_.data.materials.append(belt_m)
for k in range(10):   # 遠處白色農舍
    xh_ = rb_.uniform(-450, 100); yh_ = rb_.uniform(-140, -500)
    box(f"遠處農舍{k}", xh_, yh_, 0, xh_ + rb_.uniform(8, 20), yh_ + rb_.uniform(6, 12), rb_.uniform(4, 9), white_wall, bevel=0.05)
# 對街白色兩層樓（露台照片 IMG_6169 左前方、正上方空拍 40 左上）：白牆、二樓方格窗、一樓拱門、屋頂紅色邊條；前面一段淺綠鐵皮屋頂
AX0, AX1 = 7.4, 15.4   # v12：正上方空拍 40＋空拍 41 定 x（主體 x≥7.4、前雨遮 x≥6.7），露台照片定高度（四層）
AY1 = RY0 - 0.45 - RW - 0.6
fy = AY1 - 1.6            # 正面（前面一段 1F 淺色鐵皮雨遮）
AY0 = fy - 9.5
ZH = 13.6                 # 四層：頂層白色鐵皮加蓋（方格窗一整排）＋其下拱形鐵窗層（露台照片 IMG_6169）
box("對街白屋", AX0, AY0, 0, AX1, fy, 10.2, white_wall, bevel=0.02)
box("對街白屋頂層", AX0 + 0.05, AY0 + 0.05, 10.2, AX1 - 0.05, fy - 0.05, ZH, M_corrugated("對街頂層鐵皮", (0.86, 0.86, 0.83, 1), axis=0), bevel=0.01)
poly("對街白屋頂", [(AX0 - 0.35, fy + 0.35, ZH), (AX1 + 0.35, fy + 0.35, ZH), (AX1 + 0.35, AY0 + 4.75, ZH + 1.3), (AX0 - 0.35, AY0 + 4.75, ZH + 1.3)], [(0, 1, 2, 3)],
     M_corrugated("對街白屋頂", (0.80, 0.81, 0.80, 1), axis=1), 0.04)
poly("對街白屋頂後", [(AX0 - 0.35, AY0 + 4.75, ZH + 1.3), (AX1 + 0.35, AY0 + 4.75, ZH + 1.3), (AX1 + 0.35, AY0 - 0.35, ZH), (AX0 - 0.35, AY0 - 0.35, ZH)], [(0, 1, 2, 3)],
     M_corrugated("對街白屋頂", (0.80, 0.81, 0.80, 1), axis=1), 0.04)
for xx_ in (AX0 - 0.05, AX1 + 0.05):   # 山牆三角（白鐵皮）
    poly(f"對街白屋山牆{xx_:.1f}", [(xx_, fy, ZH), (xx_, AY0, ZH), (xx_, AY0 + 4.75, ZH + 1.3)], [(0, 1, 2)], white_wall, 0.03)
redt = M_simple("紅邊條", (0.55, 0.08, 0.06, 1), rough=0.5)
for xx_ in (AX0 - 0.40, AX1 + 0.30):   # 山牆紅色封簷板
    for (ya_, yb_) in ((fy + 0.35, AY0 + 4.75), (AY0 + 4.75, AY0 - 0.35)):
        za_ = ZH if ya_ in (fy + 0.35, AY0 - 0.35) else ZH + 1.3
        zb_ = ZH if yb_ in (fy + 0.35, AY0 - 0.35) else ZH + 1.3
        poly(f"對街紅封簷{xx_:.1f}{ya_:.1f}", [(xx_, ya_, za_ - 0.25), (xx_, yb_, zb_ - 0.25), (xx_, yb_, zb_ + 0.05), (xx_, ya_, za_ + 0.05)], [(0, 1, 2, 3)], redt, 0.08)
for k_, xv_ in enumerate((AX0 + 2.2, AX0 + 3.6)):   # 屋頂兩支通風管
    cyl(f"對街通風管{k_}", xv_, AY0 + 3.0, ZH + 0.8, ZH + 1.9, 0.14, steel, verts=12)
    cyl(f"對街通風帽{k_}", xv_, AY0 + 3.0, ZH + 1.9, ZH + 2.05, 0.24, steel, verts=12)
box("對街白屋頂層窗", AX0 + 0.4, fy, 10.7, AX1 - 0.4, fy + 0.02, 12.2, glass, bevel=0)
for k in range(17):
    x = AX0 + 0.4 + k * (AX1 - AX0 - 0.8) / 16
    box(f"對街白屋格直{k}", x - 0.02, fy + 0.02, 10.7, x + 0.02, fy + 0.07, 12.2, white, bevel=0)
for k in range(3):
    z = 10.7 + k * 0.75
    box(f"對街白屋格橫{k}", AX0 + 0.4, fy + 0.02, z - 0.02, AX1 - 0.4, fy + 0.07, z + 0.02, white, bevel=0)
archd = M_simple("拱窗暗", (0.10, 0.09, 0.08, 1), rough=0.9)
for k_, (xa_, xb_) in enumerate(((AX0 + 0.7, AX0 + 3.6), (AX0 + 4.4, AX1 - 0.7))):   # 三樓拱形鐵窗（照片：白色拱框＋直條鐵窗）
    box(f"對街拱窗{k_}", xa_, fy, 7.3, xb_, fy + 0.02, 9.0, archd, bevel=0)
    cx_, rx_ = (xa_ + xb_) / 2, (xb_ - xa_) / 2
    arc_ = [(cx_ + rx_ * math.cos(math.pi * t / 12), fy + 0.01, 9.0 + 0.55 * math.sin(math.pi * t / 12)) for t in range(13)]
    poly(f"對街拱頂{k_}", [(cx_, fy + 0.01, 9.0)] + arc_, [tuple([0] + list(range(1, 14)))], archd, 0.0)
    for j_ in range(int((xb_ - xa_) / 0.14)):
        xg_ = xa_ + 0.07 + j_ * 0.14
        zt_ = 9.0 + 0.55 * math.sqrt(max(0.0, 1 - ((xg_ - cx_) / rx_) ** 2))
        box(f"對街拱鐵{k_}_{j_}", xg_ - 0.012, fy + 0.03, 7.3, xg_ + 0.012, fy + 0.06, zt_, white, bevel=0)
box("對街白屋二樓窗", AX0 + 1.2, fy, 4.4, AX1 - 1.2, fy + 0.02, 5.8, glass, bevel=0)
box("對街鐵皮屋", AX0 - 0.7, fy, 0, AX1, AY1, 3.2, white_wall, bevel=0.02)
poly("對街鐵皮屋頂", [(AX0 - 0.9, fy, 3.7), (AX1 + 0.2, fy, 3.7), (AX1 + 0.2, AY1 + 0.2, 3.2), (AX0 - 0.9, AY1 + 0.2, 3.2)], [(0, 1, 2, 3)], nb_roofs[0], 0.04)
box("對街後棟深灰", AX1 + 0.3, AY0 - 2.0, 0, AX1 + 8.0, fy - 2.0, 9.5, M_simple("後棟灰牆", (0.30, 0.30, 0.29, 1), rough=0.8), bevel=0.02)
# v12：露台照片左後方的施工中大樓（鷹架外包）
SCx, SCy = 34.0, -62.0
scaf = M_noise("鷹架網", (0.30, 0.27, 0.22, 1), (0.48, 0.44, 0.36, 1), scale=1.5, bump=0.4)
box("施工大樓", SCx, SCy - 10.0, 0, SCx + 13.0, SCy, 33.0, scaf, bevel=0)
for k in range(11):   # 樓層橫桿
    box(f"施工大樓橫{k}", SCx - 0.15, SCy + 0.05, 3.0 * k + 2.8, SCx + 13.15, SCy + 0.2, 3.0 * k + 3.0, M_simple("鷹架鋼管", (0.55, 0.52, 0.46, 1), rough=0.5, metal=0.5), bevel=0)
rr_ = random.Random(31)   # 對街田邊的樹（喬木、香蕉）
for i_ in range(18):
    tree(f"對街樹{i_}", rr_.uniform(-25, 40), rr_.uniform(AY0 - 25, AY0 - 4), rr_.uniform(5.0, 9.0), rr_.uniform(2.5, 4.0), 200 + i_, count=4000, leaf_size=0.28)
for i_ in range(10):
    banana(f"對街香蕉{i_}", rr_.uniform(-15, 30), rr_.uniform(AY0 - 40, AY0 - 26), rr_.uniform(2.6, 3.4), 300 + i_)

# ---------------------------------------------------------------- world / lights（午後斜陽，由左前方照進來；照片 03 的光線）
SUN_ROT = math.radians(float(os.environ.get("HOUSE_SUN_AZ", "305")))   # 午後太陽在右前方，斜照立面，鐵窗與欄杆的影子才立體
SUN_ELEV = math.radians(-6 if NIGHT else float(os.environ.get("HOUSE_SUN_EL", "28")))
world = bpy.data.worlds.new("World"); scn.world = world; world.use_nodes = True
wn = world.node_tree; bg = wn.nodes.get("Background")
hdri_dir = r"D:\AI\home_render\hdri"
hdri = None
if os.environ.get("HOUSE_USE_HDRI") == "1" and os.path.isdir(hdri_dir):   # 預設用程序天空（光線已調好）；HDRI 為選用
    for f in sorted(os.listdir(hdri_dir)):
        if f.lower().endswith((".exr", ".hdr")) and (("night" in f.lower()) == NIGHT):
            hdri = os.path.join(hdri_dir, f); break
if hdri:
    env = wn.nodes.new("ShaderNodeTexEnvironment"); env.image = bpy.data.images.load(hdri)
    tc = wn.nodes.new("ShaderNodeTexCoord"); mp = wn.nodes.new("ShaderNodeMapping")
    mp.inputs["Rotation"].default_value = (0, 0, float(os.environ.get("HOUSE_HDRI_ROT", "0")) * math.pi / 180)
    wn.links.new(tc.outputs["Generated"], mp.inputs["Vector"]); wn.links.new(mp.outputs[0], env.inputs["Vector"])
    wn.links.new(env.outputs[0], bg.inputs[0]); bg.inputs[1].default_value = 0.10 if NIGHT else 0.8
    print("[house] HDRI", hdri)
else:
    sky = wn.nodes.new("ShaderNodeTexSky")
    for st in ("MULTIPLE_SCATTERING", "NISHITA"):
        try:
            sky.sky_type = st; break
        except Exception:
            pass
    if hasattr(sky, "sun_disc"): sky.sun_disc = False   # 太陽由 Sun 燈負責
    for attr, v in (("sun_elevation", SUN_ELEV), ("sun_rotation", SUN_ROT),
                    ("altitude", 300.0), ("air_density", 1.0), ("dust_density", 2.0), ("aerosol_density", 2.0)):
        if hasattr(sky, attr): setattr(sky, attr, v)
    wn.links.new(sky.outputs[0], bg.inputs[0]); bg.inputs[1].default_value = 0.004 if NIGHT else float(os.environ.get("HOUSE_SKY", "0.05"))

sun = bpy.data.lights.new("Sun", "SUN")
sun.energy = (0.25 if NIGHT else 6.0) * (0.0 if hdri and os.environ.get("HOUSE_SUN_WITH_HDRI") != "1" else 1.0); sun.angle = math.radians(0.8)
sun.color = (0.6, 0.7, 1.0) if NIGHT else (1.0, 0.90, 0.76)
so = bpy.data.objects.new("Sun", sun); scn.collection.objects.link(so)
so.rotation_euler = (math.pi / 2 - (SUN_ELEV if not NIGHT else math.radians(40)), 0, SUN_ROT)
# 遠景空氣透視：整個場景加極淡的體積霧（只在 5090 / samples 高時才開）
if not NIGHT and A.samples >= 128:
    vol = bpy.data.materials.new("霧"); vol.use_nodes = True
    vn = vol.node_tree; vn.nodes.remove(vn.nodes.get("Principled BSDF"))
    pv = vn.nodes.new("ShaderNodeVolumePrincipled"); pv.inputs["Density"].default_value = 0.0012
    pv.inputs["Color"].default_value = (0.75, 0.82, 0.95, 1)
    vn.links.new(pv.outputs[0], vn.nodes.get("Material Output").inputs["Volume"])
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 300, 150))
    fog = bpy.context.active_object; fog.scale = (4000, 2600, 300); fog.data.materials.append(vol); fog.name = "霧"
if NIGHT:
    for i, (x, y, z) in enumerate([(W / 2, -2.6, 2.85), (W / 2, -0.3, Z3 - 0.25), (W / 2, 1.0, ZR + 0.6)]):
        L = bpy.data.lights.new(f"暖光{i}", "AREA"); L.energy = 120 if i else 220; L.color = (1.0, 0.72, 0.45)
        L.size = 1.5; lo = bpy.data.objects.new(L.name, L); scn.collection.objects.link(lo)
        lo.location = (x, y, z); lo.rotation_euler = (math.radians(180), 0, 0)
    rim = bpy.data.lights.new("藍色輪廓光", "AREA"); rim.energy = 400; rim.size = 8; rim.color = (0.35, 0.6, 1.0)
    ro = bpy.data.objects.new("rim", rim); scn.collection.objects.link(ro)
    ro.location = (W + 12, D + 10, 22); ro.rotation_euler = (math.radians(-45), math.radians(35), 0)

# ---------------------------------------------------------------- camera（像空拍機停在對街左前方，看得到正面與屋頂太陽能板）
cam = bpy.data.cameras.new("Cam"); cam.lens = 32; cam.sensor_width = 36
co = bpy.data.objects.new("Cam", cam); scn.collection.objects.link(co); scn.camera = co
target = bpy.data.objects.new("Target", None); scn.collection.objects.link(target)
target.location = (W / 2 + 0.4, 0.5, 6.6)
tr = co.constraints.new("TRACK_TO"); tr.target = target; tr.track_axis = "TRACK_NEGATIVE_Z"; tr.up_axis = "UP_Y"
cam.dof.use_dof = True; cam.dof.focus_object = target; cam.dof.aperture_fstop = 8.0

if A.variant == "turntable":
    pivot = bpy.data.objects.new("Pivot", None); scn.collection.objects.link(pivot)
    pivot.location = target.location
    co.parent = pivot; co.location = (-10.0, -21.0, 8.0)
    scn.frame_start, scn.frame_end = 1, A.frames
    # 街屋只看得到正面：改成 ±50° 來回擺動，而不是 360°（背面是鄰房牆）
    for f, ang in ((1, -50), (A.frames // 2, 50), (A.frames, -50)):
        pivot.rotation_euler = (0, 0, math.radians(ang)); pivot.keyframe_insert("rotation_euler", frame=f)
elif A.cam == "car":
    co.location = (W / 2 - 4.0, -CAN_D - 6.5, 1.7); target.location = (1.95, -2.2, 0.9); cam.dof.use_dof = False
elif A.cam == "aerial":   # 對照空拍照 41：正前方高空斜拍
    co.location = (-0.6, -30.6, 61.8); target.location = (-0.6, 5.0, 11.0); cam.lens = 70; cam.dof.use_dof = False   # v10：照片 41 去黑邊後量測，俯角約 55°、直式
    cam.sensor_width = 36; cam.sensor_fit = "HORIZONTAL"
    R_ = scn.render
elif A.cam == "photo":    # 對照 Cliff 照片 IMG_8630：對街、手機高度、26 mm
    co.location = (-0.1, -16.0, 1.5); target.location = (-0.1, 0.0, 4.4); cam.lens = 26;   # v10：依照片比例重新量測（站在對街空地） cam.sensor_width = 36; cam.sensor_fit = "HORIZONTAL"; cam.dof.use_dof = False
elif A.cam == "front":    # 對照照片 03：對街正面、手機直拍 (3:4)、約 26 mm 等效
    co.location = (W / 2, -11.5, 1.5); target.location = (W / 2, 0.0, 4.6); cam.lens = 27
    cam.sensor_fit = "VERTICAL"; cam.sensor_height = 36; cam.dof.use_dof = False
elif A.cam == "nadir":    # 對照空拍照 40：正上方俯拍，馬路在畫面上方
    co.constraints.remove(tr); co.location = (1.0, 3.7, 44.0); co.rotation_euler = (0.0, 0.0, math.pi)
    cam.lens = 24; cam.sensor_fit = "VERTICAL"; cam.sensor_height = 36; cam.dof.use_dof = False
elif A.cam == "terrace":  # 對照 IMG_6169 (4F_2_terrace)：站在 4F 露台門口往馬路看，左邊是右鄰鐵皮牆
    # v12：用照片女兒牆兩端角點＋地平線反推：手機 0.5x（水平視角約 106°）、往右偏 3°、俯 8°
    co.location = (3.0, SB - 0.1, ZR + 1.5); target.location = (3.0 - 13.4 * math.sin(math.radians(3)), SB - 0.1 - 13.4 * math.cos(math.radians(3)), ZR + 1.5 - 13.4 * math.tan(math.radians(8)))
    cam.lens = 13.5; cam.sensor_width = 36; cam.sensor_fit = "HORIZONTAL"; cam.dof.use_dof = False
elif A.cam == "door":     # 對照 IMG_6137 (4F_3_door_ac)：站在露台前緣回頭看 4F 拉門、左牆冷氣（手機 0.5x 超廣角）
    co.location = (W / 2, 0.3, ZR + 1.4); target.location = (W / 2, SB, ZR + 1.6)
    cam.lens = 16; cam.sensor_width = 36; cam.sensor_fit = "HORIZONTAL"; cam.dof.use_dof = False
elif A.cam == "street":
    co.location = (W / 2 - 6.5, RY0 - 0.45 - RW + 1.0, 1.6); target.location = (W / 2, 0, 5.2); cam.lens = 20
else:
    co.location = (W / 2 - 6.0, -19.5, 16.5); cam.lens = 28; target.location = (W / 2 + 0.6, 0.5, 5.8)

# ---------------------------------------------------------------- render settings
R = scn.render
R.engine = "CYCLES"
res = {"tiny": (480, 300), "test": (960, 600), "1080": (1920, 1080), "web": (2000, 1250), "4k": (3840, 2400)}[A.res]
if A.variant == "turntable" and A.res == "4k": res = (3840, 2160)
R.resolution_x, R.resolution_y = res; R.resolution_percentage = 100
if A.cam in ("photo", "terrace", "door"): R.resolution_y = int(R.resolution_x * 0.75)
if A.cam == "front": R.resolution_x, R.resolution_y = int(res[0] * 0.6), int(res[0] * 0.8)       # 3:4 直拍
if A.cam == "aerial": R.resolution_x, R.resolution_y = int(res[0] * 0.5), int(res[0] * 0.5 / 0.598)   # 照片 41 去掉上下黑邊 1290×2157
if A.cam == "nadir": R.resolution_x, R.resolution_y = int(res[0] * 0.5), int(res[0] * 0.5 * 2796 / 1290)
R.film_transparent = False
cy = scn.cycles
cy.samples = A.samples; cy.use_adaptive_sampling = True; cy.adaptive_threshold = 0.006
cy.use_denoising = True
cy.max_bounces = 12; cy.glossy_bounces = 6; cy.transmission_bounces = 8
cy.caustics_reflective = False; cy.caustics_refractive = False
try:
    scn.view_settings.view_transform = "AgX"; scn.view_settings.look = "AgX - Medium High Contrast"
except Exception:
    try: scn.view_settings.view_transform = "Filmic"
    except Exception: pass
scn.view_settings.exposure = 0.3 if NIGHT else -0.35

dev = "CPU"
if not A.cpu:
    try:
        pr = bpy.context.preferences.addons["cycles"].preferences
        for t in ("OPTIX", "CUDA"):
            try:
                pr.compute_device_type = t; pr.get_devices()
                gpus = [d for d in pr.devices if d.type == t]
                if gpus:
                    for d in pr.devices: d.use = (d.type == t)
                    dev = t; break
            except Exception:
                continue
    except Exception as e:
        print("[house] GPU setup failed:", e)
cy.device = "GPU" if dev != "CPU" else "CPU"
try: cy.denoiser = "OPTIX" if dev == "OPTIX" else "OPENIMAGEDENOISE"
except Exception: pass
print(f"[house] variant={A.variant} res={res} samples={A.samples} device={dev} objects={len(col.objects)}")

if A.save_blend:
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(A.out, f"house_{A.variant}.blend"))

# ---------------------------------------------------------------- render
t0 = time.time()
if A.variant == "turntable":
    R.image_settings.file_format = "PNG"
    R.filepath = os.path.join(A.out, "turntable", "frame_")
    os.makedirs(os.path.dirname(R.filepath), exist_ok=True)
    bpy.ops.render.render(animation=True)
    print("[house] turntable done; encode: ffmpeg -framerate 24 -i frame_%04d.png -c:v libx264 -crf 16 -pix_fmt yuv420p house_turntable.mp4")
else:
    name = "house_render_night" if NIGHT else "house_render"
    if A.cam != "main":   # 比對鏡頭另存檔名，不會蓋掉網站用的主圖
        name += f"_{A.cam}"
    tag = "" if A.res in ("web", "4k") else f"_{A.res}"
    R.image_settings.file_format = "JPEG"; R.image_settings.quality = 94
    R.filepath = os.path.join(A.out, f"{name}{tag}_{res[0]}.jpg")
    bpy.ops.render.render(write_still=True)
    if A.res == "4k":  # 另存網頁版 2000×1250
        im = bpy.data.images.load(R.filepath); im.scale(2000, 1250)
        im.filepath_raw = os.path.join(A.out, f"{name}.jpg"); im.file_format = "JPEG"; im.save()
print(f"[house] DONE {time.time() - t0:.1f}s -> {R.filepath}")

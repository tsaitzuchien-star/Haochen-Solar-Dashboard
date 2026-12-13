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
ap.add_argument("--res", default="test", choices=["test", "1080", "web", "4k"])
ap.add_argument("--samples", type=int, default=64)
ap.add_argument("--frames", type=int, default=240)
ap.add_argument("--out", default=os.path.join(os.getcwd(), "out"))
ap.add_argument("--cpu", action="store_true", help="force CPU (testing only)")
ap.add_argument("--save-blend", action="store_true")
ap.add_argument("--car-model", default=os.environ.get("HOUSE_CAR_MODEL", r"D:\AI\home_render\car\car.glb"),
                help="現成車子模型 (.glb/.gltf/.fbx/.obj)；存在就用它取代程式車")
ap.add_argument("--cam", default="main", choices=["main", "car"], help="car = 檢查車子的近景")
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
SB = 2.6         # 4F 鐵皮屋退縮 (3F 頂露台)
EAVE = 2.5       # 鐵皮屋簷高（屋頂板上）
RISE = 0.85      # 屋脊比簷高出
PV_W, PV_L, PV_T = 1.134, 1.722, 0.035      # TSEC TS60-BMH-445 H1 尺寸
CAN_D = 3.6      # 1F 車棚往前伸出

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

def M_tile(name="外牆磁磚", color=(0.86, 0.86, 0.84, 1), grout=(0.55, 0.56, 0.56, 1), size=0.10):
    m, nt, b = mat_new(name)
    tc = nt.nodes.new("ShaderNodeTexCoord"); br = nt.nodes.new("ShaderNodeTexBrick")
    br.offset = 0.0; br.squash = 1.0
    br.inputs["Scale"].default_value = 1.0 / size
    br.inputs["Mortar Size"].default_value = 0.006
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
    # 髒污：雨痕（垂直拉長雜訊）+ 牆腳變暗
    gn = nt.nodes.new("ShaderNodeTexNoise"); gn.inputs["Scale"].default_value = 2.5
    gn.inputs["Detail"].default_value = 10.0
    gm = nt.nodes.new("ShaderNodeMapping"); gm.inputs["Scale"].default_value = (6.0, 6.0, 0.4)
    nt.links.new(tc.outputs["Object"], gm.inputs["Vector"]); nt.links.new(gm.outputs[0], gn.inputs["Vector"])
    gr = nt.nodes.new("ShaderNodeMapRange"); gr.inputs["From Min"].default_value = 0.45; gr.inputs["From Max"].default_value = 0.75
    nt.links.new(gn.outputs["Fac"], gr.inputs["Value"])
    zz = nt.nodes.new("ShaderNodeMapRange"); zz.inputs["From Min"].default_value = 0.0; zz.inputs["From Max"].default_value = 1.2
    zz.inputs["To Min"].default_value = 0.55; zz.inputs["To Max"].default_value = 0.0
    nt.links.new(sep.outputs[2], zz.inputs["Value"])
    gsum = nt.nodes.new("ShaderNodeMath"); gsum.operation = "ADD"; gsum.use_clamp = True
    nt.links.new(gr.outputs["Result"], gsum.inputs[0]); nt.links.new(zz.outputs["Result"], gsum.inputs[1])
    gk = nt.nodes.new("ShaderNodeMath"); gk.operation = "MULTIPLY"; gk.inputs[1].default_value = 0.35
    nt.links.new(gsum.outputs[0], gk.inputs[0])
    dirt = nt.nodes.new("ShaderNodeMix"); dirt.data_type = "RGBA"
    dirt.inputs[7].default_value = (0.30, 0.29, 0.26, 1)
    nt.links.new(gk.outputs[0], dirt.inputs["Factor"]); nt.links.new(mix.outputs[2], dirt.inputs[6])
    nt.links.new(dirt.outputs[2], b.inputs["Base Color"])
    rr = nt.nodes.new("ShaderNodeMapRange"); rr.inputs["To Min"].default_value = 0.16; rr.inputs["To Max"].default_value = 0.55
    nt.links.new(gk.outputs[0], rr.inputs["Value"]); rr.inputs["From Max"].default_value = 0.35
    nt.links.new(rr.outputs["Result"], b.inputs["Roughness"])
    mixf = nt.nodes.new("ShaderNodeMix"); mixf.data_type = "FLOAT"
    nt.links.new(gt.outputs[0], mixf.inputs["Factor"])
    nt.links.new(br.outputs["Fac"], mixf.inputs[2]); nt.links.new(br2.outputs["Fac"], mixf.inputs[3])
    bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.004
    inv = nt.nodes.new("ShaderNodeMath"); inv.operation = "SUBTRACT"; inv.inputs[0].default_value = 1.0
    nt.links.new(mixf.outputs[0], inv.inputs[1]); nt.links.new(inv.outputs[0], bump.inputs["Height"])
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
floor_t = M_tile("露台地磚", color=(0.70, 0.66, 0.60, 1), grout=(0.35, 0.33, 0.30, 1), size=0.30)
pvm     = M_pv()
ghost   = M_simple("鄰房量體", (0.55, 0.62, 0.60, 1), rough=0.6, alpha=0.18)
hud     = M_simple("HUD 線", (0.1, 0.9, 1.0, 1), emit=(0.15, 0.85, 1.0, 1), emit_str=8.0 if NIGHT else 0.0)

# ---------------------------------------------------------------- body
T = 0.20  # 牆厚
# 側牆、後牆
box("左牆", -T, 0, 0, 0, D, ZR + PARA, tile)
box("右牆", W, 0, 0, W + T, D, ZR + PARA, tile)
box("後牆", -T, D, 0, W + T, D + T, ZR + PARA, tile)
# 樓板
for i, z in enumerate((Z2, Z3, ZR)):
    box(f"樓板{i+2}", -T, 0, z - 0.18, W + T, D, z + 0.12, white)
# 女兒牆前緣
box("女兒牆", -T, -0.05, ZR, W + T, 0.15, ZR + PARA, tile)
box("壓頂", -T - 0.05, -0.1, ZR + PARA, W + T + 0.05, 0.2, ZR + PARA + 0.06, white)
box("露台地坪", 0, 0.15, ZR + 0.12, W, SB, ZR + 0.14, floor_t)

# 1F：車庫內退，前方鐵捲門收起一半 + 側邊不鏽鋼門
box("1F 內牆", 0, 4.5, 0, W, 4.7, F1, dark)
box("1F 地坪", 0, -CAN_D, 0, W, D, 0.06, M_tile("車庫地磚", (0.33, 0.30, 0.28, 1), (0.2, 0.2, 0.2, 1), 0.6))
box("1F 柱左", 0, -0.1, 0, 0.35, 0.3, F1, tile)
box("1F 柱右", W - 0.35, -0.1, 0, W, 0.3, F1, tile)
box("鐵捲門", 0.4, 0.05, 2.5, 3.55, 0.12, F1 - 0.2, shutter)
box("鐵捲門箱", 0.35, -0.05, F1 - 0.25, 3.6, 0.2, F1 - 0.05, steel)
box("側門", 3.75, 0.0, 0.05, W - 0.4, 0.08, 2.5, steel, bevel=0.01)
for k in range(6):
    zz = 1.35 + k * 0.18
    box(f"側門格{k}", 3.8, -0.02, zz, W - 0.45, 0.0, zz + 0.025, grille)

# 2F：大白鐵窗（整面）
box("2F 窗台", 0, -0.12, Z2, W, 0.1, Z2 + 0.35, tile)
box("2F 窗玻璃", 0.3, 0.12, Z2 + 0.35, W - 0.3, 0.16, Z3 - 0.35, glass)
box("2F 窗楣", 0, -0.12, Z3 - 0.35, W, 0.1, Z3, tile)
for k in range(1, 20):
    x = 0.3 + k * (W - 0.6) / 20
    box(f"2F 直格{k}", x - 0.012, -0.2, Z2 + 0.35, x + 0.012, -0.17, Z3 - 0.35, grille)
for k in range(4):
    z = Z2 + 0.35 + (k + 1) * (F2 - 0.7) / 5
    box(f"2F 橫格{k}", 0.3, -0.21, z - 0.012, W - 0.3, -0.17, z + 0.012, grille)
box("2F 鐵窗框", 0.3, -0.22, Z2 + 0.33, W - 0.3, 0.1, Z2 + 0.37, grille)
box("冷氣機1", 0.5, -0.65, Z2 + 0.05, 1.35, -0.2, Z2 + 0.62, acm, bevel=0.02)

# 3F：寶瓶欄杆 + 拱形白鐵窗
box("3F 陽台板", 0, -0.55, Z3 - 0.05, W, 0.1, Z3 + 0.12, white)
box("欄杆扶手", 0.1, -0.55, Z3 + 0.85, W - 0.1, -0.35, Z3 + 0.95, white)
box("欄杆底座", 0.1, -0.55, Z3 + 0.12, W - 0.1, -0.35, Z3 + 0.22, white)
n_bal = 15
for k in range(n_bal):
    x = 0.35 + k * (W - 0.7) / (n_bal - 1)
    o = cyl(f"寶瓶{k}", x, -0.45, Z3 + 0.22, Z3 + 0.85, 0.045, white, verts=12)
    sd = o.modifiers.new("shape", "SIMPLE_DEFORM"); sd.deform_method = "TAPER"; sd.factor = -0.6
box("3F 窗玻璃", 0.35, 0.12, Z3 + 0.25, W - 0.35, 0.16, ZR - 0.3, glass)
# 拱：用半圓形頂框
arch_r = (W - 0.7) / 2; cx = W / 2; zc = ZR - 0.3 - arch_r * 0.35
bm = bmesh.new(); verts = []
N = 28
for i in range(N + 1):
    a = math.pi * i / N
    verts.append(bm.verts.new((cx - arch_r * math.cos(a), -0.2, zc + arch_r * 0.35 * math.sin(a))))
for i in range(N):
    v0, v1 = verts[i], verts[i + 1]
    bm.faces.new([v0, v1, bm.verts.new(v1.co + Vector((0, 0, 0.05))), bm.verts.new(v0.co + Vector((0, 0, 0.05)))])
me = bpy.data.meshes.new("拱框"); bm.to_mesh(me); bm.free()
o = link(bpy.data.objects.new("拱框", me)); me.materials.append(grille)
o.modifiers.new("s", "SOLIDIFY").thickness = 0.04
for k in range(1, 16):
    x = 0.35 + k * (W - 0.7) / 16
    dx = (x - cx) / arch_r; top = zc + arch_r * 0.35 * math.sqrt(max(0, 1 - dx * dx))
    box(f"3F 直格{k}", x - 0.011, -0.22, Z3 + 0.25, x + 0.011, -0.19, top, grille)
for k in range(3):
    z = Z3 + 0.25 + (k + 1) * 0.55
    box(f"3F 橫格{k}", 0.35, -0.23, z - 0.011, W - 0.35, -0.19, z + 0.011, grille)
box("3F 牆左", 0, -0.02, Z3 + 0.12, 0.35, 0.1, ZR, tile)
box("3F 牆右", W - 0.35, -0.02, Z3 + 0.12, W, 0.1, ZR, tile)
box("3F 拱上牆", 0.35, -0.02, zc + arch_r * 0.35, W - 0.35, 0.1, ZR, tile)

# 1F 車棚（不鏽鋼框 + 半透明頂板）
zc_ = F1 - 0.15
for x in (0.05, W - 0.15):
    box(f"車棚柱{x}", x, -CAN_D, 0, x + 0.1, -CAN_D + 0.1, zc_, steel)
box("車棚前樑", 0.05, -CAN_D, zc_, W - 0.05, -CAN_D + 0.12, zc_ + 0.25, steel)
box("車棚邊樑L", 0.05, -CAN_D, zc_, 0.17, 0, zc_ + 0.25, steel)
box("車棚邊樑R", W - 0.17, -CAN_D, zc_, W - 0.05, 0, zc_ + 0.25, steel)
box("車棚頂板", 0.05, -CAN_D, zc_ + 0.25, W - 0.05, 0.1, zc_ + 0.29, canroof)
for k in range(1, 6):
    y = -CAN_D + k * CAN_D / 6
    box(f"車棚檁{k}", 0.1, y - 0.03, zc_ + 0.18, W - 0.1, y + 0.03, zc_ + 0.25, steel)

# ---------------------------------------------------------------- 4F 鐵皮屋 + 太陽能板
z0 = ZR + 0.12; ze = z0 + EAVE; zr = ze + RISE
y0, y1 = SB, D; ym = (y0 + y1) / 2
box("4F 前牆", 0, y0, z0, W, y0 + 0.08, ze, cream)
box("4F 後牆", 0, y1 - 0.08, z0, W, y1, ze, cream)
poly("4F 左牆", [(0, y0, z0), (0, y1, z0), (0, y1, ze), (0, ym, zr), (0, y0, ze)], [(0, 1, 2, 3, 4)], cream, 0.08)
poly("4F 右牆", [(W, y0, z0), (W, y1, z0), (W, y1, ze), (W, ym, zr), (W, y0, ze)], [(4, 3, 2, 1, 0)], cream, 0.08)
box("4F 窗玻璃", 1.3, y0 - 0.02, z0 + 1.0, 3.7, y0 + 0.02, z0 + 2.0, glass)
for k in range(1, 12):
    x = 1.3 + k * 2.4 / 12
    box(f"4F 窗格{k}", x - 0.01, y0 - 0.08, z0 + 1.0, x + 0.01, y0 - 0.05, z0 + 2.0, grille)
box("4F 窗框", 1.25, y0 - 0.09, z0 + 0.96, 3.75, y0 - 0.02, z0 + 1.0, grille)
box("4F 窗框上", 1.25, y0 - 0.09, z0 + 2.0, 3.75, y0 - 0.02, z0 + 2.04, grille)
box("4F 門", 0.35, y0 - 0.02, z0, 1.1, y0 + 0.02, z0 + 2.1, steel)
ov = 0.35  # 屋簷出挑
poly("前屋面", [(-0.15, y0 - ov, ze - ov * RISE / (ym - y0)), (W + 0.15, y0 - ov, ze - ov * RISE / (ym - y0)),
                (W + 0.15, ym, zr), (-0.15, ym, zr)], [(0, 1, 2, 3)], roofm, 0.05)
poly("後屋面", [(-0.15, ym, zr), (W + 0.15, ym, zr), (W + 0.15, y1 + ov, ze - ov * RISE / (y1 - ym)),
                (-0.15, y1 + ov, ze - ov * RISE / (y1 - ym))], [(0, 1, 2, 3)], roofm, 0.05)
box("屋脊蓋", -0.15, ym - 0.32, zr - 0.02, W + 0.15, ym + 0.32, zr + 0.06, ridge)

slope_front = math.atan2(RISE, ym - y0)
def pv_panel(name, xc, s, side):
    """xc：板中心 x；s：沿坡距離（由屋脊往下，板中心）；side：+1 前坡 / -1 後坡"""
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

cols = [PV_W * 0.5 + 0.02, PV_W * 1.5 + 0.03, W - PV_W * 1.5 - 0.03, W - PV_W * 0.5 - 0.02]
n = 0
for side in (+1, -1):
    for r in range(3):
        s = 0.55 + PV_L * (r + 0.5)
        for xc in cols:
            n += 1; pv_panel(f"PV{n:02d}", xc, s, side)
assert n == 24, n
# 走道與支架
for side in (+1, -1):
    for r in range(8):
        s = 0.5 + r * 0.72; yy = ym - side * s * math.cos(slope_front); zz = zr - s * math.sin(slope_front) + 0.04
        box(f"支架{side}{r}", 2.32, yy - 0.03, zz, 2.68, yy + 0.03, zz + 0.05, alu)

# 屋頂設備：4F 太陽能機房冷氣室外機
box("機房冷氣", W - 1.1, y0 - 0.95, z0, W - 0.25, y0 - 0.45, z0 + 0.62, acm, bevel=0.02)

# ---------------------------------------------------------------- 窗後室內（讓玻璃看得到深度）
def room(tag, x0, x1, z0, z1, ydepth=3.0, y_glass=0.16):
    box(f"{tag}_後牆", x0, y_glass + ydepth, z0, x1, y_glass + ydepth + 0.05, z1, room_w)
    box(f"{tag}_天花", x0, y_glass, z1 - 0.02, x1, y_glass + ydepth, z1, room_w)
    box(f"{tag}_地板", x0, y_glass, z0, x1, y_glass + ydepth, z0 + 0.02, room_f)
    box(f"{tag}_左", x0, y_glass, z0, x0 + 0.05, y_glass + ydepth, z1, room_w)
    box(f"{tag}_右", x1 - 0.05, y_glass, z0, x1, y_glass + ydepth, z1, room_w)
    # 半拉窗簾、櫃子
    box(f"{tag}_簾", x0 + 0.05, y_glass + 0.25, z0 + 0.1, x0 + (x1 - x0) * 0.32, y_glass + 0.32, z1 - 0.1, curtain)
    box(f"{tag}_櫃", x1 - 1.4, y_glass + ydepth - 0.6, z0, x1 - 0.2, y_glass + ydepth, z0 + 0.9, room_f)
    if NIGHT:
        L = bpy.data.lights.new(f"{tag}_燈", "POINT"); L.energy = 60; L.color = (1.0, 0.75, 0.5); L.shadow_soft_size = 0.3
        lo = bpy.data.objects.new(L.name, L); scn.collection.objects.link(lo)
        lo.location = ((x0 + x1) / 2, y_glass + ydepth * 0.6, z1 - 0.4)
room("2F室內", 0.0, W, Z2 + 0.02, Z3 - 0.2)
room("3F室內", 0.0, W, Z3 + 0.14, ZR - 0.2)
room("4F室內", 0.1, W - 0.1, z0, ze - 0.05, ydepth=2.5, y_glass=y0 + 0.08)

# 雨水管、簷槽
cyl("雨水管", W - 0.1, -0.1, 0, ZR + PARA, 0.04, steel, verts=12)
box("簷槽", -0.15, y0 - ov - 0.12, ze - ov * RISE / (ym - y0) - 0.12, W + 0.15, y0 - ov, ze - ov * RISE / (ym - y0), steel)

# 植栽：右側紅花盆 + 左側灌木與樹（程序化葉團）
def bush(name, x, y, z, r, n=7, seed=0):
    import random; rnd = random.Random(seed)
    for i in range(n):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=r * rnd.uniform(0.55, 1.0),
            location=(x + rnd.uniform(-r, r) * 0.7, y + rnd.uniform(-r, r) * 0.7, z + rnd.uniform(0, r) * 0.9))
        o = bpy.context.active_object
        for c in o.users_collection: c.objects.unlink(o)
        link(o); o.name = f"{name}{i}"; o.data.materials.append(leaf)
        tx = bpy.data.textures.new(f"{name}{i}_t", "VORONOI"); tx.noise_scale = 0.12
        d = o.modifiers.new("d", "DISPLACE"); d.texture = tx; d.strength = r * 0.35
        bpy.ops.object.select_all(action="DESELECT")
        for p in o.data.polygons: p.use_smooth = True
cyl("花盆", W + 0.0, -0.6, 0, 0.55, 0.28, pot, verts=24)
bush("盆栽", W + 0.0, -0.6, 0.75, 0.32, n=5, seed=3)
bush("左灌木", -1.0, -1.2, 0.35, 0.6, n=7, seed=7)
cyl("樹幹", -4.2, 4.0, 0, 3.4, 0.12, M_simple("樹皮", (0.12, 0.08, 0.05, 1), rough=0.9), verts=10)
bush("樹冠", -4.2, 4.0, 3.8, 1.6, n=10, seed=11)
box("道路", -12, -14, 0.0, 18, -CAN_D - 0.4, 0.02, asph, bevel=0)
box("路緣", -12, -CAN_D - 0.4, 0.0, 18, -CAN_D, 0.12, M_simple("路緣石", (0.5, 0.5, 0.48, 1), rough=0.8), bevel=0.01)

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

if A.car_model and os.path.exists(A.car_model):
    import_car(A.car_model, 1.95, -0.25)
else:
    car(1.95, -0.25)   # 照片：車停在 1F 車庫內、車頭朝外

# ---------------------------------------------------------------- 鄰房幽靈量體（不畫細節）
box("鄰房左", -W - 0.25, -0.5, 0, -0.25, D, ZR + 0.9, ghost)
box("鄰房右", W + 0.25, -0.5, 0, 2 * W + 0.25, D, ZR + 0.9 + 3.0, ghost)

# 地面
bpy.ops.mesh.primitive_plane_add(size=120, location=(W / 2, D / 2, 0))
g = bpy.context.active_object
for c in g.users_collection: c.objects.unlink(g)
link(g); g.name = "地面"; g.data.materials.append(M_ground())

# ---------------------------------------------------------------- world / lights
world = bpy.data.worlds.new("World"); scn.world = world; world.use_nodes = True
wn = world.node_tree; bg = wn.nodes.get("Background")
hdri_dir = r"D:\AI\home_render\hdri"
hdri = None
if os.path.isdir(hdri_dir):
    for f in sorted(os.listdir(hdri_dir)):
        if f.lower().endswith((".exr", ".hdr")) and (("night" in f.lower()) == NIGHT):
            hdri = os.path.join(hdri_dir, f); break
if hdri:
    env = wn.nodes.new("ShaderNodeTexEnvironment"); env.image = bpy.data.images.load(hdri)
    wn.links.new(env.outputs[0], bg.inputs[0]); bg.inputs[1].default_value = 0.08 if NIGHT else 1.0
else:
    sky = wn.nodes.new("ShaderNodeTexSky")
    for st in ("MULTIPLE_SCATTERING", "NISHITA"):
        try:
            sky.sky_type = st; break
        except Exception:
            pass
    if hasattr(sky, "sun_disc"): sky.sun_disc = False   # 太陽由 Sun 燈負責
    for attr, v in (("sun_elevation", math.radians(-6 if NIGHT else 38)), ("sun_rotation", math.radians(215)),
                    ("altitude", 300.0), ("air_density", 1.0), ("dust_density", 1.6), ("aerosol_density", 1.6)):
        if hasattr(sky, attr): setattr(sky, attr, v)
    wn.links.new(sky.outputs[0], bg.inputs[0]); bg.inputs[1].default_value = 0.004 if NIGHT else 0.12

sun = bpy.data.lights.new("Sun", "SUN")
sun.energy = 0.25 if NIGHT else 4.2; sun.angle = math.radians(0.6)
sun.color = (0.6, 0.7, 1.0) if NIGHT else (1.0, 0.95, 0.88)
so = bpy.data.objects.new("Sun", sun); scn.collection.objects.link(so)
so.rotation_euler = (math.radians(52), 0, math.radians(215))
if NIGHT:
    for i, (x, y, z) in enumerate([(W / 2, -1.5, 2.9), (W / 2, -0.8, Z3 - 0.1), (W / 2, 1.0, ZR + 0.6)]):
        L = bpy.data.lights.new(f"暖光{i}", "AREA"); L.energy = 120 if i else 220; L.color = (1.0, 0.72, 0.45)
        L.size = 1.5; lo = bpy.data.objects.new(L.name, L); scn.collection.objects.link(lo)
        lo.location = (x, y, z); lo.rotation_euler = (math.radians(180), 0, 0)
    # 天光補一點藍
    rim = bpy.data.lights.new("藍色輪廓光", "AREA"); rim.energy = 400; rim.size = 8; rim.color = (0.35, 0.6, 1.0)
    ro = bpy.data.objects.new("rim", rim); scn.collection.objects.link(ro)
    ro.location = (W + 12, D + 10, 22); ro.rotation_euler = (math.radians(-45), math.radians(35), 0)

# ---------------------------------------------------------------- camera
cam = bpy.data.cameras.new("Cam"); cam.lens = 30; cam.sensor_width = 36
co = bpy.data.objects.new("Cam", cam); scn.collection.objects.link(co); scn.camera = co
target = bpy.data.objects.new("Target", None); scn.collection.objects.link(target)
target.location = (W / 2, D * 0.30, ZR * 0.58)
tr = co.constraints.new("TRACK_TO"); tr.target = target; tr.track_axis = "TRACK_NEGATIVE_Z"; tr.up_axis = "UP_Y"
cam.dof.use_dof = True; cam.dof.focus_object = target; cam.dof.aperture_fstop = 11.0

if A.variant == "turntable":
    pivot = bpy.data.objects.new("Pivot", None); scn.collection.objects.link(pivot)
    pivot.location = target.location
    co.parent = pivot; co.location = (-15.0, -19.0, 15.0)
    scn.frame_start, scn.frame_end = 1, A.frames
    pivot.rotation_euler = (0, 0, 0); pivot.keyframe_insert("rotation_euler", frame=1)
    pivot.rotation_euler = (0, 0, 2 * math.pi); pivot.keyframe_insert("rotation_euler", frame=A.frames + 1)
    fc = pivot.animation_data.action.fcurves if hasattr(pivot.animation_data.action, "fcurves") else []
    for f in fc:
        for k in f.keyframe_points: k.interpolation = "LINEAR"
    try:  # Blender 5 layered actions
        for layer in pivot.animation_data.action.layers:
            for strip in layer.strips:
                for cb in strip.channelbags:
                    for f in cb.fcurves:
                        for k in f.keyframe_points: k.interpolation = "LINEAR"
    except Exception:
        pass
elif A.cam == "car":
    co.location = (W / 2 - 4.8, -7.8, 1.9); target.location = (1.95, 1.2, 0.8); cam.dof.use_dof = False
else:
    co.location = (W / 2 - 14.0, -17.5, 20.5)

# ---------------------------------------------------------------- render settings
R = scn.render
R.engine = "CYCLES"
res = {"test": (960, 600), "1080": (1920, 1080), "web": (2000, 1250), "4k": (3840, 2400)}[A.res]
if A.variant == "turntable" and A.res == "4k": res = (3840, 2160)
R.resolution_x, R.resolution_y = res; R.resolution_percentage = 100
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
scn.view_settings.exposure = 0.3 if NIGHT else 0.0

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
    tag = "" if A.res in ("web", "4k") else f"_{A.res}"
    R.image_settings.file_format = "JPEG"; R.image_settings.quality = 94
    R.filepath = os.path.join(A.out, f"{name}{tag}_{res[0]}.jpg")
    bpy.ops.render.render(write_still=True)
    if A.res == "4k":  # 另存網頁版 2000×1250
        im = bpy.data.images.load(R.filepath); im.scale(2000, 1250)
        im.filepath_raw = os.path.join(A.out, f"{name}.jpg"); im.file_format = "JPEG"; im.save()
print(f"[house] DONE {time.time() - t0:.1f}s -> {R.filepath}")

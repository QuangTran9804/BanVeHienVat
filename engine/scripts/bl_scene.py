"""Place the object, 5 camera frames and the ruler in the setcam template. args: obj workdir out.blend brightness line_thickness
Sizes follow the approved 4859 setup (ortho 190, ruler 50 mm) scaled to the object."""
import bpy, json, math, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hv_math import *
from mathutils import Matrix, Euler

obj, W, OUT, BRIGHT, LINE = args(); BRIGHT, LINE = float(BRIGHT), float(LINE); sc = bpy.context.scene; cam = bpy.data.objects["Camera"]; ruler = bpy.data.objects["ruler"]; ob = import_obj(obj)
for m in ob.data.materials:                      # same shader values as the setcam object
    b = next(n for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"); b.inputs["Roughness"].default_value = 1; b.inputs["IOR"].default_value = 1; b.inputs["Specular IOR Level"].default_value = 0; b.inputs["Metallic"].default_value = 0
E = np.array(json.load(open(os.path.join(W, "analysis.json")))["E"]); pose = json.load(open(os.path.join(W, "pose.json"))); F, N = pose_matrices(E, pose); v = coords(ob)


def place(M):
    q = v @ M.T; mn, mx = q.min(0), q.max(0); T = np.eye(4); T[:3, :3] = M; T[:3, 3] = -(mn + mx) / 2; return q - (mn + mx) / 2, (mx - mn) / 2, Matrix(T.tolist())


pf, (fx, fy, fz), TF = place(F); pn, (nx, ny, nz), TN = place(N); H = math.pi / 2; isoR = Euler((1.01648, 0, 2.29127)); m = np.array(isoR.to_matrix()); right, up, back = m[:, 0], m[:, 1], m[:, 2]
top = 2 * max(fz, fx, fy * .5); L = max([x for x in (5, 10, 20, 30, 50, 100, 150, 200, 300, 500, 1000) if x <= .6 * 2 * max(fz, fx)] or [5])
S = 0.0; need = max(2 * max(fz, fx) / .5273 / .93, 1.0)
while True:                                      # smallest round ortho scale where every view and its ruler fit
    e = 10 ** (math.floor(math.log10(need)) - 1); S = math.ceil(need / e - 1e-9) * e; g = S / 190; T, gap = .475 * g, 6.3 * g
    ends = np.array([[a * L / 2, ny + gap + T, -nz + T] for a in (-1, 1)]); al = np.vstack([pn, ends]); sx, sy = al @ right, al @ up
    if 2 * (max(fy, fx) + gap + 2 * T) <= .94 * S and np.ptp(sx) <= .95 * S and np.ptp(sy) <= .93 * S * .5273 and L <= .9 * S * .5273: break
    need = S * 1.0001 + e * .01
aim = right * (sx.min() + sx.max()) / 2 + up * (sy.min() + sy.max()) / 2; dist = 300 * g; D = 150 * g; ry, rx = fy + gap + T, fx + gap + T
cam.data.ortho_scale = S; cam.data.clip_start = .1 * g; cam.data.clip_end = max(1000, 1000 * g)
# Even light: uniform world + one soft sun that turns with the camera, so all views get the same light.
# The setcam HDRI lit a grey test body from 127 to 177 depending on the view; this gives about 155 everywhere.
AMBIENT, KEY = .8 * BRIGHT, 2.0 * BRIGHT
for ls in sc.view_layers[0].freestyle_settings.linesets: ls.linestyle.thickness = LINE
nt = sc.world.node_tree; bg = nt.nodes.new("ShaderNodeBackground"); bg.inputs[0].default_value = (1, 1, 1, 1); bg.inputs[1].default_value = AMBIENT; nt.links.new(bg.outputs[0], nt.nodes["World Output"].inputs[0])
sun = bpy.data.objects.new("key", bpy.data.lights.new("key", "SUN")); sc.collection.objects.link(sun); sun.data.energy = KEY; sun.data.angle = math.radians(40); from_top_left = Euler((math.radians(-35), math.radians(-30), 0)).to_matrix()
for o in (cam, ruler, ob): o.animation_data_clear(); o.rotation_mode = "XYZ"
ruler.scale = (L / 2, T, T)
keys = {1: ((dist, 0, 0), (H, 0, H), (D, ry, 0), (0, H, 0)),
        # setcam roll: front face at the bottom of the top view; 'flip' turns it 180 so the profile of a bowl stands upright
        2: ((0, 0, dist), (0, 0, -H), (0, -ry, D), (0, 0, 0)) if pose.get("top") == "flip" else ((0, 0, dist), (0, 0, H), (0, ry, D), (0, 0, 0)),
        3: ((0, dist, 0), (H, 0, math.pi), (-rx, D, 0), (0, H, 0)),
        4: ((-dist, 0, 0), (H, 0, -H), (-D, -ry, 0), (0, H, 0)),
        5: (tuple(aim + back * dist), tuple(isoR), (0, ny + gap + T, -nz + T), (0, 0, 0))}
for f, (cl, cr, rl, rr) in keys.items():
    cam.location, cam.rotation_euler, ruler.location, ruler.rotation_euler = cl, cr, rl, rr; ob.matrix_world = TF if f < 5 else TN
    sun.rotation_euler = (Euler(cr).to_matrix() @ from_top_left).to_euler(); sun.keyframe_insert("rotation_euler", frame=f)
    for o in (cam, ruler, ob): o.keyframe_insert("location", frame=f); o.keyframe_insert("rotation_euler", frame=f)

RX, RY = 8192, 4320; px = {}; c0 = np.zeros(3)
views = dict(f=(pf, 1), t=(pf, 2), s=(pf, 3), b=(pf, 4), iso=(pn, 5))
for k, (p, f) in views.items():
    q = np.array(Euler(keys[f][1]).to_matrix()); r, u = q[:, 0], q[:, 1]; cl = np.array(keys[f][0]); X = RX / 2 + (p - cl) @ r * RX / S; Y = RY / 2 - (p - cl) @ u * RX / S; px[k] = [float(X.min()), float(Y.min()), float(X.max()), float(Y.max())]
    if k == "iso":                               # clip outline: 24 supporting lines pushed out 40 px, leaves the ruler outside
        th = np.arange(24) * 2 * math.pi / 24; n = np.c_[np.cos(th), np.sin(th)]; sup = np.array([(X * a + Y * b).max() for a, b in n]) + 40; poly = [np.linalg.solve(np.array([n[i], n[(i + 1) % 24]]), [sup[i], sup[(i + 1) % 24]]).tolist() for i in range(24)]
        re_ = np.array([[RX / 2 + (e - cl) @ r * RX / S, RY / 2 - (e - cl) @ u * RX / S] for e in np.linspace(ends[0], ends[1], 40)]); gapmin = min(float((n @ q_ - sup).max()) for q_ in re_)
        if gapmin < 1.5 * T * RX / S: raise RuntimeError(f"Thuoc nam trong vung cat cua anh iso ({gapmin:.0f} px)")
json.dump(dict(W_cm=round(2 * fy / 10, 4), H_cm=round(2 * fz / 10, 4), D_cm=round(2 * fx / 10, 4), ortho=S, ruler_mm=L, line=LINE, cm_px=S / 10 / RX, px={k: px[k] for k in "ftsb"}, iso_px=px["iso"], iso_poly=poly), open(os.path.join(W, "scene.json"), "w"), indent=1)
sc.frame_start, sc.frame_end = 1, 5; sc.frame_set(1); bpy.ops.wm.save_as_mainfile(filepath=OUT, relative_remap=True)

"""Find the object's own axes and draw the candidate faces. args: obj workdir photo|-"""
import bpy, bmesh, json, math, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hv_math import *
from mathutils import Matrix, Vector

obj, W, photo = args(); bpy.ops.wm.read_factory_settings(use_empty=True); o = import_obj(obj); me = o.data; v = coords(o); n = len(v)
nn = np.empty(n * 3); me.vertices.foreach_get("normal", nn); nn = nn.reshape(-1, 3); s = slice(None, None, max(1, n // 60000)); P, Nr = v[s], nn[s]; c = (P.min(0) + P.max(0)) / 2; P = P - c; R = math.sqrt((P ** 2).sum(1).mean()); h = R / 40

# surface of revolution? every normal meets the axis (robust linear line-complex fit)
M = np.c_[np.cross(P, Nr), Nr * R]; w = np.ones(len(P))
for _ in range(40):
    G = (M * w[:, None]).T @ M; Q = G[:3, :3] - G[:3, 3:] @ np.linalg.solve(G[3:, 3:], G[3:, :3]); a = np.linalg.eigh(Q)[1][:, 0]; m = -np.linalg.solve(G[3:, 3:], G[3:, :3] @ a); r = M @ np.r_[a, m]; k = 1.4826 * np.median(abs(r)) + 1e-9; w = 1 / (1 + (r / (1.5 * k)) ** 2) ** 2
res = k / R

# minimum-volume box on the convex hull
bm = bmesh.new(); d = bpy.data.meshes.new("h"); d.from_pydata(P.tolist(), [], []); bm.from_mesh(d); hull = bmesh.ops.convex_hull(bm, input=bm.verts)
H = np.array([x.co for x in {q for g in hull["geom"] if isinstance(g, bmesh.types.BMFace) for q in g.verts}]); B = np.linalg.eigh(np.cov(P.T))[1].T; vol = lambda B: np.prod(np.ptp(H @ B.T, axis=0)); best = vol(B); step = 25.0; rng = np.random.default_rng(0)
for i in range(6000):
    q = rng.normal(size=3); C = B @ rot(q, step * abs(rng.normal())); z = vol(C)
    if z < best: B, best = C, z
    if i % 400 == 399: step *= .6
area = [silhouette_area(P, b, h) for b in B]; order = np.argsort(area)[::-1]; B = B[order]; rotational = False

# a flat plate also satisfies the normal test, so the outline seen along the axis must be round as well
p1 = np.cross(a, [1, 0, 0] if abs(a[0]) < .9 else [0, 1, 0]); p1 /= np.linalg.norm(p1); p2 = np.cross(a, p1); wd = [np.ptp(H @ (np.cos(t) * p1 + np.sin(t) * p2)) for t in np.linspace(0, np.pi, 36, endpoint=False)]
if res < .08 and min(wd) > .88 * max(wd):        # trust the fitted axis over the box
    j = int(np.argmax(abs(B @ a)))
    if abs(B[j] @ a) > .94:
        rotational = True; a = a * np.sign(B[j] @ a); oth = [b - a * (b @ a) for b in np.delete(B, j, 0)]; x = oth[0] / np.linalg.norm(oth[0]); y = np.cross(a, x)
        B = np.array([a, x, y]) if j == 0 else np.array([y, a, x])       # flat body: axis = face 0; tall body: axis = 'up' of face 0
if not rotational:
    # long direction inside face 0 from the filled silhouette: a tapered axe would otherwise align to one slanted edge
    e0 = B[0]; x, y = B[1], np.cross(B[0], B[1]); ij = np.unique(np.floor(np.c_[P @ x, P @ y] / h).astype(int), axis=0) * h; ev, V = np.linalg.eigh(np.cov(ij.T))
    e1 = (V[0, 1] * x + V[1, 1] * y) if ev[1] > 1.15 * ev[0] else (x if np.ptp(P @ x) >= np.ptp(P @ y) else y); B = np.array([e0, e1, np.cross(e0, e1)])
if np.linalg.det(B) < 0: B[2] = -B[2]
area = [silhouette_area(P, b, h) for b in B]; ext = np.ptp(v @ B.T, axis=0)
# shape facts for the suggested pose
PC = P - np.array([(P @ b).max() + (P @ b).min() for b in B]) / 2 @ B; T3 = PC @ B.T; hw = np.ptp(T3, axis=0) / 2; rec = {}
for k in range(3):                               # how deep the middle of each face lies: large = mouth of a vessel or a hole in the wall
    i, j = [x for x in range(3) if x != k]; mid = (abs(T3[:, i]) < .35 * hw[i]) & (abs(T3[:, j]) < .35 * hw[j]); t = T3[:, k]
    for sg, nm in ((1, "+"), (-1, "-")): rec[f"{nm}{k}"] = round(float((hw[k] - (sg * t[mid]).max()) / (2 * hw[k])) if mid.any() else 1.0, 3)
rim = lambda n: (lambda k, sg: float(np.percentile(np.hypot(*(np.delete(T3, k, 1)[sg * T3[:, k] > .85 * hw[k]]).T), 95)))(int(n[1]), 1 if n[0] == "+" else -1)      # a foot ring is hollow too, but narrower than an open mouth
mouth = max(rec, key=lambda n: rec[n] * rim(n)); mv = (1 if mouth[0] == "+" else -1) * B[int(mouth[1])]; best = (9, "+0", 0)
for f in rec:                                    # standing, mouth up, the most complete wall in front
    if f[1] == mouth[1]: continue
    for r in (0, 90, 180, 270):
        if pose_matrices(B, dict(face=f, roll=r, iso="stand"))[0][2] @ mv > .9 and rec[f] < best[0] - .02: best = (rec[f], f, r)
rad = np.hypot(T3[:, 1], T3[:, 2]); t = T3[:, 0]; sl = [np.percentile(rad[q], 95) if (q := (t >= a) & (t <= a + hw[0] / 10)).sum() > 5 else 0 for a in np.linspace(-hw[0], .9 * hw[0], 20)]; cap = "+0" if np.argmax(sl) >= 10 else "-0"
end = [np.ptp(T3[q, 0]) if (q := s * T3[:, 1] > .85 * hw[1]).any() else 9e9 for s in (1, -1)]; edge = 180 if end[0] < end[1] else 0      # the thinner end is the cutting edge, it goes down
json.dump(dict(recess=rec, suggest=dict(vessel=[best[1], best[2]], cap=[cap, 0], edge=["+0", edge], flat=["+0", 0]), E=B.tolist(), rotational=bool(rotational), rot_residual=round(float(res), 4), box_mm=[round(float(x), 1) for x in ext], area_cm2=[round(x / 100, 1) for x in area], ratio=round(area[0] / max(area[1:]), 2)), open(os.path.join(W, "analysis.json"), "w"))

# light copy for the 3D view in the app: triangles in the object's own axes, one texture per material, and the outermost points of the full mesh for exact sizes
V3 = v @ B.T; V3 -= (V3.max(0) + V3.min(0)) / 2; m = o.modifiers.new("d", "DECIMATE"); m.ratio = min(1.0, 60000 / max(1, len(me.polygons))); eo = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); me2 = eo.to_mesh(); me2.calc_loop_triangles(); T = len(me2.loop_triangles)
gi = lambda k, w: (lambda a: (me2.loop_triangles.foreach_get(k, a), a)[1])(np.empty(T * w, np.int32)); tv, tl, tm = gi("vertices", 3).reshape(-1, 3), gi("loops", 3).reshape(-1, 3), gi("material_index", 1); od = np.argsort(tm, kind="stable")
q = np.empty(len(me2.vertices) * 3); me2.vertices.foreach_get("co", q); q = q.reshape(-1, 3) @ B.T; q -= ((v @ B.T).max(0) + (v @ B.T).min(0)) / 2; uv = np.zeros(len(me2.loops) * 2)
if me2.uv_layers.active: me2.uv_layers.active.data.foreach_get("uv", uv)
uv = uv.reshape(-1, 2); u0, u1 = uv.min(0), np.maximum(uv.max(0), uv.min(0) + 1e-6); K = float(max(abs(q).max(), abs(V3).max())); buf = np.empty(T * 3, dtype=[("p", "<i2", 3), ("u", "<u2", 2)]); buf["p"] = np.round(q[tv[od].ravel()] / K * 32767); buf["u"] = np.round((uv[tl[od].ravel()] - u0) / (u1 - u0) * 65535)


def outer(p):                                    # convex hull points: enough for the exact size in any pose
    bm = bmesh.new(); d = bpy.data.meshes.new("h"); d.from_pydata(p.tolist(), [], []); bm.from_mesh(d); g = bmesh.ops.convex_hull(bm, input=bm.verts); r = np.array([x.co[:] for x in {y for f in g["geom"] if isinstance(f, bmesh.types.BMFace) for y in f.verts}]); bm.free(); bpy.data.meshes.remove(d); return r


pts = outer(np.vstack([outer(x) for x in np.array_split(V3, max(1, n // 60000))]))
grp = []
for k in sorted(set(tm.tolist())):
    mt = o.data.materials[k] if k < len(o.data.materials) else None; im = next((x.image for x in (mt.node_tree.nodes if mt and mt.node_tree else ()) if x.bl_idname == "ShaderNodeTexImage" and x.image), None); tx = ""
    if im:
        tx = f"view_{k}.jpg"; ic = im.copy(); w0, h0 = ic.size; z = min(1, 2048 / max(w0, h0)); ic.scale(max(1, int(w0 * z)), max(1, int(h0 * z))); ic.file_format = "JPEG"; ic.save(filepath=os.path.join(W, tx), quality=88); bpy.data.images.remove(ic)
    grp.append(dict(n=int((tm == k).sum()) * 3, tex=tx, col=[round(float(x), 3) for x in (mt.diffuse_color[:3] if mt else (.7, .7, .7))]))
eo.to_mesh_clear(); o.modifiers.remove(m); buf.tofile(os.path.join(W, "view.bin")); json.dump(dict(k=K, uv=[*map(float, u0), *map(float, u1 - u0)], groups=grp, pts=np.round(pts, 4).ravel().tolist()), open(os.path.join(W, "view.json"), "w"))

# sheet: six faces of the box, then face 0 at roll 45..315 for round objects
sc = bpy.context.scene; sc.render.engine = "BLENDER_WORKBENCH"; sc.display.shading.light = "FLAT"; sc.display.shading.color_type = "TEXTURE"; sc.display.shading.show_cavity = True; sc.view_settings.view_transform = "Standard"; sc.render.film_transparent = True
sc.render.resolution_x = sc.render.resolution_y = 420; sc.render.use_stamp = True; sc.render.use_stamp_note = True; sc.render.stamp_font_size = 18; sc.render.stamp_background = (0, 0, 0, 1)
for x in ("date", "time", "render_time", "frame", "scene", "camera", "filename"): setattr(sc.render, "use_stamp_" + x, False)
cam = bpy.data.objects.new("c", bpy.data.cameras.new("c")); sc.collection.objects.link(cam); sc.camera = cam; cam.data.type = "ORTHO"; D = float(np.linalg.norm(np.ptp(v, axis=0))); cam.data.ortho_scale = max(ext) * 1.12; cam.data.clip_end = 10 * D; cam.location = (3 * D, 0, 0); cam.rotation_euler = (math.pi / 2, 0, math.pi / 2)
cc = (v.min(0) + v.max(0)) / 2; files = []


def shot(face, roll):
    F, _ = pose_matrices(B, dict(face=face, roll=roll, iso="stand")); T = np.eye(4); T[:3, :3] = F; T[:3, 3] = -F @ cc; o.matrix_world = Matrix(T.tolist()); sc.render.stamp_note_text = f"face {face} roll {roll}"
    f = os.path.join(W, f"face_{len(files)}.png"); sc.render.filepath = f; bpy.ops.render.render(write_still=True); files.append(f)
    sc.render.use_stamp = False; sc.render.resolution_percentage = 150; sc.render.filepath = os.path.join(W, "clean_" + face.replace("+", "p").replace("-", "m") + ".png"); bpy.ops.render.render(write_still=True); sc.render.use_stamp = True; sc.render.resolution_percentage = 100


for f in ("+0", "-0", "+1", "-1", "+2", "-2"): shot(f, 0)
if rotational and abs(B[0] @ a) > .9:
    # for a flat round body the roll decides which profile shows in the top view (t): show the profile for each roll
    for r in range(0, 360, 45):
        F, _ = pose_matrices(B, dict(face="+0", roll=r, iso="stand")); q = np.array([[0, 0, 1], [0, -1, 0], [1, 0, 0]], float) @ F; T = np.eye(4); T[:3, :3] = q; T[:3, 3] = -q @ cc; o.matrix_world = Matrix(T.tolist()); sc.render.stamp_note_text = f"t view: face +0 roll {r}"
        g = os.path.join(W, f"face_{len(files)}.png"); sc.render.filepath = g; bpy.ops.render.render(write_still=True); files.append(g)
if photo != "-": files.append(photo)
sys.argv = ["", "--", os.path.join(W, "faces.png"), "5"] + files; exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "bl_sheet.py"), encoding="utf-8").read())

"""Compare rendered silhouettes and ruler with the model. args: scene.json prefix out.json"""
import bpy, json, sys
import numpy as np
sj, pre, out = sys.argv[sys.argv.index("--") + 1:]; s = json.load(open(sj)); R = {}
for k in [v + e for v in ("f", "t", "s", "b", "iso") for e in ("", "_l")]:
    i = bpy.data.images.load(f"{pre}{k}.png"); W, H = i.size; a = np.empty(W * H * 4, np.float32); i.pixels.foreach_get(a); al = a.reshape(H, W, 4)[::-1, :, 3] > .5; bpy.data.images.remove(i)
    r = dict(size=[W, H], border=bool(al[0].any() or al[-1].any() or al[:, 0].any() or al[:, -1].any())); r["ok"] = [W, H] == [8192, 4320] and not r["border"] and bool(al.any())
    if k in s["px"]:
        x0, y0, x1, y1 = s["px"][k]; c = np.where(al[:, :int(x1) + 40].any(0))[0]; y = np.where(al[:, :int(x1) + 40].any(1))[0]; r["object_err_px"] = round(max(abs(c[0] - x0), abs(c[-1] - x1), abs(y[0] - y0), abs(y[-1] - y1)), 1)
        rl = np.where(al[:, int(x1) + 40:].any(1))[0]; r["ruler_mm"] = round((rl[-1] - rl[0] + 1) * s["cm_px"] * 10, 2) if len(rl) else 0; r["ok"] = r["ok"] and r["object_err_px"] < 6 + max(0, s.get("line", 5) - 5) and abs(r["ruler_mm"] - s["ruler_mm"]) < .01 * s["ruler_mm"]
    if not k.endswith("_l"):                       # brightness of the object itself, 0-255
        y = a.reshape(H, W, 4)[::-1][::8, ::8]; y = y[:, :int((s["px"].get(k) or s["iso_px"])[2]) // 8]; y = (y[y[..., 3] > .9][:, :3] @ [.2126, .7152, .0722]) * 255; r["light"] = round(float(y.mean())); r["light_max"] = round(float(np.percentile(y, 99.5)))
    R[k] = {a: (bool(b) if isinstance(b, np.bool_) else float(b) if isinstance(b, np.floating) else b) for a, b in r.items()}
json.dump(R, open(out, "w"), indent=1)

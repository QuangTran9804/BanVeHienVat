"""Shared by the bl_*.py scripts (runs inside Blender)."""
import bpy, os, sys
import numpy as np


def args(): return sys.argv[sys.argv.index("--") + 1:]


def import_obj(path):
    before = set(bpy.data.objects); bpy.ops.wm.obj_import(filepath=path)
    new = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    if not new: raise RuntimeError("OBJ khong co mesh")
    if len(new) > 1:
        bpy.ops.object.select_all(action="DESELECT")
        for o in new: o.select_set(True)
        bpy.context.view_layer.objects.active = new[0]; bpy.ops.object.join(); new = [bpy.context.view_layer.objects.active]
    for m in new[0].data.materials:
        for n in m.node_tree.nodes if m and m.node_tree else ():
            if n.bl_idname == "ShaderNodeTexImage" and (n.image is None or not os.path.exists(bpy.path.abspath(n.image.filepath))): raise RuntimeError("Thieu file texture: " + (n.image.filepath if n.image else m.name))
    return new[0]


def coords(o):
    v = np.empty(len(o.data.vertices) * 3); o.data.vertices.foreach_get("co", v); return v.reshape(-1, 3)


def rot(axis, deg):
    k = np.asarray(axis, float); k = k / np.linalg.norm(k); K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]]); t = np.radians(deg)
    return np.eye(3) + np.sin(t) * K + (1 - np.cos(t)) * K @ K


def pose_matrices(E, pose):
    """E rows: e0 = normal of the largest face, e1 = long direction inside it, e2 = the third.
    Returns (F, N): object -> world for frames 1-4 (chosen face to +X, 'up' to +Z) and for the iso frame."""
    sgn, ax = (1 if pose["face"][0] != "-" else -1), int(pose["face"][-1]); n = sgn * E[ax]; up = E[1] if ax != 1 else E[2] if pose.get("up2") else E[0]
    F = np.array([n, np.cross(up, n), up])
    F = rot((1, 0, 0), -pose.get("roll", 0)) @ rot((0, 1, 0), pose.get("pitch", 0)) @ rot((0, 0, 1), pose.get("yaw", 0)) @ F  # roll > 0 turns the front image clockwise
    lay = np.array([[0, 0, 1], [0, -1, 0], [1, 0, 0]], float)  # front normal -> up, front 'up' -> towards the viewer
    N = rot((0, 0, 1), pose.get("iso_yaw", 0)) @ (lay @ F if pose["iso"] == "lay" else F); return F, N


def silhouette_area(P, n, h):
    x = np.cross(n, [1, 0, 0] if abs(n[0]) < .9 else [0, 1, 0]); x /= np.linalg.norm(x); y = np.cross(n, x)
    return len(np.unique(np.floor(np.c_[P @ x, P @ y] / h).astype(int), axis=0)) * h * h

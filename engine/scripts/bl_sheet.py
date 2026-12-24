"""Contact sheet on light grey. args: out.png columns img1 img2 ..."""
import bpy, sys
import numpy as np
_a = sys.argv[sys.argv.index("--") + 1:]; _out, _cols, _files = _a[0], int(_a[1]), _a[2:]; _t = []
for _f in _files:
    _i = bpy.data.images.load(_f); _w, _h = _i.size
    if not _t: _cw = 420 if _w <= 700 and _cols > 3 else 900; _ch = round(_cw * _h / _w)
    _q = min(_cw / _w, _ch / _h); _nw, _nh = max(1, round(_w * _q)), max(1, round(_h * _q)); _i.scale(_nw, _nh); _p = np.array(_i.pixels[:], dtype=np.float32).reshape(_nh, _nw, 4)
    _c = np.full((_ch + 6, _cw + 6, 3), .35, np.float32); _c[3:-3, 3:-3] = .82; _y, _x = 3 + (_ch - _nh) // 2, 3 + (_cw - _nw) // 2; _al = _p[..., 3:]
    _c[_y:_y + _nh, _x:_x + _nw] = _p[..., :3] * _al + .82 * (1 - _al); _t.append(_c)
while len(_t) % _cols: _t.append(np.full_like(_t[0], .82))
_full = np.concatenate([np.concatenate(_t[_k:_k + _cols], 1) for _k in range(0, len(_t), _cols)][::-1], 0); _o = np.ones(_full.shape[:2] + (4,), np.float32); _o[..., :3] = _full
_J = bpy.data.images.new("sheet", _o.shape[1], _o.shape[0]); _J.pixels = _o.ravel(); _J.filepath_raw = _out; _J.file_format = "PNG"; _J.save()

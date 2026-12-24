"""OBJ + catalogue -> 10 PNG + 2 DWG + 2 PDF per artifact.
Run with Blender's bundled Python (standard library only). See SKILL.md for the workflow.
The *_one functions do the work for one artifact; the command line below and the Windows app both call them.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, tempfile, time, zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), "assets")
SKIP = {"dwg", "pdf", "cad"}
RES = (8192, 4320)
VIEWS = ("f", "t", "s", "b", "iso")
SHEETS = ("", "_l")          # <ma>.dwg/.pdf with the photos, <ma>_l.dwg/.pdf with the Freestyle lines
IMAGES = [v + e for v in VIEWS for e in ("", "_l")]     # each view and its Freestyle lines
QUIET = 0x08004000 if os.name == "nt" else 0            # no console window, below normal priority

# title block texts: key -> (handle in khung_ten.dwg, approved text). An option only touches the drawing when it differs.
FRAME = dict(project=("4D9", "DI CHỈ MÁN BẠC"), item=("4DE", "SỐ HÓA DI VẬT"), place1=("4D1", "BẢO TÀNG NINH BÌNH CƠ SỞ 1"), place2=("4D2", "PHƯỜNG HOA LƯ, TỈNH NINH BÌNH"), investor=(None, ""),
             title1=("488", "BẢN VẼ SỐ HÓA HIỆN VẬT"), title2=("489", "DI CHỈ KHẢO CỔ HỌC MÁN BẠC"), director=("4D8", "Phùng Thị Huê"), lead=("4D5", "Ngô Ngọc Hiển"), maker=("4D6", "Nguyễn Minh Hiền"), quality=("4D7", "Ngô Ngọc Hiển"))


class HVError(Exception): pass


# ---------- tools ----------
def find_tool(env, patterns, name):
    if os.environ.get(env): return os.environ[env]
    for p in patterns:
        hit = sorted(glob.glob(p))
        if hit: return hit[-1]
    raise HVError(f"Không tìm thấy {name} trên máy (có thể đặt biến môi trường {env})")


def blender():
    return find_tool("HV_BLENDER", [r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe", r"C:\Program Files\Blender Foundation\Blender *\blender.exe"], "Blender")


def accore(): return find_tool("HV_ACCORE", [r"C:\Program Files\Autodesk\AutoCAD 20*\accoreconsole.exe"], "AutoCAD")


def run_blender(blend, script, args, log, timeout=600):
    cmd = [blender(), "-b"] + ([blend] if blend else ["--factory-startup"]) + ["--python-exit-code", "1", "--python", os.path.join(HERE, script), "--"] + [str(a) for a in args]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, creationflags=QUIET)
    with open(log, "w", encoding="utf-8") as f: f.write(r.stdout + "\n--stderr--\n" + r.stderr)
    if r.returncode:
        last = [l for l in r.stderr.splitlines() if re.match(r"\w*(Error|Exception)", l)]
        raise HVError(f"{script} lỗi: {last[-1] if last else 'không rõ'} (chi tiết: {log})")
    return r.stdout


def run_accore(dwg, scr, log):
    with open(log, "wb") as f: subprocess.run([accore(), "/i", dwg, "/s", scr, "/l", "en-US"], cwd=os.path.dirname(dwg), stdout=f, stderr=subprocess.STDOUT, timeout=150, stdin=subprocess.DEVNULL, creationflags=QUIET)
    t = open(log, "rb").read().decode("utf-16-le", "replace"); out = [l for l in t.splitlines() if l.startswith("LOG ")]
    if "; error" in t: raise HVError("AutoCAD báo lỗi, xem " + log)
    return out


def pool(fn, jobs, n):
    with ThreadPoolExecutor(n) as ex: return list(ex.map(fn, jobs))


# ---------- items ----------
def work(root, i):
    d = os.path.join(tempfile.gettempdir(), "hienvat", re.sub(r"\W+", "_", os.path.abspath(root)), i); os.makedirs(d, exist_ok=True); return d


def jload(p):
    with open(p, encoding="utf-8") as f: return json.load(f)


def jsave(p, o):
    with open(p + ".tmp", "w", encoding="utf-8") as f: json.dump(o, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def options(root):
    """<root>/.hienvat/options.json, written by the app: out (result folder), bright, line, frame texts."""
    p = os.path.join(root, ".hienvat", "options.json"); o = dict(out="", bright=1.0, line=5.0, frame={})
    if os.path.exists(p): o.update(jload(p))
    return o


def outroot(root): return os.path.abspath(options(root)["out"] or root)
def imgdir(root, inf): return os.path.join(outroot(root), os.path.basename(inf["folder"]))


def discover(root):
    """One folder per code. Several OBJ in a folder = several pieces of one code: <folder>_1, <folder>_2 ..."""
    out = {}
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d)
        if not os.path.isdir(p) or d.lower() in SKIP or d.startswith("."): continue
        objs = sorted(glob.glob(os.path.join(glob.escape(p), "*.obj")))
        for n, o in enumerate(objs, 1): out[d if len(objs) == 1 else f"{d}_{n}"] = dict(folder=p, obj=o, code=re.sub(r"_\d+$", "", d))
    return out


# ---------- catalogue ----------
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def rows_docx(path):
    z = zipfile.ZipFile(path); rel = {e.get("Id"): e.get("Target") for e in ET.fromstring(z.read("word/_rels/document.xml.rels"))}
    for tr in ET.fromstring(z.read("word/document.xml")).iter(W + "tr"):
        cells = [" ".join(t for t in ("".join(x.text or "" for x in p.iter(W + "t")).strip() for p in tc.iter(W + "p")) if t) for tc in tr.findall(W + "tc")]
        b = next(tr.iter(A + "blip"), None); t = rel.get(b.get(R + "embed")) if b is not None else None
        yield cells, (z.read("word/" + t), os.path.splitext(t)[1]) if t else None


def rows_xlsx(path):
    z = zipfile.ZipFile(path); names = z.namelist()
    ss = ["".join(t.text or "" for t in si.iter(S + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml"))] if "xl/sharedStrings.xml" in names else []
    for sh in sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)):
        for r in ET.fromstring(z.read(sh)).iter(S + "row"):
            cells = {}
            for c in r.findall(S + "c"):
                col = 0
                for ch in re.match(r"[A-Z]+", c.get("r"))[0]: col = col * 26 + ord(ch) - 64
                v = c.find(S + "v"); cells[col - 1] = ss[int(v.text)] if c.get("t") == "s" and v is not None else ("".join(t.text or "" for t in c.iter(S + "t")) if c.get("t") == "inlineStr" else (v.text if v is not None else ""))
            if cells: yield [str(cells.get(k, "")).strip() for k in range(max(cells) + 1)], None


HEAD = dict(name=("TÊN HIỆN VẬT", "TÊN", "LOẠI HÌNH"), inv=("SỐ KIỂM KÊ", "KIỂM KÊ", "KÝ HIỆU", "MÃ"), qty=("SỐ LƯỢNG",), size=("KÍCH THƯỚC",), note=("GHI CHÚ",))


def read_catalog(path):
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".docx", ".xlsx"): raise HVError("File thống kê phải là .docx hoặc .xlsx, hãy lưu lại sang định dạng này")
    cols, items = None, {}
    for cells, img in (rows_docx if ext == ".docx" else rows_xlsx)(path):
        up = [c.upper().strip() for c in cells]
        if cols is None:
            m = {k: next((i for h in hs for i, c in enumerate(up) if h in c), None) for k, hs in HEAD.items()}
            if m["name"] is not None and m["inv"] is not None: cols = m
            continue
        g = lambda k: cells[cols[k]].strip() if cols[k] is not None and cols[k] < len(cells) else ""
        m = re.match(r"\d+", g("inv"))
        if m: items.setdefault(m[0], []).append(dict(name=g("name"), inv=g("inv"), qty=g("qty"), size=g("size"), note=g("note"), img=img))
    if cols is None: raise HVError("Không tìm thấy dòng tiêu đề (TÊN HIỆN VẬT, SỐ KIỂM KÊ) trong file thống kê")
    return items


def catalogs(root): return [p for e in ("*.docx", "*.xlsx") for p in glob.glob(os.path.join(glob.escape(root), e)) if not os.path.basename(p).startswith("~$")]


def find_catalog(root):
    c = catalogs(root)
    if len(c) != 1: raise HVError(f"Cần chỉ rõ file thống kê (--catalog), tìm thấy {len(c)} file: {c}")
    return c[0]


def state_of(root, inf):
    """done | lines (no _l drawing yet) | old (made by the first version of the skill) | new"""
    i, o, d = inf["id"], outroot(root), imgdir(root, inf)
    has = lambda names, sheets=("",): all(os.path.exists(os.path.join(d, f"{i}_{k}.png")) for k in names) and all(os.path.exists(os.path.join(o, x, f"{i}{e}.{x}")) for x in ("dwg", "pdf") for e in sheets)
    return "done" if has(IMAGES, SHEETS) else "lines" if has(IMAGES) else "old" if has(VIEWS) else "new"


def scan(root, cat):
    """cat: result of read_catalog. Returns one info dict per artifact; 'miss' tells why the title block data is not known."""
    res = []
    for i, it in discover(root).items():
        w = work(root, i); hit = cat.get(it["code"], []); inf = dict(id=i, **it)
        if len(hit) == 1:
            h = hit[0]; inf.update({k: h[k] for k in ("name", "inv", "qty", "size", "note")})
            if h["img"]:
                inf["photo"] = os.path.join(w, "photo" + h["img"][1])
                with open(inf["photo"], "wb") as f: f.write(h["img"][0])
        else: inf["miss"] = "Không có trong thống kê" if not hit else f"Trùng {len(hit)} dòng trong thống kê"
        jsave(os.path.join(w, "info.json"), inf); res.append(dict(inf, state=state_of(root, inf)))
    return res


def info(root, i):
    p = os.path.join(work(root, i), "info.json")
    if not os.path.exists(p): raise HVError("Chạy lệnh scan trước")
    return jload(p)


# ---------- analysis, pose, renders ----------
VESSEL = ("nồi", "bát", "bình", "cốc", "âu", "vò", "hũ", "lọ", "chậu", "đĩa", "chén", "ấm", "vại", "lẵng", "gốm chân giò")
EDGE = ("rìu", "đục", "bôn", "lưỡi rìu", "phác vật rìu", "phế vật rìu", "nêm", "mảnh lưỡi rìu")


def suggest(inf, an):
    """Pose proposed from the type name and the shape. A person still has to confirm mouth/base and edge/butt."""
    n = inf.get("name", "").strip().lower(); s = an["suggest"]; is_ = lambda ws: any(n == w or n.startswith(w + " ") for w in ws)
    if is_(VESSEL): kind, iso, why = "vessel", "stand", "Đồ đựng: lấy dáng nhìn ngang, miệng lên trên."
    elif is_(("nấm",)): kind, iso, why = "cap", "lay", "Nấm: lấy mặt mũ làm mặt trước, cuống ở mặt sau."
    elif is_(EDGE): kind, iso, why = "edge", "stand", "Rìu, đục: lấy mặt dẹt lớn nhất, dựng đứng, lưỡi xuống."
    else: kind, iso, why = "flat", "stand", "Lấy mặt có tiết diện lớn nhất, chiều dài dựng đứng."
    return dict(face=s[kind][0], roll=s[kind][1], iso=iso, top="flip" if iso == "lay" else "cam", why=why)


def analyze_one(root, i):
    w = work(root, i); inf = info(root, i); run_blender(None, "bl_analyze.py", [inf["obj"], w, inf.get("photo", "-")], os.path.join(w, "analyze.log")); return jload(os.path.join(w, "analysis.json"))


def pose_one(root, i, face, roll=0, iso="stand", top="cam", yaw=0, pitch=0, iso_yaw=0): jsave(os.path.join(work(root, i), "pose.json"), dict(face=face, roll=roll, pitch=pitch, yaw=yaw, iso=iso, iso_yaw=iso_yaw, top=top))


def scene_one(root, i):
    w = work(root, i); sb = os.path.join(w, "scene.blend"); o = options(root)
    if not os.path.exists(os.path.join(w, "pose.json")): raise HVError(f"{i}: chưa chọn tư thế (lệnh pose)")
    run_blender(os.path.join(ASSETS, "setcam_template.blend"), "bl_scene.py", [info(root, i)["obj"], w, sb, o["bright"], o["line"]], os.path.join(w, "scene.log")); return sb


def draft_one(root, i, sheet=True):
    w = work(root, i); sb = scene_one(root, i); run_blender(sb, "bl_render.py", [os.path.join(w, "draft_"), 20, "f,t,s,b,iso"], os.path.join(w, "draft.log"))
    if sheet: run_blender(None, "bl_sheet.py", [os.path.join(w, "draft.png"), 2] + [os.path.join(w, f"draft_{k}.png") for k in IMAGES], os.path.join(w, "sheet.log"))
    return jload(os.path.join(w, "scene.json"))


def render_one(root, i):
    w = work(root, i); d = imgdir(root, info(root, i)); sb = os.path.join(w, "scene.blend"); pre = os.path.join(w, "final_"); os.makedirs(d, exist_ok=True)
    if not os.path.exists(sb): scene_one(root, i)
    for f in glob.glob(glob.escape(pre) + "*.png"): os.remove(f)
    # three processes keep a 28-thread / single GPU machine busy without exhausting memory
    pool(lambda k: run_blender(sb, "bl_render.py", [pre, 100, k], os.path.join(w, f"render_{k[0]}.log"), 900), ["f,iso", "t,s", "b"], 3)
    for k in IMAGES: shutil.move(pre + k + ".png", os.path.join(d, f"{i}_{k}.png"))


# ---------- drawing ----------
def lisp(s): return "".join(c if ord(c) < 128 else f"\\U+{ord(c):04X}" for c in s).replace('"', "'")
def cm(v): return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " cm"


def layout(s):
    """Positions in the 4859 reference frame (scale 0.35 = q 1), enlarged by q so the object always fits."""
    Wc, Hc, Dc = s["W_cm"], s["H_cm"], s["D_cm"]; need = 0.35 * max(Wc, Hc, Dc) / 2 / 4.6
    e = 10.0 ** (len(str(int(need))) - 2 if need >= 1 else -2 if need >= .1 else -3 if need >= .01 else -4)
    k = -(-round(need / e, 6) // 1) * e; q = k / .35
    iw, ih = (s["iso_px"][2] - s["iso_px"][0]) * s["cm_px"], (s["iso_px"][3] - s["iso_px"][1]) * s["cm_px"]
    return dict(k=float(f"{k:.6g}"), q=q, iso=min(1.3, 14.5 * q / iw, 11.6 * q / ih), c={n: (x * q, y * q) for n, (x, y) in dict(f=(6.6, 22.6), s=(19.2, 22.6), b=(31.0, 22.6), t=(6.6, 9.4), iso=(25.5, 9.0)).items()})


def frame_lines(opt, q, n):
    """Lisp calls for the title block texts that differ from the approved template."""
    o = []
    for k, (h, std) in sorted(FRAME.items(), key=lambda x: x[1][0] is not None):      # the added text copies the project text, so before that one is refitted
        t = " ".join(str(opt["frame"].get(k, std)).replace("\\", "/").split())
        if t == std or (h is None and not t): continue
        if h is None: o.append(f'(addtxt "4D9" "{lisp(t)}" {n(38.99 * q)} {n(24.75 * q)})')
        elif k in ("director", "lead", "maker", "quality"): o.append(f'(setrt "{h}" "{lisp(t) or " "}" {n(40.75 * q)})')
        else: o.append(f'(settxt "{h}" "{lisp(t) or " "}" {n(38.99 * q) if t else "nil"})')
    return o


def ensure_free(root, i, sheets=SHEETS):
    """AutoCAD waits for minutes on a PDF that another program holds open, so look before starting."""
    for e in sheets:
        if os.path.exists(os.path.join(outroot(root), "dwg", i + e + ".dwl")): raise HVError(f"{i}{e}.dwg đang mở trong AutoCAD, hãy đóng lại")
        for x in ("dwg", "pdf"):
            p = os.path.join(outroot(root), x, f"{i}{e}.{x}")
            if os.path.exists(p):
                try: open(p, "r+b").close()
                except PermissionError: raise HVError(f"{i}{e}.{x} đang mở ở chương trình khác, hãy đóng lại")


def draw_one(root, i, e=""):
    """One drawing (DWG + PDF). e: '' = photos, '_l' = Freestyle lines."""
    out = outroot(root); dd, pd = os.path.join(out, "dwg"), os.path.join(out, "pdf"); os.makedirs(dd, exist_ok=True); os.makedirs(pd, exist_ok=True); shutil.copy(os.path.join(ASSETS, "logo_gitviet.png"), dd)
    w = work(root, i); inf = info(root, i); s = jload(os.path.join(w, "scene.json")); L = layout(s); q = L["q"]; u = s["cm_px"]; d = imgdir(root, inf); dwg, pdf = os.path.join(dd, i + e + ".dwg"), os.path.join(pd, i + e + ".pdf")
    ensure_free(root, i, (e,))
    miss = [f"{i}_{k}{e}.png" for k in VIEWS if not os.path.exists(os.path.join(d, f"{i}_{k}{e}.png"))]
    if miss: raise HVError(f"Thiếu ảnh {', '.join(miss)}; chạy render trước")
    if not inf.get("inv") or not inf.get("name"): raise HVError(f"{i}: chưa có ký hiệu hoặc loại hình; bổ sung vào {os.path.join(w, 'info.json')}")
    try: shutil.copy(os.path.join(ASSETS, "khung_ten.dwg"), dwg)
    except PermissionError: raise HVError(f"{i}{e}.dwg đang mở ở chương trình khác, hãy đóng lại")
    rel = os.path.relpath(d, dd); n = lambda v: f"{v:.6f}"; o = []
    dims = " X ".join(cm(v) for v in sorted((s["W_cm"], s["H_cm"], s["D_cm"]), reverse=True)); suffix = i[len(inf["code"]):] if i != os.path.basename(inf["folder"]) else ""
    with open(os.path.join(HERE, "draw_lib.lsp"), encoding="ascii") as f: o.append(f.read())
    o.append(f'(progn (command "_.SCALE" (ssget "_X" \'((410 . "Model"))) "" \'(0.0 0.0 0.0) {n(q)}) (setq mx {n(4.0 * q)}) (princ))')
    for h, t in (("48A", inf["inv"] + suffix), ("48B", inf["name"]), ("48C", dims)): o.append(f'(settxt "{h}" "{lisp(t)}" {n(38.99 * q)})')
    o += frame_lines(options(root), q, n); o.append(f'(settxt "4E8" "sc {L["k"]:g} c\\U+1EE7a 1" nil)')

    def view(k, scale, center_px, clip):
        cx, cy = L["c"][k]; us = u * scale; ox, oy = cx - center_px[0] * us, cy - (RES[1] - center_px[1]) * us
        pts = " ".join(f"'({n(ox + x * us)} {n(oy + (RES[1] - y) * us)} 0.0)" for x, y in clip); f = f"{i}_{k}{e}"
        o.append(f'(putimg "{lisp(os.path.join(d, f + ".png").replace(chr(92), "/"))}" "{f}" "{lisp(os.path.join(rel, f + ".png").replace(chr(92), chr(92) * 2))}" \'({n(ox)} {n(oy)} 0.0) {us:.12f} (list {pts}))')
    for k in ("f", "s", "b", "t"):
        x0, y0, x1, y1 = s["px"][k]; g = 30; view(k, 1, (RES[0] / 2, RES[1] / 2), [(x0 - g, y0 - g), (x1 + g, y1 + g)])
    x0, y0, x1, y1 = s["iso_px"]; view("iso", L["iso"], ((x0 + x1) / 2, (y0 + y1) / 2), s["iso_poly"])
    o.append(f'(mkstyle "ISO-25 sc {L["k"]:g}" {n(q)})')
    W2, H2, D2 = s["W_cm"] / 2, s["H_cm"] / 2, s["D_cm"] / 2; off = 1.667 * q
    for f, k, h, p in (("dv", "f", H2, W2 + off), ("dh", "s", D2, -H2 - off), ("dh", "t", W2, -D2 - off), ("dv", "t", D2, W2 + off)): o.append(f"({f} {n(L['c'][k][0])} {n(L['c'][k][1])} {n(h)} {n(p)} {n(.6 * q)})")
    win = [-.03 * q, -.03 * q, 41.61 * q, 29.43 * q]
    o.append("(setwin " + " ".join(map(n, win)) + ")"); o.append(f'(plotpdf "{lisp(pdf.replace(chr(92), "/"))}" ' + " ".join(map(n, win)) + ")"); o += ["_.QSAVE", "_.QUIT", "_Y", ""]
    scr = os.path.join(w, f"draw{e}.scr"); t0 = time.time()
    with open(scr, "w", encoding="ascii", newline="\r\n") as f: f.write("\n".join(o))
    log = run_accore(dwg, scr, os.path.join(w, f"draw{e}.log"))
    if not os.path.exists(pdf) or os.path.getmtime(pdf) < t0 - 2: raise HVError(f"{i}{e}: không xuất được PDF (file PDF cũ có đang mở không?), xem draw{e}.log")
    if os.path.exists(dwg[:-4] + ".bak"): os.remove(dwg[:-4] + ".bak")
    jsave(os.path.join(w, "layout.json"), L); return f"{i}{e}: khung sc {L['k']:g}, iso x{L['iso']:.2f}, {dims}\n   " + " | ".join(l[4:] for l in log if l.startswith("LOG dim"))


# ---------- checks ----------
def compare(inf, s, iso="stand"):
    """[label, model cm, catalogue cm] for the height and the largest dimension; [] when the catalogue has no numbers."""
    num = lambda x: float(x.replace(",", ".")); size = inf.get("size", ""); r = []; c = re.search(r"(?<![A-Za-zÀ-ỹ])C:\s*(\d+(?:[.,]\d+)?)", size); nums = [num(x) for x in re.findall(r"\d+(?:[.,]\d+)?", size)]; real = (s["W_cm"], s["H_cm"], s["D_cm"])
    if c and num(c[1]): r.append(["Cao", s["D_cm"] if iso == "lay" else s["H_cm"], num(c[1])])
    if nums and max(nums) and not (c and max(nums) == num(c[1])): r.append(["Rộng nhất", max(real), max(nums)])
    elif nums and max(nums) and not c: r.append(["Dài nhất", max(real), max(nums)])
    return r


def check_one(root, i):
    """dict: ok, bad (list), light, real (cm, sorted), cmp, unit (True when the OBJ is probably not in mm)"""
    out = outroot(root); w = work(root, i); inf = info(root, i); s = jload(os.path.join(w, "scene.json")); bad = []
    run_blender(None, "bl_measure.py", [os.path.join(w, "scene.json"), os.path.join(imgdir(root, inf), i + "_"), os.path.join(w, "measure.json")], os.path.join(w, "measure.log")); m = jload(os.path.join(w, "measure.json"))
    bad += [f"ảnh {k}: {v}" for k, v in m.items() if not v["ok"]]; want = sorted([s["H_cm"], s["D_cm"], s["W_cm"], s["D_cm"]])
    for e in SHEETS:                             # work on a copy so that the delivered DWG is not touched; it stays in dwg/ because image paths are relative
        src = os.path.join(out, "dwg", i + e + ".dwg"); c = os.path.join(out, "dwg", f"_check_{i}{e}.dwg"); miss = [os.path.basename(f) for f in (src, os.path.join(out, "pdf", i + e + ".pdf")) if not os.path.exists(f)]
        if miss: bad.append(f"thiếu {', '.join(miss)}"); continue
        shutil.copy(src, c)
        try: log = run_accore(c, os.path.join(HERE, "check.scr"), os.path.join(w, f"check{e}.log"))
        finally:
            for f in (c, c[:-4] + ".bak"):
                if os.path.exists(f): os.remove(f)
        img = [l for l in log if l.startswith("LOG img")]; dm = sorted(float(l.split()[2]) for l in log if l.startswith("LOG dim"))
        if len(img) != 6 or any("found=yes" not in l for l in img) or any(not any(f"{i}_{k}{e}.png" in l for l in img) for k in VIEWS): bad.append(f"liên kết ảnh trong {i}{e}.dwg: " + "; ".join(img))
        if len(dm) != 4 or max(abs(x - y) for x, y in zip(dm, want)) > .006: bad.append(f"{i}{e}.dwg: dim {dm} khác mô hình {want}")
    p = os.path.join(w, "pose.json"); cmp_ = compare(inf, s, jload(p)["iso"] if os.path.exists(p) else "stand"); big = [a / b for n, a, b in cmp_ if n != "Cao"]
    return dict(ok=not bad, bad=bad, light={k: [v["light"], v["light_max"]] for k, v in m.items() if "light" in v}, real=sorted((s["W_cm"], s["H_cm"], s["D_cm"]), reverse=True), cmp=cmp_, unit=bool(big and (big[0] > 3 or big[0] < .34)))


def clean_one(root, i):
    w = glob.escape(work(root, i))
    for f in glob.glob(os.path.join(w, "*.blend*")) + glob.glob(os.path.join(w, "draft_*.png")): os.remove(f)


# ---------- command line ----------
def ids(a):
    have = discover(a.root); miss = [i for i in a.ids if i not in have]
    if miss: raise HVError(f"Không có folder/OBJ cho: {miss}")
    return a.ids


def cmd_scan(a):
    note = dict(done="đã có đủ kết quả", lines="thiếu bản vẽ nét _l (chạy: draw <mã> --only net)", old="làm theo bản cũ của skill (thiếu Freestyle từng mặt, ánh sáng cũ); hỏi trước khi làm lại", new="")
    r = scan(a.root, read_catalog(a.catalog or find_catalog(a.root)))
    for x in r: print(f"{x['id']:10} | {x.get('inv', '?'):16} | {x.get('name', '?'):20} | SL {x.get('qty', '?')} | {x.get('size', '')} | {'; '.join(t for t in (x.get('miss'), note[x['state']]) if t)}")
    print(f"{len(r)} vật")


def cmd_analyze(a):
    def one(i):
        r = analyze_one(a.root, i); s = suggest(info(a.root, i), r)
        return f"{i}: hộp {r['box_mm']} mm | diện tích 3 mặt {r['area_cm2']} cm2 | mặt 0/mặt kế {r['ratio']} | tròn xoay {r['rotational']} (dư {r['rot_residual']})\n   gợi ý: --face={s['face']} --roll {s['roll']} --iso {s['iso']} --top {s['top']}  ({s['why']})\n   xem {os.path.join(work(a.root, i), 'faces.png')}"
    print("\n".join(pool(one, ids(a), 2)))


def cmd_pose(a):
    for i in ids(a): pose_one(a.root, i, a.face, a.roll, a.iso, a.top, a.yaw, a.pitch, a.iso_yaw); print(i, a.face, "roll", a.roll, "yaw", a.yaw, "iso", a.iso, "top", a.top)


def cmd_draft(a):
    def one(i):
        s = draft_one(a.root, i); return f"{i}: rộng {s['W_cm']} x cao {s['H_cm']} x dày {s['D_cm']} cm | thước {s['ruler_mm']} mm | ortho {s['ortho']}\n   xem {os.path.join(work(a.root, i), 'draft.png')}  (mỗi hàng: ảnh | nét; thứ tự f, t, s, b, iso)"
    print("\n".join(pool(one, ids(a), 2)))


def cmd_render(a):
    for i in ids(a): t = time.time(); render_one(a.root, i); print(f"{i}: xong {len(IMAGES)} ảnh trong {time.time() - t:.0f} s")


def cmd_draw(a): print("\n".join(pool(lambda j: draw_one(a.root, *j), [(i, e) for i in ids(a) for e in {"tat-ca": SHEETS, "anh": ("",), "net": ("_l",)}[a.only]], 2)))


def cmd_check(a):
    def one(i):
        r = check_one(a.root, i); o = [f"{i}: {'ĐẠT' if r['ok'] else 'LỖI: ' + ' / '.join(r['bad'])} | mô hình {r['real']} cm | thống kê: {info(a.root, i).get('size', '')}"]
        o.append("   độ sáng vật (0-255): " + ", ".join(f"{k} {v[0]}/{v[1]}" for k, v in r["light"].items()) + "  (trung bình/chỗ sáng nhất)")
        for n, x, y in r["cmp"]: o.append(f"   {n}: mô hình/thống kê = {x / y:.2f}" + (f"  <-- LỆCH > {8 if n == 'Cao' else 5}%, cần báo người dùng" if abs(x / y - 1) > (.08 if n == "Cao" else .05) else ""))
        if r["unit"]: o.append("   <-- KHẢ NĂNG SAI ĐƠN VỊ OBJ")
        return "\n".join(o)
    print("\n".join(pool(one, ids(a), 2)))


def cmd_clean(a):
    for i in ids(a): clean_one(a.root, i); print("đã dọn", i)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8"); ap = argparse.ArgumentParser(); ap.add_argument("--root", required=True); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("scan"); p.add_argument("--catalog")
    for c in ("analyze", "pose", "draft", "render", "draw", "check", "clean"):
        p = sub.add_parser(c); p.add_argument("ids", nargs="+")
        if c == "draw": p.add_argument("--only", choices=("tat-ca", "anh", "net"), default="tat-ca")
        if c == "pose":
            p.add_argument("--face", default="+0"); p.add_argument("--iso", choices=("lay", "stand"), required=True); p.add_argument("--top", choices=("cam", "flip"), default="cam")
            for x in ("roll", "pitch", "yaw", "iso-yaw"): p.add_argument("--" + x, type=float, default=0)
    a = ap.parse_args()
    try: globals()["cmd_" + a.cmd](a)
    except HVError as e: sys.exit(str(e))

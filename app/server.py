"""Local server behind the app window. Standard library only; listens on 127.0.0.1 and never opens an outgoing connection
(the only client call is to its own address, to find an instance that is already running)."""
import copy, ctypes, glob, json, mimetypes, os, secrets, shutil, subprocess, sys, tempfile, threading, time, traceback, urllib.request, zipfile
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse
from xml.sax.saxutils import escape

APP = os.path.dirname(os.path.abspath(__file__)); BASE = os.path.dirname(APP); sys.path.insert(0, os.path.join(BASE, "engine", "scripts"))
import hienvat as hv

CONF = os.path.join(os.environ.get("HV_CONFIG") or os.path.join(os.environ["APPDATA"], "BanVeHienVat"), "config.json"); SESSION = os.path.join(tempfile.gettempdir(), "hienvat", "app.json" if not os.environ.get("HV_CONFIG") else "app_test.json")
EXE = os.path.join(BASE, "BanVeHienVat.exe"); LOCK = threading.RLock(); WAKE = threading.Condition(LOCK); TOKEN = secrets.token_urlsafe(24)
FACES = ("+0", "-0", "+1", "-1", "+2", "-2"); PHASES = ("Render 10 ảnh", "Bản vẽ ảnh", "Bản vẽ nét", "Kiểm tra")
KEEP = ("face", "roll", "pitch", "yaw", "cnt", "iso", "posed", "approved", "name", "inv", "cmp", "sel", "fin", "rk")          # saved per artifact in <root>/.hienvat/state.json
TEXTS = [("Thieu file texture", "Thiếu file ảnh texture của OBJ"), ("OBJ khong co mesh", "File OBJ không có khối nào"), ("Thuoc nam trong vung cat", "Thước nằm quá sát vật ở ảnh iso")]


class S: root = ""; out = ""; cat = ""; ncat = 0; items = {}; order = []; v = 1; cur = ""; prep = False; run = "idle"; msg = ""; secs = []; missed = 0; bye = 0; scanning = False; opt = {}


def conf(): return hv.jload(CONF) if os.path.exists(CONF) else {}
def save_conf(**k): os.makedirs(os.path.dirname(CONF), exist_ok=True); hv.jsave(CONF, dict(conf(), **k))
def bump(): S.v += 1; WAKE.notify_all()
def side(root, *p): return os.path.join(root, ".hienvat", *p)


def human(e):
    t = str(e)
    for a, b in TEXTS:
        if a in t: return b + (": " + t.split(a, 1)[1].split("(chi tiết")[0].strip(" :") if a.startswith("Thieu") else "")
    if "script failed" in t and t.startswith("bl_"): return "Blender không xử lý được vật này. Hãy kiểm tra file OBJ, MTL và ảnh texture còn đủ và mở được." + (" (chi tiết" + t.split("(chi tiết", 1)[1] if "(chi tiết" in t else "")
    if isinstance(e, subprocess.TimeoutExpired): return "Chạy quá lâu nên đã dừng. Thử lại, hoặc giảm số chương trình đang mở."
    if isinstance(e, PermissionError): return f"Không ghi hoặc đọc được file, có thể đang mở ở chương trình khác: {e.filename}"
    if isinstance(e, OSError) and e.errno == 28: return "Ổ đĩa đã đầy"
    return t if isinstance(e, hv.HVError) else f"{type(e).__name__}: {t}"


# ---------- project ----------
def save_state():
    with LOCK:
        if not S.root: return
        d = {i: {k: x[k] for k in KEEP if x.get(k) not in (None, "")} for i, x in S.items.items()}; p = side(S.root, "state.json")
        old = hv.jload(p) if os.path.exists(p) else {}; old.update(d); os.makedirs(os.path.dirname(p), exist_ok=True); hv.jsave(p, old)


def load(root, cat=None):
    """Read the folder and the catalogue. Runs in a request thread."""
    root = os.path.abspath(root)
    if not os.path.isdir(root): raise hv.HVError(f"Không tìm thấy thư mục {root}")
    if S.run in ("on", "stopping"): raise hv.HVError("App đang chạy, hãy tạm dừng trước khi đổi thư mục")
    c = conf(); found = hv.catalogs(root); cat = cat or c.get("cats", {}).get(root); msg = ""
    if not cat or not os.path.exists(cat): cat = found[0] if len(found) == 1 else ""; msg = "" if cat else "Chưa có file thống kê. Hãy chọn file Word hoặc Excel." if not found else f"Có {len(found)} file Word/Excel trong thư mục, hãy chọn file thống kê."
    data = {}
    if cat:
        try: data = hv.read_catalog(cat)
        except PermissionError: msg = "File thống kê đang bị chương trình khác khóa, hãy đóng rồi đọc lại."
        except Exception as e: msg = human(e); cat = cat if isinstance(e, hv.HVError) else ""
    try: rows = hv.scan(root, data)
    except PermissionError as e: raise hv.HVError(human(e))
    p = side(root, "state.json"); saved = hv.jload(p) if os.path.exists(p) else {}; items = {}
    for inf in rows:
        i = inf["id"]; st = saved.get(i, {}); w = hv.work(root, i); x = dict(id=i, code=inf["code"], name=inf.get("name", ""), inv=inf.get("inv", ""), size=inf.get("size", ""), qty=inf.get("qty", ""), miss=inf.get("miss", ""), photo=inf.get("photo", ""), folder=inf["folder"], obj=inf["obj"], state=inf["state"], sel=False, an="", sug=None, face="", roll=0, pitch=0, yaw=0, cnt=None, vt=0, iso="stand", posed=False, approved=False, draft="", dkey="", dims=None, cmp=None, fit="cover", job="", phase=0, prog=0.0, err="", jerr="", ts=0)
        x.update({k: v for k, v in st.items() if k in KEEP and not (k in ("name", "inv") and not x["miss"])}); x["sel"] = st.get("sel", x["state"] == "new" and not x["miss"])
        if x.get("fin"): x.update(sel=False, posed=False, approved=False, fin=False)      # finished in an earlier session
        if x["state"] == "done" and x["cmp"] is None and os.path.exists(os.path.join(w, "scene.json")) and os.path.exists(os.path.join(w, "pose.json")):
            try: x["cmp"] = hv.compare(x, hv.jload(os.path.join(w, "scene.json")), hv.jload(os.path.join(w, "pose.json"))["iso"])      # made with the skill, before the app
            except (KeyError, ValueError): pass
        if x["miss"] and (x["name"] or x["inv"]): put_info(root, x)
        items[i] = x
    with LOCK:
        S.root, S.cat, S.ncat, S.items, S.order, S.msg = root, cat, sum(map(len, data.values())), items, list(items), msg; S.opt = hv.options(root); S.out = hv.outroot(root); S.prep = any(x["posed"] for x in items.values() if x["sel"]); S.run = "idle"; S.cur = ""
        for x in items.values(): restore(x)
        bump()
    cats = dict(c.get("cats", {})); cats[root] = cat; save_conf(root=root, cats=cats)


def put_info(root, x):
    p = os.path.join(hv.work(root, x["id"]), "info.json"); inf = hv.jload(p); inf.update(name=x["name"], inv=x["inv"]); hv.jsave(p, inf)


def restore(x):
    """Pick up analysis and drafts that are still in the temp folder."""
    w = hv.work(S.root, x["id"]); a = os.path.join(w, "analysis.json")
    if os.path.exists(a) and os.path.exists(os.path.join(w, "clean_m2.png")) and os.path.exists(os.path.join(w, "view.json")) and os.path.getmtime(a) > os.path.getmtime(x["obj"]):
        an = hv.jload(a)
        if "suggest" in an: ready(x, an)
    m = os.path.join(w, "draft_key.json")
    if x["an"] == "ok" and os.path.exists(m) and all(os.path.exists(os.path.join(w, f"draft_{k}.png")) for k in hv.IMAGES) and hv.jload(m) == key(x): drafted(x)


def ready(x, an):
    s = hv.suggest(x, an); p = os.path.join(hv.work(S.root, x["id"]), "pose.json")
    if os.path.exists(p):                        # a roll chosen earlier for the same face is better than the raw suggestion
        q = hv.jload(p)
        if q["face"] == s["face"] and q["iso"] == s["iso"] and not (q.get("yaw") or q.get("pitch")): s["roll"] = q.get("roll", 0)
    x["sug"] = s; x["an"] = "ok"; x["vt"] = int(mtime(os.path.join(hv.work(S.root, x["id"]), "view.json")))
    if not x["posed"] or not x["face"]: x.update(face=s["face"], roll=s["roll"], pitch=0, yaw=0, cnt=None, iso=s["iso"], posed=False, approved=False)


def key(x):
    k = [x["face"], round(x["roll"] % 360, 2), x["iso"], S.opt["bright"], S.opt["line"], mtime(x["obj"])]; t = [round(x["pitch"], 2) + 0.0, round(x["yaw"], 2) + 0.0]
    return k + t if any(t) else k                # poses without tilt keep the key of the first version


def put_pose(root, i, p): hv.pose_one(root, i, p["face"], p["roll"] % 360, p["iso"], "flip" if p["iso"] == "lay" else "cam", yaw=p["yaw"], pitch=p["pitch"])


def mtime(p):
    try: return os.path.getmtime(p)
    except OSError: return 0


def drafted(x):
    s = hv.jload(os.path.join(hv.work(S.root, x["id"]), "scene.json")); X = [s["px"][k] for k in s["px"]]; wide = min(p[0] for p in X) < .28 * hv.RES[0] or max(p[2] for p in X) > .715 * hv.RES[0]
    x.update(draft="ok", dkey=key(x), dims=[s["W_cm"], s["H_cm"], s["D_cm"]], cmp=hv.compare(x, s, x["iso"]), fit="contain" if wide else "cover", ts=int(time.time()))


# ---------- background: analysis and drafts ----------
def next_prep():
    if not S.root or not S.prep: return None
    L = [S.items[i] for i in S.order if S.items[i]["sel"] and not blocked(S.items[i])]; L.sort(key=lambda x: x["id"] != S.cur)
    for x in L:
        if x["posed"] and x["an"] == "ok" and x["job"] in ("", "err", "done") and x["draft"] in ("", "ok") and (x["draft"] == "" or x["dkey"] != key(x)): return "draft", x
    for x in L:
        if x["an"] == "": return "analyze", x


def blocked(x): return bool(x["miss"]) and not (x["name"] and x["inv"])


def prep_loop():
    while True:
        with LOCK:
            j = next_prep()
            while not j: WAKE.wait(); j = next_prep()
            kind, x = j; root = S.root; i = x["id"]; k = key(x); ps = {n: x[n] for n in ("face", "roll", "pitch", "yaw", "iso")}; x["an" if kind == "analyze" else "draft"] = "run"; x["err"] = ""; bump()
        try:
            if kind == "analyze": r = hv.analyze_one(root, i)
            else:
                put_pose(root, i, ps); hv.draft_one(root, i, sheet=False); b = os.path.join(hv.work(root, i), "scene.blend"); os.path.exists(b) and os.remove(b); hv.jsave(os.path.join(hv.work(root, i), "draft_key.json"), k)
            with LOCK:
                if S.items.get(i) is x:
                    if kind == "analyze": ready(x, r)
                    elif key(x) == k: drafted(x)
                    else: x["draft"] = ""          # the pose changed meanwhile: draft again
                bump()
            if kind == "draft": save_state()
        except Exception as e:
            log(e)
            with LOCK: x["an" if kind == "analyze" else "draft"] = "err"; x["err"] = human(e); bump()


# ---------- background: the real run ----------
def backup(i):
    """Keep the previous drawings: the user may have edited them by hand in AutoCAD."""
    t = time.strftime("%Y%m%d_%H%M%S"); src = [os.path.join(S.out, e, f"{i}{s}.{e}") for e in ("dwg", "pdf") for s in hv.SHEETS]; src = [p for p in src if os.path.exists(p)]
    if src:
        d = side(S.out, "ban_cu", f"{i}_{t}"); os.makedirs(d, exist_ok=True)
        for p in src: shutil.copy2(p, d)


def todo(): return [S.items[i] for i in S.order if S.items[i]["sel"] and S.items[i]["approved"] and S.items[i]["job"] in ("wait", "run")]


def run_loop():
    while True:
        with LOCK:
            while S.run != "on": WAKE.wait()
            L = todo(); x = L[0] if L else None
            if not x: S.run = "done"; bump(); continue
            i, root = x["id"], S.root; x.update(job="run", phase=0, prog=0.0, jerr=""); bump()
        awake(True); t = time.time(); stop = threading.Event(); w = hv.work(root, i)

        def watch():
            while not stop.wait(1):
                n = len(glob.glob(os.path.join(glob.escape(w), "final_*.png")))
                with LOCK:
                    p = max(x["prog"], min(.7, .03 + n * .067), min(.6, .03 + (time.time() - t) / 200))      # files come late and in bursts, so also move with time
                    if x["phase"] == 0 and p > x["prog"]: x["prog"] = p; bump()

        def phase(n, p):
            with LOCK: x["phase"], x["prog"] = n, p; bump()
        th = threading.Thread(target=watch, daemon=True); th.start()
        try:
            hv.ensure_free(root, i)
            if x["dkey"] != key(x) or not os.path.exists(os.path.join(w, "scene.json")): put_pose(root, i, x)
            backup(i)
            if x.get("rk") != key(x) + [S.out] or not all(os.path.exists(os.path.join(hv.imgdir(root, x), f"{i}_{k}.png")) for k in hv.IMAGES): hv.render_one(root, i); x["rk"] = key(x) + [S.out]      # after an error in the drawing step the images are still good
            phase(1, .74); hv.draw_one(root, i, ""); phase(2, .84); hv.draw_one(root, i, "_l"); phase(3, .93); r = hv.check_one(root, i)
            with LOCK:
                x["cmp"] = r["cmp"]; x["state"] = "done"; x["ts"] = int(time.time()); S.secs.append(time.time() - t)
                if r["ok"]: x.update(job="done", prog=1.0, phase=4, fin=True, rk="")
                else: x.update(job="err", jerr="Kiểm tra không đạt: " + "; ".join(r["bad"])[:400])
        except Exception as e:
            log(e)
            with LOCK: x.update(job="err", jerr=human(e))
        finally:
            stop.set(); th.join(); b = os.path.join(w, "scene.blend")
            try: os.path.exists(b) and os.remove(b)
            except OSError: pass
        with LOCK:
            if S.run == "stopping": S.run = "pause"
            bump()
        save_state(); awake(False)


def awake(on):
    if os.name == "nt" and conf().get("awake", True): ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def log(e):
    try:
        with open(os.path.join(tempfile.gettempdir(), "hienvat", "app.log"), "a", encoding="utf-8") as f: f.write(time.strftime("%F %T ") + "".join(traceback.format_exception(e)) + "\n")
    except OSError: pass


# ---------- actions called by the window ----------
def pick(kind, title, start=""):
    r = subprocess.run([EXE, "--pick", kind, title, start or ""], capture_output=True, stdin=subprocess.DEVNULL, timeout=1800); return r.stdout.decode("utf-8", "replace").strip()


def setopt(**k):
    p = side(S.root, "options.json"); o = dict(hv.options(S.root), **k); os.makedirs(os.path.dirname(p), exist_ok=True); hv.jsave(p, o)
    with LOCK: S.opt = hv.options(S.root); S.out = hv.outroot(S.root); bump()


def item(d):
    x = S.items.get(d.get("id"))
    if not x: raise hv.HVError("Không còn vật này trong danh sách")
    return x


def a_pick_root(d):
    p = d.get("path") or pick("folder", "Chọn thư mục chứa các folder hiện vật", S.root)
    if p: load(p)


def a_pick_catalog(d):
    p = d.get("path") or pick("catalog", "Chọn file thống kê hiện vật", S.root)
    if p: load(S.root, p)


def a_pick_out(d):
    p = "" if d.get("reset") else d.get("path") or pick("folder", "Chọn nơi lưu ảnh, DWG và PDF", S.out)
    if p or d.get("reset"):
        p = "" if not p or os.path.normcase(os.path.abspath(p)) == os.path.normcase(S.root) else os.path.abspath(p)
        if S.run in ("on", "stopping"): raise hv.HVError("App đang chạy, hãy tạm dừng trước khi đổi nơi lưu")
        setopt(out=p); load(S.root)


def a_rescan(d): save_state(); load(S.root)


def a_select(d):
    with LOCK:
        for i in d["ids"]:
            x = S.items.get(i)
            if x and x["job"] != "run":
                x["sel"] = bool(d["on"]) and not blocked(x)
                if x["sel"] and x["job"] == "done": x.update(job="", prog=0, approved=False, fin=False)
        bump()
    save_state()


def a_begin(d):
    with LOCK: S.prep = True; S.cur = d.get("id", S.cur); bump()


def a_cur(d):
    with LOCK: S.cur = d.get("id", ""); WAKE.notify_all()


def a_pose(d):
    with LOCK:
        x = item(d)
        if x["job"] in ("run", "wait"): raise hv.HVError("Vật này đang chạy, chưa đổi được")
        a = {k: float(d.get(k) or 0) for k in ("roll", "pitch", "yaw")}; c = d.get("cnt")
        if not all(abs(v) < 1e5 for v in a.values()): raise hv.HVError("Góc xoay không hợp lệ")
        if d.get("face") in FACES: x["face"] = d["face"]
        x.update(roll=a["roll"] % 360, pitch=a["pitch"], yaw=a["yaw"], cnt=[float(v) for v in c] if isinstance(c, list) and len(c) == 3 else None)
        if d.get("iso") in ("stand", "lay"): x["iso"] = d["iso"]
        if d.get("reset") and x["sug"]: x.update({k: x["sug"][k] for k in ("face", "roll", "iso")}, pitch=0, yaw=0, cnt=None)
        x.update(posed=bool(d.get("ok")), approved=False, job="", jerr="")
        if d.get("ok") and x["draft"] == "err": x["draft"] = ""
        bump()
    if d.get("ok"): save_state()


def a_approve(d):
    with LOCK:
        x = item(d)
        if x["draft"] != "ok" or x["dkey"] != key(x): raise hv.HVError("Bản nháp chưa xong")
        x["approved"] = bool(d.get("on", True)); x["job"] = "wait" if x["approved"] else ""; x["prog"] = 0; S.run = "idle" if S.run == "done" else S.run; bump()
    save_state()


def a_retry(d):
    with LOCK:
        x = item(d)
        if x["an"] == "err": x["an"] = ""
        if x["draft"] == "err": x["draft"] = ""
        if x["job"] == "err": x.update(job="wait", jerr="", prog=0); S.run = S.run if S.run == "stopping" else "on"
        x["err"] = ""; bump()


def a_info(d):
    n, v = d.get("name", "").strip(), d.get("inv", "").strip()
    if not n or not v: raise hv.HVError("Hãy điền cả ký hiệu và loại hình")
    with LOCK:
        x = item(d); x.update(name=n, inv=v, sel=True); put_info(S.root, x)
        if x["an"] == "ok": x["an"] = ""; restore(x)
        bump()
    save_state()


def a_options(d):
    if S.run in ("on", "stopping"): raise hv.HVError("App đang chạy, hãy tạm dừng trước khi đổi cài đặt")
    b, l = float(d["bright"]), float(d["line"])
    if not (.4 <= b <= 1.6 and 1 <= l <= 20): raise hv.HVError("Giá trị cài đặt không hợp lệ")
    setopt(bright=b, line=l, frame={k: str(d["frame"].get(k, v[1])).strip()[:120] for k, v in hv.FRAME.items()})
    with LOCK:
        for x in S.items.values():
            if x["job"] in ("wait", "") and x["approved"] and x["draft"] == "ok" and x["dkey"] != key(x): x["approved"] = False; x["job"] = ""
        bump()


def a_run(d):
    hv.blender(); hv.accore(); save_conf(awake=bool(d.get("awake", True)))
    with LOCK:
        for x in S.items.values():
            if x["sel"] and x["approved"] and x["job"] == "": x["job"] = "wait"
        if not todo(): raise hv.HVError("Chưa có vật nào được duyệt để chạy")
        S.run = "on"; bump()


def a_pause(d):
    with LOCK: S.run = "stopping" if S.run == "on" else S.run; bump()


def show(p):
    """Open with the program Windows uses for this file; without one, show the file in its folder."""
    try: os.startfile(p)
    except OSError: subprocess.Popen(f'explorer.exe /select,"{os.path.normpath(p)}"')


def a_open(d):
    w, i = d["what"], d.get("id", ""); e = "_l" if d.get("line") else ""
    p = dict(root=lambda: S.root, out=lambda: S.out, dwgdir=lambda: os.path.join(S.out, "dwg"), pdfdir=lambda: os.path.join(S.out, "pdf"), pdf=lambda: os.path.join(S.out, "pdf", i + e + ".pdf"), dwg=lambda: os.path.join(S.out, "dwg", i + e + ".dwg"), img=lambda: hv.imgdir(S.root, item(d)))[w]()
    if i: item(d)
    if not os.path.exists(p): raise hv.HVError(f"Chưa có {p}")
    show(p)


def a_tool(d):
    k = d["kind"]; p = pick(k, "Chọn file blender.exe" if k == "blender" else "Chọn file accoreconsole.exe trong thư mục AutoCAD")
    if p:
        if os.path.basename(p).lower() != dict(blender="blender.exe", accore="accoreconsole.exe")[k]: raise hv.HVError("Chưa đúng file cần chọn")
        save_conf(**{k: p}); tools()
        with LOCK: bump()


def a_export(d):
    rows = [["Ký hiệu", "Loại hình", "Kích thước", "Mô hình 3D (cm)", "Thống kê (cm)", "Lệch (%)"]]
    for i in S.order:
        x = S.items[i]
        rows += [[x["inv"] or i, x["name"], n, round(a, 2), b, round((a / b - 1) * 100, 1)] for n, a, b in x["cmp"] or [] if abs(a / b - 1) > .05]
    if len(rows) == 1: raise hv.HVError("Không có vật nào lệch trên 5%")
    p = os.path.join(S.out, "Danh sach can do lai.xlsx")
    try: xlsx(p, rows)
    except PermissionError: raise hv.HVError("File danh sách đang mở trong Excel, hãy đóng rồi xuất lại")
    show(p)


def xlsx(p, rows):
    cell = lambda v: f"<c><v>{v}</v></c>" if isinstance(v, (int, float)) else f'<c t="inlineStr"><is><t>{escape(str(v))}</t></is></c>'
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'; hd = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'; R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"; P = "http://schemas.openxmlformats.org/package/2006"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'{hd}<Types xmlns="{P}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels", f'{hd}<Relationships xmlns="{P}/relationships"><Relationship Id="rId1" Type="{R}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", f'{hd}<workbook {ns} xmlns:r="{R}"><sheets><sheet name="Can do lai" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", f'{hd}<Relationships xmlns="{P}/relationships"><Relationship Id="rId1" Type="{R}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f'{hd}<worksheet {ns}><cols><col min="1" max="6" width="18" customWidth="1"/></cols><sheetData>' + "".join("<row>" + "".join(map(cell, r)) + "</row>" for r in rows) + "</sheetData></worksheet>")


def a_clean(d):
    with LOCK: L = [x for x in S.items.values() if x["job"] not in ("run", "wait") and x["draft"] != "run" and x["an"] != "run" and not x["sel"]]
    for x in L:
        shutil.rmtree(os.path.join(hv.work(S.root, x["id"])), ignore_errors=True)
    save_state(); load(S.root)


def a_bye(d): S.bye = time.time()


def tools():
    c = conf()
    for k, e in (("blender", "HV_BLENDER"), ("accore", "HV_ACCORE")):
        if c.get(k) and os.path.exists(c[k]): os.environ[e] = c[k]


def tool_path(f):
    try: return f()
    except hv.HVError: return ""


def snapshot():
    with LOCK:
        it = []
        for i in S.order:
            x = {k: v for k, v in S.items[i].items() if k not in ("obj", "folder", "photo", "dkey", "code")}; x["photo"] = bool(S.items[i]["photo"]); x["blocked"] = blocked(S.items[i]); x["stale"] = S.items[i]["draft"] == "ok" and S.items[i]["dkey"] != key(S.items[i]); it.append(x)
        avg = sum(S.secs) / len(S.secs) if S.secs else 165; left = sum((1 - x["prog"]) * avg for x in S.items.values() if x["sel"] and x["job"] in ("wait", "run"))
        return copy.deepcopy(dict(v=S.v, root=S.root, out=S.out, sameout=os.path.normcase(S.out) == os.path.normcase(S.root), cat=os.path.basename(S.cat), ncat=S.ncat, msg=S.msg, run=S.run, left=round(left), awake=conf().get("awake", True), prep=S.prep, items=it, phases=PHASES, opt=dict(bright=S.opt.get("bright", 1), line=S.opt.get("line", 5), frame={k: S.opt.get("frame", {}).get(k, v[1]) for k, v in hv.FRAME.items()}), blender=tool_path(hv.blender), accore=tool_path(hv.accore)))


# ---------- http ----------
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass

    def send(self, code, body=b"", ctype="application/json; charset=utf-8", extra=()):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body))); self.send_header("X-Content-Type-Options", "nosniff")
        if ctype.startswith("text/html"): self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src 'self'; connect-src 'self'")
        for k, v in extra: self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)

    def js(self, o, code=200): self.send(code, json.dumps(o, ensure_ascii=False).encode("utf-8"), extra=[("Cache-Control", "no-store")])

    def allowed(self):
        c = SimpleCookie(self.headers.get("Cookie", "")).get("hv"); return self.headers.get("Host") == f"127.0.0.1:{PORT}" and c is not None and secrets.compare_digest(c.value, TOKEN)

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query); p = [unquote(x) for x in u.path.strip("/").split("/")]
        if u.path == "/" and self.headers.get("Host") == f"127.0.0.1:{PORT}" and secrets.compare_digest(q.get("k", [""])[0], TOKEN):
            return self.send(302, extra=[("Location", "/app"), ("Set-Cookie", f"hv={TOKEN}; Path=/; HttpOnly; SameSite=Strict")])
        if not self.allowed(): return self.send(403, "Hãy mở app bằng biểu tượng BanVeHienVat.".encode("utf-8"), "text/plain; charset=utf-8")
        if u.path == "/app":
            with open(os.path.join(APP, "ui.html"), "rb") as f: return self.send(200, f.read(), "text/html; charset=utf-8", [("Cache-Control", "no-store")])
        if u.path == "/api/state":
            S.missed = 0; S.bye = 0; v = int(q.get("v", ["0"])[0] or 0); return self.send(204) if v == S.v else self.js(snapshot())
        f = self.file(p)
        if not f or not os.path.isfile(f): return self.send(404)
        try:
            with open(f, "rb") as h: b = h.read()
        except OSError: return self.send(404)
        self.send(200, b, mimetypes.guess_type(f)[0] or "application/octet-stream", [("Cache-Control", "private, max-age=86400")])

    def file(self, p):
        if len(p) != 3 or p[1] not in S.items: return None
        x = S.items[p[1]]; w = hv.work(S.root, x["id"]); k = p[2]
        if p[0] == "img":
            if k == "photo": return x["photo"]
            if k in ("p0", "m0", "p1", "m1", "p2", "m2"): return os.path.join(w, f"clean_{k}.png")
            if k in hv.IMAGES: return os.path.join(w, f"draft_{k}.png")
        if p[0] == "view" and (k in ("view.json", "view.bin") or k.startswith("view_") and k[5:-4].isdigit() and k.endswith(".jpg")): return os.path.join(w, k)
        if p[0] == "pdf" and k in ("anh.pdf", "net.pdf"): return os.path.join(S.out, "pdf", x["id"] + ("_l" if k == "net.pdf" else "") + ".pdf")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); b = self.rfile.read(min(n, 1 << 20)); org = self.headers.get("Origin")
        if not self.allowed() or org not in (None, f"http://127.0.0.1:{PORT}"): return self.send(403)
        f = globals().get("a_" + urlparse(self.path).path.replace("/api/", "", 1)); S.missed = 0
        if not f: return self.send(404)
        try:
            f(json.loads(b or b"{}"))
            if f is a_bye: return self.send(204)
            self.js(snapshot())
        except Exception as e:
            if not isinstance(e, hv.HVError): log(e)
            self.js(dict(error=human(e)), 400)


def keeper(srv):
    """Close with the window: leave when nobody has asked for the state for a while and no work is running. Counts ticks, so sleep does not trigger it."""
    while True:
        time.sleep(5); S.missed += 1
        if S.run not in ("on", "stopping") and (S.missed > 36 or (S.bye and time.time() - S.bye > 6)): save_state(); break
    try: os.remove(SESSION)
    except OSError: pass
    os._exit(0)


def running():
    try:
        s = hv.jload(SESSION); r = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(f"http://127.0.0.1:{s['port']}/api/state", headers={"Cookie": "hv=" + s["token"]}), timeout=3); r.read(); return s
    except Exception: return None


if __name__ == "__main__":
    os.makedirs(os.path.dirname(SESSION), exist_ok=True); s = running()
    if not s:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H); srv.daemon_threads = True; PORT = srv.server_address[1]; s = dict(port=PORT, token=TOKEN, pid=os.getpid()); hv.jsave(SESSION, s); tools(); S.opt = dict(bright=1.0, line=5.0, frame={})
        r = conf().get("root")
        if r and os.path.isdir(r):
            try: load(r)
            except Exception as e: log(e); S.msg = human(e)
        for t in [prep_loop, prep_loop, run_loop]: threading.Thread(target=t, daemon=True).start()
        threading.Thread(target=keeper, args=(srv,), daemon=True).start(); print(f"READY http://127.0.0.1:{PORT}/?k={TOKEN}", flush=True); sys.stdout = sys.stderr = open(os.devnull, "w"); srv.serve_forever()
    else: print(f"READY http://127.0.0.1:{s['port']}/?k={s['token']}", flush=True)

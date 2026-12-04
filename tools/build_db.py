"""สร้างฐานข้อมูล data/regdb.json จากเอกสาร อย. ใน data/regs/
รัน: python tools/build_db.py"""
import datetime, json, os, re, sys, unicodedata
import pymupdf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGS = os.path.join(ROOT, "data", "regs")
QUOTES = "“”\"'"
CAS_RE = re.compile(r"\b\d{2,7}-\d{2}-\d\b")
TH = "ก-ฮ"
GARBLE = "@Ö×Üß$èðîê"
BROKEN = {"on": False}   # หน้าที่ฟอนต์ไทยเพี้ยน ("ส ำอำง")


def set_page(pg):
    BROKEN["on"] = bool(re.search(r"[%s] [ำา]|[%s]ำ[%s]ำ" % (TH, TH, TH), pg.get_text()))


def fix_thai(s):
    if not BROKEN["on"]:
        return s
    s = re.sub(r"([%s][่-๋]?)ำ(?=[%s])" % (TH, TH), r"\1า", s)  # กำร -> การ
    s = re.sub(r"([%s][่-๋]?)\s+[ำา]" % TH, r"\1ำ", s)          # ส ำ -> สำ
    return s


def garbled(s):
    return sum(s.count(c) for c in GARBLE) >= 3


def strip_garble(s):
    """ตัดข้อความไทยที่ฟอนต์เพี้ยน (อ่านไม่ได้) ออก"""
    if sum(s.count(c) for c in GARBLE) < 2:   # ตัวเดียว = อักษรจริงในชื่อเคมี (เช่น ß ใน 17ß-) ไม่ใช่ฟอนต์เพี้ยน
        return s
    toks = s.split(" ")
    for i, t in enumerate(toks):
        if any(c in t for c in GARBLE):
            head = " ".join(toks[:i]).rstrip()
            return (head + " " if head else "") + "[ข้อความภาษาไทยในเอกสารอ่านไม่ได้ — ดูหน้าเอกสาร]"
    return s


# ---- หน้าที่ฟอนต์ไทยไม่มีตารางแปลงตัวอักษร (ข้อความที่ดึงได้เป็น "(ล>!.?èฑ์") ----
# รหัสรูปตัวอักษร (glyph id) ของฟอนต์ TH Sarabun เหมือนกันทุกหน้า → เรียนรู้ glyph id → ตัวอักษร จากหน้าที่อ่านได้
# แล้วใช้ถอดหน้าที่อ่านไม่ได้ (แม่นยำ ไม่ใช่การเดา/ OCR); glyph ที่ไม่เคยเห็น → "�"
GID = {}
_PCACHE = {}


def _sarabun(font):
    return "sarabun" in (font or "").lower()


def learn_gids(files):
    votes = {}
    for fn in files:
        d = pymupdf.open(os.path.join(REGS, fn))
        for pg in d:
            tr = pg.get_texttrace()
            if any(c[0] == 0xFFFD for sp in tr for c in sp["chars"]) or garbled(pg.get_text()):
                continue
            for sp in tr:
                if not _sarabun(sp["font"]):
                    continue
                for c in sp["chars"]:
                    if 0x0E00 <= c[0] <= 0x0E7F:
                        v = votes.setdefault(c[1], {})
                        v[c[0]] = v.get(c[0], 0) + 1
    GID.clear()
    for g, v in votes.items():
        if set(v) <= {0x0E32, 0x0E33}:   # รูป "า" — บางหน้าฟอนต์บอกผิดว่าเป็น "ำ"
            v = {0x0E32: sum(v.values())}
        u, n = max(v.items(), key=lambda x: x[1])
        if n >= 3 and n >= 0.9 * sum(v.values()):
            GID[g] = chr(u)
    return GID


def fixed_lines(pg):
    """บรรทัดข้อความของหน้าที่ฟอนต์เพี้ยน ถอดจาก glyph id → [(bbox, text, [(ch, cx, cy)])]; หน้าปกติคืน None"""
    key = (pg.parent.name, pg.number)
    if key in _PCACHE:
        return _PCACHE[key]
    tr = pg.get_texttrace()
    if not GID or not any(c[0] == 0xFFFD for sp in tr for c in sp["chars"]):
        _PCACHE[key] = None
        return None
    segs = []
    for sp in tr:
        sar = _sarabun(sp["font"])
        chars = []
        for c in sp["chars"]:
            u, g, org, bb = c[0], c[1], c[2], c[3]
            if sar and g in GID:
                ch = GID[g]
            elif u == 0xFFFD or (sar and g >= min(GID) and u < 0x0E00 and u != 32):
                ch = "\ufffd"
            else:
                ch = chr(u)
            chars.append((ch, org[0], org[1], bb))
        if chars:
            segs.append(chars)
    lines = []
    for chars in sorted(segs, key=lambda cs: (round(cs[0][2]), cs[0][1])):
        y = chars[0][2]
        if lines and abs(lines[-1]["y"] - y) < 2.5:
            lines[-1]["segs"].append(chars)
        else:
            lines.append({"y": y, "segs": [chars]})
    out = []
    for l in lines:
        groups, last = [], None   # ช่องว่างกว้าง = คนละคอลัมน์ → แยกเป็นคนละบรรทัด (เหมือนที่ PyMuPDF แยกบล็อก)
        for chars in sorted(l["segs"], key=lambda cs: cs[0][1]):
            h = max(chars[0][3][3] - chars[0][3][1], 6)
            gap = None if last is None else chars[0][1] - last
            if gap is None or gap > h * 1.5:
                groups.append({"txt": "", "pts": [], "boxes": []})
            elif gap > h * 0.18 and not groups[-1]["txt"].endswith(" "):
                groups[-1]["txt"] += " "
                groups[-1]["pts"].append((" ", chars[0][1], l["y"]))
            g = groups[-1]
            for ch, x, y, bb in chars:
                g["txt"] += ch
                g["pts"].append((ch, (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2))
                g["boxes"].append(bb)
                last = bb[2]
        for g in groups:
            if g["txt"].strip():
                bs = g["boxes"]
                out.append(((min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)),
                            g["txt"], g["pts"]))
    _PCACHE[key] = out
    return out


def clip_text(pg, rect):
    """ข้อความในกรอบ (เหมือน pg.get_text("text", clip=rect)) — หน้าที่ฟอนต์เพี้ยนใช้ข้อความที่ถอดจาก glyph id"""
    fl = fixed_lines(pg)
    if fl is None:
        return pg.get_text("text", clip=rect)
    x0, y0, x1, y1 = rect[0], rect[1], rect[2], rect[3]
    out = []
    for bb, txt, pts in fl:
        t = "".join(ch for ch, cx, cy in pts if x0 <= cx <= x1 and y0 <= cy <= y1)
        if t.strip():
            out.append(t.strip())
    return "\n".join(out)


def clean(s):
    s = unicodedata.normalize("NFC", s.replace(" ", " ").replace("", "").replace("", ""))
    s = s.replace("ํา", "ำ")   # นิคหิต + า → ำ
    return re.sub(r"\s+", " ", s).strip()


def decoded_lines(pg):
    """เหมือน page_lines แต่คืน (bbox, ข้อความที่ถอดแล้ว, ข้อความเดิมเพี้ยนไหม) — โครงบรรทัดเดิมของ PyMuPDF"""
    lines = page_lines(pg)
    if fixed_lines(pg) is None:
        return [(bb, t, False) for bb, t in lines]
    look = {}   # ตัวอักษรที่ถอดแล้ว จัดตามตำแหน่ง (จุดกำเนิด) — สระ/วรรณยุกต์อยู่จุดเดียวกับตัวถัดไป จึงเก็บเป็นคิวตามลำดับ
    for sp in pg.get_texttrace():
        sar = _sarabun(sp["font"])
        for c in sp["chars"]:
            u, g = c[0], c[1]
            ch = GID[g] if sar and g in GID else ("�" if u == 0xFFFD else chr(u))
            look.setdefault((int(c[2][0]), int(c[2][1])), []).append([c[2][0], c[2][1], ch, False])

    def take(x, y):
        for dx in (0, -1, 1):
            for dy in (0, -1, 1):
                for e in look.get((int(x) + dx, int(y) + dy), ()):
                    if not e[3] and abs(e[0] - x) < 0.3 and abs(e[1] - y) < 0.3:
                        e[3] = True
                        return e[2]
        return None

    out = []
    for b in pg.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            raw = "".join(c["c"] for s_ in l["spans"] for c in s_["chars"])
            if not raw.strip():
                continue
            txt = ""
            for s_ in l["spans"]:
                for c in s_["chars"]:
                    q = take(c["origin"][0], c["origin"][1])
                    txt += c["c"] if q is None else q
            out.append((l["bbox"], txt, garbled(raw) or "�" in raw))
    out.sort(key=lambda x: (round(x[0][1]), x[0][0]))
    return out


def page_lines(pg):
    out = []
    for b in pg.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            t = "".join(s["text"] for s in l["spans"])
            if t.strip():
                out.append((l["bbox"], t))
    out.sort(key=lambda x: (round(x[0][1]), x[0][0]))
    return out


SKIP = re.compile(r"ราชกิจจา|^หน[้]?า\s|^เล[่]?ม\s|ตอนพิเศษ|Powered by|^-\s*\d+\s*-$|^CAS\s*Number|^ล\s*[ำา]\s*ดับ|^ลํ|วัตถุที่ห้ามใช้เป็นส่วนผสม")


def parse_banned(fn, label):
    d = pymupdf.open(os.path.join(REGS, fn))
    items, cur = [], None
    for pi, pg in enumerate(d):
        set_page(pg)
        W = pg.rect.width
        lines = decoded_lines(pg)
        if not any(re.match(r"\s*CAS\s*Number", t) for _, t, _g in lines):
            continue
        start = min(bb[1] for bb, t, _g in lines if re.match(r"\s*CAS\s*Number", t))
        left = min((bb[0] for bb, t, g in lines if not g and bb[1] > start + 4 and bb[0] < W * 0.22
                    and re.match(r"^[0-9]{1,4}\.?(\s|$)", t.strip().lstrip(QUOTES))), default=0)
        for bb, t, was_garbled in lines:
            if bb[1] <= start + 4:
                continue
            ts = clean(t).lstrip(QUOTES).strip()
            is_no = re.match(r"^[0-9]{1,4}\.?\s", ts) and bb[0] <= left + 6
            if re.match(r"^ข้อ\s", ts) or "�" in ts:
                cur = None
                continue
            # บรรทัดไทยที่ฟอนต์เพี้ยน (ถอดแล้ว): ในช่องชื่อสารของรายการเดียวกัน = ส่วนต่อของชื่อ (เช่น "ยกเว้น …"); นอกนั้น = เนื้อความประกาศ
            if was_garbled and not is_no and not (cur and cur["page"] == pi + 1 and left + 25 < bb[0] < W * 0.74
                                                   and bb[1] - cur["rects"][-1][3] < 8):
                cur = None
                continue
            if SKIP.search(ts):
                continue
            m = re.match(r"^([0-9]{1,4})\.?\s*(.*)$", ts)
            if m and bb[0] <= left + 6 and not m.group(2).startswith(("-", ")", "]", ",")):
                cur = {"no": m.group(1), "name": m.group(2), "cas": "", "src": label, "file": fn,
                       "page": pi + 1, "rects": [list(bb)]}
                items.append(cur)
                continue
            if cur is None:
                continue
            if cur["page"] != pi + 1 and bb[0] < W * 0.22:
                continue
            if bb[0] > W * 0.74:
                cur["cas"] += " " + ts
            else:
                cur["name"] += " " + ts
            if cur["page"] == pi + 1:
                cur["rects"].append(list(bb))
    out = []
    for it in items:
        name = strip_garble(clean(fix_thai(it["name"]))).rstrip("”\"")
        if not name:
            continue
        r = it["rects"]
        rect = [min(x[0] for x in r), min(x[1] for x in r), max(x[2] for x in r), max(x[3] for x in r)]
        out.append({"no": it["no"], "name": name, "cas": sorted(set(CAS_RE.findall(it["cas"] + " " + name))),
                    "src": it["src"], "file": it["file"], "page": it["page"], "rect": [round(v, 1) for v in rect]})
    return out


THNUM = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")


def cell_text(pg, rect):
    return strip_garble(clean(fix_thai(clip_text(pg, rect)))) if rect else ""


def parse_restricted(fn):
    d = pymupdf.open(os.path.join(REGS, fn))
    entries, cur, cols, amend = [], None, None, "ประกาศ พ.ศ. 2561 (ฉบับหลัก)"
    for pi, pg in enumerate(d):
        pg.remove_rotation()
        set_page(pg)
        txt = re.sub(r"\s+", " ", fix_thai(" ".join(t for _, t, _g in decoded_lines(pg)).translate(THNUM)))
        m = re.search(r"\(ฉบับที่ (\d+)\)", txt)
        if m:
            amend = "ประกาศแก้ไข (ฉบับที่ %s)" % m.group(1)
        for tab in pg.find_tables().tables:
            rows = tab.rows
            hdr, hdr_rows = {}, set()
            for ri, r in enumerate(rows[:2]):
                for c in r.cells:
                    if not c:
                        continue
                    t = clean(clip_text(pg, c))
                    if len(t) > 70:
                        continue
                    key = None
                    if re.search(r"Chemical", t, re.I): key = "chem"
                    elif re.search(r"Glossary", t, re.I): key = "inci"
                    elif re.search(r"^CAS", t): key = "cas"
                    elif re.search(r"บร.?เวณ|ร>Nว", t): key = "area"
                    elif re.search(r"เข้มข้น|N×้ม|ข้ม", t): key = "max"
                    elif re.search(r"เงื่อนไข|NÜ?่อî|อนไข", t): key = "cond"
                    elif re.search(r"ดับ|ลํ@", t) and c[0] < tab.bbox[0] + 40: key = "no"
                    elif re.search(r"ชื่อวัตถุ|ช\?่อว", t): hdr_rows.add(ri)
                    if key:
                        hdr_rows.add(ri)
                        if key not in hdr:
                            hdr[key] = (c[0], c[2])
            if len(hdr) >= 5:
                cols = dict(hdr)
                if "no" not in cols:
                    cols["no"] = (tab.bbox[0], min(v[0] for v in cols.values()))
                body = [r for ri, r in enumerate(rows) if ri not in hdr_rows]
            elif cols:
                body = rows
            else:
                continue

            def col_of(c):
                xc = (c[0] + c[2]) / 2
                best, bd = None, 1e9
                for k, (a, b) in cols.items():
                    dist = 0 if a <= xc <= b else min(abs(xc - a), abs(xc - b))
                    if dist < bd:
                        best, bd = k, dist
                return best

            for bi, r in enumerate(body):
                vals, raw = {}, []
                for c in r.cells:
                    if not c:
                        continue
                    t = cell_text(pg, c)
                    if not t:
                        continue
                    k = col_of(c)
                    vals[k] = (vals.get(k, "") + " " + t).strip()
                    if k in ("chem", "inci"):
                        raw += [clean(fix_thai(x)) for x in clip_text(pg, c).split("\n") if x.strip()]
                if not vals:
                    continue
                no = vals.get("no", "").strip().strip("“”\"").rstrip(".")
                if no and re.match(r"^\d{1,3}[a-z]?$", no):
                    cur = {"no": no, "chem": "", "inci": "", "cas": "", "uses": [], "lines": [],
                           "src": amend, "file": fn, "page": pi + 1, "rect": list(r.bbox)}
                    entries.append(cur)
                elif cur is None:
                    continue
                elif cur["page"] == pi + 1:
                    rb = r.bbox
                    cur["rect"] = [min(cur["rect"][0], rb[0]), min(cur["rect"][1], rb[1]),
                                   max(cur["rect"][2], rb[2]), max(cur["rect"][3], rb[3])]
                cur["lines"] += [x for x in raw if not garbled(x)]
                for k in ("chem", "inci", "cas"):
                    if vals.get(k):
                        cur[k] = (cur[k] + " " + vals[k]).strip()
                if any(vals.get(k) for k in ("area", "max", "cond")):
                    # แถวแรกของหน้าใหม่ที่ไม่มีทั้งลำดับและความเข้มข้น = แถวเดิมที่ถูกตัดข้ามหน้า → ต่อท้ายแถวก่อน
                    if bi == 0 and not vals.get("no") and not vals.get("max") and cur["uses"] and cur["page"] != pi + 1                             and cur.get("_last_page") == pi:
                        for k in ("area", "cond"):
                            if vals.get(k):
                                cur["uses"][-1][k] = (cur["uses"][-1][k] + " " + vals[k]).strip()
                    else:
                        cur["uses"].append({k: vals.get(k, "") for k in ("area", "max", "cond")})
                cur["_last_page"] = pi + 1
    out = []
    for e in entries:
        if not (e["chem"] or e["inci"]):
            continue
        last = {}
        for u in e["uses"]:  # ช่องผสาน: ว่าง = เหมือนแถวก่อนหน้า
            for k in ("area", "max", "cond"):
                if u[k]:
                    last[k] = u[k]
                else:
                    u[k] = last.get(k, "")
        e["cas"] = sorted(set(CAS_RE.findall(e["cas"])))
        e["rect"] = [round(v, 1) for v in e["rect"]]
        # ชื่อที่ใช้จับคู่: แต่ละบรรทัดในช่องชื่อ + บรรทัดที่ต่อกัน (ชื่อยาวถูกตัดบรรทัด)
        e.pop("_last_page", None)
        ls = e.pop("lines")
        names = set(ls)
        for a, b in zip(ls, ls[1:]):
            names.add((a + b) if a.endswith("-") else (a + " " + b))
        e["names"] = sorted(n for n in names if len(n) > 2 and n != "-")
        out.append(e)
    return out


def parse_words(fn):
    d = pymupdf.open(os.path.join(REGS, fn))
    words = []
    for pi, pg in enumerate(d):
        set_page(pg)
        lines = page_lines(pg)
        head = " ".join(fix_thai(t) for _, t in lines[:12])
        if not re.search(r"ห\s*้\s*[ำา]มใช้|คำห้ามใช้|ค\s*[ำา]\s*/\s*ชื่อ", head):
            continue
        for bb, t in lines:
            t = t.strip()
            if not re.fullmatch(r"\d{1,3}", t):
                continue
            cands = [(nb[0] - bb[2], nb, nt) for nb, nt in lines
                     if abs((nb[1] + nb[3]) / 2 - (bb[1] + bb[3]) / 2) < 5 and nb[0] > bb[2] - 1
                     and not re.fullmatch(r"[\d ]+", nt.strip())]
            if not cands:
                continue
            _, nb, nt = min(cands, key=lambda c: c[0])
            if nb[0] - bb[2] > 160:
                continue
            w = clean(fix_thai(nt))
            words.append({"no": int(t), "word": w, "file": fn, "page": pi + 1,
                          "rect": [round(bb[0], 1), round(min(bb[1], nb[1]), 1),
                                   round(nb[2], 1), round(max(bb[3], nb[3]), 1)]})
    seen, out = set(), []
    for w in words:
        if w["no"] not in seen:
            seen.add(w["no"])
            out.append(w)
    return out


def parse_mentions(fn, skip_pages=()):
    """ชื่อสาร (ตัวพิมพ์ใหญ่) ที่ถูกกล่าวถึงในหลักเกณฑ์ อย. พร้อมหน้าและบรรทัด"""
    d = pymupdf.open(os.path.join(REGS, fn))
    out = []
    for pi, pg in enumerate(d):
        if pi + 1 in skip_pages:
            continue
        set_page(pg)
        for bb, t in page_lines(pg):
            for m in re.finditer(r"[A-Z0-9][A-Z0-9 ,\-/().'\[\]]{2,}[A-Z0-9)]", t):
                # ตัดเลขลำดับหน้าชื่อ เช่น "43. UREA", "(7) ..."
                name = re.sub(r"^\(?\d{1,3}[.)]\s*", "", m.group(0)).strip(" ,-/(")
                if len(re.sub(r"[^A-Z]", "", name)) < 4:
                    continue
                out.append({"text": name, "page": pi + 1, "line": clean(fix_thai(t)),
                            "rect": [round(v, 1) for v in bb]})
    return out


COND_KEYS = [  # (คำในหัวข้อ, key) — ลำดับสำคัญ: "สเปรย์อัดแก๊ส" ก่อน "สเปรย์"
    ("อัดแก๊ส", "aerosol"), ("ฉีดพ่น", "spray"), ("ต่ำกว่า 3 ปี", "child3"), ("ต่ำกว่า 10 ปี", "child10"),
    ("วัตถุประสงค์", "purpose"), ("แจ้งปริมาณ", "amount"),
]


def parse_conds(fn):
    """ตาราง "รายการสารที่ต้องเพิ่มเงื่อนไขประกอบการจดแจ้งหรือต่ออายุใบรับจดแจ้งเครื่องสำอาง"
    ซ้าย = เงื่อนไข (ช่องที่ต้องติ๊กตอนจดแจ้ง), ขวา = รายชื่อสาร"""
    d = pymupdf.open(os.path.join(REGS, fn))
    start = None
    for pi, pg in enumerate(d):
        t = pg.get_text()
        if "รายการสารที่ต้องเพิ่มเงื่อนไขประกอบการจดแจ้ง" in t and "ต่ำกว่า 3 ปี" in t:
            start = pi  # หน้าตารางจริง (ไม่ใช่สารบัญ)
            break
    if start is None:
        return []
    conds, cur = [], None
    for pi in range(start, len(d)):
        pg = d[pi]
        lines = []
        for b in pg.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                t = clean("".join(s["text"] for s in l["spans"]))
                if t:
                    lines.append((l["bbox"], t))
        heads, items = [], []
        for bb, t in lines:
            if bb[1] < 60 or "รายการสารที่ต้องเพิ่มเงื่อนไข" in t:
                continue
            (heads if bb[0] < 290 else items).append((bb, t))
        # หัวข้อหลายบรรทัด → รวมบรรทัดที่ห่างกันไม่เกิน 26pt
        merged = []
        for bb, t in sorted(heads, key=lambda x: x[0][1]):
            haskey = lambda s: any(w in s for w, _ in COND_KEYS)
            if merged and bb[1] - merged[-1][0][3] < 12 and not (haskey(merged[-1][1]) and haskey(t)):
                pb, pt = merged[-1]
                merged[-1] = ((pb[0], pb[1], max(pb[2], bb[2]), bb[3]), pt + " " + t)
            else:
                merged.append((bb, t))
        newheads = []
        for bb, t in merged:
            if "(ต่อ" in t:
                continue
            key = next((k for w, k in COND_KEYS if w in t), None)
            if key:
                newheads.append((bb[1] - 3, {"key": key, "title": t, "page": pi + 1,
                                             "rect": [round(v, 1) for v in bb], "items": []}))
        if not newheads and not cur:
            continue
        # รายชื่อ: "1." แยกบรรทัดกับชื่อ / ชื่อยาว 2 บรรทัด (บรรทัดต่อไม่มีเลข)
        rows = []
        for bb, t in sorted(items, key=lambda x: (round(x[0][1]), x[0][0])):
            m = re.match(r"^(\d{1,3})\.\s*(.*)$", t)
            if m:
                rows.append([bb, m.group(2).strip(), bb[1]])
            elif re.match(r"^-\s", t) or (rows and rows[-1][1].startswith("หรือ")):
                if rows:
                    rows[-1][1] += " " + t
            elif rows and (not rows[-1][1] or (bb[1] - rows[-1][0][3] < 12 and bb[0] > 320)):
                pb = rows[-1][0]
                rows[-1][0] = (min(pb[0], bb[0]), min(pb[1], bb[1]), max(pb[2], bb[2]), max(pb[3], bb[3]))
                rows[-1][1] = (rows[-1][1] + " " + t).strip()
        for bb, name, y in rows:
            owner = cur
            for hy, h in newheads:
                if y >= hy:
                    owner = h
            if owner is None or not re.search(r"[A-Z]{3}", name):
                continue
            owner["items"].append({"name": name, "page": pi + 1, "rect": [round(v, 1) for v in bb]})
        for _, h in newheads:
            conds.append(h)
        if newheads:
            cur = newheads[-1][1]
    return conds


def build():
    db = {"version": datetime.date.today().isoformat()}
    learn_gids(["restricted-2561-amend1-9.pdf", "banned-2566-update-2568.pdf", "forbidden-words.pdf"])
    db["banned"] = parse_banned("banned-2566-update-2568.pdf", "บัญชีวัตถุห้ามใช้ พ.ศ. 2566 (ปรับปรุงถึง ม.ค. 2568)")
    last = {}
    for i, b in enumerate(db["banned"]):  # ลำดับเดิมซ้ำ = ประกาศแก้ไขภายหลังใช้แทน
        if b["no"] in last:
            db["banned"][last[b["no"]]]["superseded"] = True
        last[b["no"]] = i
    db["restricted"] = parse_restricted("restricted-2561-amend1-9.pdf")
    db["words"] = parse_words("forbidden-words.pdf")
    db["mentions"] = parse_mentions("forbidden-words.pdf", {w["page"] for w in db["words"]})
    db["conds"] = parse_conds("forbidden-words.pdf")
    db["sources"] = {
        "banned-2566-update-2568.pdf": "ประกาศกระทรวงสาธารณสุข เรื่อง ชื่อวัตถุที่ห้ามใช้เป็นส่วนผสมในการผลิตเครื่องสำอาง พ.ศ. 2566 (รวมฉบับแก้ไขถึง 31 ม.ค. 2568)",
        "restricted-2561-amend1-9.pdf": "ประกาศกระทรวงสาธารณสุข เรื่อง กำหนดชื่อ ปริมาณ และเงื่อนไขของวัตถุที่อาจใช้เป็นส่วนผสมในการผลิตเครื่องสำอาง พ.ศ. 2561 (รวมฉบับแก้ไขที่ 1–9)",
        "forbidden-words.pdf": "แนวทางการพิจารณารับจดแจ้ง / คำห้ามใช้ในชื่อเครื่องสำอาง (ฉบับปรับปรุง 2 ธ.ค. 2564)",
    }
    return db


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    db = build()
    print("banned", len(db["banned"]), "restricted", len(db["restricted"]),
          "words", len(db["words"]), "mentions", len(db["mentions"]))
    with open(os.path.join(ROOT, "data", "regdb.json"), "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, separators=(",", ":"))

"""ตรวจกฎสำคัญของโปรแกรม + ฐานข้อมูล อย. (ไม่ใช้ไฟล์ลูกค้า) — รันก่อนออกเวอร์ชันทุกครั้ง
    python tools/selfcheck.py        (ออกรหัส 1 ถ้ามีข้อไม่ผ่าน)"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
import core  # noqa: E402

FAIL = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ((" — " + str(detail)) if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    # ---- หัวตาราง / ชื่อสาร
    m = core._map_header([("No", 0), ("I N G R E D I E N T", 1)])
    check("หัวตารางเว้นวรรคทีละตัวอักษร", m.get("inci") == 1 and m.get("no") == 0, m)
    m = core._map_header([("INCI Name", 0), ("Japanese name", 1), ("CAS No.", 2), ("%", 3)])
    check("หัวตารางสูตรปกติ", (m.get("inci"), m.get("jp"), m.get("cas"), m.get("pct")) == (0, 1, 2, 3), m)
    alts = core.banned_alts("(2-Isopropylpent-4-enoyl)urea")
    check("วงเล็บในชื่อเคมีไม่ถูกตัดเหลือ urea", not any(core.norm_latin(a) == "urea" for a in alts), alts)
    check("ตัด ', if it contains' ออกจากชื่อ", "Butane" in core.banned_alts("Butane, if it contains ≥0.1% Butadiene"))
    check("สารละเว้นฉลากญี่ปุ่น (ชื่อ)", (core.omit_jp(["Sodium Chloride"]) or {}).get("inci") == "Sodium Chloride")
    check("สารละเว้นฉลากญี่ปุ่น (CAS)", core.omit_jp([], ["60-12-8"]) is not None)
    check("สารทั่วไปไม่ใช่สารละเว้น", core.omit_jp(["Glycerin"]) is None)
    check("norm: ひらがな/ขีด/ช่องว่าง", core.norm("ＰＥＧ－50 ") == core.norm("PEG-50"))

    # ---- ข้อมูลที่ส่งออกเน็ต: ปริมาณ/% ต้องถูกตัดก่อนส่ง แต่ตัวเลขที่เป็นส่วนของชื่อสารต้องอยู่
    for a, b in (("GLYCERIN 12.5%", "GLYCERIN"), ("WATER (70.25 %)", "WATER"), ("Sodium Chloride 0.0000085％", "Sodium Chloride"),
                 ("Butadiene 10 ppm", "Butadiene"), ("Niacinamide 2% w/w", "Niacinamide"),
                 ("PEG-50 HYDROGENATED CASTOR OIL", "PEG-50 HYDROGENATED CASTOR OIL"), ("1,2-HEXANEDIOL", "1,2-HEXANEDIOL"),
                 ("CI 77947", "CI 77947"), ("C13-14 ISOALKANE", "C13-14 ISOALKANE"), ("東京都港区北青山3-5-17", "東京都港区北青山3-5-17")):
        check("ไม่ส่งปริมาณออกเน็ต: " + a, core.no_pct(a) == b, core.no_pct(a))

    # ---- ปริมาณ (%) จากไฟล์สูตร
    for a, b in (("12.5 %", 12.5), ("5E-05", 0.00005), ("1e-05", 0.00001), ("0,5", 0.5), ("<0.1", 0.1), ("q.s.", None)):
        check("อ่าน %: " + a, core._clean_pct(a) == b, core._clean_pct(a))

    class _C:
        def __init__(self, v, f="General"):
            self.value, self.number_format = v, f
    check("Excel ช่องรูปแบบ % (0.05 = 5%)", core._clean_pct(core._cell_str(_C(0.05, "0.00%"))) == 5.0, core._cell_str(_C(0.05, "0.00%")))
    check("Excel เลขเล็กมากไม่กลายเป็น 5%", core._clean_pct(core._cell_str(_C(0.00005))) == 0.00005, core._cell_str(_C(0.00005)))
    check("Excel เลขเต็ม/ข้อความคงเดิม", (core._cell_str(_C(3)), core._cell_str(_C(" Water ")), core._cell_str(_C(None))) == ("3", "Water", ""))

    # ---- จับคู่ชื่อ ฉลาก ↔ สูตร
    def cmp(label, formula):
        lab = {"items": [{"text": t, "marks": [], "pos": i} for i, t in enumerate(label)]}
        rows = [{"inci": n, "jp": j, "th": "", "cas": [], "pct": p, "names": [x for x in (n, j) if x], "label": n or j, "idx": i}
                for i, (n, j, p) in enumerate(formula)]
        return core.compare(lab, rows)
    st = lambda r: [x["status"] for x in r["results"]]
    r = cmp(["Caprylic/Capric Glycerides"], [("Caprylic/Capric Triglyceride", "", 5)])
    check("ชื่อที่มี / ร่วมกันแค่ชิ้นเดียวไม่นับว่าตรง (Caprylic/Capric …)", st(r) != ["ok"], st(r))
    r = cmp(["(アクリレーツ/メタクリル酸ステアレス-20)コポリマー"], [("", "(アクリレーツ/アクリル酸アルキル(C10-30))クロスポリマー", 0.5)])
    check("โคพอลิเมอร์ญี่ปุ่นคนละตัวไม่นับว่าตรง", st(r) != ["ok"], st(r))
    r = cmp(["Aqua (Water)", "Parfum", "Titanium Dioxide", "Vitamin E (Tocopherol)", "BG", "Aqua/Water/Eau"],
            [("Water", "", None), ("Fragrance (Parfum)", "", None), ("CI 77891 (Titanium Dioxide)", "", None),
             ("Tocopherol (Vitamin E)", "", None), ("Butylene Glycol", "", None), ("WATER (AQUA)", "", None)])
    check("ชื่อเรียกอื่นในวงเล็บ / คำพ้อง ยังตรงกัน", st(r) == ["ok"] * 6, st(r))
    r = cmp(["Glycerin", "Water", "Niacinamide"], [("Water", "", 80), ("Glycerin", "", 0.5), ("Niacinamide", "", 5)])
    check("ลำดับ: สาร <1% อยู่หน้าสาร ≥1% ต้องเตือน", r["summary"]["order"] == 1 and bool(r["results"][0].get("order_warn")), r["summary"])
    r = cmp(["Water", "Niacinamide", "Tocopherol", "Glycerin"], [("Water", "", 80), ("Niacinamide", "", 5), ("Tocopherol", "", 0.1), ("Glycerin", "", 0.5)])
    check("ลำดับ: สาร <1% สลับกันเองไม่เตือน", r["summary"]["order"] == 0, r["summary"])

    # ---- แยกรายการบนฉลาก: เลขตำแหน่ง 1,2- ไม่ใช่ตัวคั่น
    lc = lambda t, st_, i: core.locant_comma(t, st_, i)
    check("1,2-Hexanediol ไม่ถูกตัดที่ ,", lc("Water, 1,2-Hexanediol", 6, 8) and not lc("Water, 1,2-Hexanediol", 0, 5))
    check("PEG-8, 1,2-… ตัดหลัง PEG-8", not lc("PEG-8,1,2-Hexanediol", 0, 5) and lc("PEG-8,1,2-Hexanediol", 6, 7))
    check("CI 77891, CI 77492 ยังตัดตามปกติ", not lc("CI 77891,CI 77492", 0, 8))
    import pymupdf, tempfile
    with tempfile.TemporaryDirectory() as td:
        pdf = pymupdf.open()
        pg = pdf.new_page()
        pg.insert_text((50, 100), "Ingredients: Water, Glycerin, 1,2-Hexanediol, Tocopherol (Vitamin E, natural), CI 77891.", fontsize=8)
        pg.insert_text((50, 140), "COMPOSITION: see above. ACNE CONTROL CREAM", fontsize=8)
        fp = os.path.join(td, "label.pdf")
        pdf.save(fp)
        doc = core.Doc(fp)
        lab = core.extract_label(doc)
        got = [i["text"] for i in lab["items"]]
        check("ฉลาก: รายการมี 1,2-Hexanediol เป็นชื่อเดียว", got == ["Water", "Glycerin", "1,2-Hexanediol", "Tocopherol (Vitamin E, natural)", "CI 77891"], got)
        rows = [{"inci": n, "jp": "", "th": "", "cas": [], "pct": None, "names": [n], "label": n, "idx": i}
                for i, n in enumerate(["Water", "Glycerin", "1,2-Hexanediol", "Tocopherol", "CI 77891"])]
        r = core.compare(lab, rows)
        check("ฉลาก: 'Tocopherol (Vitamin E, natural)' ไม่ถูกแยกเป็นชื่อเกิน", st(r) == ["ok"] * 5, [(x["status"], x["label_text"]) for x in r["results"]])
        reg0 = core.RegDB()
        rc = core.reg_check(doc, reg0)
        check("ฉลากที่มีคำว่า Composition ยังตรวจคำห้ามใช้", rc["mode"] == "label" and rc["summary"]["words"] >= 1, rc["summary"])

    # ---- ฐานข้อมูล อย.
    with open(os.path.join(ROOT, "data", "regdb.json"), encoding="utf-8") as f:
        raw = f.read()
    db = json.loads(raw)
    check("ฐานข้อมูล: ไม่มีข้อความ 'อ่านไม่ได้'", "อ่านไม่ได้" not in raw, raw.count("อ่านไม่ได้"))
    check("ฐานข้อมูล: ไม่มีอักษรที่ถอดไม่ได้ (U+FFFD)", "�" not in raw, raw.count("�"))
    check("ฐานข้อมูล: จำนวนรายการ", len(db["banned"]) >= 1660 and len(db["restricted"]) >= 245 and len(db["words"]) >= 430,
          (len(db["banned"]), len(db["restricted"]), len(db["words"])))
    garble = sum(raw.count(c) for c in "@Ö×Üèðîê")
    check("ฐานข้อมูล: ไม่มีข้อความฟอนต์เพี้ยน", garble < 5, garble)

    reg = core.RegDB()
    reg.db = db
    reg._index()
    kinds = lambda names, cas=(): {(h["kind"], h["entry"]["no"]) for h in reg.lookup(list(names), list(cas))
                                   if not h["entry"].get("superseded")}
    check("Urea ไม่ใช่วัตถุห้ามใช้", not any(k == "banned" for k, _ in kinds(["Urea"])), kinds(["Urea"]))
    check("Cyclotetrasiloxane (D4) = ห้ามใช้ ลำดับ 1613", ("banned", "1613") in kinds(["Cyclotetrasiloxane"]))
    check("Dioxane = ห้ามใช้ (CAS)", any(k == "banned" for k, _ in kinds([], ["123-91-1"])))
    ti = kinds(["Titanium Dioxide"])
    check("Titanium Dioxide = วัตถุที่อาจใช้ 212a", ("restricted", "212a") in ti, ti)
    e = next(r for r in db["restricted"] if r["no"] == "212a")
    check("212a: อ่านเงื่อนไขภาษาไทยได้", any(u["max"] == "25%" and "ผิวหน้า" in u["area"] and "pigmentary" in u["cond"]
                                            for u in e["uses"]), e["uses"][:1])
    check("212a: แถวที่ตัดข้ามหน้าต่อกัน", any(u["max"] == "1.1%" and "ช่างทำผม" in u["area"] for u in e["uses"]),
          [u["area"] for u in e["uses"]])
    ch = lambda n: {(db["conds"][ci]["key"], bool(e.get("maybe"))) for ci, e in reg.cond_hits([n])}
    check("Zinc Oxide (ไม่บอกเกรด) = เตือนเงื่อนไขสเปรย์แบบ 'ถ้าเป็นนาโน'", ("spray", True) in ch("Zinc Oxide"), ch("Zinc Oxide"))
    check("Titanium Dioxide (ไม่บอกเกรด) = เตือนแบบ 'ถ้าเป็นนาโน'", ("spray", True) in ch("TITANIUM DIOXIDE"), ch("TITANIUM DIOXIDE"))
    check("Zinc Oxide (Nano) = ต้องติ๊กแน่นอน", ("spray", False) in ch("Zinc Oxide (Nano)"), ch("Zinc Oxide (Nano)"))
    check("Triclosan = ต้องติ๊กแน่นอน", ("spray", False) in ch("Triclosan"), ch("Triclosan"))
    check("Glycerin ไม่มีเงื่อนไขสเปรย์", not any(k == "spray" for k, _ in ch("Glycerin")), ch("Glycerin"))
    check("Water / Glycerin ไม่ติดบัญชี", not kinds(["Water"]) and not kinds(["Glycerin"]))

    print("\n%d ข้อไม่ผ่าน" % len(FAIL) if FAIL else "\nผ่านทุกข้อ")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())

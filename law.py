"""Local search over Vietnamese legal texts. Run `law.py -h` for commands; AGENTS.md has the usage rules."""
import argparse, datetime as dt, glob, http.cookiejar, os, re, sqlite3, sys, time, unicodedata, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent
DB = ROOT / "data" / "law.db"
SITE = "https://congbao.chinhphu.vn"
SECTIONS = {"luat": "luat-l13", "nghi-dinh": "nghi-dinh-l1", "nghi-quyet": "nghi-quyet-l6", "quyet-dinh": "quyet-dinh-l2", "thong-tu": "thong-tu-l3", "hop-nhat": "van-ban-hop-nhat-l7"}
PORTAL = "https://vanban.chinhphu.vn/he-thong-van-ban?classid=1&mode=1&typegroupid="
# The portal publishes weeks before the gazette, but often as scans, so it runs last and only fills gaps.
SECTIONS |= {"cp-luat": 3, "cp-nghi-dinh": 4, "cp-thong-tu": 6}
TYPES = {"luat": "Luật", "nghi-dinh": "Nghị định", "nghi-quyet": "Nghị quyết", "quyet-dinh": "Quyết định", "thong-tu": "Thông tư", "hop-nhat": "Văn bản hợp nhất"}
NUM = re.compile(r"\b\d{1,5}/(?:\d{4}/)?(?:VBHN|[A-ZĐ]{2,}[A-ZĐ0-9]*)(?:-[A-ZĐ0-9]+)*")
EFFECT = re.compile(r"sửa đổi|bổ sung|thay thế|bãi bỏ|hết hiệu lực", re.I)
STOP = set("là và của có thì được không gì như nào phải cho các những một này khi hay hoặc với tôi trong về theo bị đã sẽ để từ".split())
TONES = {"oa": "òa óa ỏa õa ọa", "oe": "òe óe ỏe õe ọe", "uy": "ùy úy ủy ũy ụy"}
NEW2OLD = {}
for base, olds in TONES.items():
    for old, mark in zip(olds.split(), ["\u0300", "\u0301", "\u0309", "\u0303", "\u0323"]):
        NEW2OLD[base[0] + unicodedata.normalize("NFC", base[1] + mark)] = old
TONE_RE = re.compile(r"(?<!q)(" + "|".join(NEW2OLD) + r")(?!\w)")


def norm(s):
    """Lowercase NFC, with one spelling for tone marks (hoà -> hòa), so both spellings match."""
    return TONE_RE.sub(lambda m: NEW2OLD[m[1]], unicodedata.normalize("NFC", s).lower())


def key(s):
    # The government sites sometimes type Cyrillic letters that look like Latin ones.
    s = unicodedata.normalize("NFC", s or "").upper().strip().translate(str.maketrans("АВСЕНКМОРТХÐ", "ABCEHKMOPTXĐ"))
    s = re.sub(r"^\D+", "", s)
    return re.sub(r"\s+", "", s).replace("ND-CP", "NĐ-CP").replace("QD-TTG", "QĐ-TTG")


def iso(s):
    m = re.search(r"(\d\d)/(\d\d)/(\d{4})", s or "")
    return f"{m[3]}-{m[2]}-{m[1]}" if m else (s if re.match(r"\d{4}-\d\d-\d\d", s or "") else None)


# The snapshot marks these as expired, but the National Assembly Office published a consolidated text
# (19/VBHN-VPQH, 2026-02-12) and Law 53/2026/QH16 still amends the law.
WRONG_DEAD = {"41/2024/QH15"}
LINK = re.compile(r"\[([^\]\n]*)\]\([^)\n]*\)")


def clean(s):
    s = LINK.sub(r"\1", s or "")
    s = re.sub(r"\\([\\_*.\-()\[\]#+>])", r"\1", unicodedata.normalize("NFC", s or "")).replace("*", "")
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"_{3,}", "", s)).strip()


ART = re.compile(r"^[\s#]*Điều\s+(\d+[a-zđ]?)\s*[.:]\s*(.*)", re.I)


def split(text, size=3500):
    """Return (article, heading, text) chunks. Quoted articles inside an amending law stay in their parent."""
    out, art, head, buf = [], "", "", []

    def flush():
        cur = ""
        for line in buf:
            if cur and len(cur) + len(line) > size:
                out.append((art, head, cur)); cur = ""
            cur += line + "\n"
        if cur.strip():
            out.append((art, head, cur))
    quoted = last = 0
    for line in text.split("\n"):
        m = ART.match(line)
        # A lost closing quote (common in scans) must not hide the articles that follow.
        number = int(re.match(r"\d+", m[1])[0]) if m else 0
        if m and (quoted <= 0 or number == last + 1 and m[1].isdigit()):
            quoted, last = 0, number
            flush(); buf = []; art, head = m[1].lower(), m[2].strip()[:200]
        quoted = max(0, quoted + line.count("“") - line.count("”"))
        if quoted > 3:
            quoted = 0
        buf.append(line.strip())
    flush()
    return out


def ocr(doc):
    import tesserocr
    from PIL import Image
    with tesserocr.PyTessBaseAPI(path=str(ROOT / "data" / "tessdata"), lang="vie") as api:
        out = []
        for page in doc:
            px = page.get_pixmap(dpi=200, colorspace="gray")
            api.SetImage(Image.frombytes("L", (px.width, px.height), px.samples)); api.SetSourceResolution(200)
            out.append(api.GetUTF8Text())
    t = re.sub(r"(?i)(sửa )đ[ồốôỗộ]i", r"\1đổi", "\n".join(out))
    return re.sub(r"(?i)\b(b)[ồốôỗộ]( sung)", r"\1ổ\2", t)


def pdf_text(data, use_ocr=True):
    """Return (text, used_ocr)."""
    import pymupdf
    with pymupdf.open(stream=data, filetype="pdf") as d:
        raw = "\n".join(p.get_text() for p in d)
        scan = len(raw) < 250 * len(d)
        if scan and use_ocr:
            raw = ocr(d)
    return tidy(raw), scan


def tidy(raw):
    """Join wrapped lines. Keep one line for each clause or point."""
    out = []
    for line in unicodedata.normalize("NFC", raw).split("\n"):
        line = line.strip()
        if not line or re.fullmatch(r"\d{1,4}", line) or re.match(r"(\d+\s+)?CÔNG BÁO/Số", line):
            continue
        new = re.match(r"(“?\s*Điều \d|Chương [IVX\d]|Mục \d|\d+[a-zđ]?\.\s|[a-zđ]\)\s|[-–+“]|[A-ZĐ ]{6,}$)", line)
        if out and not new and not re.search(r"[.;:”]$", out[-1]):
            out[-1] += " " + line
        else:
            out.append(line)
    return "\n".join(out)


def connect():
    DB.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(DB, timeout=180)
    c.executescript("""
    create table if not exists docs(id integer primary key, key text, number text, title text, type text, agency text,
      issued text, effective text, expired text, status text, base text, source text, url text, fetched text, chars int);
    create index if not exists docs_key on docs(key); create index if not exists docs_base on docs(base);
    create table if not exists chunks(id integer primary key, doc int, article text, heading text, text text);
    create index if not exists chunks_doc on chunks(doc, article);
    create table if not exists refs(doc int, target text, line text);
    create index if not exists refs_target on refs(target);
    create index if not exists refs_doc on refs(doc);
    create table if not exists meta(k text primary key, v text);
    create virtual table if not exists fts using fts5(title, heading, body, content='', tokenize="unicode61 remove_diacritics 0");
    """)
    return c


def add(c, d, text):
    k, vbhn = key(d["number"]), "VBHN" in key(d["number"]) or "hợp nhất" in (d["type"] or "").lower()
    base = next((key(n) for n in NUM.findall(text[:6000]) if key(n) != k and "VBHN" not in n), None) if vbhn else None
    cur = c.execute("insert into docs(key,number,title,type,agency,issued,effective,expired,status,base,source,url,fetched,chars) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (k, d["number"], d["title"], d["type"], d.get("agency"), d.get("issued"), d.get("effective"), d.get("expired"), d.get("status"),
         base, d["source"], d["url"], d["fetched"], len(text)))
    i = cur.lastrowid
    for art, head, body in split(text):
        r = c.execute("insert into chunks(doc,article,heading,text) values(?,?,?,?)", (i, art, head, body)).lastrowid
        c.execute("insert into fts(rowid,title,heading,body) values(?,?,?,?)", (r, norm(f"{d['type']} {d['title']}"), norm(head), norm(body)))
    if not vbhn:
        seen = {k}
        for line in text.split("\n"):
            if EFFECT.search(line) and not line.lstrip().lower().startswith("căn cứ"):
                for n in NUM.findall(line):
                    if key(n) not in seen:
                        seen.add(key(n)); p = line.find(n)
                        c.execute("insert into refs values(?,?,?)", (i, key(n), line[max(0, p - 160):p + 160]))
    return i


def own_number(title, text):
    """Find the number of a document whose source record has no number."""
    m = re.search(r"^[ \t]*(?:Luật |Bộ luật )?số[ \t]*:[ \t]*(" + NUM.pattern + ")", text, re.I | re.M) or re.search(r"^(?:Bộ )?(?:Luật|Nghị định|Nghị quyết|Thông tư|Pháp lệnh|Quyết định)[^\d]{0,160}số\s*(" + NUM.pattern + ")", title, re.I)
    return m[1] if m else None


def cmd_build(a):
    import pyarrow.parquet as pq
    c = connect()
    # A law and a resolution of one National Assembly can share a number, so the key alone is not unique.
    have = {(d["key"], is_law(d)) for d in rows(c, "select key,type,title from docs")}
    extra = {}
    for r in pq.read_table(ROOT / "data/raw/th1nhng0/metadata.parquet").to_pylist():
        extra.setdefault(key(r["so_ky_hieu"]), []).append(r)
    n = 0
    for f in sorted(glob.glob(str(ROOT / "data/raw/billpham/*.parquet"))):
        for batch in pq.ParquetFile(f).iter_batches(500):
            for r in batch.to_pylist():
                r["so_ky_hieu"] = r["so_ky_hieu"] or own_number(clean(r["tieu_de"]), clean(r["noi_dung"][:900]))
                k = key(r["so_ky_hieu"])
                if (k, is_law(dict(type=r["loai_van_ban"] or "", title=clean(r["tieu_de"])))) in have:
                    continue
                if not re.match(r"\d", k) or re.search(r"UB|HĐND|HDND", k):
                    continue
                m = [e for e in extra.get(k, []) if not r["loai_van_ban"] or e["loai_van_ban"] == r["loai_van_ban"]]
                m = m[0] if len(m) == 1 else {}
                if k in WRONG_DEAD:
                    r["tinh_trang"], r["ngay_het_hieu_luc"], m = "Hết hiệu lực một phần", None, {}
                dead = r["tinh_trang"] == "Hết hiệu lực toàn bộ"
                add(c, dict(number=r["so_ky_hieu"], title=clean(r["tieu_de"])[:600], type=r["loai_van_ban"] or m.get("loai_van_ban") or "",
                    agency=m.get("co_quan_ban_hanh") or (r["co_quan_ban_hanh"] or "").split(" / ")[0], issued=r["ngay_ban_hanh"] or iso(m.get("ngay_ban_hanh")),
                    effective=r["ngay_hieu_luc"] or iso(m.get("ngay_co_hieu_luc")), expired=r["ngay_het_hieu_luc"] or iso(m.get("ngay_het_hieu_luc")),
                    status=r["tinh_trang"] or m.get("tinh_trang_hieu_luc"), source="vbpl.vn (snapshot 2026-10-14)", url=r["url"], fetched="2026-10-14"),
                    "" if dead else clean(r["noi_dung"]))
                n += 1
        c.commit()
    c.commit()
    print("documents", n)


def fetch(url, tries=3):
    for i in range(tries):
        try:
            q = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (law-reader)"})
            return urllib.request.urlopen(q, timeout=60).read()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2 * (i + 1))


def listing(section, page):
    from bs4 import BeautifulSoup
    s = BeautifulSoup(fetch(f"{SITE}/van-ban-dang-cong-bao/{section}/trang-{page}.htm"), "html.parser")
    out = []
    for b in s.select("div.item--vb"):
        t, days = b.select_one("a.sapo"), re.findall(r"\d\d/\d\d/\d{4}", b.select_one("span.days").get_text() if b.select_one("span.days") else "")
        files = list(dict.fromkeys(x["href"] for x in b.select("div.lstdowload a[href]")))
        if t:
            out.append(dict(number=b.select_one("span.kh").get_text().split(":", 1)[1].strip(), title=" ".join(t.get_text().split()), url=SITE + t["href"],
                issued=iso(days[0]) if days else None, effective=iso(days[1]) if len(days) > 1 else None, files=files))
    return out


def gazette(section):
    page = 1
    while items := listing(section, page):
        yield items
        page += 1


def portal(group):
    from bs4 import BeautifulSoup
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", "Mozilla/5.0 (law-reader)")]
    url, form, page = PORTAL + str(group), None, 1
    while True:
        s = BeautifulSoup(op.open(url, urllib.parse.urlencode(form).encode() if form else None, timeout=60).read(), "html.parser")
        items = []
        for tr in s.select("table.search-result tr"):
            code = tr.select_one(".code")
            if code and not re.search(r"L-CTN|UBND|HĐND", code.get_text()):
                a = tr.find("a", href=re.compile("docid="))
                items.append(dict(number=code.get_text(strip=True), title=tr.select_one(".substract").get_text(" ", strip=True), issued=iso(tr.select_one(".issued-date").get_text()),
                    effective=None, url="https://vanban.chinhphu.vn" + a["href"], files=[x["href"] for x in tr.select(".bl-doc-file a[href]")]))
        yield items
        page += 1
        if f"Page${page}" not in str(s):
            return
        form = {i["name"]: i.get("value", "") for i in s.select("form input[type=hidden]") if i.get("name")}
        form |= {"__EVENTTARGET": "ctrl_191017_163$grvDocument", "__EVENTARGUMENT": f"Page${page}"}


def effective_date(text):
    """Read the effective date from the final clauses, for sources that do not list it."""
    day = r"có hiệu lực (?:thi hành )?(?:kể )?từ ngày\s+(\d{1,2})\s*(?:tháng|/)\s*(\d{1,2})\s*(?:năm|/)\s*(\d{4})"
    # Later sentences often give other dates for single articles, so the sentence about the whole document wins.
    m = re.search(r"(?:Luật|Bộ luật|Nghị định|Nghị quyết|Thông tư|Quyết định) này " + day, text) or re.search(day, text)
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}" if m else None


def cmd_update(a):
    c = connect()
    row = c.execute("select v from meta where k='updated'").fetchone()
    since = a.since or (str(dt.date.fromisoformat(row[0]) - dt.timedelta(21)) if row else "2026-04-01")
    today, failed, added = str(dt.date.today()), [], 0

    def get(d):
        try:
            text = ""
            for u in [u for u in d["files"] if ".pdf" in u.lower()]:
                t, scan = pdf_text(fetch(u), not a.no_ocr)
                text += "\n" + t; d["scan"] = d.get("scan") or scan
            d["effective"] = d["effective"] or effective_date(text)
            return d, text.strip(), None
        except Exception as e:
            return d, "", str(e)
    with ThreadPoolExecutor(a.threads) as pool:
        for name in a.sections.split(","):
            sec, page, count, official = SECTIONS[name], 0, 0, not name.startswith("cp-")
            for items in gazette(sec) if official else portal(sec):
                page += 1
                todo = []
                for d in items:
                    if d["issued"] and d["issued"] < since:
                        continue
                    old = c.execute("select id,chars,issued,source from docs where key=?", (key(d["number"]),)).fetchall()
                    same = [o for o in old if not o[2] or not d["issued"] or o[2] == d["issued"]]
                    if same and all("vbpl" in o[3] and not o[1] for o in same):
                        continue  # stored without text because it is no longer in force
                    if same and (all(o[1] < 500 for o in same) or official and all("OCR" in o[3] for o in same)):
                        d["replaces"] = [o[0] for o in same]; todo.append(d)
                    elif any((o[1] or 0) > 500 for o in same):
                        c.execute("update docs set issued=coalesce(issued,?), effective=coalesce(effective,?) where id=?", (d["issued"], d["effective"], same[0][0]))
                    else:
                        todo.append(d)
                c.commit()  # release the write lock before the slow downloads
                for d, text, err in pool.map(get, todo):
                    if err or len(text) < 300 or d.get("scan") and a.no_ocr:
                        failed.append((d["number"], err or "no text layer (scan)", d["url"]))
                    d.update(type=TYPES[name.removeprefix("cp-")], fetched=today,
                        source=("congbao.chinhphu.vn" if official else "vanban.chinhphu.vn") + (" (OCR, có thể sai chữ)" if d.get("scan") else ""))
                    if not err and not (d.get("scan") and a.no_ocr):
                        for o in d.get("replaces", []):
                            c.execute("update chunks set doc=-doc where doc=?", (o,)); c.execute("delete from refs where doc=?", (o,)); c.execute("delete from docs where id=?", (o,))
                        add(c, d, text); added += 1; count += 1
                    c.commit()
                if page >= a.max_pages or (items and all(d["issued"] and d["issued"] < since for d in items)):
                    break
            print(f"{name}: {count} new, {page} pages", flush=True)
    if not a.partial:
        c.execute("insert or replace into meta values('updated',?)", (today,))
    c.commit()
    print("added", added, "failed", len(failed))
    for f in failed:
        print("  FAILED", *f)


def state(d, on):
    """Status on a date. The stored status is a snapshot, so dates win over it."""
    if d["expired"] and d["expired"] <= on:
        return f"HẾT HIỆU LỰC từ {d['expired']}"
    if d["effective"] and d["effective"] > on:
        return f"CHƯA CÓ HIỆU LỰC (từ {d['effective']})"
    if d["base"]:
        return "Bản hợp nhất (để tra cứu; văn bản gốc mới có giá trị áp dụng)"
    if d["status"] == "Chưa có hiệu lực":
        return f"Còn hiệu lực (từ {d['effective']})"
    if d["status"] and d["status"] != "Chưa xác định":
        return d["status"]
    return f"Đã có hiệu lực từ {d['effective'] or '(chưa rõ ngày)'}; chưa kiểm tra bị sửa hay thay thế, chạy status"


def rows(c, sql, args=()):
    q = c.execute(sql, args); names = [x[0] for x in q.description]
    return [dict(zip(names, r)) for r in q]


def label(d):
    t = d["title"]
    return t if norm(t).startswith(norm(d["type"] or "")) else f"{d['type']} {t}"


def is_law(d):
    return bool(re.match("(bộ )?luật|pháp lệnh|hiến pháp", norm(label(d))))


def newest_vbhn(c, k):
    r = rows(c, "select * from docs where base=? and chars>500 order by issued desc limit 1", (k,))
    return r[0] if r else None


def query(q):
    words = re.findall(r"\w+", norm(q)); parts, run = [], []
    for w in words + ["là"]:
        if w in STOP:
            parts += [f'"{x} {y}"' for x, y in zip(run, run[1:])] or [f'"{x}"' for x in run]
            run = []
        else:
            run.append(w)
    return " OR ".join(dict.fromkeys(parts)) or " OR ".join(f'"{w}"' for w in words)


def search(c, q, on, limit=8, typ=None, only=None, include_dead=False):
    sql = """select d.*, k.id cid, k.article, k.heading, k.text, bm25(fts,3,4,1) s from fts join chunks k on k.id=fts.rowid join docs d on d.id=k.doc
             where fts match ? """ + (" and d.key=?" if only else "") + " order by s limit 600"
    res, per = [], {}
    latest = {}
    for r in rows(c, sql, (query(q), key(only)) if only else (query(q),)):
        r["state"] = state(r, on)
        if not include_dead and r["state"].startswith("HẾT"):
            continue
        if typ and norm(typ) not in norm(r["type"] + " " + r["title"]):
            continue
        if r["base"]:
            if r["base"] not in latest:
                latest[r["base"]] = newest_vbhn(c, r["base"])["id"]
            if latest[r["base"]] != r["id"]:
                continue
        t, w = norm(label(r)), 0.8
        for p, v in (("luật", 1.35), ("bộ luật", 1.35), ("nghị định", 1.2), ("văn bản hợp nhất", 1.2), ("thông tư", 1.0)):
            if t.startswith(p):
                w = v
        # Old documents are often dead in practice while the source still calls them valid.
        age = dt.date.today().year - int((r["issued"] or "2015")[:4])
        r["score"] = -r["s"] * w * max(0.5, 1 - 0.03 * age)
        res.append(r)
    out = []
    for r in sorted(res, key=lambda r: -r["score"]):
        if only or per.get(r["id"], 0) < 2:
            per[r["id"]] = per.get(r["id"], 0) + 1; out.append(r)
        if len(out) == limit:
            break
    return out


def cmd_search(a):
    c = connect()
    for i, r in enumerate(search(c, a.query, a.on, a.limit, a.type, a.doc, a.dead), 1):
        print(f"\n[{i}] {name(r)} — Điều {r['article'] or '(mở đầu/phụ lục)'}. {r['heading']}\n    {label(r)[:170]}\n    {r['state']} | ban hành {r['issued']} | {r['url']}")
        v = newest_vbhn(c, r["key"]) if not r["base"] else None
        if v:
            print(f"    Có bản hợp nhất mới nhất: {name(v)} ({v['issued']})")
        words = [w for w in re.findall(r"\w+", norm(a.query)) if w not in STOP]
        lines = sorted(r["text"].split("\n"), key=lambda l: -sum(w in norm(l) for w in words))[:2]
        for l in lines:
            print("    >", l[:350])


def name(d):
    return f"{d['number']}@{d['issued'][:4]}" if d["base"] and d["issued"] else d["number"]


def pick(c, number):
    number, _, year = number.partition("@")
    d = [x for x in rows(c, "select * from docs where key=? order by chars desc", (key(number),)) if not year or (x["issued"] or "").startswith(year)]
    if not d:
        sys.exit(f"Không có {number} trong kho. Tra trên web, rồi ghi rõ nguồn.")
    return sorted(d, key=lambda d: not is_law(d))


def cmd_get(a):
    c = connect(); found = pick(c, a.number); d = found[0]
    # Consolidated texts restart their numbers each year, so a guess could open the wrong law.
    if d["base"] and any(o["base"] != d["base"] for o in found[1:]):
        sys.exit("Số này dùng cho nhiều văn bản. Chọn năm:\n" + "\n".join(f"  {name(o)} — {label(o)[:120]} ({o['issued']})" for o in found))
    for o in found[1:]:
        print(f"Cùng số hiệu, không hiện ở đây: {label(o)[:120]} | {o['url']}")
    print(f"{d['number']} — {label(d)}\n{state(d, a.on)} | hiệu lực {d['effective']} | nguồn {d['source']} | {d['url']}")
    v = newest_vbhn(c, d["key"])
    if v:
        print(f"CHÚ Ý: có bản hợp nhất {name(v)} ({v['issued']}). Đọc bản đó để thấy nội dung đã sửa.")
    if not a.article:
        for r in rows(c, "select distinct article, heading from chunks where doc=? order by id", (d["id"],)):
            print(f"  Điều {r['article']}. {r['heading']}" if r["article"] else "  (mở đầu)")
        return
    for art in a.article:
        got = rows(c, "select text from chunks where doc=? and article=? order by id", (d["id"], art.lower()))
        print("\n" + ("".join(r["text"] for r in got) if got else f"Không thấy Điều {art}."))


def cmd_status(a):
    c = connect()
    for d in pick(c, a.number):
        print(f"{d['number']} — {label(d)[:200]}\n  {state(d, a.on)} | ban hành {d['issued']} | hiệu lực {d['effective']} | hết {d['expired']}\n  Trạng thái ghi trong nguồn: {d['status']} ({d['source']}) | {d['url']}")
    k = key(a.number.partition("@")[0])
    print("Bản hợp nhất:", *[f"\n  {name(v)} ({v['issued']}) {v['url']}" for v in rows(c, "select * from docs where base=? order by issued desc limit 5", (k,))] or ["không có trong kho"])
    print("Văn bản sửa đổi, thay thế, bãi bỏ (đọc câu trích để biết loại):")
    # "X, amended by Y" in a recital names the target as an amender, not as amended text.
    recital = re.compile(r"được sửa đổi[^;]*(?:bởi|theo)[^;]*" + re.escape(k))
    shown = 0
    for r in rows(c, "select d.*, r.line from refs r join docs d on d.id=r.doc where r.target=? order by d.issued desc", (k,)):
        r["line"] = LINK.sub(r"\1", r["line"])
        if "căn cứ" in norm(r["line"][:20]) or recital.search(r["line"]):
            continue
        shown += 1
        if shown > a.limit:
            print("  … còn nữa, tăng --limit"); break
        print(f"  {r['number']} | {r['issued']} | {state(r, a.on)} | {label(r)[:110]}\n      …{r['line']}…")


def cmd_info(a):
    c = connect()
    print("Cập nhật Công báo lần cuối:", (c.execute("select v from meta where k='updated'").fetchone() or ["chưa"])[0], "| hôm nay", dt.date.today())
    for r in c.execute("select source, count(*), sum(chars>500), max(issued) from docs group by 1"):
        print(f"  {r[0]}: {r[1]} văn bản, {r[2]} có toàn văn, mới nhất {r[3]}")
    print("  số đoạn:", c.execute("select count(*) from chunks").fetchone()[0], "| dung lượng", DB.stat().st_size // 10**6, "MB")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__); s = p.add_subparsers(required=True)
    today = str(dt.date.today())
    x = s.add_parser("search", help="find articles by topic"); x.set_defaults(f=cmd_search); x.add_argument("query"); x.add_argument("--limit", type=int, default=8)
    x.add_argument("--type"); x.add_argument("--doc", help="search inside one document number"); x.add_argument("--on", default=today); x.add_argument("--dead", action="store_true", help="include expired")
    x = s.add_parser("get", help="table of contents, or the full text of articles"); x.set_defaults(f=cmd_get); x.add_argument("number"); x.add_argument("article", nargs="*"); x.add_argument("--on", default=today)
    x = s.add_parser("status", help="validity, consolidated texts, amending documents"); x.set_defaults(f=cmd_status); x.add_argument("number"); x.add_argument("--on", default=today); x.add_argument("--limit", type=int, default=15)
    x = s.add_parser("update", help="add new documents from the official gazette"); x.set_defaults(f=cmd_update); x.add_argument("--since"); x.add_argument("--sections", default=",".join(SECTIONS)); x.add_argument("--max-pages", type=int, default=200); x.add_argument("--threads", type=int, default=4)
    x.add_argument("--no-ocr", action="store_true", help="skip scans; a later run without this flag reads them")
    x.add_argument("--partial", action="store_true", help="do not record the run as a full update")
    s.add_parser("info", help="coverage and last update").set_defaults(f=cmd_info)
    s.add_parser("build", help="create the database from data/raw").set_defaults(f=cmd_build)
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    a = p.parse_args(); a.f(a)


if __name__ == "__main__":
    main()

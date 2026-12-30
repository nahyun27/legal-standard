"""초안 본문 → 변호사 기본양식 모양의 Word 서면.

app/drafting/forms/<slug>.<atty|self>.docx 는 변호사 기본양식에서 본문만 비운 파일이다(scripts/make_form_shells.py 로 만든다).
머리글·바닥글(쪽 번호)·로고·글꼴·여백·문단 스타일(TL7 표제, TL4 당사자, TL3 청구취지 같은 큰 제목, TL1 번호 붙는 소제목,
TLa 소명방법·첨부서류, TL5 본문, TL8 작성일, TL9 소송대리인, TL6 ○○법원 귀중)은 양식 것을 그대로 쓰고,
초안의 줄마다 양식에서 같은 자리 문단의 서식을 골라 붙인다. 같은 .json 에 양식 문단의 서식 견본이 있다.

줄 고르기: 첫 줄 → 표제, 첫 큰 제목 앞 → 당사자(‘채권자 홍길동’ → ‘채 권 자<탭>홍길동’처럼 양식 머리말에 맞춰 탭),
‘청구취지’ 같은 제목 → 양식의 같은 제목(양식 띄어쓰기 그대로), ‘1. 당사자의 관계’ 같은 짧은 번호 줄 → 번호 붙는 소제목,
소명방법·첨부서류 아래 → 목록, 작성일 → TL8, 그 아래 → 소송대리인, ‘… 귀중’ → TL6, 나머지 → 본문.
양식 파일이 없으면 None — docx.build 가 일반 서면으로 만든다.
"""
import io
import json
import re
import zipfile
from collections import Counter
from functools import lru_cache
from pathlib import Path

from app.drafting.docx import HEADINGS, TITLE_RE, _body_runs, _run

FORMS = Path(__file__).resolve().parent / "forms"
DATE_RE = re.compile(r"^\s*(\d{4}\s*\.\s*\d{1,2}\s*\.\s*\d{1,2}\s*\.?|\d{4}년\s*\d{1,2}월\s*\d{1,2}일|\[작성일\])\s*$")
NUM_RE = re.compile(r"^\s*(\d{1,2}|[가-하])\s*[.)]\s*(.+)$")
SIGN_REL = '<Relationship Id="rIdSign" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/sign.png"/>'


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


@lru_cache(maxsize=32)
def _load(form: str) -> tuple[bytes, list[dict]] | None:
    docx, meta = FORMS / f"{form}.docx", FORMS / f"{form}.json"
    if not docx.exists() or not meta.exists():
        return None
    return docx.read_bytes(), json.loads(meta.read_text())["protos"]


def available(form: str) -> bool:
    return _load(form) is not None


def skeleton(form: str) -> str | None:
    """AI 에게 줄 양식 본문(문단 순서·고정 문구·{{변수}}·작성요령)."""
    meta = FORMS / f"{form}.json"
    if not meta.exists():
        return None
    lines = json.loads(meta.read_text()).get("skeleton") or []
    return "\n".join(lines) or None


class Protos:
    """양식 문단 견본을 자리별로."""

    def __init__(self, protos: list[dict]):
        self.all = protos
        by = lambda st: [p for p in protos if p["style"] == st]  # noqa: E731
        self.title = (by("TL7") or [None])[0]
        heads = [i for i, p in enumerate(protos) if p["style"] in ("TL3", "TLa")]
        dates = [i for i, p in enumerate(protos) if p["style"] == "TL8"]
        first_head = heads[0] if heads else len(protos)
        date_at = dates[0] if dates else len(protos)
        self.party = [p for p in protos[:first_head] if p["style"] != "TL7"]
        self.headings = [p for p in protos if p["style"] in ("TL3", "TLa", "TL1")]
        self.big = (by("TL3") or by("TLa") or [None])[0]
        self.sub = (by("TL1") or [None])[0]
        body = [p for p in protos[first_head:date_at] if p["style"] == "TL5"]
        common = Counter(p["ppr"] for p in body if not p["label"]).most_common(1)
        self.body = next((p for p in body if common and p["ppr"] == common[0][0]), None) or (by("TL5") or [None])[0]
        lists, cur = [], False
        for p in protos[first_head:date_at]:
            if p["style"] == "TLa":
                cur = True
            elif p["style"] in ("TL3", "TL1"):
                cur = False
            elif cur:
                lists.append(p)
        self.lists = lists
        self.date = (by("TL8") or [None])[0]
        self.sign = [p for p in protos[date_at:] if p["style"] == "TL9"]
        self.court = (by("TL6") or [None])[0]
        self.patterns = [_pattern(p["text"]) for p in protos]

    def match(self, line: str, start: int) -> int | None:
        """양식 문단 중 이 줄과 고정 문구가 같은 것 — 양식 순서대로 쓰므로 앞에서 찾은 곳 뒤쪽부터."""
        s = squash(line)
        for i in list(range(start, min(start + 20, len(self.all)))) + list(range(0, start)):
            pat = self.patterns[i]
            if pat and pat.fullmatch(s):
                return i
        return None


def _pattern(text: str) -> re.Pattern | None:
    parts = re.split(r"\{\{[^}]*\}\}", squash(text))
    if sum(len(x) for x in parts) < 2 or len(parts) == 1 and len(parts[0]) < 4:
        return None  # 고정 문구가 거의 없는 문단('{{주소}}')이나 짧은 낱말은 자리로만 고른다
    return re.compile(".*?".join(re.escape(x) for x in parts), re.S)


def _p(proto: dict | None, inner: str, *, ppr: str | None = None) -> str:
    return f'<w:p>{ppr if ppr is not None else (proto or {}).get("ppr", "")}{inner}</w:p>'


def _rpr(proto: dict | None) -> str:
    return (proto or {}).get("rpr", "")


def _label_split(line: str, protos: list[dict]) -> tuple[dict, str, str] | None:
    """'채권자 홍길동' + 견본 머리말 '채 권 자' → (견본, '채 권 자', '홍길동')."""
    s = line.strip()
    for p in protos:
        lab = p.get("label")
        if not lab:
            continue
        key = squash(lab)
        if not squash(s).startswith(key):
            continue
        i, n = 0, 0
        while i < len(s) and n < len(key):  # 띄어쓰기를 무시하고 머리말 길이만큼 원문을 건너뛴다
            if not s[i].isspace():
                n += 1
            i += 1
        if i < len(s) and not (s[i].isspace() or s[i] in ":："):
            continue  # '채권자의 소송대리인'은 '채권자' 머리말이 아니다
        rest = s[i:].lstrip(" :：\t")
        if rest and len(key) >= 2:
            return p, lab, rest
    return None


def _labeled(proto: dict, label: str, rest: str, sign, counter) -> str:
    rpr = _rpr(proto)
    return _p(proto, _run(label, rpr=rpr) + f"<w:r>{rpr}<w:tab/></w:r>" + _body_runs(rest, sign, counter, rpr))


def _plain(proto: dict | None, text: str, sign, counter) -> str:
    rpr = _rpr(proto)
    tab = f"<w:r>{rpr}<w:tab/></w:r>" if (proto or {}).get("lead_tab") else ""  # 양식이 탭으로 머리말 칸만큼 띄운 줄
    return _p(proto, tab + _body_runs(text, sign, counter, rpr))


def _heading(line: str, pr: Protos, extra: set[str]) -> tuple[dict | None, str] | None:
    s = squash(line).strip("[]#*:")
    for p in pr.headings:
        if squash(p["text"]) == s:
            return p, p["text"].strip()
    if s in HEADINGS | extra:
        return pr.big, line.strip().strip("#*")
    return None


def body_xml(text: str, pr: Protos, extra: set[str], sign: bytes | None) -> str:
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").split("\n")]
    lines = [ln.strip("#* ") if ln.lstrip().startswith(("#", "**")) else ln for ln in lines]
    out: list[str] = []
    counter = [0]
    stage = "start"  # start → party → body → tail
    in_list = False
    party_proto = None
    sign_i = 0
    ptr = 0
    rows: list[list[str]] = []
    blank = False
    for ln in lines:
        s = re.sub(r"【작성요령】.*$", "", ln).strip()  # 양식 안내가 줄 끝에 따라 나온 경우
        if not s:
            blank = True
            continue
        if s.startswith(("【", "[선택]")) or s in ("[표]", "[표 끝]"):
            continue  # 양식 안내·표 표시는 서면에 쓰지 않는다
        if " | " in s:
            cells = [c.strip() for c in s.split("|")]
            if s.startswith("|") and len(cells) > 1 and not cells[0]:
                cells = cells[1:]  # '| 가 | 나 |' 처럼 양 끝에 칸막이를 친 줄
            if s.endswith("|") and len(cells) > 1 and not cells[-1]:
                cells = cells[:-1]
            rows.append(cells)
            continue
        if rows:
            out.append(_table(rows, pr.body))
            rows = []
        if blank and out and stage != "start":
            out.append(_p(pr.body, "", ppr=f'<w:pPr><w:pStyle w:val="{(pr.body or {}).get("style") or "TL5"}"/></w:pPr>'))
        blank = False
        if stage == "start":
            stage = "party"
            if len(squash(s)) <= 24 and TITLE_RE.search(squash(s)):
                if pr.title:
                    t = pr.title["text"].strip() if squash(pr.title["text"]) == squash(s) else s  # 양식 띄어쓰기('지 급 명 령 …')
                    out.append(_p(pr.title, _run(t, rpr=_rpr(pr.title))))
                    ptr = pr.all.index(pr.title) + 1
                else:  # 표제 스타일이 없는 양식(내용증명) — 가운데 크게
                    out.append(_p(None, _run(s, bold=True, size=36, spacing=60), ppr='<w:pPr><w:spacing w:after="360"/><w:jc w:val="center"/></w:pPr>'))
                continue
        hit_i = pr.match(s, ptr)
        if hit_i is not None:
            p = pr.all[hit_i]
            ptr = hit_i + 1
            st = p["style"]
            if st in ("TL3", "TLa"):
                stage, in_list = "body", st == "TLa"
                out.append(_p(p, _run(p["text"].strip(), rpr=_rpr(p))))
                continue
            if st in ("TL1", "TL"):
                m = NUM_RE.match(s)
                out.append(_p(p, _run((m.group(2) if m else s).strip(), rpr=_rpr(p))))
                continue
            if st == "TL8":
                stage = "tail"
            if stage == "start":
                stage = "party"
            lab = _label_split(s, [p]) if p.get("label") else None
            out.append(_labeled(*lab, sign, counter) if lab else _plain(p, s, sign, counter))
            if st == "TL4" and p.get("label"):
                party_proto = p
            continue
        if squash(s).endswith("귀중") and len(squash(s)) <= 40:
            out.append(_plain(pr.court, s, sign, counter))
            continue
        if DATE_RE.match(s):
            out.append(_plain(pr.date, s, sign, counter))
            stage = "tail"
            continue
        if stage == "tail":
            p = pr.sign[min(sign_i, len(pr.sign) - 1)] if pr.sign else pr.body
            if pr.sign and "법무법인" in s:
                p = next((q for q in pr.sign if "법무법인" in q["text"]), p)
            sign_i += 1
            out.append(_plain(p, s, sign, counter))
            continue
        h = _heading(s, pr, extra)
        if h:
            p, t = h
            stage = "body"
            in_list = bool(p and p["style"] == "TLa")
            out.append(_p(p, _run(t, rpr=_rpr(p))))
            continue
        if stage == "party":
            hit = _label_split(s, pr.party)
            if hit:
                party_proto = hit[0]
                out.append(_labeled(*hit, sign, counter))
                continue
            # 머리말 없는 당사자 줄(주소·연락처·소송대리인) — 바로 앞 머리말 줄 다음 견본(들여쓰기)을 쓴다
            nxt = None
            if party_proto in pr.party:
                i = pr.party.index(party_proto)
                nxt = next((q for q in pr.party[i + 1:i + 2] if not q.get("label")), None)
            if nxt is None and party_proto is not None:
                nxt = {**party_proto, "lead_tab": True}  # 양식은 한 문단 안 줄바꿈 — 머리말 칸만큼 띄워 값 칸에 맞춘다
            out.append(_plain(nxt or (pr.party[0] if pr.party else pr.body), s, sign, counter))
            continue
        if in_list:
            hit = _label_split(s, pr.lists)
            if hit:
                out.append(_labeled(*hit, sign, counter))
            else:
                out.append(_plain(pr.lists[0] if pr.lists else pr.body, s, sign, counter))
            continue
        m = NUM_RE.match(s)
        if pr.sub and m and len(m.group(2)) <= 30 and not re.search(r"(다|요|음)[.]?$", m.group(2)):
            out.append(_p(pr.sub, _run(m.group(2).strip(), rpr=_rpr(pr.sub))))  # 번호는 양식 스타일이 매긴다
            continue
        out.append(_plain(pr.body, s, sign, counter))
    if rows:
        out.append(_table(rows, pr.body))
    return "".join(out)


def _table(rows: list[list[str]], body: dict | None) -> str:
    """'일시 | 내용 | 증거' 같은 줄들 → 테두리 있는 Word 표(첫 줄은 머리줄로 굵게)."""
    n = max(len(r) for r in rows)
    rpr = _rpr(body)
    style = (body or {}).get("style") or "TL5"
    b = "".join(f'<w:{e} w:val="single" w:sz="4" w:space="0" w:color="000000"/>' for e in ("top", "left", "bottom", "right", "insideH", "insideV"))
    out = [f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>{b}</w:tblBorders></w:tblPr><w:tblGrid>'
           + "".join("<w:gridCol/>" for _ in range(n)) + "</w:tblGrid>"]
    for ri, r in enumerate(rows):
        cells = []
        for ci in range(n):
            t = r[ci] if ci < len(r) else ""
            run = _run(t, bold=True) if ri == 0 else _run(t, rpr=rpr)
            cells.append(f'<w:tc><w:p><w:pPr><w:pStyle w:val="{style}"/><w:ind w:firstLine="0" w:firstLineChars="0"/></w:pPr>{run}</w:p></w:tc>')
        out.append("<w:tr>" + "".join(cells) + "</w:tr>")
    return "".join(out) + "</w:tbl>"


def build(text: str, form: str, section_titles, sign: bytes | None, fill_text=None) -> bytes | None:
    loaded = _load(form)
    if loaded is None:
        return None
    shell, protos = loaded
    pr = Protos(protos)
    extra = {squash(t) for t in section_titles}
    zin = zipfile.ZipFile(io.BytesIO(shell))
    doc = zin.read("word/document.xml").decode()
    start = doc.index("<w:body>") + len("<w:body>")
    sect_at = doc.rindex("<w:sectPr")
    pre = doc[start:sect_at]  # 레터헤드(로고·주소) — 표시가 있으면 채운다
    if fill_text and "[" in pre:
        pre = re.sub(r"(<w:t(?: [^>]*)?>)([^<]*)(</w:t>)", lambda m: m.group(1) + _xml(fill_text(_unxml(m.group(2)))) + m.group(3), pre)
    doc = doc[:start] + pre + body_xml(text, pr, extra, sign) + doc[sect_at:]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "word/document.xml":
                data = doc.encode()
            elif sign and info.filename == "word/_rels/document.xml.rels":
                data = data.decode().replace("</Relationships>", SIGN_REL + "</Relationships>").encode()
            elif sign and info.filename == "[Content_Types].xml" and b'Extension="png"' not in data:
                data = data.decode().replace("<Default ", '<Default Extension="png" ContentType="image/png"/><Default ', 1).encode()
            z.writestr(info, data)
        if sign:
            z.writestr("word/media/sign.png", sign)
    return buf.getvalue()


def _unxml(s: str) -> str:
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&amp;", "&")


def _xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def form_name(slug: str, track: str | None) -> str:
    return f"{slug}.{'self' if track == 'self' else 'atty'}"

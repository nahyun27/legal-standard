"""변호사 기본양식(.docx)에서 '빈 양식'을 만든다 — Word 서면을 그 양식 모양(글꼴·문단 스타일·머리글·바닥글·로고·쪽 번호)으로 만들기 위해.

    python scripts/make_form_shells.py "<기본양식 폴더>/04_우선출시 상품(12개)"

만드는 것(app/drafting/forms/):
  <slug>.<atty|self>.docx  본문을 비운 양식. 양식 맨 위 '작성요령' 상자 앞의 레터헤드(로고·주소)만 남긴다.
  <slug>.<atty|self>.json  양식 문단들의 서식 견본(스타일·문단 속성·글자 속성·탭 앞 머리말) — docx.py 가 줄마다 고른다.
지우는 것: 작성요령 상자·파란 안내 글, 문서 사용자 정의 속성(customXml·custom.xml). 레터헤드의 이메일은 [담당변호사 이메일] 표시로 바꾼다.
양식이 바뀌면 이 스크립트를 다시 돌리고 forms/ 를 커밋한다.
"""
import json
import re
import sys
import zipfile
from pathlib import Path

FORMS = {  # 상품 slug → 양식 파일 앞부분(변호사용/당사자용은 파일 이름 끝)
    "certified-letter": "민사/1. 내용증명/M01-1_내용증명",
    "payment-order": "민사/2. 지급명령신청/M02-1_지급명령신청서",
    "lease-registration": "민사/3. 임차권등기명령/M03-1_임차권등기명령신청서",
    "evidence-preservation": "민사/4. 증거보전 신청/M04-1_증거보전신청서",
    "complaint": "형사/1. 고소장/C01-1_고소장",
    "objection": "형사/2. 불송치이의신청, 재정신청/C02-1_불송치이의신청서",
    "petition": "형사/3. 엄벌탄원서/C03-1_엄벌탄원서",
    "restitution": "형사/4. 배상명령신청/C04-1_배상명령신청서",
    "divorce-mediation": "가사/1. 이혼조정신청/F01-1_이혼조정신청서",
    "divorce-agreement": "가사/2. 협의이혼 패키지/F02-1_협의이혼_재산분할협의서",
    "paramour-plaintiff": "가사/3. 상간자 소송(원고)/F03-1_상간자소송_소장_원고",
    "paramour-defendant": "가사/4. 상간자 소송(피고)/F04-1_상간자소송_답변서_피고",
}
TRACKS = {"atty": "변호사용", "self": "당사자용"}
OUT = Path(__file__).resolve().parent.parent / "app" / "drafting" / "forms"
EMAIL_TOKEN = "[담당변호사 이메일]"
SIGN_LAWYER = "[담당변호사]"

EL = re.compile(r"<w:tbl>.*?</w:tbl>|<w:p[ >].*?</w:p>|<w:p/>", re.S)


def text_of(el: str) -> str:
    return "".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", el))


def _runs_text(el: str) -> str:
    out = []
    for m in re.finditer(r"<w:t(?: [^>]*)?>([^<]*)</w:t>|<w:tab/>|<w:br/>", el):
        out.append(m.group(1) if m.group(1) is not None else ("  " if m.group(0) == "<w:tab/>" else "\n"))
    return "".join(out)


def plain(el: str) -> str:
    """AI 에게 줄 양식 글 — 탭은 띄어쓰기 두 칸. 표는 칸이 하나면(설명 상자) 문단대로, 여러 칸이면 줄마다 ' | '."""
    if not el.startswith("<w:tbl"):
        return _runs_text(el).strip()
    rows = []
    for tr in re.findall(r"<w:tr[ >].*?</w:tr>", el, re.S):
        cells = [[_runs_text(p).strip() for p in re.findall(r"<w:p[ >].*?</w:p>", tc, re.S)] for tc in re.findall(r"<w:tc>.*?</w:tc>", tr, re.S)]
        rows.append(cells)
    if all(len(r) <= 1 for r in rows):
        return "\n".join(p for r in rows for c in r for p in c if p)
    return "\n".join(" | ".join(" ".join(p for p in c if p) for c in r) for r in rows)


SKELETON_TOKENS = {  # 양식 변수 → 시스템이 나중에 채우는 표시(app/drafting/fill.py)
    "{{담당변호사}}": "[담당변호사]", "{{담당변호사_이메일}}": "[담당변호사 이메일]",
}


def skeleton_line(el: str) -> str:
    t = plain(el)
    for k, v in SKELETON_TOKENS.items():
        t = t.replace(k, v)
    t = re.sub(r"\{\{작성일자[^}]*\}\}", "[작성일]", t)
    t = re.sub(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", "[담당변호사 이메일]", t)
    if el.startswith("<w:tbl"):
        return "[표]\n" + t + "\n[표 끝]"
    if is_guide(el) and not t.startswith(("【", "[선택]")):
        t = "【작성요령】 " + t
    return t


def is_guide(el: str) -> bool:
    t = text_of(el).strip()
    return ('w:val="0070C0"' in el) or t.startswith(("【", "[선택]", "[모두의 변호사")) or "작성요령" in t[:8]


def first_rpr(p: str) -> str:
    for r in re.findall(r"<w:r[ >].*?</w:r>", p, re.S):
        if "<w:t" in r:
            m = re.search(r"<w:rPr>.*?</w:rPr>", r, re.S)
            return m.group(0) if m else ""
    return ""


def proto(p: str) -> dict:
    ppr = re.search(r"<w:pPr>.*?</w:pPr>", p, re.S)
    ppr_xml = re.sub(r"<w:rPr>.*?</w:rPr>", "", ppr.group(0), flags=re.S) if ppr else ""
    style = re.search(r'<w:pStyle w:val="([^"]+)"', ppr_xml)
    label, lead_tab = None, False
    if "<w:tab/>" in p:
        before = p.split("<w:tab/>")[0]
        label = text_of(before).strip() or None
        lead_tab = label is None
    rpr = re.sub(r'<w:color w:val="[^"]+"/>', "", first_rpr(p))
    text = re.sub(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", EMAIL_TOKEN, text_of(p))
    return {"style": style.group(1) if style else "", "ppr": ppr_xml, "rpr": rpr, "text": text, "label": label, "lead_tab": lead_tab}


def shell(src: Path, slug: str, track: str) -> None:
    zin = zipfile.ZipFile(src)
    doc = zin.read("word/document.xml").decode()
    head, body = doc[: doc.index("<w:body>") + 8], doc[doc.index("<w:body>") + 8: doc.rindex("</w:body>")]
    sect = re.findall(r"<w:sectPr.*?</w:sectPr>", body, re.S)[-1]
    els = [m.group(0) for m in EL.finditer(body)]
    # 레터헤드: 첫 표(작성요령 상자) 앞의 문단들 — 이메일은 표시로
    pre = []
    for el in els:
        if el.startswith("<w:tbl"):
            break
        if "@" in text_of(el):
            t = re.sub(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", EMAIL_TOKEN, text_of(el))
            ppr = re.search(r"<w:pPr>.*?</w:pPr>", el, re.S)
            el = f'<w:p>{ppr.group(0) if ppr else ""}<w:r>{first_rpr(el)}<w:t xml:space="preserve">{t}</w:t></w:r></w:p>'
        pre.append(el)
    has_table = any(el.startswith("<w:tbl") for el in els)
    skip = len(pre) if has_table else 0  # 레터헤드 문단은 견본에서 뺀다
    if not has_table:
        pre = []
    if pre and not text_of(pre[-1]).strip() and "<w:drawing" not in pre[-1]:
        pre = pre[:-1]
    protos = [proto(el) for el in els[skip:] if not el.startswith("<w:tbl") and text_of(el).strip() and not is_guide(el)]
    # AI 에게 줄 양식 본문 — 맨 위 안내 상자는 빼고(사용법뿐), 작성요령·[선택] 안내는 남긴다(완성본에는 쓰지 않게 지시)
    first_tbl = next((i for i, el in enumerate(els) if el.startswith("<w:tbl")), None)
    skel, n1, n2 = [], 0, 0
    for i, el in enumerate(els[skip:], skip):
        if i == first_tbl or not plain(el):
            continue
        st = re.search(r'<w:pStyle w:val="([^"]+)"', el[:600])
        st = st.group(1) if st and not el.startswith("<w:tbl") else ""
        line = skeleton_line(el)
        if st == "TL3":
            n1 = 0
        elif st == "TL1":  # 양식 스타일이 번호를 매기는 소제목 — AI 에게는 번호를 보여 준다
            n1, n2 = n1 + 1, 0
            line = f"{n1}. {line}"
        elif st == "TL":
            n2 += 1
            line = f"{'가나다라마바사아자차'[min(n2, 10) - 1]}. {line}"
        skel.append(line)
    if any(SIGN_LAWYER in x for x in skel):
        skel = [x + " [담당변호사 서명]" if x.replace(" ", "").startswith("담당변호사[담당변호사]") and i > len(skel) // 2 else x
                for i, x in enumerate(skel)]
    new_doc = head + "".join(pre) + sect + "</w:body></w:document>"

    drop = lambda n: n.startswith("customXml/") or n == "docProps/custom.xml"  # noqa: E731
    out = OUT / f"{slug}.{track}.docx"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in zin.infolist():
            n = info.filename
            if drop(n):
                continue
            data = zin.read(n)
            if n == "word/document.xml":
                data = new_doc.encode()
            elif n == "docProps/core.xml":
                t = data.decode()
                for tag in ("dc:creator", "cp:lastModifiedBy", "dc:title", "dc:subject", "cp:keywords", "dc:description"):
                    t = re.sub(rf"<{tag}>[^<]*</{tag}>", f"<{tag}>모두의 변호사</{tag}>" if tag in ("dc:creator", "cp:lastModifiedBy") else "", t)
                data = t.encode()
            elif n == "docProps/app.xml":
                data = re.sub(r"<(Company|Manager)>[^<]*</\1>", "", data.decode()).encode()
            elif n == "[Content_Types].xml":
                data = re.sub(r'<Override PartName="/(customXml/[^"]+|docProps/custom\.xml)"[^>]*/>', "", data.decode()).encode()
            elif n.endswith(".rels"):
                data = re.sub(r'<Relationship [^>]*Target="(\.\./)?(customXml/[^"]+|docProps/custom\.xml)"[^>]*/>', "", data.decode()).encode()
            elif n.startswith("word/footer") or n.startswith("word/header"):
                data = data.replace(b"SECTIONPAGES", b"NUMPAGES")  # 한 구역뿐이라 같은 값 — LibreOffice 도 셈한다
            if n.startswith("word/") and n.endswith(".xml") and b"@" in data and n != "word/settings.xml":
                for e in set(re.findall(rb"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", data)):
                    data = data.replace(e, EMAIL_TOKEN.encode())
            z.writestr(info, data)
    (OUT / f"{slug}.{track}.json").write_text(json.dumps({"source": src.name, "protos": protos, "skeleton": skel}, ensure_ascii=False, indent=1))
    print(f"{out.name}: 레터헤드 {len(pre)}문단, 견본 {len(protos)}개")


def main(root: str) -> None:
    base = Path(root)
    OUT.mkdir(parents=True, exist_ok=True)
    for slug, stem in FORMS.items():
        for track, suffix in TRACKS.items():
            src = base / f"{stem}_{suffix}.docx"
            if src.exists():
                shell(src, slug, track)
            else:
                print("없음:", src)


if __name__ == "__main__":
    main(sys.argv[1])

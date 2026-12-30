"""초안 본문(글)을 Word(.docx) 서면으로 — 라이브러리 없이 OOXML 을 직접 묶는다.

법원 제출 서면 모양: A4, 여백 위 45mm·좌우 20mm·아래 30mm, 바탕 12pt, 줄 간격 160%.
첫 줄이 서면 이름이면 가운데 크게, '청구취지'·'소명방법' 같은 소제목과 '○○법원 귀중'은 가운데 굵게.
화면 미리보기(src/components/admin/DraftPreview.tsx)도 같은 규칙으로 줄을 나눈다 — 바꾸면 둘 다 바꿀 것.
[담당변호사 서명] 자리에는 변호사가 등록한 서명 PNG 를 글줄 안에 넣는다(높이 1.4cm). 없으면 '(인)'.
"""
import io
import re
import zipfile
from xml.sax.saxutils import escape

FONT = "바탕"
SIGN = "[담당변호사 서명]"
SIGN_H = 504000  # EMU (1.4cm)
SIGN_MAX_W = 1800000  # EMU (5cm)
NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')
# 소제목으로 볼 줄(띄어쓰기를 지우고 비교). 템플릿 섹션 제목은 build() 가 더한다.
HEADINGS = {
    "신청취지", "청구취지", "신청이유", "청구원인", "소명방법", "입증방법", "증거방법", "첨부서류", "당사자", "당사자표시",
    "고소취지", "고소사실", "고소이유", "범죄사실", "피고소인", "고소인", "증거자료", "관련사건", "결론", "요지", "사건개요",
    "답변취지", "답변이유", "의견", "신청인", "피신청인", "채권자", "채무자", "소명자료", "별지", "목록", "청구금액",
}
TITLE_RE = re.compile(r"(신청서|소장|고소장|내용증명|통고서|답변서|의견서|준비서면|진정서|합의서|탄원서|계약서|확인서|서면)$")


def kind(line: str, index: int, extra: set[str]) -> str:
    """title | heading | court | body"""
    s = re.sub(r"\s+", "", line)
    if not s:
        return "blank"
    if index == 0 and len(s) <= 24 and TITLE_RE.search(s):
        return "title"
    if s.strip("[]#*") in HEADINGS | extra or (len(s) <= 14 and s.rstrip(":") in HEADINGS | extra):
        return "heading"
    if s.endswith("귀중") and len(s) <= 40:
        return "court"
    return "body"


def _run(text: str, *, bold=False, size=24, spacing=0, rpr: str | None = None) -> str:
    """rpr 을 주면(양식 문단의 글자 속성) 그대로 쓴다."""
    if rpr is not None:
        return f'<w:r>{rpr}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'
    rpr = f'<w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" w:eastAsia="{FONT}"/>' + ("<w:b/>" if bold else "") \
        + (f'<w:spacing w:val="{spacing}"/>' if spacing else "") + f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
    return f'<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def png_size(data: bytes) -> tuple[int, int]:
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _sign_run(n: int, png: bytes) -> str:
    w, h = png_size(png)
    cy = SIGN_H
    cx = min(SIGN_MAX_W, int(cy * w / h)) if w and h else cy * 2
    if cx == SIGN_MAX_W and w and h:
        cy = int(cx * h / w)
    return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:docPr id="{n}" name="서명 {n}"/><a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:nvPicPr><pic:cNvPr id="{n}" name="sign.png"/><pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill><a:blip r:embed="rIdSign"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')


def _body_runs(line: str, sign: bytes | None, counter: list[int], rpr: str | None = None) -> str:
    if SIGN not in line:
        return _run(line, rpr=rpr)
    out = []
    for i, part in enumerate(line.split(SIGN)):
        if i:
            if sign:
                counter[0] += 1
                out.append(_sign_run(counter[0], sign))
            else:
                out.append(_run("(인)", rpr=rpr))
        if part:
            out.append(_run(part, rpr=rpr))
    return "".join(out)


def _p(inner: str, *, jc="both", before=0, after=0) -> str:
    return (f'<w:p><w:pPr><w:spacing w:before="{before}" w:after="{after}" w:line="384" w:lineRule="auto"/>'
            f'<w:jc w:val="{jc}"/></w:pPr>{inner}</w:p>')


def body_xml(text: str, extra_headings: set[str], sign: bytes | None = None) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    first = next((i for i, l in enumerate(lines) if l.strip()), 0)
    out = []
    counter = [0]
    for i, raw in enumerate(lines):
        line = raw.strip("#* ").rstrip() if raw.lstrip().startswith(("#", "**")) else raw.rstrip()
        k = kind(line, i - first, extra_headings)
        if k == "blank":
            out.append(_p(""))
        elif k == "title":
            out.append(_p(_run(line.strip(), bold=True, size=36, spacing=60), jc="center", after=360))
        elif k == "heading":
            out.append(_p(_run(line.strip(), bold=True, size=26, spacing=40), jc="center", before=240, after=120))
        elif k == "court":
            out.append(_p(_run(line.strip(), bold=True, size=28), jc="center", before=240))
        else:
            out.append(_p(_body_runs(line, sign, counter)))
    return "".join(out)


def build(text: str, section_titles: list[str] | tuple[str, ...] = (), signature: bytes | None = None,
          form: str | None = None, fill_text=None) -> bytes:
    """signature: 서명 PNG. None 이면 [담당변호사 서명] 자리에 '(인)'.
    form: 'certified-letter.atty' 처럼 변호사 기본양식 이름 — 있으면 그 양식(app/drafting/forms/)의 글꼴·문단 스타일·머리글·바닥글로.
    fill_text: 양식 레터헤드에 든 표시([담당변호사 이메일] 등)를 채우는 함수."""
    if form:
        from app.drafting import formdoc
        data = formdoc.build(text, form, section_titles, signature if signature and SIGN in text else None, fill_text)
        if data:
            return data
    extra = {re.sub(r"\s+", "", t) for t in section_titles}
    sign = signature if signature and SIGN in text else None
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document ' + NS + '><w:body>'
        + body_xml(text, extra, sign)
        + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
          '<w:pgMar w:top="2551" w:right="1134" w:bottom="1701" w:left="1134" w:header="851" w:footer="992" w:gutter="0"/></w:sectPr>'
          '</w:body></w:document>'
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:docDefaults><w:rPrDefault><w:rPr>'
        f'<w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" w:eastAsia="{FONT}" w:cs="{FONT}"/><w:sz w:val="24"/><w:szCs w:val="24"/><w:lang w:val="ko-KR" w:eastAsia="ko-KR"/>'
        '</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="384" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style></w:styles>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>'
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        + ('<Relationship Id="rIdSign" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/sign.png"/>' if sign else '')
        + '</Relationships>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("word/styles.xml", styles)
        if sign:
            z.writestr("word/media/sign.png", sign)
    return buf.getvalue()

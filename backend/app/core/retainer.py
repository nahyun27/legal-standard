"""전자 수임약정 — 변호사 명의 선택지(atty 등)는 수임 확정 뒤 의뢰인이 온라인으로 서명해야 검수를 마칠 수 있다.

문안은 법무법인 기본양식의 분야별 사건위임계약서를 옮긴 것이다(06_수임·계약서류).
- K01 사건위임계약서(민사·정찰제) Ver 1.4 (2026. 12. 23.)
- K02 사건위임계약서(형사 고소대리·정찰제) Ver 1.4 (2026. 12. 23.)
- K03 사건위임계약서(형사 피의사건·한정수임) Ver 1.4 (2026. 12. 23.)
- K13 사건위임계약서(가사·정찰제) Ver 1.2 (2026. 12. 23.)
양식의 {{변수}}는 사건 정보(상품·선택지·금액·실비)로 서버가 채운다. 금액은 모두 부가가치세 포함,
보수는 전자결제로만 받는다(계좌번호 없음) — 둘 다 양식 자체에 반영됐다. 양식과 다르게 한 점:
- 출석 요금은 사이트에서 실제로 청구하는 금액(catalog.py 의 APPEARANCE_*: 수도권 / 그 밖의 지역)으로 적는다.
- 주소·생년월일은 서명할 때 의뢰인이 입력하고 서명 기록에 남긴다(문안 해시에는 넣지 않는다).
서명할 때 본문의 SHA-256 과 본문 자체를 함께 남겨 나중에 "어떤 문안에 서명했는지"를 재현·대조할 수 있게 한다.
"""

import hashlib
from dataclasses import dataclass

from app.core.catalog import APPEARANCE_CIVIL, APPEARANCE_CRIMINAL, Product
from app.core.config import settings
from app.models.case import Case
from app.models.user import User


def won(n: int) -> str:
    return f"{n:,}원"


@dataclass(frozen=True)
class Scope:
    """양식 전문의 {{위임단계}}와 제2조 제1항의 {{포함업무}}, [선택] 포함 출석 횟수."""

    stage: str
    tasks: tuple[str, ...]
    attend: int = 0


# 상품별 위임 범위. 민사·가사의 예시는 양식의 【작성요령】에 적힌 것을 그대로 썼다.
# 수임약정이 필요한 상품을 catalog.py 에 열면 여기에도 넣어야 한다(tests/test_retainer.py 가 확인).
SCOPES: dict[str, Scope] = {
    "certified-letter": Scope("내용증명 작성·발송", ("내용증명의 작성 및 법무법인 명의의 발송",)),
    "payment-order": Scope("지급명령 신청(독촉절차)", ("지급명령신청서의 작성·제출", "주소보정 등 송달에 필요한 조치")),
    "lease-registration": Scope("주택임차권등기명령 신청", ("임차권등기명령신청서의 작성·제출",)),
    "evidence-preservation": Scope("증거보전 신청", ("증거보전신청서의 작성·제출",)),
    "divorce-mediation": Scope("이혼 등 조정신청", ("조정신청서의 작성·제출",), attend=1),
    "divorce-agreement": Scope("협의이혼 재산분할협의서 작성", ("재산분할협의서의 작성", "협의서 내용에 관한 상대방과의 협의")),
    "paramour-plaintiff": Scope("상간자 위자료 청구 소송(원고)", ("소장의 작성·제출",), attend=1),
    "paramour-defendant": Scope("상간자 위자료 청구 소송(피고)", ("답변서의 작성·제출",), attend=1),
    "complaint": Scope("고소대리(고소장 제출 단계)", ()),  # 업무는 K02 제2조에 고정
}

# 피의사건 정찰 변호 — K03 제2조 제1항의 단계(선택한 단계에 ☑)
SUSPECT_STAGES: tuple[tuple[str, str], ...] = (
    ("opinion", "수사단계 의견서: 양형자료의 정리 및 변호인 의견서의 작성·제출"),
    ("appear", "수사단계 출석 변호: 제1호의 업무 및 피의자신문 {n}회 참여"),
    ("trial", "법원단계 변론: 약식명령에 대한 정식재판청구 또는 제1심 공판에서의 변론"),
)

CONTRACT_TITLE = {
    "K01": ("사건위임계약서(민사·정찰제)", "Ver 1.4"),
    "K02": ("사건위임계약서(형사 고소대리·정찰제)", "Ver 1.4"),
    "K03": ("사건위임계약서(형사 피의사건·한정수임)", "Ver 1.4"),
    "K13": ("사건위임계약서(가사·정찰제)", "Ver 1.2"),
}


def contract_code(product: Product) -> str:
    if product.slug == "suspect-defense":
        return "K03"
    return {"criminal": "K02", "family": "K13"}.get(product.area, "K01")


def numbered(items: list[str]) -> list[str]:
    return [f"{i}. {t}" for i, t in enumerate(items, 1)]


def circled(n: int) -> str:
    return "①②③④⑤⑥⑦⑧⑨⑩"[n - 1]


def paragraphs(*paras: str | list[str]) -> list[str]:
    """항 번호(①②…)를 차례로 붙인다. 리스트는 앞 항에 딸린 호."""
    out: list[str] = []
    n = 0
    for p in paras:
        if isinstance(p, list):
            out += p
        else:
            n += 1
            out.append(f"{circled(n)} {p}")
    return out


def appearance_fees(product: Product) -> tuple[int, int]:
    """사이트에서 청구하는 출석 1회 요금(부가세 포함) — (수도권, 그 밖의 지역). 출석 추가 요금이 없는 상품은 분야 기본값."""
    options = product.addons[0].options if product.addons else (APPEARANCE_CRIMINAL if product.area == "criminal" else APPEARANCE_CIVIL)
    return options["수도권"], options["그 밖의 지역"]


def case_name(c: Case, product: Product, code: str) -> str:
    if code == "K02":
        kinds = (c.intake.get("answers") or {}).get("crime_type") or []
        kinds = [k for k in kinds if isinstance(k, str)] if isinstance(kinds, list) else []
        return f"{', '.join(kinds)} 고소" if kinds else "형사 고소"
    if code == "K03":
        return "피의사건"
    return product.name


def retainer_text(c: Case, product: Product, owner: User | None = None, lawyer: User | None = None) -> str:
    code = contract_code(product)
    title, ver = CONTRACT_TITLE[code]
    client = c.intake.get("client_name") or "의뢰인"
    opponent = c.opponent_name or "(문진에 적은 상대방)"
    criminal = code in ("K02", "K03")
    total = c.fee + c.vat
    costs = sum(int(x.get("amount") or 0) for x in (c.costs or []))
    metro_fee, other_fee = appearance_fees(product)
    pay_days = settings.APPEARANCE_PAY_DAYS_BEFORE

    if code == "K03":
        stage = "법원단계" if c.track == "trial" else "수사단계"
    else:
        stage = SCOPES[product.slug].stage
    scope = SCOPES.get(product.slug)

    L: list[str] = [
        title,
        f"(모두의 변호사 기본양식 {code} {ver} · 문안 {settings.RETAINER_VERSION})",
        "",
        f"위임인(갑): {client}",
        f"수임인(을): {settings.FIRM_NAME}",
        "",
        "[사건의 표시]",
        f"사건번호: (접수 전) · 모두의 변호사 접수번호 {c.case_no}",
        f"사건명: {case_name(c, product, code)}",
        f"당사자: {client}",
        f"상대방: {opponent}",
        "",
        f"위 당사자들은 위 표시 사건의 {stage}에 있어서의 사건처리에 관한 위임계약을 다음과 같이 체결한다.",
        "",
        "제1조 [목적] 갑은 을에게 위 표시 사건의 처리(이하 “위임사무”라 한다)를 위임하고, 을은 이를 수임한다.",
        "",
    ]
    art: list[list[str]] = []  # 제2조부터 차례로 — 조 번호는 아래에서 붙인다

    # ── 제2조 위임사무의 범위 (K03 은 제2조~제4조가 다르다)
    if code == "K03":
        n = settings.SUSPECT_INTERVIEW_INCLUDED
        stages = [f"{'☑' if key == c.track else '□'} {label.format(n=n)}" for key, label in SUSPECT_STAGES]
        art.append(["[위임사무의 범위]"] + paragraphs(
            "위임사무는 모두의 변호사 서비스의 「피의사건 정찰 변호」 상품 중 갑이 선택한 다음 단계의 업무에 한한다(해당 단계에 표시).",
            numbered(stages),
            "다음 각 호의 사항은 위임사무에 포함되지 아니하며, 필요한 경우 갑과 을이 따로 정한다.",
            numbered(["제1항에서 선택하지 아니한 단계의 업무", "피해자와의 합의 교섭 및 합의금 전달의 대행",
                      "구속영장 실질심사, 구속적부심사, 보석 등 구속에 관한 절차", "상소심 절차 및 이 사건과 관련된 민사·행정 절차"]),
        ))
        art.append(["[한정수임의 조건]"] + paragraphs(
            "이 계약의 정찰 보수는 위 표시 사건이 다음 각 호의 조건을 모두 갖춘 사건임을 전제로 한다.",
            numbered(["갑이 혐의사실을 인정하고 사실관계를 다투지 아니할 것", "혐의(죄명)가 1개일 것",
                      "갑이 구속되어 있지 아니하고, 구속 또는 중한 형의 선고가 예상되지 아니할 것", "공범 또는 여죄에 관한 쟁점이 없을 것"]),
            "갑은 을에게 위 표시 사건 및 이와 관련된 수사·재판에 관한 사실을 숨김없이 알려야 한다.",
        ))
        art.append(["[일반 수임으로의 전환]"] + paragraphs(
            "위임사무의 처리 중 다음 각 호의 어느 하나에 해당하게 된 때에는 이 계약에 의한 정찰 보수의 적용은 종료하고, 갑과 을은 보수를 다시 정하여 일반 사건위임계약을 체결한다.",
            numbered(["갑이 혐의사실의 전부 또는 일부를 다투게 된 때", "혐의가 추가되거나 죄명이 변경된 때",
                      "갑에 대하여 구속영장이 청구된 때", "그 밖에 제3조 제1항의 조건을 갖추지 못하게 된 때"]),
            "제1항의 경우 갑이 이 계약에 따라 이미 지급한 보수는 새로 정하는 보수에서 전액 공제한다.",
            "갑이 일반 수임으로의 전환에 동의하지 아니하는 경우 을은 이 계약을 해지하고 사임할 수 있다. 이 경우 을은 갑의 방어권 행사에 지장이 없도록 필요한 조치를 하고, "
            "그때까지 수행한 업무에 상응하는 보수를 제외한 나머지 금액을 갑에게 반환한다.",
        ))
    elif code == "K02":
        unit_price = round((product.fees or {}).get(c.track or "", 0) * 0.5)
        art.append(["[위임사무의 범위]"] + paragraphs(
            f"위임사무는 모두의 변호사 서비스의 「{product.name}」 상품(변호사에게 맡기기)에서 정한 다음 각 호의 업무에 한한다.",
            numbered([f"고소사실 {max(1, c.units or 1)}개에 관한 고소장 및 고소이유서의 작성과 제출", "고소대리인 선임신고서의 제출",
                      "수사기관의 보완 요구에 대한 1회의 서면 대응"]),
            "다음 각 호의 사항은 위임사무에 포함되지 아니하며, 필요한 경우 갑과 을이 따로 정한다.",
            numbered(["고소인 조사에의 출석 동행(제7조에 따라 출석 요금을 지급한 조사는 제외한다)", "피고소인 측과의 합의 교섭 및 합의서 작성",
                      "불송치 결정에 대한 이의신청, 검사의 불기소처분에 대한 항고·재정신청 및 공판 단계의 피해자 대리", "손해배상청구 등 민사 절차"]),
            f"접수 후 고소사실이 추가로 확인되는 경우 갑은 추가되는 고소사실 1개당 금 {won(unit_price)}(부가가치세 포함)을 '내 사건' 화면에서 추가로 결제한다.",
        ))
    else:
        assert scope is not None
        family = code == "K13"
        tasks = list(scope.tasks) + ["위 절차에서의 보정명령, 송달, 가사조사 등에 대한 대응" if family else "위 절차에서의 보정명령, 송달 등에 대한 대응"]
        if family:
            first = ("변론기일·조정기일·심문기일 등 기일에의 출석(제4항에 따라 포함된 출석과 제7조에 따라 출석 요금을 지급한 기일은 제외한다)" if scope.attend
                     else "변론기일·조정기일·심문기일 등 기일에의 출석(제7조에 따라 출석 요금을 지급한 기일은 제외한다)")
            excluded = [first,
                        "조정이 성립하지 아니한 뒤의 소송절차, 상소·즉시항고의 제기, 사전처분·보전처분, 강제집행·이행확보 절차, 이혼신고·개명신고 등 각종 신고와 등기 등 위 상품에 이어지는 절차",
                        "상대방과의 재판 외 협의·교섭(위 상품의 업무에 포함된 경우는 제외한다)"]
            beyond = ("위임사무의 처리 중 상대방의 반소 제기, 청구의 추가(재산분할, 친권자·양육자 지정 등), 사건의 병합, 당사자의 추가 등으로 위 상품의 업무범위를 벗어나게 된 경우, "
                      "을은 갑에게 이를 알리고 갑과 을은 보수를 다시 정하여 별도의 위임계약을 체결한다. 이 경우 갑이 이 계약에 따라 이미 지급한 보수는 새로 정하는 보수에서 공제한다.")
        else:
            excluded = ["변론기일·심문기일 등 기일에의 출석(제7조에 따라 출석 요금을 지급한 기일은 제외한다)",
                        "이의신청 이후의 소송절차, 상소의 제기, 강제집행, 보전처분 등 위 상품에 이어지는 절차",
                        "상대방과의 재판 외 협의·교섭"]
            beyond = ("위임사무의 처리 중 소송목적의 값이 3,000만 원을 초과하게 되거나 반소의 제기, 당사자의 추가 등으로 위 상품의 업무범위를 벗어나게 된 경우, "
                      "을은 갑에게 이를 알리고 갑과 을은 보수를 다시 정하여 별도의 위임계약을 체결한다. 이 경우 갑이 이 계약에 따라 이미 지급한 보수는 새로 정하는 보수에서 공제한다.")
        paras: list[str | list[str]] = [
            f"위임사무는 모두의 변호사 서비스의 「{product.name}」 상품(변호사에게 맡기기)에서 정한 다음 각 호의 업무에 한한다.",
            numbered(tasks),
            "다음 각 호의 사항은 위임사무에 포함되지 아니하며, 필요한 경우 갑과 을이 따로 정한다.",
            numbered(excluded),
            beyond,
        ]
        if scope.attend:
            paras.append(f"위 상품이 기일 출석을 포함하는 경우 을은 제2항 제1호에도 불구하고 {scope.attend}회까지 변론기일·조정기일·심문기일 등에 출석하며, 이를 넘는 기일의 출석에는 제7조를 적용한다.")
        if family:
            paras.append("가사사건의 기일에는 당사자 본인이 출석하여야 하는 경우가 있으며, 을이 대리인으로 출석하더라도 법원이 갑 본인의 출석을 명하면 갑은 이에 따라야 한다. "
                         "협의이혼의 의사확인은 당사자 본인이 받는 절차이므로 을은 그 기일에 출석하지 아니한다.")
        art.append(["[위임사무의 범위]"] + paragraphs(*paras))

    # ── 수권범위 · 수임인의 의무 · 자료제공
    art.append(["[수권범위] 갑은 을에게 따로 작성하여 교부하는 위임장 또는 선임서에 적은 자격과 권한을 수여한다."])
    duty = "을은 변호사로서 법령에 정한 권리와 의무에 입각하여, 위임의 내용에 따라 선량한 관리자의 주의를 다하여 위임사무를 처리한다."
    if code == "K03":
        art.append([f"[수임인의 의무] {duty}"])
    else:
        guarantee = {
            "K01": "을은 승소 등 재판의 결과나 채권의 회수를 보장하지 아니한다.",
            "K02": "을은 피고소인의 입건·기소·처벌 등 수사 및 재판의 결과를 보장하지 아니한다.",
            "K13": "을은 조정의 성립, 심판·판결의 결과나 금전의 지급·회수를 보장하지 아니한다.",
        }[code]
        art.append(["[수임인의 의무]"] + paragraphs(duty, guarantee))
    truth = ("갑은 고소의 내용과 을에게 제공하는 자료·진술이 사실과 다르지 아니함을 보장하며, 사실과 다른 내용의 고소로 인하여 발생하는 책임은 갑이 부담한다." if code == "K02"
             else "갑은 을에게 제공하는 자료와 진술이 사실과 다르지 아니함을 보장하며, 갑이 제공한 자료·진술의 오류로 인하여 발생한 결과에 대하여 을은 책임을 지지 아니한다.")
    data = ["을이 위임사무를 처리하는데 필요하다고 인정하여 요구한 자료 또는 조회한 사항에 대하여 갑은 지체 없이 이에 응하여야 한다.", truth]
    if code == "K13":
        data.append("상속포기·한정승인의 신고기간 등 법령이 정한 기간이 있는 사건에서 을은 계약을 체결할 때 그 기한을 갑에게 알리고, "
                    "갑이 자료의 제공이나 서류의 날인·교부를 지체하여 그 기간을 지키지 못한 경우 을은 책임을 지지 아니한다.")
    art.append(["[자료제공 등]"] + paragraphs(*data))

    # ── 보수 (부가가치세 포함, 전자결제로만 — 계좌번호 없음)
    paid = ("갑은 이 보수를 모두의 변호사 서비스의 결제 화면에서 을이 정한 전자결제대행사를 통하여 신용카드, 간편결제, 가상계좌, 계좌이체 등 그 화면에 표시된 결제수단으로 결제하는 방법으로만 지급하며, "
            "갑이 이 계약을 체결하기 전에 위 서비스에서 결제한 금액은 이 보수의 지급으로 본다.")
    refund_before = ("을이 수임 검토 결과 위 표시 사건을 수임하지 아니하기로 하거나, 을이 위임사무에 착수하기 전에 이 계약이 해지된 경우 을은 지급받은 보수 전액을 갑에게 반환한다. "
                     "반환은 그 사유가 생긴 날부터 3영업일 이내에, 결제를 취소하는 등 갑이 결제한 수단으로 한다.")
    refund_after = ("을은 갑이 이 계약에 서명한 때에 위임사무에 관한 검토, 조사, 서면작성 등에 착수한다. "
                    "을이 착수한 후에는 을에게 책임 없는 사유로 위임사무가 종료되더라도 갑은 보수의 반환을 청구하지 못하는 것을 원칙으로 하되, "
                    "필요한 경우 갑과 을의 협의하에 이를 조정할 수 있다.")
    receipt = "을은 갑이 결제한 수단에 따라 신용카드 매출전표, 현금영수증 또는 세금계산서를 발급한다."
    cost_article = "제9조" if code == "K03" else "제8조"
    no_costs = f"제1항의 보수는 위임사무의 처리에 대한 대가이며, {cost_article}의 실비는 포함되지 아니한다. 을은 예상되는 실비의 항목과 금액을 미리 갑에게 안내한다."
    if code == "K03":
        fees = product.fees or {}
        art.append(["[보수]"] + paragraphs(
            f"갑은 을에게 위임사무에 대한 보수로 제2조 제1항에서 선택한 단계에 따라 다음 각 호의 금액(부가가치세 포함)을 지급한다. {paid}",
            numbered([f"수사단계 의견서: 금 {won(fees.get('opinion', 0))}", f"수사단계 출석 변호: 금 {won(fees.get('appear', 0))}",
                      f"법원단계 변론: 금 {won(fees.get('trial', 0))}"]),
            "제1항의 보수는 사전에 공개된 정찰 보수이며, 불기소, 약식명령, 집행유예, 무죄 등 수사 또는 재판의 결과에 따른 성과보수는 약정하지 아니한다.",
            "을은 위임사무를 성실히 수행하되, 처분 또는 판결의 결과를 보장하지 아니한다.",
            refund_before, refund_after, no_costs, receipt,
        ))
    else:
        result = ("제1항의 보수는 사전에 공개된 정찰 보수이며, 수사 또는 재판의 결과, 합의금의 수령 등에 따른 성과보수는 없다." if code == "K02"
                  else "제1항의 보수는 사전에 공개된 정찰 보수이며, 위임사무의 결과에 따른 성과보수는 없다.")
        art.append(["[보수]"] + paragraphs(
            f"갑은 을에게 위임사무에 대한 보수로 금 {won(total)}(부가가치세 포함)을 지급한다. {paid}",
            result, refund_before, refund_after, no_costs, receipt,
        ))

        # ── 출석 요금 (사이트 청구 금액, 부가가치세 포함 — 수도권 / 그 밖의 지역)
        where = "법원" if code == "K13" else "법원·수사기관"
        regions = numbered([f"수도권(서울특별시·인천광역시·경기도)에 있는 {where}: 금 {won(metro_fee)}", f"그 밖의 지역에 있는 {where}: 금 {won(other_fee)}"])
        refund_attend = "결제한 뒤 그 출석이 이루어지지 아니한 경우 을은 해당 출석 요금 전액을 결제한 수단으로 반환한다."
        if code == "K02":
            art.append(["[출석 요금]"] + paragraphs(
                "을이 갑의 요청에 따라 고소인 조사에 출석하는 경우, 갑은 을에게 조사 1회당 다음 각 호의 요금(부가가치세 포함)을 지급한다.",
                regions,
                "영상·전화 등 원격으로 진행되는 조사에는 제1항 제1호의 요금을 적용한다.",
                f"갑은 출석 요금을 해당 조사일의 {pay_days}일 전까지 모두의 변호사 서비스의 '내 사건' 화면에서 결제하여야 하며, 결제하지 아니한 경우 을은 그 조사에 출석하지 아니할 수 있다. {refund_attend}",
            ))
        else:
            art.append(["[출석 요금]"] + paragraphs(
                "을이 갑의 요청에 따라 변론기일 등에 출석하는 경우, 갑은 을에게 기일 1회당 다음 각 호의 요금(부가가치세 포함)을 지급한다.",
                regions,
                "영상재판 등 원격으로 진행되는 기일에는 제1항 제1호의 요금을 적용한다.",
                f"갑은 출석 요금을 해당 기일의 {pay_days}일 전까지 모두의 변호사 서비스의 '내 사건' 화면에서 결제하여야 하며, 결제하지 아니한 경우 을은 그 기일에 출석하지 아니할 수 있다. {refund_attend}",
            ))

    # ── 비용부담
    items = ("인지대, 송달료, 우편료, 등사료, 증명서 발급비용, 기타 필요한 실비" if criminal
             else "인지대, 송달료, 우편료, 등사료, 증명서 발급비용, 감정료, 신문공고료, 담보 제공에 필요한 보증보험료·공탁금, 기타 필요한 실비")
    deposit = (f"갑은 제1항의 비용에 충당하기 위하여 금 {won(costs)}을 보수와 함께 결제하여 예치한다." if costs
               else "제1항의 비용이 필요한 경우 을은 그 항목과 금액을 미리 갑에게 안내하고, 갑은 이를 지급하여 예치한다.")
    art.append(["[비용부담]"] + paragraphs(
        f"을이 위임사무를 처리하는데 필요한 {items}는 그 전액을 갑이 부담한다.",
        deposit,
        "을은 위임사무가 종료한 때에 제2항의 예치금을 정산하여, 남은 금액은 결제를 일부 취소하거나 갑이 지정한 계좌로 송금하는 방법으로 갑에게 반환하고, "
        "부족한 금액은 갑이 '내 사건' 화면에서 결제하도록 청구한다.",
    ))

    # ── 공통 조항
    art.append(["[계약해지] 갑이 이 위임계약에 정한 의무를 이행하지 아니하거나 위임사무의 내용에 관하여 진술한 사실이 허위인 때에는, 고의가 아닌 경우라도 을은 이 계약을 해지하고 사임할 수 있다."])
    art.append(["[통지의무]"] + paragraphs(
        "을은 위임사무의 중요한 처리상황 및 그 결과를 갑에게 통지하고, 위임이 종료한 때에는 그 결과를 갑에게 지체 없이 통지하여야 한다.",
        "제1항의 통지는 모두의 변호사 서비스의 ‘내 사건’ 화면, 전자우편 또는 문자메시지로 할 수 있다.",
    ))
    art.append(["[보수지급의 지체]"] + paragraphs(
        f"갑이 이 위임계약에 정한 {'보수 또는 비용' if code == 'K03' else '보수, 출석 요금 또는 비용'}을 결제하지 아니하거나 결제를 취소하는 등으로 을이 그 대금을 지급받지 못한 때에는, "
        "을은 위임사무에 착수하지 않거나 그 위임사무의 처리를 중단하거나 사임할 수 있다.",
        "전항의 경우 을은 신속하게 갑에게 그 취지를 통지하여야 한다.",
    ))
    art.append(["[자료의 보관책임] 을이 위임사무를 처리하기 위하여 갑으로부터 제공받은 자료는 위임 종료 시 갑에게 수령할 것을 통지한 후 3개월 내에 별다른 의사표시가 없을 경우 을은 이를 임의로 폐기할 수 있다."])
    art.append(["[비밀유지] 을은 업무상 취득한 갑의 모든 비밀정보를 비밀로 유지하고, 업무수행상 필요하거나 법적으로 공개가 요구되는 경우 이외에는 갑의 동의 없이 제3자에게 공개하지 아니한다."])
    art.append(["[인공지능의 활용]"] + paragraphs(
        "을은 위임사무와 관련한 서면의 초안 작성과 자료 정리에 생성형 인공지능 서비스를 활용할 수 있고, 갑은 이에 동의한다.",
        f"을은 인공지능이 생성한 결과물을 담당변호사가 검토·수정한 뒤 갑에게 제공하거나 {'수사기관·법원 등' if criminal else '법원 등'}에 제출하며, 그 내용에 대한 책임은 을이 진다.",
        "을은 갑이 제공한 정보와 자료를 제1항의 목적 범위에서만 인공지능 서비스에 입력하고, 그 처리에 관한 사항은 개인정보 수집·이용 동의서에서 정한다.",
    ))
    art.append(["[전자적 체결] 이 계약은 전자문서와 전자서명으로 체결할 수 있으며, 갑과 을이 전자서명한 전자문서는 서면으로 작성한 계약서와 같은 효력을 가진다."])
    art.append(["[민법과의 관계] 기타 위임사항에 관하여 이 위임계약서에 특별히 규정되어 있는 사항을 제외하고는 민법상 위임에 관한 규정이 정한 바에 의한다."])
    art.append([f"[특약] {settings.RETAINER_SPECIAL_TERMS}"])

    for i, a in enumerate(art, 2):
        head, *rest = a
        # "[제목] 본문" 한 줄짜리와 "[제목]" + 항 목록을 같은 모양으로 — "제n조 [제목] ①…"
        if rest:
            L.append(f"제{i}조 {head} {rest[0]}")
            L += rest[1:]
        else:
            L.append(f"제{i}조 {head}")
        L.append("")

    lawyer_name = (lawyer.name if lawyer else None) or "(수임 확정 시 지정)"
    L += [
        "이 계약의 성립을 증명하기 위하여 이 계약서 2통을 작성하고, 갑과 을이 각 1통씩 보관한다. 전자문서로 체결하는 경우에는 갑과 을이 전자서명한 전자문서를 각자 보관한다.",
        "",
        "체결일: 갑이 전자서명한 날(서명 기록의 일시)",
        "",
        "갑: 위임인",
        f"성명: {client}",
        "주소: (서명할 때 입력)",
        "생년월일 또는 사업자등록번호: (서명할 때 입력)",
        f"전화: {c.intake.get('phone') or '—'}",
        f"이메일: {(owner.email if owner else None) or '—'}",
        "",
        "을: 수임인",
        f"법인명: {settings.FIRM_NAME}",
        f"담당변호사: {lawyer_name}",
        "",
        "[개인정보 처리 동의]",
        "수임인이 위임사무의 수행, 보수의 청구 및 정산 등 위임인과 관련된 사건의 수행을 위하여 위에 기재된 위임인의 정보를 처리하고 처리 목적 달성 시 또는 위임인의 파기 요청 시까지 보유함에 대해, "
        "위임인은 이에 동의합니다. 수집 항목과 보유기간 등 구체적인 사항은 개인정보 수집·이용 동의서(결제 전 동의 화면을 포함한다)에서 정한 바에 따릅니다."
        + (" 범죄경력·수사 자료, 건강 정보 등 민감정보의 처리에 관하여는 위 동의서에 따라 별도로 동의를 받습니다." if criminal else ""),
    ]
    return "\n".join(L)


def signed_view(record: dict) -> str:
    """서명 기록의 본문에 서명할 때 입력한 주소·생년월일과 서명 내역을 채워 보여 준다(해시는 입력 전 본문 기준)."""
    text = (record["text"]
            .replace("주소: (서명할 때 입력)", f"주소: {record.get('address') or '—'}")
            .replace("생년월일 또는 사업자등록번호: (서명할 때 입력)", f"생년월일 또는 사업자등록번호: {record.get('birth') or '—'}"))
    return text + f"\n\n[전자서명] {record.get('name')} · {record.get('signed_at')} · 문안 {record.get('version')} · SHA-256 {record.get('sha256')}"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

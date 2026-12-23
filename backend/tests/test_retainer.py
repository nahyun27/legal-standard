"""분야별 사건위임계약서(K01·K02·K03·K13) — 양식의 빈칸이 다 채워지고, 금액은 부가세 포함, 조 번호가 양식과 같은지."""

import re
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.core import retainer
from app.core.catalog import PRODUCTS, get_product

FAMILY = ("divorce-mediation", "divorce-agreement", "paramour-plaintiff", "paramour-defendant")


def fake_case(product, track, **over):
    fee = (product.fees or {}).get(track, 0)
    return SimpleNamespace(**{
        "intake": {"client_name": "홍길동", "phone": "01012345678", "answers": {"crime_type": ["사기(돈·물건)"]}},
        "opponent_name": "김철수", "case_no": "LS-2612-0001", "track": track, "units": 1,
        "fee": round(fee / 1.1), "vat": fee - round(fee / 1.1), "costs": [], **over,
    })


def cases():
    for p in PRODUCTS.values():
        for t in p.retainer_options:
            if p.needs_retainer(t):
                yield p, t
    base = get_product("payment-order")
    for slug in FAMILY:  # 가사 상품은 아직 주문을 열지 않았지만 K13 문안은 미리 확인한다
        yield replace(base, slug=slug, name=slug, area="family", fees={"atty": 770_000}, addons=()), "atty"


@pytest.mark.parametrize("product,track", list(cases()), ids=lambda x: getattr(x, "slug", x))
def test_contract_is_complete(product, track):
    code = retainer.contract_code(product)
    assert code == {"suspect-defense": "K03"}.get(product.slug) or code == {"criminal": "K02", "family": "K13"}.get(product.area, "K01")
    text = retainer.retainer_text(fake_case(product, track), product)
    assert "{{" not in text and "}}" not in text
    assert "부가가치세 별도" not in text and "계좌번호" not in text  # 금액은 모두 포함, 계좌 입금 없음(법무법인 2026-12-23)
    assert "(부가가치세 포함)" in text
    nums = [int(n) for n in re.findall(r"^제(\d+)조 \[", text, re.M)]
    assert nums == list(range(1, len(nums) + 1)) and nums[-1] == (18 if code == "K03" else 17)
    assert "[특약]" in text and "[개인정보 처리 동의]" in text
    # 2026-12-23 개정(K01·K02·K03 Ver 1.4, K13 Ver 1.2): 전자결제로만, 서명 때 착수, 3영업일 반환, 영수증
    assert "결제하는 방법으로만 지급" in text and "을은 갑이 이 계약에 서명한 때에" in text
    assert "3영업일 이내에, 결제를 취소하는 등 갑이 결제한 수단으로 한다" in text and "신용카드 매출전표" in text
    assert "위임계약의 성립과 동시에" not in text
    if code != "K03":
        assert "제1항 제1호의 요금을 적용한다" in text and "그 밖의 지역에 있는" in text and "출석 요금 전액을 결제한 수단으로 반환한다" in text
    if code == "K13":
        assert "협의이혼의 의사확인은 당사자 본인이 받는 절차" in text
        attend = retainer.SCOPES[product.slug].attend
        assert ("제4항에 따라 포함된 출석" in text) == bool(attend)
        assert ("④ 위 상품이 기일 출석을 포함하는 경우" in text) == bool(attend)


def test_every_retainer_product_has_a_scope():
    for p, t in cases():
        if retainer.contract_code(p) != "K03":
            assert p.slug in retainer.SCOPES, f"{p.slug}: 수임약정 위임 범위(SCOPES)를 넣어 주세요"


def test_amounts_follow_the_case():
    p = get_product("complaint")
    text = retainer.retainer_text(fake_case(p, "atty", units=2, fee=750_000, vat=75_000), p)
    assert "고소사실 2개에 관한 고소장" in text and "금 825,000원(부가가치세 포함)" in text
    assert "1개당 금 275,000원(부가가치세 포함)을 '내 사건' 화면에서 추가로 결제한다" in text
    assert "수사기관: 금 1,100,000원" in text and "그 밖의 지역에 있는 법원·수사기관: 금 1,400,000원" in text
    assert "사건명: 사기(돈·물건) 고소" in text and "민감정보의 처리" in text
    d = get_product("suspect-defense")
    text = retainer.retainer_text(fake_case(d, "appear"), d)
    assert "☑ 수사단계 출석 변호" in text and "□ 수사단계 의견서" in text and "금 2,420,000원" in text
    po = get_product("payment-order")
    text = retainer.retainer_text(fake_case(po, "atty", costs=[{"amount": 30_000}, {"amount": 5_000}]), po)
    assert "금 35,000원을 보수와 함께 결제하여 예치한다" in text
    assert "수도권(서울특별시·인천광역시·경기도)에 있는 법원·수사기관: 금 770,000원" in text and "법원·수사기관: 금 1,400,000원" in text

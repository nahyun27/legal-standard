"""정찰가 총액 계산 — 수임료 + 부가세 + 실비(인지대·송달료·발송비).

결제 전 총액 화면에 항목별로 보여주고(기획서 VII "실비·부가세는 결제 전 총액 화면에서 항목별 표시"),
결제 금액도 이 함수가 만든 값만 쓴다.
"""

from dataclasses import dataclass

from app.core.catalog import Product
from app.core.config import settings


def _paper_stamp(claim: int) -> float:
    """민사소송 등 인지법 제2조 — 종이 소장 인지액(버림 전). 전자소송 포털 「소송비용 계산」 표 그대로."""
    if claim < 10_000_000:
        return claim * 0.005
    if claim < 100_000_000:
        return claim * 0.0045 + 5_000
    if claim < 1_000_000_000:
        return claim * 0.004 + 55_000
    return claim * 0.0035 + 555_000


def _round_stamp(x: float, floor: int = 900) -> int:
    """1,000원 미만이면 900원, 1,000원 이상이면 100원 미만 버림."""
    x = round(x, 4)  # 부동소수 오차(206,999.99…) 방지
    return floor if x < 1_000 else int(x) // 100 * 100


def stamp_fee(claim: int) -> int:
    """종이 소장 인지액. 100원 미만 버림, 최저 1,000원(종이 기준)."""
    return max(1_000, int(_paper_stamp(claim)) // 100 * 100)


def electronic(fee: int) -> int:
    """전자소송은 인지액의 1/10 을 감액한다. 100원 미만 버림."""
    return _round_stamp(fee * 0.9)


def civil_suit_stamp(claim: int) -> int:
    """민사 제1심 소장(전자): 종이 인지액 × 0.9."""
    return _round_stamp(_paper_stamp(claim) * 0.9)


def payment_order_stamp(claim: int) -> int:
    """지급명령 신청(전자): (종이 소장 인지액 ÷ 10) × 0.9."""
    return _round_stamp(_paper_stamp(claim) / 10 * 0.9)


FAMILY_MEDIATION_FEE = 4_500  # 가사 조정신청 정액 조정수수료(종이 기준)


@dataclass
class CostLine:
    label: str
    amount: int
    note: str | None = None


@dataclass
class Quote:
    fee: int
    vat: int
    costs: list[CostLine]

    @property
    def costs_total(self) -> int:
        return sum(c.amount for c in self.costs)

    @property
    def total(self) -> int:
        return self.fee + self.vat + self.costs_total


def split_vat(gross: int) -> tuple[int, int]:
    """부가세 포함 총액 → (공급가, 부가세). 정찰가는 총액으로 공개하고 내역은 이렇게 나눠 보여 준다."""
    supply = round(gross * 10 / 11)
    return supply, gross - supply


def quote(product: Product, claim_amount: int | None, track: str | None = None, units: int = 1) -> Quote:
    fee, vat = split_vat(product.fee(track, units))  # fee = 공급가
    unit = settings.COURT_SERVICE_UNIT_KRW
    costs: list[CostLine] = []
    claim = max(0, claim_amount or 0)
    # 직접 제출 방식은 의뢰인이 우체국·법원에 실비를 직접 낸다 — 대신 받는 실비는 변호사 명의 방식에만 붙는다
    kind = product.cost_kind if track == "atty" else "none"

    if kind == "certified_letter":
        costs.append(CostLine("내용증명 우편 발송비", settings.CERTIFIED_LETTER_POSTAGE_KRW, "우체국 요금 기준 예상액"))
    elif kind == "payment_order" and claim:
        # 송달료: (채권자수 + 채무자수) × 6회분
        costs.append(CostLine("인지대", payment_order_stamp(claim), f"청구금액 {claim:,}원 기준(전자소송)"))
        costs.append(CostLine("송달료", unit * 2 * 6, f"당사자 2인 × 6회분 × {unit:,}원"))
    elif kind == "family_mediation":
        # 가사 조정: 정액 4,500원(전자 10% 감액), 송달료 (신청인 + 피신청인) × 5회분 — 사건마다 같다
        costs.append(CostLine("조정수수료(인지대)", _round_stamp(FAMILY_MEDIATION_FEE * 0.9), "가사 조정신청 정액(전자소송)"))
        costs.append(CostLine("송달료", unit * 2 * 5, f"당사자 2인 × 5회분 × {unit:,}원"))
    elif kind in ("civil_suit", "small_claims") and claim:
        # 민사 제1심: 소가 3천만 원 이하는 소액(피고수 × 10회분), 넘으면 단독·합의(피고수 × 15회분)
        rounds = 10 if claim <= 30_000_000 else 15
        costs.append(CostLine("인지대", civil_suit_stamp(claim), f"소가 {claim:,}원 기준(전자소송)"))
        costs.append(CostLine("송달료", unit * rounds, f"피고 1인 × {rounds}회분 × {unit:,}원"))
    return Quote(fee=fee, vat=vat, costs=costs)

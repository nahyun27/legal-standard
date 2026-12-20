import type { Service } from '@/data/types';
import { lowestAmount, optionOf } from '@/data/services';

export const won = (n: number) => `${n.toLocaleString('ko-KR')}원`;

/** 개수 상품(고소사실 등)의 수임료: 1개 기준가 + 1개 늘 때마다 기준가의 50%(백엔드 catalog.Product.fee 와 같게) */
export const unitFee = (base: number, units: number) => Math.round(base * (1 + 0.5 * (Math.max(1, units) - 1)));

/**
 * 상품 가격 한 줄 표기(VAT 별도 표시는 호출하는 쪽에서). 선택지(방식·단계·장수 구간)를 주면 그 가격,
 * 안 주면 두 방식을 "서면만 55,000원 / 맡기기 450,000원"처럼 함께 보여 준다.
 */
export function priceText(s: Service, key?: string): string {
  const picked = optionOf(s, key);
  if (picked) return `${won(picked.amount)}${picked.per ? `/${picked.per}` : ''}`;
  if (s.tracks?.length) {
    const one = s.tracks.length === 1 ? s.tracks[0] : undefined;
    if (one) return `${won(one.amount)}${one.per ? `/${one.per}` : ''}`;
    return s.tracks.map((t) => `${t.kind === 'self' ? '서면만' : '맡기기'} ${won(t.amount)}`).join(' / ');
  }
  const low = lowestAmount(s);
  if (low !== null) return `${won(low)}~`;
  return s.price?.kind === 'quote' ? '개별 견적' : '가격 확정 전';
}

/** 금액을 읽기 쉬운 한글 단위로: 12345678 → "1,234만 5,678원", 100000000 → "1억 원" */
export function koreanMoney(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return '';
  const eok = Math.floor(n / 1e8);
  const man = Math.floor((n % 1e8) / 1e4);
  const won = n % 1e4;
  const parts = [eok && `${eok.toLocaleString('ko-KR')}억`, man && `${man.toLocaleString('ko-KR')}만`, won && won.toLocaleString('ko-KR')].filter(Boolean);
  return `${parts.join(' ')}${won ? '원' : ' 원'}`;
}

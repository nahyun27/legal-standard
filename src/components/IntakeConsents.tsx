'use client';

import { useEffect, useState } from 'react';
import LegalDoc from '@/components/LegalDoc';
import { CONSENT_DETAIL, CONSENT_FOOTNOTE, CONSENT_TITLE } from '@/data/legal/consents';
import { api } from '@/lib/api';

export interface ConsentItem { key: string; text: string; required: boolean }

/** 상품·방식별 동의 항목(서버가 정한다 — 민감정보는 형사·가사만 필수, 수임약정은 「변호사에게 맡기기」만). */
export function useIntakeConsents(service: string, track: string | null | undefined) {
  const [items, setItems] = useState<ConsentItem[] | null>(null);
  useEffect(() => {
    const q = new URLSearchParams({ service, ...(track ? { track } : {}) });
    api<{ items: ConsentItem[] }>(`/consents/intake?${q}`, {}, false).then((r) => setItems(r.items)).catch(() => setItems(null));
  }, [service, track]);
  return items;
}

export const requiredOk = (items: ConsentItem[] | null, v: Record<string, boolean>) =>
  !!items && items.every((i) => !i.required || v[i.key]);

/**
 * 결제 전 개인정보 등 동의(법무법인 최종안). 항목마다 따로 체크하고, 내용은 접지 않고 펼쳐 둔다 —
 * 그래서 '모두 동의'를 둘 수 있다(최종안: 내용이 펼쳐진 상태에서만 일괄 체크). 청약철회 제한 동의는 여기 묶지 않고
 * 결제 버튼 바로 위(PaymentConsent)에 따로 둔다.
 */
export default function IntakeConsents({ items, value, onChange }: {
  items: ConsentItem[]; value: Record<string, boolean>; onChange: (v: Record<string, boolean>) => void;
}) {
  const all = items.every((i) => value[i.key]);
  return (
    <fieldset className="consents intake-agree">
      <legend>개인정보 등 동의</legend>
      <label className="consent consent-all">
        <input type="checkbox" checked={all} onChange={(e) => onChange(Object.fromEntries(items.map((i) => [i.key, e.target.checked])))} />
        <span>아래 내용을 모두 확인했고 모두 동의합니다</span>
      </label>
      {items.map((i) => {
        const d = CONSENT_DETAIL[i.key];
        const detail = typeof d === 'function' ? d(i.required) : d;
        return (
          <div key={i.key} className="consent-item">
            <h4>{CONSENT_TITLE[i.key] ?? i.text}</h4>
            {detail && <div className="consent-detail" tabIndex={0}><LegalDoc source={detail} /></div>}
            <label className="consent consent-long">
              <input type="checkbox" checked={!!value[i.key]} onChange={(e) => onChange({ ...value, [i.key]: e.target.checked })} />
              <span><em className={i.required ? 'req' : 'opt'}>{i.required ? '[필수]' : '[선택]'}</em> {i.text}</span>
            </label>
          </div>
        );
      })}
      <div className="consent-foot"><LegalDoc source={CONSENT_FOOTNOTE} /></div>
    </fieldset>
  );
}

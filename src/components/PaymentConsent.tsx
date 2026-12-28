'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { api } from '@/lib/api';
import { PAY_METHODS, type Consents, type PayMethod } from '@/lib/payment';

/**
 * 결제수단 선택과 결제 전 확인. 문안은 서버가 내려준다(버전 관리, 결제할 때 사건에 그대로 기록).
 * 착수 후 청약철회 제한은 법무법인 최종안대로 결제 버튼 바로 위에 접지 않은 고지 상자 + 따로 받는 체크로 둔다
 * (다른 항목과 묶지 않는다 — '모두 확인'에도 들어가지 않는다). 그래서 이 컴포넌트 바로 다음에 결제 버튼을 둔다.
 */
export default function PaymentConsent({ value, onChange, method, onMethod, service, track }: {
  value: Consents; onChange: (v: Consents) => void; method: PayMethod; onMethod: (m: PayMethod) => void;
  service?: string; track?: string | null;
}) {
  const [doc, setDoc] = useState<{ items: Record<string, string>; notice: string[] } | null>(null);
  useEffect(() => {
    const q = new URLSearchParams({ ...(service ? { service } : {}), ...(track ? { track } : {}) });
    api<{ items: Record<string, string>; notice: string[] }>(`/consents/payment?${q}`, {}, false)
      .then(setDoc).catch(() => setDoc({ items: {}, notice: [] }));
  }, [service, track]);
  if (!doc) return null;
  const { items, notice } = doc;
  const keys = (Object.keys(items) as (keyof Consents)[]).filter((k) => k !== 'agree_withdrawal');
  const all = keys.every((k) => value[k]);
  return (
    <div className="pay-box">
      <div className="consents" style={{ margin: 0 }}>
        <label className="consent consent-all">
          <input type="checkbox" checked={all} onChange={(e) => onChange({ ...value, ...Object.fromEntries(keys.map((k) => [k, e.target.checked])) })} />
          <span>업무범위와 실비 안내를 모두 확인했습니다</span>
        </label>
        {keys.map((k) => (
          <label key={k} className="consent consent-long">
            <input type="checkbox" checked={value[k]} onChange={(e) => onChange({ ...value, [k]: e.target.checked })} />
            <span><em className="req">[필수]</em> {items[k]}</span>
          </label>
        ))}
      </div>
      {items.agree_withdrawal && (
        <div className="withdraw-box" role="region" aria-label="결제 전 꼭 확인해 주세요">
          <h4>결제 전 꼭 확인해 주세요</h4>
          <ul>{notice.map((n) => <li key={n}>{n}</li>)}</ul>
          <p><Link href="/refund" target="_blank">청약철회·환불 규정 보기</Link></p>
          <label className="consent consent-long">
            <input type="checkbox" checked={value.agree_withdrawal} onChange={(e) => onChange({ ...value, agree_withdrawal: e.target.checked })} />
            <span><em className="req">[필수]</em> {items.agree_withdrawal}</span>
          </label>
        </div>
      )}
      {/* 결제수단은 동의를 다 본 뒤 결제 버튼 바로 위에서 고른다 */}
      <p className="pay-methods-label">결제수단</p>
      <div className="pay-methods" role="radiogroup" aria-label="결제수단">
        {PAY_METHODS.map((m) => (
          <button key={m.value} type="button" role="radio" aria-checked={method === m.value} className={method === m.value ? 'on' : ''} onClick={() => onMethod(m.value)}>
            {m.label}
          </button>
        ))}
      </div>
    </div>
  );
}

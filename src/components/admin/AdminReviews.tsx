'use client';

import { useCallback, useEffect, useState } from 'react';
import { AdminHead } from '@/components/admin/ui';
import { api, fmtDate } from '@/lib/api';

type Row = {
  id: number; rating: number; title: string; body: string; status: 'pending' | 'approved' | 'hidden'; created_at: string;
  case_id: number; case_no: string; service: string; name: string | null; masked: string; admin_note: string | null;
  banned: string[]; caution: string[];
};
const TABS = [['pending', '검토 대기'], ['approved', '공개 중'], ['hidden', '숨김'], ['', '전체']] as const;
const LABEL = { pending: '검토 대기', approved: '공개 중', hidden: '숨김' } as const;

/** 이용 후기 검수. 광고 금칙어가 있으면 서버가 승인을 막고, 결과 약속으로 읽힐 수 있는 말은 주의로 표시한다. */
export default function AdminReviews() {
  const [tab, setTab] = useState<string>('pending');
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState('');
  const load = useCallback(() => { api<Row[]>(`/admin/reviews${tab ? `?status=${tab}` : ''}`).then(setRows).catch((e) => setError((e as Error).message)); }, [tab]);
  useEffect(() => { setRows(null); load(); }, [load]);

  async function decide(id: number, status: Row['status']) {
    setError('');
    try { await api(`/admin/reviews/${id}`, { method: 'POST', body: JSON.stringify({ status }) }); load(); } catch (e) { setError((e as Error).message); }
  }

  return (
    <>
      <AdminHead title="이용 후기" sub="승인한 후기만 홈에 이름을 가려 공개됩니다. 사건 결과·금액을 약속하는 것처럼 읽히는 후기는 공개하지 마세요." />
      <div className="filters" style={{ marginBottom: 14 }}>
        {TABS.map(([k, l]) => <button key={k} type="button" className={`opt-chip${tab === k ? ' on' : ''}`} onClick={() => setTab(k)}>{l}</button>)}
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {!rows ? <div className="spinner" /> : !rows.length ? <div className="admin-card"><p className="sub">후기가 없습니다.</p></div> : rows.map((r) => (
        <div key={r.id} className="admin-card review-admin">
          <div className="review-admin-top">
            <span className={`status-pill s-${r.status === 'approved' ? 'delivered' : r.status === 'hidden' ? 'canceled' : 'reviewing'}`}>{LABEL[r.status]}</span>
            <span className="review-stars">{'★'.repeat(r.rating)}<span>{'★'.repeat(5 - r.rating)}</span></span>
            <span className="sub">{r.service} · <a className="link" href={`/admin/cases/${r.case_id}`}>{r.case_no}</a> · {r.name ?? '탈퇴 회원'} (공개 이름 {r.masked}) · {fmtDate(r.created_at)}</span>
          </div>
          <b>{r.title}</b>
          <p style={{ whiteSpace: 'pre-wrap', margin: '6px 0 10px' }}>{r.body}</p>
          {r.banned.length > 0 && <p className="notice warn">광고 금칙어: {r.banned.join(', ')} — 공개할 수 없습니다.</p>}
          {r.caution.length > 0 && <p className="notice">주의할 말: {r.caution.join(', ')} — 결과를 약속하는 것처럼 읽히는지 확인하세요.</p>}
          <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
            {r.status !== 'approved' && <button type="button" className="btn btn-primary" disabled={r.banned.length > 0} onClick={() => decide(r.id, 'approved')}>공개</button>}
            {r.status !== 'hidden' && <button type="button" className="btn btn-ghost" onClick={() => decide(r.id, 'hidden')}>숨기기</button>}
          </div>
        </div>
      ))}
    </>
  );
}

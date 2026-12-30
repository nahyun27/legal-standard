'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, Check, PenLine, Download, FileText, Paperclip, ShieldCheck } from 'lucide-react';
import { useStaff } from '@/components/admin/AdminShell';
import DraftPanel from '@/components/admin/DraftPanel';
import IntakeAnswers from '@/components/admin/IntakeAnswers';
import { useReason } from '@/components/admin/ReasonDialog';
import { ACTION_LABEL, StatusPill } from '@/components/admin/ui';
import ReviewChecklist from '@/components/admin/ReviewChecklist';
import { DRAFT_PREVIEW_EVENT } from '@/components/admin/DraftPreview';
import { api, fileUrl, fmtDate, fmtSize, upload, type Charge, type CostLine } from '@/lib/api';
import { won } from '@/lib/format';

interface Detail {
  id: number; case_no: string; service_slug: string; service_name: string; status: string; status_label: string;
  client_name: string | null; opponent_name: string | null; total: number; fee: number; vat: number; costs: CostLine[];
  claim_amount: number | null; units: number;
  intake: { client_name?: string; phone?: string; facts?: string; answers?: Record<string, string>; screening?: Record<string, string> };
  retainer: { required: boolean; signed_at: string | null; version: string | null } | null;
  retainer_record: { version: string; signed_at: string; name: string; ip: string | null; sha256: string; contract?: string; address?: string; birth?: string; text?: string } | null;
  charges: Charge[];
  addons: { key: string; label: string; per: string; options: Record<string, number> }[];
  client: { id: number; name: string; phone: string; email: string | null } | null; source: string | null;
  lawyer_id: number | null; lawyer_name: string | null; reviewer_name: string | null; approved_file_id: number | null;
  checklist: string[]; review_checklist: string[] | null;
  /** 서면 파일 id → 그 파일을 만든 초안 버전 */
  doc_drafts: Record<string, number>; reject_reason: string | null; delivery_note: string | null;
  created_at: string; paid_at: string | null; accepted_at: string | null; submitted_at: string | null; approved_at: string | null;
  delivered_at: string | null; due_at: string | null; overdue: boolean;
  files: { id: number; kind: string; filename: string; size: number; created_at: string; sha256: string }[];
  payments: { id: number; order_id: string; amount: number; status: string; method: string | null; simulated: boolean; approved_at: string | null; canceled_at: string | null }[];
  conflicts: { kind: string; case_id?: number; case_no?: string; user_id?: number; name: string; note?: string }[];
  consents: { version: string; agreed_at: string; items: Record<string, string> } | null;
  quote_note: string | null; review_seconds: number | null; is_quote: boolean;
  parent: { id: number; case_no: string; service_name: string } | null;
  children: { id: number; case_no: string; service_name: string; status_label: string }[];
  notifications: { id: number; event: string; channel: string; to: string | null; status: string; error: string | null; created_at: string }[];
  logs: { id: number; action: string; actor_name: string | null; reason: string | null; detail: Record<string, unknown> | null; created_at: string }[];
}

const PAY_STATUS: Record<string, string> = { ready: '결제 시도', done: '결제 완료', canceled: '환불', failed: '실패' };
const NOTIFY_EVENT: Record<string, string> = { paid: '결제 완료', accepted: '수임 확정', rejected: '불성립·환불', approved: '검수 완료·서면 확인 요청', delivered: '발송 완료', reminder: '결제 대기 안내', quoted: '견적 안내', retainer: '수임약정 서명 요청', charge: '추가 요금 청구' };
const NOTIFY_STATUS: Record<string, string> = { sent: '발송', skipped: '미발송(채널 없음)', failed: '실패' };

// 진행 단계(기획서 IX 공정) — 사건 상태가 몇 번째 단계인지, 각 단계가 끝난 시각
const STEPS: { label: string; done: keyof Detail | null }[] = [
  { label: '결제', done: 'paid_at' }, { label: '수임 검토', done: 'accepted_at' }, { label: '서면 준비', done: 'submitted_at' },
  { label: '변호사 검수', done: 'approved_at' }, { label: '발송·제출', done: 'delivered_at' },
];
const STEP_AT: Record<string, number> = { pending_payment: 0, reviewing: 1, in_progress: 2, lawyer_review: 3, approved: 4, delivered: 5 };

interface Citation { kind: string; ref: string; status: 'found' | 'not_found' | 'unknown'; message: string }

export default function AdminCaseDetail({ id }: { id: number }) {
  const staff = useStaff();
  const [c, setC] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [lawyers, setLawyers] = useState<{ id: number; name: string; open_cases: number; limit: number; has_signature: boolean }[]>([]);
  const [quoteFee, setQuoteFee] = useState('');
  const [quoteNote, setQuoteNote] = useState('');
  const [citeText, setCiteText] = useState('');
  const [cites, setCites] = useState<{ items: Citation[]; api_configured: boolean } | null>(null);
  const ask = useReason();
  const [lawyerId, setLawyerId] = useState<number | ''>('');
  const [conflictOk, setConflictOk] = useState(false);
  const [checked, setChecked] = useState<string[]>([]);
  const [note, setNote] = useState('');
  const [editNote, setEditNote] = useState<string | null>(null);
  const [memo, setMemo] = useState('');
  const [addonKey, setAddonKey] = useState('');
  const [addonOpt, setAddonOpt] = useState('');
  const [chargeNote, setChargeNote] = useState('');
  const fileInput = useRef<HTMLInputElement>(null);

  const load = useCallback(() => api<Detail>(`/admin/cases/${id}`).then((d) => { setC(d); setChecked([]); }).catch((e) => setError((e as Error).message)), [id]);
  useEffect(() => { load(); api<typeof lawyers>('/admin/lawyers').then(setLawyers); }, [load]);
  useEffect(() => { if (staff.is_lawyer && lawyerId === '') setLawyerId(staff.id); }, [staff, lawyerId]);

  async function act(path: string, body?: unknown): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      await api(`/admin/cases/${id}/${path}`, { method: 'POST', body: body ? JSON.stringify(body) : undefined });
      await load();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function uploadDoc(list: FileList | null) {
    if (!list?.length) return;
    setBusy(true);
    setError(null);
    try {
      for (const f of Array.from(list)) await upload(`/admin/cases/${id}/files`, f, { kind: 'document' });
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      if (fileInput.current) fileInput.current.value = '';
    }
  }

  if (!c) return error ? <p className="form-error">{error}</p> : <div className="spinner" />;

  const docs = c.files.filter((f) => f.kind === 'document');
  const evidence = c.files.filter((f) => f.kind === 'evidence');
  const latestDoc = docs[docs.length - 1];
  const retainerMissing = !!c.retainer && !c.retainer.signed_at;
  const lawyerOnly = !staff.is_lawyer && <p className="sub">이 단계는 변호사만 처리할 수 있습니다.</p>;
  const answered = Object.keys(c.intake.answers ?? {}).length;
  const intakeCard = (
    <section className="admin-card" id="intake">
      <h2>문진 <span className="sub">답한 질문 {answered}개</span></h2>
      <IntakeAnswers slug={c.service_slug} facts={c.intake.facts} answers={c.intake.answers} screening={c.intake.screening} />
    </section>
  );

  return (
    <>
      <Link href="/admin/cases" className="sub">← 사건 목록</Link>
      <header className="case-head">
        <div className="case-title">
          <small>{c.case_no} · 접수 {fmtDate(c.created_at, true)}{c.source ? ` · 유입 ${c.source}` : ''}</small>
          <h1>{c.service_name} <StatusPill status={c.status} label={c.status_label} /></h1>
        </div>
        <dl className="case-facts">
          <div><dt>의뢰인</dt><dd>{c.intake.client_name ?? '—'} <span className="sub">{c.intake.phone}</span>{c.client && <Link href={`/admin/users/${c.client.id}`} className="sub"> 회원 #{c.client.id}</Link>}</dd></div>
          <div><dt>상대방</dt><dd>{c.opponent_name ?? '—'}</dd></div>
          {c.claim_amount !== null && <div><dt>청구 금액</dt><dd>{won(c.claim_amount)}</dd></div>}
          {c.units > 1 && <div><dt>개수</dt><dd>{c.units}개</dd></div>}
          <div><dt>결제</dt><dd>{c.paid_at ? won(c.total) : <span className="sub">미결제</span>}</dd></div>
          <div><dt>담당</dt><dd>{c.lawyer_name ?? <span className="sub">미배정</span>}</dd></div>
          <div><dt>납기</dt><dd className={c.overdue ? 'overdue' : ''}>{c.due_at ? `${fmtDate(c.due_at)}${c.overdue ? ' (지남)' : ''}` : <span className="sub">수임 확정 때 정해짐</span>}</dd></div>
        </dl>
        {c.status in STEP_AT ? (
          <ol className="case-steps" aria-label="진행 단계">
            {STEPS.map((st, i) => {
              const at = STEP_AT[c.status];
              const state = i < at ? 'done' : i === at ? 'now' : 'wait';
              const when = st.done ? (c[st.done] as string | null) : null;
              return (
                <li key={st.label} className={`is-${state}`} aria-current={state === 'now' ? 'step' : undefined}>
                  <span className="dot">{state === 'done' ? <Check size={12} strokeWidth={3} /> : i + 1}</span>
                  <span className="lbl">{st.label}<small>{state === 'done' && when ? fmtDate(when) : state === 'now' ? '지금' : ''}</small></span>
                </li>
              );
            })}
          </ol>
        ) : (
          <p className={`case-ended s-${c.status}`}>{c.status === 'rejected' ? `수임 불성립·환불 — ${c.reject_reason ?? ''}` : '접수 취소된 사건입니다.'}</p>
        )}
      </header>
      <nav className="case-jump" aria-label="이 사건의 구역">
        <a href="#todo">지금 할 일</a>
        <a href="#intake">문진</a>
        {!['pending_payment', 'canceled'].includes(c.status) && <a href="#drafts">서면 초안</a>}
        <a href="#files">파일 {c.files.length > 0 && <b>{c.files.length}</b>}</a>
        {(c.retainer || c.addons.length > 0 || c.charges.length > 0) && <a href="#retainer">수임약정{c.retainer && !c.retainer.signed_at ? <i className="dot-warn" aria-label="미서명" /> : null}</a>}
        <a href="#money">금액</a>
        <a href="#logs">처리 기록</a>
      </nav>
      {error && <p className="form-error" role="alert">{error}</p>}

      <div className="admin-grid">
        <div className="admin-col">
          {/* ── 지금 할 일 ── */}
          <section className="admin-card action-card" id="todo">
            <h2>지금 할 일</h2>

            {c.status === 'pending_payment' && <p className="sub">고객 결제를 기다리고 있습니다.</p>}

            {c.status === 'reviewing' && (
              <>
                {c.conflicts.length > 0 ? (
                  <div className="banner banner-warn" style={{ display: 'block' }}>
                    <b><AlertTriangle size={16} style={{ verticalAlign: -3 }} /> 이해충돌 후보 {c.conflicts.length}건</b>: 동명이인일 수 있으니 직접 확인하세요.
                    <ul style={{ margin: '8px 0 0 18px' }}>
                      {c.conflicts.map((x, i) => (
                        <li key={i}>{x.kind}: {x.name} {x.case_id ? <Link href={`/admin/cases/${x.case_id}`}>({x.case_no})</Link> : x.user_id ? <Link href={`/admin/users/${x.user_id}`}>(회원 #{x.user_id})</Link> : null}</li>
                      ))}
                    </ul>
                  </div>
                ) : <p className="sub" style={{ marginBottom: 12 }}><ShieldCheck size={15} style={{ verticalAlign: -3 }} /> 자동 대조에서 이해충돌 후보가 없습니다. (법인 기존 사건 목록과의 대조는 별도로 확인하세요)</p>}
                {c.is_quote && !c.paid_at ? (
                  staff.is_lawyer ? (
                    <div className="quote-form">
                      <p className="sub" style={{ marginBottom: 10 }}>개별 견적 사건입니다. 내용을 검토하고 견적을 보내면 고객이 결제한 뒤 수임 절차로 넘어옵니다.</p>
                      <div className="field">
                        <label htmlFor="qf">수임료(부가세 별도)</label>
                        <input id="qf" inputMode="numeric" value={quoteFee} placeholder="예: 1,500,000"
                          onChange={(e) => { const v = e.target.value.replace(/\D/g, ''); setQuoteFee(v ? Number(v).toLocaleString('ko-KR') : ''); }} />
                      </div>
                      <div className="field">
                        <label htmlFor="qn">고객에게 보일 견적 안내</label>
                        <textarea id="qn" value={quoteNote} onChange={(e) => setQuoteNote(e.target.value)} placeholder="업무범위·포함 절차·예상 기간 등" style={{ minHeight: 90 }} />
                      </div>
                      <div className="action-row">
                        <button className="btn btn-primary" disabled={busy || !quoteFee || quoteNote.trim().length < 2} onClick={() => act('quote', { fee: Number(quoteFee.replace(/\D/g, '')), note: quoteNote })}>견적 보내기</button>
                        <button className="btn btn-ghost" disabled={busy} onClick={async () => { const r = await ask({ title: '수임 불성립', description: '고객에게 사유가 보입니다.', danger: true, confirmLabel: '불성립 처리' }); if (r) act('reject', { reason: r }); }}>진행 불가 안내</button>
                      </div>
                    </div>
                  ) : lawyerOnly
                ) : staff.is_lawyer ? (
                  <>
                    <div className="field">
                      <label>담당 변호사</label>
                      <select value={lawyerId} onChange={(e) => setLawyerId(Number(e.target.value))}>
                        {lawyers.map((l) => <option key={l.id} value={l.id} disabled={l.open_cases >= l.limit}>{l.name} (진행 {l.open_cases}/{l.limit}건{l.open_cases >= l.limit ? ' · 한도 도달' : ''})</option>)}
                      </select>
                    </div>
                    {(() => {
                      const pick = lawyers.find((l) => l.id === lawyerId);
                      if (!pick || pick.has_signature) return null;
                      const mine = pick.id === staff.id;
                      return (
                        <div className="banner banner-warn sign-missing">
                          <PenLine size={16} />
                          <span><b>{pick.name} 변호사의 서명이 아직 등록되지 않았습니다.</b> 서면 서명란에 들어갈 서명(PNG)을 먼저 등록해 주세요. 등록 전에는 서명란에 &lsquo;(인)&rsquo;이 들어갑니다.
                            {!mine && <> {pick.name} 변호사 계정으로 로그인해 「설정 → 내 서명」에서 등록합니다.</>}</span>
                          {mine && <Link href="/admin/settings#signature" className="btn btn-primary btn-sm">서명 등록하러 가기</Link>}
                        </div>
                      );
                    })()}
                    <label className="consent"><input type="checkbox" checked={conflictOk} onChange={(e) => setConflictOk(e.target.checked)} /> 이해충돌이 없음을 확인했습니다</label>
                    <div className="action-row">
                      <button className="btn btn-primary" disabled={busy || !conflictOk || !lawyerId} onClick={() => act('accept', { lawyer_id: lawyerId, conflict_checked: true })}>수임 확정</button>
                      <button className="btn btn-ghost" disabled={busy} onClick={async () => { const r = await ask({ title: '수임 불성립·환불', description: '고객에게 사유가 보이고, 결제금액은 전액 환불됩니다.', placeholder: '예: 표준 업무범위를 넘는 고액 사건으로 본체 법인 상담이 필요합니다', danger: true, confirmLabel: '불성립·환불' }); if (r) act('reject', { reason: r }); }}>수임 불성립·환불</button>
                    </div>
                  </>
                ) : lawyerOnly}
              </>
            )}

            {c.status === 'in_progress' && (
              <>
                <p className="sub" style={{ marginBottom: 12 }}>
                  {docs.length === 0
                    ? (staff.is_lawyer
                      ? <>아래 「서면 초안」에서 <b>미리보기·확정</b>을 열어 체크리스트를 확인하고 확정하면 검수까지 한 번에 끝납니다. 직접 만든 파일은 「서면 올리기」로 올리세요.</>
                      : <>아래 「서면 초안」에서 <b>미리보기·확정</b>을 누르면 서면 파일이 됩니다. 직접 만든 파일은 「서면 올리기」로 올리세요. 그다음 변호사 검수를 요청합니다.</>)
                    : staff.is_lawyer
                      ? <>서면 파일 {docs.length}개. 체크리스트를 확인하고 검수를 마치세요. 검수가 끝난 뒤에는 서면을 바꿀 수 없습니다.</>
                      : <>서면 파일 {docs.length}개 · 마지막: {latestDoc?.filename}. 검수를 요청하세요. 검수가 끝난 뒤에는 서면을 바꿀 수 없습니다.</>}
                </p>
                {staff.is_lawyer && latestDoc && (
                  <>
                    <ReviewTarget doc={latestDoc} version={c.doc_drafts?.[String(latestDoc.id)]} />
                    {retainerMissing && (
                      <p className="banner banner-warn" style={{ marginBottom: 12 }}>
                        <AlertTriangle size={16} /> 의뢰인이 전자 수임약정에 아직 서명하지 않았습니다. 서명 전에는 검수를 마칠 수 없습니다(고객에게 서명 요청 알림을 보냈습니다).
                      </p>
                    )}
                    <ReviewChecklist items={c.checklist} checked={checked} onChange={setChecked} />
                  </>
                )}
                <input ref={fileInput} type="file" hidden onChange={(e) => uploadDoc(e.target.files)} />
                <div className="action-row">
                  <button className="btn btn-ghost" disabled={busy} onClick={() => fileInput.current?.click()}><Paperclip size={15} /> 서면 올리기</button>
                  {staff.is_lawyer && docs.length > 0 ? (
                    <button className="btn btn-primary" disabled={busy || retainerMissing || checked.length < c.checklist.length} onClick={() => act('approve', { checklist: checked })}>
                      검수 완료 ({checked.length}/{c.checklist.length})
                    </button>
                  ) : <button className="btn btn-primary" disabled={busy || docs.length === 0} onClick={() => act('submit-review')}>검수 요청</button>}
                </div>
              </>
            )}

            {c.status === 'lawyer_review' && (
              <>
                {latestDoc && <ReviewTarget doc={latestDoc} version={c.doc_drafts?.[String(latestDoc.id)]} />}
                {retainerMissing && (
                  <p className="banner banner-warn" style={{ marginBottom: 12 }}>
                    <AlertTriangle size={16} /> 의뢰인이 전자 수임약정에 아직 서명하지 않았습니다. 서명 전에는 검수를 마칠 수 없습니다(고객에게 서명 요청 알림을 보냈습니다).
                  </p>
                )}
                {staff.is_lawyer ? (
                  <>
                    <ReviewChecklist items={c.checklist} checked={checked} onChange={setChecked} />
                    <div className="action-row">
                      <button className="btn btn-primary" disabled={busy || checked.length < c.checklist.length} onClick={() => act('approve', { checklist: checked })}>
                        검수 완료 ({checked.length}/{c.checklist.length})
                      </button>
                      <button className="btn btn-ghost" disabled={busy} onClick={async () => { const r = await ask({ title: '검수 반려', description: '반려 사유는 템플릿·문진 개선 자료가 됩니다.', placeholder: '예: 요건사실 누락(지연손해금 기산일)', confirmLabel: '반려' }); if (r) act('send-back', { reason: r }); }}>반려</button>
                    </div>
                    <div className="cite-box">
                      <h3 className="sub-h" style={{ marginTop: 18 }}>인용 법령·판례 확인</h3>
                      <textarea value={citeText} onChange={(e) => setCiteText(e.target.value)} placeholder="서면에서 인용 부분을 붙여 넣으세요. 예: 대법원 2019다12345 판결, 민법 제750조" />
                      <button className="btn btn-ghost" disabled={busy || citeText.trim().length < 2} onClick={async () => {
                        setError(null);
                        try { setCites(await api(`/admin/cases/${id}/citations`, { method: 'POST', body: JSON.stringify({ text: citeText }) })); load(); }
                        catch (e) { setError((e as Error).message); }
                      }}>확인하기</button>
                      {cites && (
                        <ul className="cite-list">
                          {!cites.api_configured && <li className="sub">국가법령정보센터 인증값이 설정되지 않아 자동 확인을 할 수 없습니다. 직접 확인해 주세요.</li>}
                          {cites.items.length === 0 && <li className="sub">인용으로 보이는 판례 번호·법령을 찾지 못했습니다.</li>}
                          {cites.items.map((it) => (
                            <li key={it.ref}><span className={`cite-badge c-${it.status}`}>{it.status === 'found' ? '확인' : it.status === 'not_found' ? '없음' : '미확인'}</span><b>{it.ref}</b> <span className="sub">{it.message}</span></li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </>
                ) : lawyerOnly}
              </>
            )}

            {c.status === 'approved' && (
              <>
                <p className="sub" style={{ marginBottom: 10 }}>검수 완료: {c.reviewer_name} 변호사 · {fmtDate(c.approved_at, true)}</p>
                <div className="field">
                  <label>발송·제출 내역</label>
                  <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="예: 내용증명 등기번호 1234-5678-9012 / 전자소송 접수번호" />
                  <span className="hint">고객에게 그대로 보입니다.</span>
                </div>
                <button className="btn btn-primary" disabled={busy || note.trim().length < 2} onClick={() => act('deliver', { note })}>발송·제출 완료</button>
              </>
            )}

            {c.status === 'delivered' && (editNote === null ? (
              <p>완료 {fmtDate(c.delivered_at, true)} · {c.delivery_note}{' '}
                <button type="button" className="link-btn" onClick={() => setEditNote(c.delivery_note || '')}>수정</button></p>
            ) : (
              <>
                <div className="field">
                  <label>발송·제출 내역 고치기</label>
                  <input value={editNote} onChange={(e) => setEditNote(e.target.value)} maxLength={1000} autoFocus />
                  <span className="hint">고객 화면에도 고친 내용으로 보입니다(알림은 다시 보내지 않음). 고치기 전 내용은 기록에 남습니다.</span>
                </div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <button className="btn btn-primary btn-sm" disabled={busy || editNote.trim().length < 2}
                    onClick={async () => { if (await act('delivery-note', { note: editNote.trim() })) setEditNote(null); }}>저장</button>
                  <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => setEditNote(null)}>취소</button>
                </div>
              </>
            ))}
            {c.status === 'rejected' && <p>수임 불성립: {c.reject_reason}</p>}
          </section>

          {/* 수임 검토 때는 문진을 먼저 읽고, 그 뒤 단계에서는 초안 작업이 먼저 */}
          {c.status === 'reviewing' || c.status === 'pending_payment' ? intakeCard : null}
          {!['pending_payment', 'canceled'].includes(c.status) && <div id="drafts" className="case-anchor"><DraftPanel caseId={c.id} onChange={load} /></div>}
          {c.status === 'reviewing' || c.status === 'pending_payment' ? null : intakeCard}

          {(c.retainer || c.addons.length > 0 || c.charges.length > 0) && (
            <section className="admin-card" id="retainer">
              <h2>수임약정 · 추가 요금</h2>
              {c.retainer && (
                <p style={{ marginBottom: 12 }}>
                  <b>전자 수임약정</b>{' '}
                  {c.retainer_record
                    ? <>서명 {fmtDate(c.retainer_record.signed_at, true)} · {c.retainer_record.name} · {c.retainer_record.contract ?? '—'} 문안 {c.retainer_record.version} · 주소 {c.retainer_record.address ?? '—'} · 생년월일 {c.retainer_record.birth ?? '—'} · IP {c.retainer_record.ip ?? '—'} <span className="sub mono">({c.retainer_record.sha256.slice(0, 12)}…)</span></>
                    : <span className="sub">미서명 (수임 확정 뒤 고객이 내 사건에서 서명합니다)</span>}
                </p>
              )}
              {c.retainer_record?.text && (
                <details style={{ marginBottom: 12 }}>
                  <summary>서명한 계약서 본문 보기</summary>
                  <pre className="retainer-text" tabIndex={0}>{c.retainer_record.text}</pre>
                </details>
              )}
              {c.charges.length > 0 && (
                <table className="table compact" style={{ marginBottom: 12 }}>
                  <tbody>
                    {c.charges.map((x) => (
                      <tr key={x.id}>
                        <td><b>{x.label}</b><span className="sub" style={{ display: 'block' }}>{x.note}</span></td>
                        <td className="num">{won(x.total)}</td>
                        <td>{x.status === 'paid' ? '결제 완료' : x.status === 'canceled' ? '취소' : (
                          <>결제 대기 <button className="link-btn" disabled={busy} onClick={async () => { const r = await ask({ title: '추가 요금 취소', description: '결제 전 청구만 취소할 수 있습니다.', placeholder: '예: 기일 변경', confirmLabel: '청구 취소' }); if (r) act(`charges/${x.id}/cancel`, { reason: r }); }}>취소</button></>
                        )}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {c.addons.length > 0 && ['in_progress', 'lawyer_review', 'approved', 'delivered'].includes(c.status) && (staff.is_lawyer ? (
                <div className="charge-form">
                  <h3 className="sub-h">추가 요금 청구</h3>
                  <div className="action-row">
                    <select value={addonKey} onChange={(e) => { setAddonKey(e.target.value); setAddonOpt(''); }}>
                      <option value="">항목 선택</option>
                      {c.addons.map((a) => <option key={a.key} value={a.key}>{a.label} ({a.per})</option>)}
                    </select>
                    <select value={addonOpt} onChange={(e) => setAddonOpt(e.target.value)} disabled={!addonKey}>
                      <option value="">지역 선택</option>
                      {Object.entries(c.addons.find((a) => a.key === addonKey)?.options ?? {}).map(([k, v]) => <option key={k} value={k}>{k} {won(v)} (부가세 포함)</option>)}
                    </select>
                  </div>
                  <div className="field" style={{ marginTop: 10 }}>
                    <input value={chargeNote} onChange={(e) => setChargeNote(e.target.value)} placeholder="예: 11/20(목) 14:00 서초경찰서 고소인 조사" />
                    <span className="hint">일시·장소를 적으면 고객에게 그대로 보입니다. 금액은 상품의 정찰가로 정해집니다.</span>
                  </div>
                  <button className="btn btn-ghost" disabled={busy || !addonKey || !addonOpt || chargeNote.trim().length < 2}
                    onClick={async () => { await act('charges', { addon: addonKey, option: addonOpt, note: chargeNote }); setAddonKey(''); setAddonOpt(''); setChargeNote(''); }}>
                    청구하기
                  </button>
                </div>
              ) : lawyerOnly)}
            </section>
          )}

          <section className="admin-card" id="files">
            <h2>파일</h2>
            <h3 className="sub-h">서면 ({docs.length})</h3>
            {docs.length === 0 ? <p className="sub">아직 없음</p> : docs.map((f) => (
              <a key={f.id} href={fileUrl(f.id)} className="file-row">
                <FileText size={16} /><span>{f.filename}{f.id === c.approved_file_id && <em className="approved"> 검수 승인본</em>}</span>
                <small title={`SHA-256 ${f.sha256}`}>{fmtSize(f.size)} · {fmtDate(f.created_at, true)}</small>
              </a>
            ))}
            <h3 className="sub-h">의뢰인 자료 ({evidence.length})</h3>
            {evidence.length === 0 ? <p className="sub">아직 없음</p> : evidence.map((f) => (
              <a key={f.id} href={fileUrl(f.id)} className="file-row">
                <Paperclip size={16} /><span>{f.filename}</span><small>{fmtSize(f.size)} · {fmtDate(f.created_at, true)}</small>
              </a>
            ))}
          </section>
        </div>

        <div className="admin-col">
          <section className="admin-card">
            <h2>진행 일정</h2>
            <ol className="case-timeline">
              {([['접수', c.created_at], ['결제', c.paid_at], ['수임 확정', c.accepted_at], ['검수 요청', c.submitted_at],
                 ['검수 완료', c.approved_at], ['발송·제출', c.delivered_at]] as const).map(([l, at]) => (
                <li key={l} className={at ? 'is-done' : ''}><span>{l}</span><time>{at ? fmtDate(at, true) : '—'}</time></li>
              ))}
            </ol>
            {(c.reviewer_name || c.review_seconds) && <p className="sub" style={{ marginTop: 8 }}>검수 {c.reviewer_name ?? ''}{c.review_seconds ? ` · ${Math.round(c.review_seconds / 60)}분` : ''}</p>}
            {c.parent && <p className="sub" style={{ marginTop: 8 }}>이전 사건 <Link href={`/admin/cases/${c.parent.id}`}>{c.parent.case_no}</Link> {c.parent.service_name}</p>}
            {c.children.length > 0 && <div className="sub" style={{ marginTop: 8 }}>후속 사건 {c.children.map((x) => <div key={x.id}><Link href={`/admin/cases/${x.id}`}>{x.case_no}</Link> {x.service_name} · {x.status_label}</div>)}</div>}
          </section>

          <section className="admin-card">
            <h2>고객 알림</h2>
            {c.notifications.length === 0 ? <p className="sub">보낸 알림이 없습니다.</p> : (
              <ol className="log-list">
                {c.notifications.map((n) => (
                  <li key={n.id}>
                    <b>{NOTIFY_EVENT[n.event] ?? n.event}</b> <span className={`sub ${n.status === 'failed' ? 'overdue' : ''}`}>{n.channel.toUpperCase()} · {NOTIFY_STATUS[n.status] ?? n.status} · {fmtDate(n.created_at, true)}</span>
                    {n.error && <p>{n.error}</p>}
                  </li>
                ))}
              </ol>
            )}
          </section>

          <section className="admin-card" id="money">
            <h2>금액</h2>
            <table className="table compact">
              <tbody>
                <tr><td>수임료</td><td className="num">{won(c.fee)}</td></tr>
                <tr><td>부가세</td><td className="num">{won(c.vat)}</td></tr>
                {c.costs.map((x) => <tr key={x.label}><td>{x.label}</td><td className="num">{won(x.amount)}</td></tr>)}
                <tr className="total-row"><td>합계</td><td className="num">{won(c.total)}</td></tr>
              </tbody>
            </table>
            {c.consents && <p className="sub" style={{ marginTop: 8 }}>결제 전 동의 {fmtDate(c.consents.agreed_at, true)} · 문안 {c.consents.version}</p>}
            {c.payments.filter((p) => p.status !== 'ready').map((p) => (
              <p key={p.id} className="sub" style={{ marginTop: 8 }}>
                {PAY_STATUS[p.status]} {won(p.amount)} · {p.simulated ? '시뮬레이션 결제' : p.method ?? ''} · {fmtDate(p.canceled_at ?? p.approved_at, true)}
              </p>
            ))}
          </section>

          <section className="admin-card" id="logs">
            <h2>처리 기록</h2>
            <form className="memo" onSubmit={async (e) => { e.preventDefault(); if (memo.trim()) { await act('notes', { text: memo }); setMemo(''); } }}>
              <input value={memo} onChange={(e) => setMemo(e.target.value)} placeholder="내부 메모 (고객에게 보이지 않음)" />
              <button className="btn btn-ghost" disabled={busy || !memo.trim()}>남기기</button>
            </form>
            <ol className="log-list">
              {c.logs.filter((l) => l.action !== 'case.view').map((l) => (
                <li key={l.id}>
                  <b>{ACTION_LABEL[l.action] ?? l.action}</b> <span className="sub">{l.actor_name ?? '시스템'} · {fmtDate(l.created_at, true)}</span>
                  {l.reason && <p>{l.reason}</p>}
                </li>
              ))}
            </ol>
          </section>
        </div>
      </div>
    </>
  );
}

/** 검수 대상 — 초안에서 확정한 파일이면 '초안 vN 미리보기'로 검수한다(파일은 확정 당시 값이라 그 뒤 의뢰인 서명 정보 등이 빠져 있을 수 있음).
 * 검수 완료 때 서버가 그 초안 버전을 지금 값으로 다시 만들어 최종본으로 고정한다. 직접 올린 파일은 그 파일 그대로. */
function ReviewTarget({ doc, version }: { doc: { id: number; filename: string; created_at: string }; version: number | undefined }) {
  if (version === undefined) {
    return (
      <a href={fileUrl(doc.id)} className="file-row" style={{ marginBottom: 12 }}>
        <FileText size={17} /><span>검수 대상: {doc.filename}</span><small>{fmtDate(doc.created_at, true)}</small><Download size={15} />
      </a>
    );
  }
  return (
    <div className="file-row review-target" style={{ marginBottom: 12 }}>
      <FileText size={17} />
      <span>검수 대상: 서면 초안 v{version}<small className="sub"> · 검수 완료 때 지금 정보(의뢰인 서명 정보 등)로 서면 파일을 다시 만들어 최종본으로 고정합니다</small></span>
      <button type="button" className="btn btn-primary btn-sm" onClick={() => window.dispatchEvent(new CustomEvent(DRAFT_PREVIEW_EVENT, { detail: version }))}>미리보기</button>
    </div>
  );
}


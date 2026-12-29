'use client';

/**
 * 작성 규칙과 초안 품질.
 * - 변호사가 검수 승인하면 그 사건의 AI 초안과 최종본을 비교해 '고친 점'이 쌓인다(서버 drafting/learn.py).
 * - 여기서 상품별로 고친 점을 모아 AI에게 규칙을 제안받고, 변호사·관리자가 승인한 규칙만 AI 초안 지시문에 들어간다.
 * - 초안 품질: 최종본 중 AI 초안이 그대로 남은 비율(높을수록 덜 고쳤다는 뜻).
 */
import Link from 'next/link';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Check, Pencil, Plus, Power, Sparkles, Trash2 } from 'lucide-react';
import { useStaff } from '@/components/admin/AdminShell';
import { AdminHead } from '@/components/admin/ui';
import { ALL_SERVICES as SERVICES } from '@/data/services';
import { api, fmtDate } from '@/lib/api';

interface Rule { id: number; service_slug: string; text: string; status: 'pending' | 'active' | 'off'; source: 'ai' | 'human'; created_at: string }
interface Quality { service_slug: string; approved: number; with_ai: number; kept: number | null; recent: number | null; recent_n: number; notes: number }
interface CaseRow { id: number; approved_at: string; kept: number | null; notes: string[]; error: string | null; ai_version: number | null }
interface Data { rules: Rule[]; quality: Quality[]; cases: CaseRow[]; ai_enabled: boolean }

const PRODUCTS = SERVICES.filter((s) => s.area !== 'consult');
const productName = (slug: string) => SERVICES.find((s) => s.slug === slug)?.name ?? slug;
const pct = (v: number | null | undefined) => (v === null || v === undefined ? '—' : `${Math.round(v * 100)}%`);

export default function AdminStyleRules() {
  const staff = useStaff();
  const canEdit = staff.is_lawyer || staff.is_admin;
  const [slug, setSlug] = useState<string>('');
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState('');
  const [editing, setEditing] = useState<{ id: number; text: string } | null>(null);

  const load = useCallback(async (s: string) => {
    try {
      const d = await api<Data>(`/admin/style-rules${s ? `?service_slug=${encodeURIComponent(s)}` : ''}`);
      setData(d);
      if (!s) setSlug(d.quality[0]?.service_slug ?? PRODUCTS[0]?.slug ?? '');
    } catch (e) { setError((e as Error).message); }
  }, []);
  useEffect(() => { load(slug); }, [load, slug]);

  const rules = useMemo(() => (data?.rules ?? []).filter((r) => r.service_slug === slug), [data, slug]);
  const pending = rules.filter((r) => r.status === 'pending');
  const active = rules.filter((r) => r.status === 'active');
  const off = rules.filter((r) => r.status === 'off');
  const q = data?.quality.find((x) => x.service_slug === slug);

  async function run(fn: () => Promise<unknown>, ok?: string) {
    setBusy(true); setError(null);
    try { await fn(); if (ok) setMsg(ok); await load(slug); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  const patch = (r: Rule, body: Partial<Rule>, ok: string) => run(() => api(`/admin/style-rules/${r.id}`, { method: 'PATCH', body: JSON.stringify(body) }), ok);
  const remove = (r: Rule) => { if (confirm('이 규칙을 지울까요?')) run(() => api(`/admin/style-rules/${r.id}`, { method: 'DELETE' }), '규칙을 지웠습니다.'); };
  const suggest = () => run(async () => {
    const r = await api<{ added: Rule[]; notes: number }>('/admin/style-rules/suggest', { method: 'POST', body: JSON.stringify({ service_slug: slug }) });
    setMsg(r.added.length ? `고친 점 ${r.notes}개를 모아 새 규칙 ${r.added.length}개를 제안받았습니다. 읽어 보고 승인해 주세요.` : `고친 점 ${r.notes}개를 살펴봤지만 새로 제안할 규칙이 없습니다.`);
  });
  const add = () => run(async () => { await api('/admin/style-rules', { method: 'POST', body: JSON.stringify({ service_slug: slug, text: draft }) }); setDraft(''); }, '규칙을 넣었습니다. 다음 AI 초안부터 쓰입니다.');

  const ruleRow = (r: Rule) => (
    <li key={r.id} className={`rule-row is-${r.status}`}>
      {editing?.id === r.id ? (
        <div className="rule-edit">
          <textarea rows={3} value={editing.text} onChange={(e) => setEditing({ id: r.id, text: e.target.value })} aria-label="규칙 고치기" />
          <div className="action-row">
            <button className="btn btn-primary" disabled={busy || editing.text.trim().length < 4}
              onClick={() => { const t = editing.text; setEditing(null); patch(r, { text: t }, '규칙을 고쳤습니다.'); }}>저장</button>
            <button className="btn btn-ghost" onClick={() => setEditing(null)}>취소</button>
          </div>
        </div>
      ) : (
        <>
          <p className="rule-text">{r.text}</p>
          <div className="rule-meta">
            <span className="sub">{r.source === 'ai' ? 'AI 제안' : '직접 넣음'} · {fmtDate(r.created_at, true)}</span>
            {canEdit && (
              <span className="rule-actions">
                {r.status === 'pending' && <button className="btn btn-primary" disabled={busy} onClick={() => patch(r, { status: 'active' }, '승인했습니다. 다음 AI 초안부터 쓰입니다.')}><Check size={14} /> 승인</button>}
                {r.status === 'active' && <button className="btn btn-ghost" disabled={busy} onClick={() => patch(r, { status: 'off' }, '규칙을 껐습니다.')}><Power size={14} /> 끄기</button>}
                {r.status === 'off' && <button className="btn btn-ghost" disabled={busy} onClick={() => patch(r, { status: 'active' }, '규칙을 다시 켰습니다.')}><Power size={14} /> 다시 쓰기</button>}
                <button className="link-btn" aria-label="고치기" onClick={() => setEditing({ id: r.id, text: r.text })}><Pencil size={14} /></button>
                <button className="link-btn" aria-label="지우기" onClick={() => remove(r)}><Trash2 size={14} /></button>
              </span>
            )}
          </div>
        </>
      )}
    </li>
  );

  return (
    <>
      <AdminHead title="작성 규칙" sub="변호사님이 AI 초안을 고친 점을 모아 규칙으로 만듭니다. 승인한 규칙은 그 상품의 모든 AI 초안 지시문에 들어가고, 예시 서면보다 먼저 따릅니다." />
      {error && <p className="form-error" role="alert">{error}</p>}
      {msg && <p className="banner banner-good" style={{ marginTop: 0, marginBottom: 14 }}>{msg}</p>}

      <section className="admin-card">
        <h2>초안 품질</h2>
        <p className="sub">검수 승인한 최종본에 AI 초안이 그대로 남은 비율입니다. 높을수록 변호사님이 덜 고쳤다는 뜻입니다. 줄을 누르면 그 상품을 봅니다.</p>
        {!data ? <div className="spinner" /> : data.quality.length === 0 ? (
          <p className="sub" style={{ marginTop: 10 }}>아직 기록이 없습니다. AI 초안을 쓴 사건을 변호사가 검수 승인하면 여기에 쌓입니다.</p>
        ) : (
          <table className="table admin-table" style={{ marginTop: 10 }}>
            <thead><tr><th>상품</th><th>검수 승인</th><th>AI 초안 쓴 사건</th><th>AI 초안 유지율</th><th>최근 30일</th><th>고친 점</th></tr></thead>
            <tbody>
              {data.quality.map((x) => (
                <tr key={x.service_slug} className={`can-jump${x.service_slug === slug ? ' is-cur' : ''}`} onClick={() => setSlug(x.service_slug)}>
                  <td>{productName(x.service_slug)}</td>
                  <td>{x.approved}건</td>
                  <td>{x.with_ai}건</td>
                  <td><span className="kept-bar" aria-hidden="true"><span style={{ width: pct(x.kept) === '—' ? 0 : pct(x.kept) }} /></span> {pct(x.kept)}</td>
                  <td>{pct(x.recent)}{x.recent_n ? <span className="sub"> ({x.recent_n}건)</span> : null}</td>
                  <td>{x.notes}개</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="admin-card">
        <div className="action-row" style={{ justifyContent: 'space-between' }}>
          <h2 style={{ margin: 0 }}>상품별 규칙</h2>
          <select className="ex-inline-select" value={slug} aria-label="상품 고르기" onChange={(e) => { setSlug(e.target.value); setEditing(null); setMsg(null); }}>
            {PRODUCTS.map((s) => <option key={s.slug} value={s.slug}>{s.name}</option>)}
          </select>
        </div>

        {canEdit && (
          <div className="action-row" style={{ marginTop: 12 }}>
            <button className="btn btn-primary" disabled={busy || !data?.ai_enabled || !q?.notes} onClick={suggest}>
              <Sparkles size={15} /> {busy ? '처리하는 중…' : `고친 점 ${q?.notes ?? 0}개로 규칙 제안받기`}
            </button>
            <span className="sub">{!data?.ai_enabled ? 'AI가 꺼져 있어 제안받을 수 없습니다.' : !q?.notes ? '이 상품은 아직 모인 고친 점이 없습니다.' : '이미 있는 규칙과 겹치는 것은 빼고 제안합니다. 승인해야 쓰입니다.'}</span>
          </div>
        )}

        {pending.length > 0 && (<>
          <h3 className="rule-group">승인 기다리는 제안 {pending.length}</h3>
          <ul className="rule-list">{pending.map(ruleRow)}</ul>
        </>)}
        <h3 className="rule-group">쓰는 규칙 {active.length}</h3>
        {active.length ? <ul className="rule-list">{active.map(ruleRow)}</ul> : <p className="sub">아직 없습니다.</p>}
        {canEdit && (
          <div className="rule-add">
            <textarea rows={2} value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="직접 넣을 규칙 (예: 맺음말은 '위와 같이 신청합니다.'로 쓴다)" aria-label="직접 넣을 규칙" />
            <button className="btn btn-ghost" disabled={busy || draft.trim().length < 4} onClick={add}><Plus size={15} /> 넣기</button>
          </div>
        )}
        {off.length > 0 && (
          <details className="rule-off">
            <summary>꺼 둔 규칙 {off.length}</summary>
            <ul className="rule-list">{off.map(ruleRow)}</ul>
          </details>
        )}
      </section>

      <section className="admin-card">
        <h2>최근 검수 승인 사건 · {productName(slug)}</h2>
        {!data?.cases.length ? <p className="sub">없습니다.</p> : (
          <table className="table admin-table" style={{ marginTop: 10 }}>
            <thead><tr><th>사건</th><th>검수 승인</th><th>AI 초안 유지율</th><th>변호사가 고친 점</th></tr></thead>
            <tbody>
              {data.cases.map((c) => (
                <tr key={c.id}>
                  <td><Link className="link-btn" href={`/admin/cases/${c.id}`}>#{c.id}</Link></td>
                  <td>{fmtDate(c.approved_at, true)}</td>
                  <td>{c.ai_version ? pct(c.kept) : <span className="sub">AI 초안 없음</span>}</td>
                  <td>
                    {c.notes.length ? <ul className="rule-notes">{c.notes.map((n, i) => <li key={i}>{n}</li>)}</ul> : <span className="sub">—</span>}
                    {c.error && <div className="sub" style={{ color: 'var(--warn)' }}>{c.error}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

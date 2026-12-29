'use client';

/**
 * 예시 서면(AI 초안 참고 자료).
 * 1) 올려 두기: 변호사가 파일을 여러 개 끌어 놓기만 하면, 서버가 개인정보를 지운 본만 "검토 대기"로 저장한다(원본 미저장).
 *    상품은 본문을 보고 자동으로 고르고, 제목도 자동으로 붙는다.
 * 2) 검토: 담당자가 나중에 대기 건을 하나씩 열어 고치고(필요하면 AI 2차) "개인정보 없음"을 확인해 승인한다.
 *    승인된 것만 같은 상품의 AI 초안을 만들 때 참고한다. 번호(주민·전화·계좌 등)가 남아 있으면 승인되지 않는다.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, FileText, ShieldCheck, Sparkles, Trash2, Upload, X } from 'lucide-react';
import { useStaff } from '@/components/admin/AdminShell';
import { AdminHead } from '@/components/admin/ui';
import { ALL_SERVICES as SERVICES } from '@/data/services';
import { api, fmtDate } from '@/lib/api';

interface Report { counts: Record<string, number>; names: number; companies: number; suspects: string[]; blocking: string[]; ai_used: boolean; guessed?: boolean; ai_state?: string; ai_error?: string; ai_warnings?: string[] }
interface AiBatch { ai_enabled: boolean; pending: number; done: number; waiting: number; failed: number; errors?: [string, number][] }
interface Item {
  id: number; service_slug: string; title: string; note: string | null; active: boolean; chars: number; pending: boolean;
  checked_by_name: string | null; created_by_name: string | null; checked_at: string | null; created_at: string; report: Report | null;
  content?: string; ai_current?: boolean; source?: 'upload' | 'final';
}
/** 한 번에 승인할 수 있는 대기 건: 지금 판 AI 확인을 마쳤고, 번호가 남지 않았고, 상품이 정해짐(서버가 다시 확인한다) */
const canBulk = (i: Item) => i.pending && !!i.ai_current && !i.report?.ai_state && !(i.report?.blocking?.length) && i.service_slug !== 'unclassified';
interface Status { ai_enabled: boolean; chunk: number; max_chars: number; max_exemplars: number }
interface UploadResult { name: string; ok: boolean; error?: string; id?: number; service_slug?: string; leftovers?: string[] }

const KIND: Record<string, string> = {
  rrn: '주민등록번호', phone: '전화번호', email: '이메일', card: '카드번호', account: '계좌번호', brn: '사업자등록번호',
  case_no: '사건번호', plate: '차량번호', address: '주소',
};
const PRODUCTS = SERVICES.filter((s) => s.area !== 'consult');
const productName = (slug: string) => (slug === 'unclassified' ? '미분류' : SERVICES.find((s) => s.slug === slug)?.name ?? slug);
const V1 = '/api/v1';
/** 자동 제목은 서버에 「slug 예시 n」으로 저장된다 — 화면에서는 상품 이름으로 보여 준다 */
const showTitle = (t: string) => t.replace(/^([a-z][a-z0-9-]+) 예시 (\d+)$/, (_, s: string, n: string) => `${productName(s)} 예시 ${n}`);
const LEFT_PATS: [string, RegExp][] = [
  ['주민등록번호', /\d{6}\s*-\s*[1-8]\d{6}/], ['전화번호', /0\d{1,2}[-. ]\d{3,4}[-. ]\d{4}|01[016789]\d{7,8}/],
  ['이메일', /[\w.+-]+@[\w-]+\.[\w.-]+/], ['계좌번호', /\d{2,6}-\d{2,6}-\d{2,8}/],
];
const leftoversIn = (t: string) => LEFT_PATS.filter(([, p]) => p.test(t)).map(([k]) => k);
const fmtSize = (n: number) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))}KB` : `${(n / 1024 / 1024).toFixed(1)}MB`);

export default function AdminExemplars() {
  const staff = useStaff();
  const canEdit = staff.is_lawyer || staff.is_admin;
  const [st, setSt] = useState<Status | null>(null);
  const [items, setItems] = useState<Item[] | null>(null);
  const [tab, setTab] = useState<'pending' | 'done'>('pending');
  const [redoing, setRedoing] = useState(false);
  const [batch, setBatch] = useState<AiBatch | null>(null);
  const loadBatch = useCallback(() => api<AiBatch>('/admin/exemplars/ai-pending').then(setBatch).catch(() => setBatch(null)), []);
  useEffect(() => { loadBatch(); }, [loadBatch]);
  // 돌고 있는 동안 10초마다 진행을 다시 본다
  useEffect(() => {
    if (!batch?.waiting) return;
    const t = setTimeout(() => { loadBatch(); load(); }, 10000);
    return () => clearTimeout(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [batch]);
  async function startBatch() {
    setError(null);
    try { setBatch(await api<AiBatch>('/admin/exemplars/ai-pending', { method: 'POST' })); setMsg('AI 확인을 시작했습니다. 창을 닫아도 서버에서 계속 진행됩니다.'); }
    catch (e) { setError((e as Error).message); }
  }
  async function stopBatch() {
    setError(null);
    try { setBatch(await api<AiBatch>('/admin/exemplars/ai-pending/stop', { method: 'POST' })); setMsg('AI 확인을 멈췄습니다. 지금 처리 중이던 한 건은 끝나면 저장됩니다. 다시 누르면 남은 것부터 이어서 합니다.'); load(); }
    catch (e) { setError((e as Error).message); }
  }
  async function redo() {
    setRedoing(true); setError(null);
    try {
      const r = await api<{ pending: number; changed: number }>('/admin/exemplars/redo-pending', { method: 'POST' });
      setMsg(r.changed ? `대기 ${r.pending}건 중 ${r.changed}건에서 놓쳤던 개인정보를 더 지웠습니다. 열어서 확인해 주세요.` : '더 지울 것을 찾지 못했습니다. 열어서 직접 확인해 주세요.');
      load(); loadBatch();
    } catch (e) { setError((e as Error).message); } finally { setRedoing(false); }
  }
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [open, setOpen] = useState<Item | null>(null);

  const load = useCallback(async () => {
    try { setItems((await api<{ items: Item[] }>('/admin/exemplars')).items); } catch (e) { setError((e as Error).message); }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { api<Status>('/admin/exemplars/status').then(setSt).catch(() => setSt(null)); }, []);

  const pending = useMemo(() => items?.filter((i) => i.pending) ?? [], [items]);
  const done = useMemo(() => items?.filter((i) => !i.pending) ?? [], [items]);
  const shown = tab === 'pending' ? pending : done;
  const bulkable = useMemo(() => pending.filter(canBulk), [pending]);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [approving, setApproving] = useState(false);
  // 목록이 바뀌면 더는 승인할 수 없는 건은 선택에서 뺀다
  useEffect(() => { setPicked((p) => { const ok = new Set(bulkable.map((i) => i.id)); const n = new Set([...p].filter((id) => ok.has(id))); return n.size === p.size ? p : n; }); }, [bulkable]);
  const pick = (id: number, on: boolean) => setPicked((p) => { const n = new Set(p); if (on) n.add(id); else n.delete(id); return n; });
  const allPicked = bulkable.length > 0 && bulkable.every((i) => picked.has(i.id));
  async function approvePicked() {
    const ids = bulkable.filter((i) => picked.has(i.id)).map((i) => i.id);
    if (!ids.length) return;
    if (!confirm(`선택한 ${ids.length}건을 본문을 하나씩 열어 보지 않고 승인합니다.\nAI 확인을 마쳤고 번호(주민·전화·계좌 등)가 남지 않은 건만 승인되며, 승인하면 바로 AI 초안에 참고됩니다.\n승인할까요?`)) return;
    setApproving(true); setError(null);
    try {
      const r = await api<{ approved: number[]; skipped: { id: number; reason: string }[] }>('/admin/exemplars/approve-bulk', { method: 'POST', body: JSON.stringify({ ids }) });
      const why = [...new Set(r.skipped.map((x) => x.reason))].join(', ');
      setMsg(`${r.approved.length}건을 승인했습니다.${r.skipped.length ? ` ${r.skipped.length}건은 건너뛰었습니다(${why}).` : ''}`);
      setPicked(new Set());
      await load(); loadBatch();
    } catch (e) { setError((e as Error).message); } finally { setApproving(false); }
  }

  async function openItem(id: number) {
    setError(null);
    try { setOpen(await api<Item>(`/admin/exemplars/${id}`)); } catch (e) { setError((e as Error).message); }
  }

  async function afterReview(approvedId: number | null) {
    await load();
    if (approvedId === null) { setOpen(null); setMsg('고친 내용을 저장했습니다.'); return; }
    // 승인하면 다음 대기 건을 바로 연다
    const rest = (await api<{ items: Item[] }>('/admin/exemplars?pending=true')).items;
    if (rest.length) { setOpen(await api<Item>(`/admin/exemplars/${rest[0].id}`)); setMsg(`승인했습니다. 다음 대기 건을 열었습니다 (남은 ${rest.length}건).`); }
    else { setOpen(null); setMsg('승인했습니다. 검토 대기 건을 모두 처리했습니다.'); }
  }

  async function setProduct(i: Item, slug: string) {
    if (slug === 'unclassified' || slug === i.service_slug) return;
    try {
      await api(`/admin/exemplars/${i.id}`, { method: 'PATCH', body: JSON.stringify({ service_slug: slug }) });
      setMsg(`「${showTitle(i.title)}」의 상품을 ${productName(slug)}(으)로 바꿨습니다.`);
      load();
    } catch (e) { setError((e as Error).message); }
  }

  async function toggle(i: Item) {
    try { await api(`/admin/exemplars/${i.id}`, { method: 'PATCH', body: JSON.stringify({ active: !i.active }) }); load(); } catch (e) { setError((e as Error).message); }
  }

  async function remove(id: number) {
    if (!confirm('이 예시 서면을 지울까요? 되돌릴 수 없습니다.')) return;
    try { await api(`/admin/exemplars/${id}`, { method: 'DELETE' }); if (open?.id === id) setOpen(null); load(); } catch (e) { setError((e as Error).message); }
  }

  return (
    <>
      <AdminHead title="예시 서면" sub="AI 초안의 품질을 높이기 위한 참고 자료입니다. 개인정보를 지운 본만 저장하고, 원본 파일은 저장하지 않습니다." />
      {error && <p className="form-error" role="alert">{error}</p>}
      {msg && <p className="banner banner-good" style={{ marginTop: 0, marginBottom: 14 }}>{msg}</p>}

      {canEdit ? <UploadCard onDone={(m) => { setMsg(m); setTab('pending'); load(); loadBatch(); }} onError={setError} /> : (
        <p className="sub" style={{ marginBottom: 14 }}>예시 서면은 변호사 또는 관리자만 올릴 수 있습니다.</p>
      )}

      {open && (
        <div className="ex-modal" role="dialog" aria-modal="true" aria-label="예시 서면 검토">
          <ReviewCard key={open.id} item={open} canEdit={canEdit} st={st} onClose={() => { setOpen(null); setError(null); }} onError={setError}
            error={error} onSaved={(approved) => afterReview(approved ? open.id : null)} />
        </div>
      )}

      <section className="admin-card">
        <div className="tabs" role="tablist" style={{ marginBottom: 10 }}>
          <button role="tab" aria-selected={tab === 'pending'} className={tab === 'pending' ? 'on' : ''} onClick={() => setTab('pending')}>검토 대기 {pending.length}</button>
          <button role="tab" aria-selected={tab === 'done'} className={tab === 'done' ? 'on' : ''} onClick={() => setTab('done')}>승인됨 {done.length}</button>
        </div>
        <p className="sub">
          {tab === 'pending'
            ? '올려 둔 서면입니다. 열어서 개인정보가 남지 않았는지 확인하고 승인하면 AI 초안에 참고됩니다. 승인 전에는 쓰이지 않습니다.'
            : `AI 초안을 만들 때 같은 상품의 사용 중인 예시 중 그 사건의 문진 답변·경위와 가장 비슷한 ${st?.max_exemplars ?? 3}건을 골라 참고합니다.`}
        </p>
        {tab === 'pending' && canEdit && pending.length > 0 && (
          <div className="action-row" style={{ marginTop: 8 }}>
            <button className="btn btn-ghost" disabled={redoing} onClick={redo}>
              <ShieldCheck size={15} /> {redoing ? '다시 지우는 중…' : `대기 ${pending.length}건 개인정보 다시 지우기`}
            </button>
            <span className="sub">지우는 규칙이 나아졌을 때 이미 올린 서면에도 적용합니다. 승인한 서면은 건드리지 않습니다.</span>
          </div>
        )}
        {tab === 'pending' && canEdit && pending.length > 0 && batch && (
          batch.ai_enabled ? (
            <div className="ex-batch">
              <div className="action-row" style={{ marginTop: 4 }}>
                <button className="btn btn-primary" disabled={batch.waiting > 0 || batch.done >= batch.pending} onClick={startBatch}>
                  <Sparkles size={15} /> {batch.waiting > 0 ? `AI 확인 중… ${batch.done} / ${batch.pending}`
                    : batch.done >= batch.pending ? `대기 ${batch.pending}건 모두 AI 확인함`
                    : batch.done > 0 ? `남은 ${batch.pending - batch.done}건 AI로 이어서 확인` : `대기 ${batch.pending}건 AI로 한 번에 확인`}
                </button>
                {batch.waiting > 0 && <button className="btn btn-ghost" onClick={stopBatch}>멈추기</button>}
                <span className="sub">이름·가게 이름처럼 규칙으로 못 찾은 것을 AI가 한 번 더 지웁니다. 서면 하나에 수십 초쯤 걸리고, 창을 닫아도 계속됩니다.</span>
              </div>
              {(batch.waiting > 0 || batch.done > 0) && (
                <div className="ex-progress" role="progressbar" aria-valuemin={0} aria-valuemax={batch.pending} aria-valuenow={batch.done}>
                  <span style={{ width: `${Math.round((batch.done / Math.max(1, batch.pending)) * 100)}%` }} />
                </div>
              )}
              {batch.failed > 0 && batch.waiting === 0 && (
                <div className="form-error">
                  <p>{batch.failed}건은 AI 확인에 실패했습니다. 다시 누르면 실패한 것부터 이어서 합니다.</p>
                  {!!batch.errors?.length && (
                    <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
                      {batch.errors.map(([m, n]) => <li key={m}>{m} ({n}건)</li>)}
                    </ul>
                  )}
                </div>
              )}
            </div>
          ) : <p className="sub" style={{ marginTop: 4 }}>AI가 켜지면 여기서 대기 건 전체를 AI로 한 번에 확인할 수 있습니다.</p>
        )}
        {tab === 'pending' && canEdit && bulkable.length > 0 && (
          <div className="action-row ex-bulk" style={{ marginTop: 8 }}>
            <button className="btn btn-ghost" onClick={() => setPicked(allPicked ? new Set() : new Set(bulkable.map((i) => i.id)))}>
              {allPicked ? '선택 해제' : `AI 확인된 ${bulkable.length}건 모두 선택`}
            </button>
            <button className="btn btn-primary" disabled={!picked.size || approving} onClick={approvePicked}>
              <CheckCircle2 size={15} /> {approving ? '승인하는 중…' : `선택한 ${picked.size}건 승인`}
            </button>
            <span className="sub">AI 확인을 마쳤고 남은 번호가 없으며 상품이 정해진 건만 고를 수 있습니다.</span>
          </div>
        )}
        {!items ? <div className="spinner" /> : shown.length === 0 ? <p className="sub" style={{ marginTop: 12 }}>없습니다.</p> : (
          <table className="table admin-table" style={{ marginTop: 12 }}>
            <thead><tr>{tab === 'pending' && canEdit && (
              <th className="ex-pick"><input type="checkbox" aria-label="AI 확인된 건 모두 선택" checked={allPicked} disabled={!bulkable.length}
                onChange={(e) => setPicked(e.target.checked ? new Set(bulkable.map((x) => x.id)) : new Set())} /></th>
            )}<th>상품</th><th>제목</th><th>분량</th><th>{tab === 'pending' ? '올림' : '확인'}</th>{tab === 'done' && <th>사용</th>}<th /></tr></thead>
            <tbody>
              {shown.map((i) => {
                const left = i.report?.blocking ?? [];
                return (
                  <tr key={i.id} className={i.active ? '' : 'muted-row'}>
                    {tab === 'pending' && canEdit && (
                      <td className="ex-pick">
                        <input type="checkbox" aria-label={`「${showTitle(i.title)}」 선택`} checked={picked.has(i.id)} disabled={!canBulk(i)}
                          title={canBulk(i) ? '한 번에 승인할 건으로 고르기' : '열어서 검토한 뒤 승인해 주세요(AI 확인 전이거나 남은 정보·미분류)'}
                          onChange={(e) => pick(i.id, e.target.checked)} />
                      </td>
                    )}
                    <td>
                      {canEdit ? (
                        <select className="ex-inline-select" value={i.service_slug} aria-label="상품 바꾸기" onChange={(e) => setProduct(i, e.target.value)}>
                          {i.service_slug === 'unclassified' && <option value="unclassified">미분류</option>}
                          {PRODUCTS.map((s) => <option key={s.slug} value={s.slug}>{s.name}</option>)}
                        </select>
                      ) : productName(i.service_slug)}
                      {i.service_slug === 'unclassified' && <div className="sub" style={{ color: 'var(--warn)' }}>상품 골라야 함</div>}
                      {i.report?.guessed && <div className="sub">자동 분류</div>}
                    </td>
                    <td>
                      <button className="link-btn" onClick={() => openItem(i.id)}>{showTitle(i.title)}</button>
                      {i.source === 'final' && <span className="ex-final-tag" title="변호사가 검수 승인한 우리 사건 최종본에서 자동으로 넣은 서면입니다">최종본</span>}
                      {left.length > 0 && <div className="sub" style={{ color: 'var(--tag)' }}><AlertTriangle size={12} style={{ verticalAlign: -2 }} /> 남은 정보: {left.map((k) => KIND[k] ?? k).join(', ')}</div>}
                      {i.note && <div className="sub">{i.note}</div>}
                    </td>
                    <td>{i.chars.toLocaleString('ko-KR')}자</td>
                    <td>
                      {tab === 'pending' ? (i.created_by_name ?? '—') : (i.checked_by_name ?? '—')}
                      <div className="sub">{fmtDate((tab === 'pending' ? i.created_at : i.checked_at) ?? i.created_at, true)}{i.report?.ai_used ? ' · AI 확인' : i.report?.ai_state ? ' · AI 확인 중' : i.report?.ai_error ? ` · AI 실패: ${i.report.ai_error}` : ''}</div>
                    </td>
                    {tab === 'done' && (
                      <td>
                        <label className="consent" style={{ margin: 0 }}>
                          <input type="checkbox" checked={i.active} disabled={!canEdit} onChange={() => toggle(i)} /> {i.active ? '사용' : '안 씀'}
                        </label>
                      </td>
                    )}
                    <td style={{ whiteSpace: 'nowrap' }}>
                      {tab === 'pending' && canEdit && <button className="btn btn-ghost" style={{ padding: '6px 12px' }} onClick={() => openItem(i.id)}>검토</button>}
                      {canEdit && <button className="link-btn" aria-label="지우기" onClick={() => remove(i.id)} style={{ marginLeft: 8 }}><Trash2 size={14} /></button>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

/** 올려 두기: 끌어 놓고 버튼 한 번. 결과는 검토 대기로 들어간다 */
function UploadCard({ onDone, onError }: { onDone: (msg: string) => void; onError: (e: string | null) => void }) {
  const [mode, setMode] = useState<'file' | 'paste'>('file');
  const [files, setFiles] = useState<File[]>([]);
  const [paste, setPaste] = useState('');
  const [skipped, setSkipped] = useState<string[]>([]);
  const [failed, setFailed] = useState<UploadResult[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  function addFiles(list: FileList | null) {
    const picked = Array.from(list ?? []);
    const ok = picked.filter((f) => /\.(hwpx|docx|pdf|txt)$/i.test(f.name));
    setSkipped(picked.filter((f) => !ok.includes(f)).map((f) => f.name));
    setFiles((prev) => [...prev, ...ok.filter((f) => !prev.some((p) => p.name === f.name && p.size === f.size))].slice(0, 30));
  }

  async function send() {
    setBusy(true); onError(null); setFailed([]);
    const results: UploadResult[] = [];
    try {
      // 파일은 5개씩 나눠 보낸다(한 요청이 짧게 끝나도록)
      // 한 묶음이 실패해도 나머지 묶음은 계속 보내고, 실패한 묶음의 파일은 「읽지 못한 파일」로 보여 준다
      const batches: { fd: FormData; names: string[] }[] = [];
      if (mode === 'file') {
        // 5개 또는 20MB 를 넘지 않게 묶는다(서버는 요청 하나에 25MB 까지 받음)
        let part: File[] = []; let size = 0;
        const flush = () => {
          if (!part.length) return;
          const fd = new FormData(); part.forEach((f) => fd.append('files', f));
          batches.push({ fd, names: part.map((f) => f.name) }); part = []; size = 0;
        };
        for (const f of files) {
          if (part.length >= 5 || (part.length && size + f.size > 20 * 1024 * 1024)) flush();
          part.push(f); size += f.size;
        }
        flush();
      } else {
        const fd = new FormData(); fd.append('text', paste); batches.push({ fd, names: ['붙여넣은 본문'] });
      }
      for (const { fd, names } of batches) {
        let m = '';
        try {
          const res = await fetch(`${V1}/admin/exemplars/upload`, { method: 'POST', credentials: 'include', body: fd });
          if (res.ok) { results.push(...(await res.json() as { results: UploadResult[] }).results); continue; }
          m = res.status === 413 ? '파일이 너무 큽니다. 한 번에 올리는 개수를 줄여 주세요.' : `서버 오류로 올리지 못했습니다 (${res.status})`;
          try { const j = await res.json(); if (typeof j.detail === 'string') m = j.detail; } catch { /* 본문 없음 */ }
        } catch { m = '네트워크 오류로 올리지 못했습니다.'; }
        results.push(...names.map((name) => ({ name, ok: false, error: m })));
      }
      const ok = results.filter((r) => r.ok).length;
      setFailed(results.filter((r) => !r.ok));
      // 실패한 파일은 목록에 남겨 바로 다시 올릴 수 있게 한다
      const bad = new Set(results.filter((r) => !r.ok).map((r) => r.name));
      setFiles(files.filter((f) => bad.has(f.name))); setSkipped([]);
      if (!bad.size) setPaste('');
      if (fileInput.current) fileInput.current.value = '';
      if (ok) onDone(`${ok}건을 올렸습니다. 개인정보를 지운 본만 「검토 대기」에 저장했습니다. 원본은 저장하지 않았습니다.`);
    } catch (e) {
      onError((e as Error).message);
    } finally { setBusy(false); }
  }

  return (
    <section className="admin-card ex-upload">
      <h2><Upload size={17} style={{ verticalAlign: -3 }} /> 예시 서면 올리기</h2>
      <p className="sub" style={{ marginBottom: 10 }}>파일만 올려 두면 됩니다. 개인정보는 자동으로 지우고, 상품·제목도 자동으로 붙습니다. 검토는 나중에 따로 합니다.</p>
      <div className="tabs" role="tablist" style={{ margin: '0 0 10px' }}>
        <button role="tab" aria-selected={mode === 'file'} className={mode === 'file' ? 'on' : ''} onClick={() => setMode('file')}>파일 올리기</button>
        <button role="tab" aria-selected={mode === 'paste'} className={mode === 'paste' ? 'on' : ''} onClick={() => setMode('paste')}>본문 붙여넣기</button>
      </div>
      {mode === 'file' ? (
        <div className="field">
          <div className={`dropzone${dragOver ? ' is-over' : ''}`} role="button" tabIndex={0}
            onClick={() => fileInput.current?.click()}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.current?.click(); } }}
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }} onDragLeave={() => setDragOver(false)}
            onDrop={(e) => { e.preventDefault(); setDragOver(false); addFiles(e.dataTransfer.files); }}>
            <Upload size={18} /> 파일을 여기로 끌어 놓거나 눌러서 고르세요
            <small>여러 개 한 번에 · 30개까지 · HWPX·DOCX·PDF·TXT · 파일당 15MB</small>
          </div>
          <input ref={fileInput} type="file" multiple hidden accept=".hwpx,.docx,.pdf,.txt" onChange={(e) => { addFiles(e.target.files); e.target.value = ''; }} />
          {skipped.length > 0 && <p className="sub" style={{ color: 'var(--warn)' }}>올릴 수 없는 형식이라 뺐습니다: {skipped.join(', ')}. HWP 는 HWPX 로, DOC 는 DOCX 로 저장해 올려 주세요.</p>}
          {files.length > 0 && (
            <ul className="file-list">
              {files.map((f, i) => (
                <li key={`${f.name}-${i}`}>
                  <span>{f.name}</span><small>{fmtSize(f.size)}</small>
                  <button type="button" aria-label={`${f.name} 빼기`} onClick={() => setFiles(files.filter((_, k) => k !== i))}><X size={14} /></button>
                </li>
              ))}
            </ul>
          )}
          <span className="hint">스캔한 PDF(사진처럼 된 PDF)는 글자를 읽을 수 없습니다. 구글 문서는 「다운로드 → DOCX」로 받아 올려 주세요.</span>
        </div>
      ) : (
        <div className="field">
          <textarea value={paste} onChange={(e) => setPaste(e.target.value)} placeholder="서면 본문을 붙여 넣어 주세요." style={{ minHeight: 180 }} />
        </div>
      )}
      {failed.length > 0 && (
        <div className="banner banner-warn" style={{ display: 'block', marginTop: 10 }}>
          <b>읽지 못한 파일 {failed.length}개</b>
          <ul style={{ margin: '6px 0 0 18px' }}>{failed.map((f) => <li key={f.name}>{f.name}: {f.error}</li>)}</ul>
        </div>
      )}
      <div className="action-row">
        <button className="btn btn-primary" disabled={busy || !(mode === 'file' ? files.length : paste.trim().length >= 50)} onClick={send}>
          <ShieldCheck size={15} /> {busy ? '올리는 중…' : mode === 'file' && files.length > 1 ? `${files.length}개 올리기` : '올리기'}
        </button>
        <span className="sub">원본은 저장하지 않습니다.</span>
      </div>
    </section>
  );
}

/** 검토: 본문 확인·수정, (선택) AI 2차, 확인 체크 후 승인 */
function ReviewCard({ item, canEdit, st, onClose, onSaved, onError, error }: {
  item: Item; canEdit: boolean; st: Status | null; onClose: () => void; onSaved: (approved: boolean) => void; onError: (e: string | null) => void; error: string | null;
}) {
  // 모달이 열려 있는 동안 뒤 화면이 같이 스크롤되지 않게
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = prev; };
  }, []);
  const [text, setText] = useState(item.content ?? '');
  const [slug, setSlug] = useState(item.service_slug);
  const [title, setTitle] = useState(showTitle(item.title));
  const [note, setNote] = useState(item.note ?? '');
  const [aiUsed, setAiUsed] = useState(!!item.report?.ai_used);
  const [aiProgress, setAiProgress] = useState<string | null>(null);
  const [aiWarn, setAiWarn] = useState<string[]>(item.report?.ai_warnings ?? []);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const left = useMemo(() => leftoversIn(text), [text]);
  const rep = item.report;
  const editor = useRef<HTMLTextAreaElement>(null);
  const [masked, setMasked] = useState<string | null>(null);
  // 경고 목록 중 아직 본문에 남아 있는 것만
  /** 본문 전체에서 같은 글자(띄어 쓴 꼴 포함)를 아직 안 쓴 자리표시로 바꾼다 */
  function maskAll(word: string) {
    const w = word.trim();
    if (w.length < 2) { setMasked('두 글자 이상 골라 주세요.'); return; }
    const used = new Set(text.match(/\[[^\]\n]{1,12}\]/g) ?? []);
    let n = 1; while (used.has(`[인물${n}]`)) n++;
    const ph = `[인물${n}]`;
    const esc = (c: string) => c.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp(Array.from(w.replace(/\s+/g, '')).map(esc).join('[ \\t]?'), /[A-Za-z]/.test(w) ? 'gi' : 'g');
    const count = (text.match(re) ?? []).length;
    if (!count) { setMasked(`「${w}」을(를) 본문에서 찾지 못했습니다.`); return; }
    setText(text.replace(re, ph)); setConfirmed(false);
    setMasked(`「${w}」 ${count}곳을 ${ph}(으)로 바꿨습니다. 저장해야 반영됩니다.`);
  }
  function maskSelection() {
    const el = editor.current;
    if (!el) return;
    const sel = text.slice(el.selectionStart, el.selectionEnd);
    if (!sel.trim()) { setMasked('본문에서 가릴 글자를 먼저 끌어서 골라 주세요.'); return; }
    if (sel.length > 40 || sel.includes('\n')) { setMasked('이름처럼 짧은 글자만 골라 주세요(한 줄, 40자 이내).'); return; }
    maskAll(sel);
  }

  async function aiPass() {
    if (!st) return;
    setBusy(true); onError(null); setAiWarn([]);
    try {
      const chunks: string[] = [];
      let cur = '';
      for (const para of text.split('\n')) {
        if (cur && cur.length + para.length + 1 > st.chunk) { chunks.push(cur); cur = ''; }
        cur = cur ? `${cur}\n${para}` : para;
      }
      if (cur) chunks.push(cur);
      // 조각을 3개씩 동시에 보낸다(한 조각에 1분 안팎). 이미 쓰인 자리표시는 본문 전체에서 모아 알려 준다
      const out: string[] = new Array(chunks.length);
      const warns: string[][] = chunks.map(() => []);
      const known = Array.from(new Set(text.match(/\[[^\]\n]{1,12}\]/g) ?? []));
      let next = 0, done = 0;
      setAiProgress(`0 / ${chunks.length}`);
      const worker = async () => {
        while (next < chunks.length) {
          const i = next++;
          const r = await api<{ text: string; warnings: string[] }>('/admin/exemplars/ai-pass', { method: 'POST', body: JSON.stringify({ text: chunks[i], known }) });
          out[i] = r.text;
          warns[i] = r.warnings.map((w) => `${i + 1}번째 조각: ${w}`);
          setAiProgress(`${++done} / ${chunks.length}`);
        }
      };
      await Promise.all(Array.from({ length: Math.min(3, chunks.length) }, worker));
      setText(out.join('\n')); setAiUsed(true); setAiWarn(warns.flat()); setConfirmed(false);
    } catch (e) { onError((e as Error).message); } finally { setBusy(false); setAiProgress(null); }
  }

  async function save(approve: boolean) {
    setBusy(true); onError(null);
    try {
      await api(`/admin/exemplars/${item.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          content: text, title: title.trim() || undefined, note, ai_used: aiUsed, approve,
          service_slug: slug !== 'unclassified' ? slug : undefined,
        }),
      });
      onSaved(approve);
    } catch (e) { onError((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <section className="admin-card ex-review">
      <div className="admin-head" style={{ marginBottom: 8 }}>
        <div>
          <h2 style={{ margin: 0 }}><FileText size={17} style={{ verticalAlign: -3 }} /> {item.pending ? '검토' : '예시 서면'}: {showTitle(item.title)}</h2>
          <p className="sub">
            {item.pending ? `${item.created_by_name ?? '—'} 님이 ${fmtDate(item.created_at, true)}에 올림` : `확인 ${item.checked_by_name ?? '—'} · ${item.checked_at ? fmtDate(item.checked_at, true) : ''}`}
          </p>
        </div>
        <button className="btn btn-ghost" onClick={onClose}>닫기</button>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}

      {rep && (
        <div className="ex-report">
          <b>자동으로 지운 정보</b>
          {rep.names > 0 && <span className="ex-chip">사람 이름 {rep.names}명</span>}
          {rep.companies > 0 && <span className="ex-chip">회사명 {rep.companies}곳</span>}
          {Object.entries(rep.counts ?? {}).map(([k, n]) => <span key={k} className="ex-chip">{KIND[k] ?? k} {n}건</span>)}
          {aiUsed && <span className="ex-chip ex-ai"><Sparkles size={12} /> AI 2차 확인함</span>}
        </div>
      )}
      {masked && <p className="sub" role="status">{masked}</p>}
      {left.length > 0 && <p className="form-error">아직 남은 정보: {left.join(', ')}. 지우지 않으면 승인되지 않습니다.</p>}
      {aiWarn.map((w) => <p key={w} className="sub">· {w}</p>)}

      <div className="field">
        <label htmlFor="ex-text">본문 <span className="sub">직접 고칠 수 있습니다. 사람은 [갑]·[을], 회사는 [회사1] 처럼 바꿔 주세요.</span></label>
        <textarea id="ex-text" ref={editor} className="draft-editor" style={{ minHeight: 420 }} value={text} readOnly={!canEdit}
          onChange={(e) => { setText(e.target.value); setConfirmed(false); }} />
        {canEdit && (
          <div className="action-row" style={{ marginTop: 6 }}>
            <button type="button" className="btn btn-ghost" style={{ padding: '6px 12px' }} onClick={maskSelection}>고른 글자 모두 가리기</button>
            <span className="sub">본문에서 이름을 끌어서 고른 뒤 누르면, 같은 글자가 모두 [인물]로 바뀝니다.</span>
          </div>
        )}
      </div>

      {canEdit && (
        <>
          <div className="ex-grid">
            <div className="field">
              <label htmlFor="ex-slug">상품 <span className="sub">{rep?.guessed && slug === item.service_slug ? '본문을 보고 자동으로 골랐습니다' : ''}</span></label>
              <select id="ex-slug" value={slug} onChange={(e) => setSlug(e.target.value)}>
                {slug === 'unclassified' && <option value="unclassified">상품을 골라 주세요</option>}
                {PRODUCTS.map((s) => <option key={s.slug} value={s.slug}>{s.name}</option>)}
              </select>
            </div>
          </div>
          <details className="ex-more">
            <summary>제목·메모 고치기 (선택)</summary>
            <div className="ex-grid">
              <div className="field">
                <label htmlFor="ex-title">제목</label>
                <input id="ex-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="ex-note">메모 <span className="sub">어떤 점이 잘 쓰였는지</span></label>
                <input id="ex-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} placeholder="예: 청구원인 구성이 깔끔함" />
              </div>
            </div>
          </details>

          <div className="action-row" style={{ flexWrap: 'wrap', alignItems: 'center' }}>
            {st?.ai_enabled ? (
              <button className="btn btn-ghost" disabled={busy} onClick={aiPass}>
                <Sparkles size={15} /> {aiProgress ? `AI 확인 중… ${aiProgress}` : aiUsed ? 'AI로 다시 확인' : 'AI로 한 번 더 확인'}
              </button>
            ) : (
              <span className="sub">AI 가 아직 켜져 있지 않아 이름·장소는 자동으로 다 못 찾을 수 있습니다. 본문을 직접 확인해 주세요.</span>
            )}
          </div>
          <label className="consent" style={{ marginTop: 12 }}>
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            본문에 의뢰인·상대방 등을 알아볼 수 있는 정보가 남아 있지 않음을 확인했습니다.
          </label>
          <div className="action-row">
            {item.pending ? (
              <>
                <button className="btn btn-primary" disabled={busy || !confirmed || left.length > 0 || slug === 'unclassified' || text.trim().length < 50} onClick={() => save(true)}>
                  <CheckCircle2 size={15} /> 승인하고 참고 자료로 쓰기
                </button>
                <button className="btn btn-ghost" disabled={busy} onClick={() => save(false)}>고친 내용만 저장</button>
              </>
            ) : (
              <button className="btn btn-primary" disabled={busy || !confirmed || left.length > 0 || text.trim().length < 50} onClick={() => save(false)}>저장</button>
            )}
          </div>
        </>
      )}
    </section>
  );
}

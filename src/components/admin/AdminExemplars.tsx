'use client';

/**
 * 예시 서면(AI 초안 참고 자료) — 변호사가 예전에 잘 쓴 서면을 올리면 개인정보를 지운 본만 저장한다.
 * 원본 파일은 서버 메모리에서 글자만 뽑고 버린다(저장하지 않음). 저장한 사람이 비식별화 확인자가 된다.
 * 같은 상품의 초안을 만들 때 활성 예시 중 최신 몇 건이 AI 에 함께 들어간다.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, FileText, ShieldCheck, Sparkles, Trash2, Upload, X } from 'lucide-react';
import { useStaff } from '@/components/admin/AdminShell';
import { AdminHead } from '@/components/admin/ui';
import { SERVICES } from '@/data/services';
import { api, fmtDate } from '@/lib/api';

interface Report { counts: Record<string, number>; names: number; companies: number; suspects: string[]; blocking: string[]; ai_used: boolean }
interface Item {
  id: number; service_slug: string; title: string; note: string | null; active: boolean; chars: number;
  checked_by_name: string | null; created_by_name: string | null; checked_at: string | null; created_at: string; report: Report | null;
  content?: string;
}
interface Status { ai_enabled: boolean; chunk: number; max_chars: number; max_exemplars: number }
interface DeidResult { text: string; report: Report; chunks: string[]; truncated: boolean }
/** 여러 파일을 한 번에 올리면 지운 결과를 줄 세워 두고, 하나씩 확인·저장한다 */
interface Queued { name: string; res: DeidResult }
const baseName = (n: string) => n.replace(/\.[^.]+$/, '').slice(0, 60);

const KIND: Record<string, string> = {
  rrn: '주민등록번호', phone: '전화번호', email: '이메일', card: '카드번호', account: '계좌번호', brn: '사업자등록번호',
  case_no: '사건번호', plate: '차량번호', address: '주소',
};
const PRODUCTS = SERVICES.filter((s) => s.area !== 'consult');
const productName = (slug: string) => SERVICES.find((s) => s.slug === slug)?.name ?? slug;
const V1 = '/api/v1';

async function postForm<T>(path: string, body: FormData): Promise<T> {
  const res = await fetch(`${V1}${path}`, { method: 'POST', credentials: 'include', body });
  if (!res.ok) {
    let msg = `요청에 실패했습니다 (${res.status})`;
    try { const j = await res.json(); if (typeof j.detail === 'string') msg = j.detail; } catch { /* 본문 없음 */ }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export default function AdminExemplars() {
  const staff = useStaff();
  const canEdit = staff.is_lawyer || staff.is_admin;
  const [st, setSt] = useState<Status | null>(null);
  const [items, setItems] = useState<Item[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  // 올리기 단계
  const [slug, setSlug] = useState(PRODUCTS[0]?.slug ?? '');
  const [title, setTitle] = useState('');
  const [note, setNote] = useState('');
  const [mode, setMode] = useState<'file' | 'paste'>('file');
  const [paste, setPaste] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [queue, setQueue] = useState<Queued[]>([]);
  const [failed, setFailed] = useState<{ name: string; error: string }[]>([]);
  const [current, setCurrent] = useState<string | null>(null);
  const [progress, setProgress] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [skipped, setSkipped] = useState<string[]>([]);

  function addFiles(list: FileList | null) {
    const picked = Array.from(list ?? []);
    const ok = picked.filter((f) => /\.(hwpx|docx|pdf|txt)$/i.test(f.name));
    setSkipped(picked.filter((f) => !ok.includes(f)).map((f) => f.name));
    setFiles((prev) => [...prev, ...ok.filter((f) => !prev.some((p) => p.name === f.name && p.size === f.size))].slice(0, 30));
  }
  const fileInput = useRef<HTMLInputElement>(null);
  const [res, setRes] = useState<DeidResult | null>(null);
  const [text, setText] = useState('');
  const [aiUsed, setAiUsed] = useState(false);
  const [aiProgress, setAiProgress] = useState<string | null>(null);
  const [aiWarn, setAiWarn] = useState<string[]>([]);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);

  // 목록 보기
  const [open, setOpen] = useState<Item | null>(null);
  const [filter, setFilter] = useState('');

  const load = useCallback(async () => {
    try {
      const d = await api<{ items: Item[] }>(`/admin/exemplars${filter ? `?service_slug=${filter}` : ''}`);
      setItems(d.items);
    } catch (e) { setError((e as Error).message); }
  }, [filter]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { api<Status>('/admin/exemplars/status').then(setSt).catch(() => setSt(null)); }, []);

  const leftovers = useMemo(() => {
    if (!res) return [];
    // 화면에서 바로 보이게: 남은 형식 정보(서버가 저장 때 다시 막는다)
    const pats: [string, RegExp][] = [
      ['주민등록번호', /\d{6}\s*-\s*[1-8]\d{6}/], ['전화번호', /0\d{1,2}[-. ]\d{3,4}[-. ]\d{4}|01[016789]\d{7,8}/],
      ['이메일', /[\w.+-]+@[\w-]+\.[\w.-]+/], ['계좌번호', /\d{2,6}-\d{2,6}-\d{2,8}/],
    ];
    return pats.filter(([, p]) => p.test(text)).map(([k]) => k);
  }, [res, text]);

  function show(q: Queued | null) {
    setRes(q?.res ?? null); setText(q?.res.text ?? ''); setCurrent(q?.name ?? null);
    setTitle(q && q.name !== '붙여넣은 본문' ? baseName(q.name) : ''); setNote(''); setAiUsed(false); setAiWarn([]); setConfirmed(false);
  }

  /** 지금 것을 끝내고(저장 또는 버림) 다음 파일로. 남은 게 없으면 처음 화면으로 */
  function next() {
    const [head, ...rest] = queue;
    setQueue(rest);
    show(head ?? null);
    if (!head) {
      setFiles([]); setPaste(''); setFailed([]);
      if (fileInput.current) fileInput.current.value = '';
    }
  }

  function cancelAll() {
    if (queue.length && !confirm(`확인하지 않은 파일 ${queue.length}개도 함께 버릴까요? (원본은 저장되지 않았습니다)`)) return;
    setQueue([]); show(null); setFiles([]); setPaste(''); setFailed([]);
    if (fileInput.current) fileInput.current.value = '';
  }

  async function deidentify() {
    setBusy(true); setError(null); setMsg(null); setFailed([]);
    const done: Queued[] = [];
    const bad: { name: string; error: string }[] = [];
    // 파일은 하나씩 차례로 보낸다(한 요청이 짧게 끝나도록, 실패한 파일만 따로 알리도록)
    const jobs: { name: string; fd: FormData }[] = mode === 'file'
      ? files.map((f) => { const fd = new FormData(); fd.append('file', f); return { name: f.name, fd }; })
      : [{ name: '붙여넣은 본문', fd: (() => { const fd = new FormData(); fd.append('text', paste); return fd; })() }];
    for (let i = 0; i < jobs.length; i++) {
      if (jobs.length > 1) setProgress(`${i + 1} / ${jobs.length}`);
      try {
        done.push({ name: jobs[i].name, res: await postForm<DeidResult>('/admin/exemplars/deidentify', jobs[i].fd) });
      } catch (e) {
        bad.push({ name: jobs[i].name, error: (e as Error).message });
      }
    }
    // 원본은 화면에서도 비운다
    setPaste(''); setFiles([]); setSkipped([]);
    if (fileInput.current) fileInput.current.value = '';
    setFailed(bad); setProgress(null); setBusy(false);
    const [head, ...rest] = done;
    setQueue(rest);
    if (head) {
      show(head);
      // 한 파일만 올렸고 제목을 미리 적었으면 그 제목을 쓴다
      if (jobs.length === 1 && title.trim()) setTitle(title);
    } else if (bad.length === 1) {
      setError(`${bad[0].name}: ${bad[0].error}`); setFailed([]);
    }
  }

  async function aiPass() {
    if (!st) return;
    setBusy(true); setError(null); setAiWarn([]);
    try {
      // 지금 편집 중인 글(1차 결과)을 조각내어 차례로 보낸다 — 한 번 요청이 프록시 제한 시간 안에 끝나게
      const chunks: string[] = [];
      let cur = '';
      for (const para of text.split('\n')) {
        if (cur && cur.length + para.length + 1 > st.chunk) { chunks.push(cur); cur = ''; }
        cur = cur ? `${cur}\n${para}` : para;
      }
      if (cur) chunks.push(cur);
      const out: string[] = [];
      const warns: string[] = [];
      for (let i = 0; i < chunks.length; i++) {
        setAiProgress(`${i + 1} / ${chunks.length}`);
        const known = Array.from(new Set((out.join('\n') + text).match(/\[[^\]\n]{1,12}\]/g) ?? []));
        const r = await api<{ text: string; warnings: string[] }>('/admin/exemplars/ai-pass', { method: 'POST', body: JSON.stringify({ text: chunks[i], known }) });
        out.push(r.text);
        warns.push(...r.warnings.map((w) => `${i + 1}번째 조각: ${w}`));
      }
      setText(out.join('\n')); setAiUsed(true); setAiWarn(warns); setConfirmed(false);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); setAiProgress(null); }
  }

  async function save() {
    setBusy(true); setError(null);
    try {
      await api<Item>('/admin/exemplars', { method: 'POST', body: JSON.stringify({ service_slug: slug, title: title.trim(), content: text, note: note.trim() || null, ai_used: aiUsed }) });
      setMsg(queue.length ? `「${title.trim()}」을 저장했습니다. 다음 파일을 확인해 주세요 (남은 파일 ${queue.length}개).` : '예시 서면을 저장했습니다. 이 상품의 AI 초안을 만들 때 참고합니다.');
      next();
      load();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function view(id: number) {
    try { setOpen(await api<Item>(`/admin/exemplars/${id}`)); } catch (e) { setError((e as Error).message); }
  }

  async function patch(id: number, body: Partial<Pick<Item, 'active' | 'title' | 'note' | 'content'>>) {
    setError(null);
    try {
      const r = await api<Item>(`/admin/exemplars/${id}`, { method: 'PATCH', body: JSON.stringify(body) });
      if (open?.id === id) setOpen(r);
      load();
    } catch (e) { setError((e as Error).message); }
  }

  async function remove(id: number) {
    if (!confirm('이 예시 서면을 지울까요? 되돌릴 수 없습니다.')) return;
    try { await api(`/admin/exemplars/${id}`, { method: 'DELETE' }); if (open?.id === id) setOpen(null); load(); } catch (e) { setError((e as Error).message); }
  }

  const activeCount = (s: string) => items?.filter((i) => i.service_slug === s && i.active).length ?? 0;

  return (
    <>
      <AdminHead title="예시 서면" sub="AI 초안의 품질을 높이기 위한 참고 자료입니다. 개인정보를 지운 본만 저장하고, 원본 파일은 저장하지 않습니다." />
      {error && <p className="form-error" role="alert">{error}</p>}
      {msg && <p className="banner banner-good" style={{ marginTop: 0, marginBottom: 14 }}>{msg}</p>}

      {canEdit ? (
        <section className="admin-card ex-upload">
          <h2><Upload size={17} style={{ verticalAlign: -3 }} /> 예시 서면 올리기</h2>
          <ol className="ex-steps">
            <li className={!res ? 'now' : 'done'}>원본 올리기</li>
            <li className={res && !confirmed ? 'now' : confirmed ? 'done' : ''}>개인정보 지우기·확인</li>
            <li className={confirmed ? 'now' : ''}>저장</li>
          </ol>

          {failed.length > 0 && (
            <div className="banner banner-warn" style={{ display: 'block', marginBottom: 12 }}>
              <b>읽지 못한 파일 {failed.length}개</b>
              <ul style={{ margin: '6px 0 0 18px' }}>{failed.map((f) => <li key={f.name}>{f.name} — {f.error}</li>)}</ul>
            </div>
          )}
          {!res ? (
            <>
              <div className="ex-grid">
                <div className="field">
                  <label htmlFor="ex-slug">상품</label>
                  <select id="ex-slug" value={slug} onChange={(e) => setSlug(e.target.value)}>
                    {PRODUCTS.map((s) => <option key={s.slug} value={s.slug}>{s.name}{activeCount(s.slug) ? ` (${activeCount(s.slug)}건)` : ''}</option>)}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="ex-title">제목 <span className="sub">(이름 등 개인정보 없이)</span></label>
                  <input id="ex-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} placeholder="예: 대여금 지급명령 — 분할 대여, 일부 변제" />
                </div>
              </div>
              <div className="tabs" role="tablist" style={{ margin: '6px 0 10px' }}>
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
                  {skipped.length > 0 && <p className="sub" style={{ color: 'var(--warn)' }}>올릴 수 없는 형식이라 뺐습니다: {skipped.join(', ')} — HWP 는 HWPX 로, DOC 는 DOCX 로 저장해 올려 주세요.</p>}
                  {files.length > 0 && (
                    <ul className="file-list">
                      {files.map((f, i) => (
                        <li key={`${f.name}-${i}`}>
                          <span>{f.name}</span><small>{f.size < 1024 * 1024 ? `${Math.max(1, Math.round(f.size / 1024))}KB` : `${(f.size / 1024 / 1024).toFixed(1)}MB`}</small>
                          <button type="button" aria-label={`${f.name} 빼기`} onClick={() => setFiles(files.filter((_, k) => k !== i))}><X size={14} /></button>
                        </li>
                      ))}
                    </ul>
                  )}
                  {files.length > 1 && <span className="hint">모두 위에서 고른 상품으로 올라갑니다(확인할 때 파일마다 바꿀 수 있습니다). 제목은 파일 이름으로 채워집니다.</span>}
                  <span className="hint">스캔한 PDF(사진처럼 된 PDF)는 글자를 읽을 수 없습니다. 구글 문서는 「다운로드 → DOCX」로 받아 올려 주세요.</span>
                </div>
              ) : (
                <div className="field">
                  <textarea value={paste} onChange={(e) => setPaste(e.target.value)} placeholder="서면 본문을 붙여 넣어 주세요." style={{ minHeight: 180 }} />
                </div>
              )}
              <div className="action-row">
                <button className="btn btn-primary" disabled={busy || !(mode === 'file' ? files.length : paste.trim().length >= 50)} onClick={deidentify}>
                  <ShieldCheck size={15} /> {busy ? `처리 중…${progress ? ` ${progress}` : ''}` : '개인정보 지우기'}
                </button>
                <span className="sub">원본은 저장하지 않습니다. 결과를 확인한 뒤 저장해야 참고 자료로 쓰입니다.</span>
              </div>
            </>
          ) : (
            <>
              <div className="ex-queue">
                <span><FileText size={14} style={{ verticalAlign: -2 }} /> <b>{current}</b></span>
                {queue.length > 0 && <span className="sub">다음 확인할 파일 {queue.length}개: {queue.map((q) => q.name).join(', ')}</span>}
              </div>
              <div className="ex-report">
                <b>지운 정보</b>
                {res.report.names > 0 && <span className="ex-chip">사람 이름 {res.report.names}명</span>}
                {res.report.companies > 0 && <span className="ex-chip">회사명 {res.report.companies}곳</span>}
                {Object.entries(res.report.counts).map(([k, n]) => <span key={k} className="ex-chip">{KIND[k] ?? k} {n}건</span>)}
                {!res.report.names && !res.report.companies && !Object.keys(res.report.counts).length && <span className="sub">자동으로 찾은 정보가 없습니다.</span>}
                {aiUsed && <span className="ex-chip ex-ai"><Sparkles size={12} /> AI 2차 확인함</span>}
              </div>
              {res.truncated && <p className="banner banner-warn" style={{ display: 'block' }}>본문이 길어 앞부분 {st?.max_chars.toLocaleString('ko-KR')}자만 처리했습니다.</p>}
              {res.report.suspects.length > 0 && (
                <div className="banner banner-warn" style={{ display: 'block' }}>
                  <b><AlertTriangle size={14} style={{ verticalAlign: -2 }} /> 이름일 수 있는 낱말</b> — 본문에서 찾아 확인해 주세요: {res.report.suspects.join(', ')}
                </div>
              )}
              {leftovers.length > 0 && <p className="form-error">아직 남은 정보: {leftovers.join(', ')} — 지우지 않으면 저장되지 않습니다.</p>}
              {aiWarn.map((w) => <p key={w} className="sub">· {w}</p>)}

              <div className="field">
                <label htmlFor="ex-text">지운 결과 <span className="sub">— 직접 고칠 수 있습니다. 사람은 [갑]·[을], 회사는 [회사1] 처럼 바꿔 주세요.</span></label>
                <textarea id="ex-text" className="draft-editor" style={{ minHeight: 420 }} value={text} onChange={(e) => { setText(e.target.value); setConfirmed(false); }} />
              </div>
              <div className="ex-grid ex-grid-3">
                <div className="field">
                  <label htmlFor="ex-slug2">상품</label>
                  <select id="ex-slug2" value={slug} onChange={(e) => setSlug(e.target.value)}>
                    {PRODUCTS.map((s) => <option key={s.slug} value={s.slug}>{s.name}</option>)}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="ex-title2">제목 <span className="sub">(이름 등 개인정보 없이)</span></label>
                  <input id="ex-title2" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
                </div>
                <div className="field">
                  <label htmlFor="ex-note">메모 (선택) <span className="sub">— 어떤 점이 잘 쓰였는지</span></label>
                  <input id="ex-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} placeholder="예: 청구원인 구성이 깔끔함, 지연손해금 계산 예시" />
                </div>
              </div>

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
                본문에 의뢰인·상대방 등을 알아볼 수 있는 정보가 남아 있지 않음을 확인했습니다.{staff.name ? ` (확인자: ${staff.name})` : ''}
              </label>
              <div className="action-row">
                <button className="btn btn-primary" disabled={busy || !confirmed || !title.trim() || leftovers.length > 0 || text.trim().length < 50} onClick={save}>저장</button>
                <button className="btn btn-ghost" disabled={busy} onClick={next}>{queue.length ? '이 파일 버리고 다음' : '버리기'}</button>
                {queue.length > 0 && <button className="btn btn-ghost" disabled={busy} onClick={cancelAll}>모두 그만두기</button>}
              </div>
            </>
          )}
        </section>
      ) : (
        <p className="sub" style={{ marginBottom: 14 }}>예시 서면은 변호사 또는 관리자만 올릴 수 있습니다.</p>
      )}

      <section className="admin-card">
        <div className="admin-head" style={{ marginBottom: 8 }}>
          <h2 style={{ margin: 0 }}><FileText size={17} style={{ verticalAlign: -3 }} /> 저장된 예시 서면</h2>
          <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="상품으로 거르기">
            <option value="">전체 상품</option>
            {PRODUCTS.map((s) => <option key={s.slug} value={s.slug}>{s.name}</option>)}
          </select>
        </div>
        <p className="sub">초안을 만들 때 같은 상품의 사용 중인 예시 중 최신 {st?.max_exemplars ?? 3}건을 참고합니다.</p>
        {!items ? <div className="spinner" /> : items.length === 0 ? <p className="sub" style={{ marginTop: 12 }}>아직 없습니다.</p> : (
          <table className="table admin-table" style={{ marginTop: 12 }}>
            <thead><tr><th>상품</th><th>제목</th><th>분량</th><th>확인</th><th>사용</th><th /></tr></thead>
            <tbody>
              {items.map((i) => (
                <tr key={i.id} className={i.active ? '' : 'muted-row'}>
                  <td>{productName(i.service_slug)}</td>
                  <td><button className="link-btn" onClick={() => view(i.id)}>{i.title}</button>{i.note && <div className="sub">{i.note}</div>}</td>
                  <td>{i.chars.toLocaleString('ko-KR')}자</td>
                  <td>{i.checked_by_name ?? '—'}<div className="sub">{i.checked_at ? fmtDate(i.checked_at, true) : ''}{i.report?.ai_used ? ' · AI 확인' : ''}</div></td>
                  <td>
                    <label className="consent" style={{ margin: 0 }}>
                      <input type="checkbox" checked={i.active} disabled={!canEdit} onChange={(e) => patch(i.id, { active: e.target.checked })} />
                      {i.active ? '사용' : '안 씀'}
                    </label>
                  </td>
                  <td>{canEdit && <button className="link-btn" aria-label="지우기" onClick={() => remove(i.id)}><Trash2 size={14} /></button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {open && <ExemplarView item={open} canEdit={canEdit} onClose={() => setOpen(null)} onSave={(content) => patch(open.id, { content })} />}
    </>
  );
}

function ExemplarView({ item, canEdit, onClose, onSave }: { item: Item; canEdit: boolean; onClose: () => void; onSave: (content: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(item.content ?? '');
  useEffect(() => { setText(item.content ?? ''); setEditing(false); }, [item]);
  return (
    <section className="admin-card">
      <div className="admin-head" style={{ marginBottom: 8 }}>
        <div>
          <h2 style={{ margin: 0 }}>{item.title}</h2>
          <p className="sub">{productName(item.service_slug)} · 확인 {item.checked_by_name ?? '—'} {item.checked_at ? fmtDate(item.checked_at, true) : ''}</p>
        </div>
        <div className="action-row" style={{ margin: 0 }}>
          {canEdit && !editing && <button className="btn btn-ghost" onClick={() => setEditing(true)}>고치기</button>}
          <button className="btn btn-ghost" onClick={onClose}>닫기</button>
        </div>
      </div>
      {editing ? (
        <>
          <textarea className="draft-editor" style={{ minHeight: 420 }} value={text} onChange={(e) => setText(e.target.value)} />
          <p className="sub" style={{ marginBottom: 8 }}>고쳐 저장하면 고친 사람이 비식별화 확인자로 바뀝니다.</p>
          <div className="action-row">
            <button className="btn btn-primary" disabled={text.trim().length < 50} onClick={() => onSave(text)}>저장</button>
            <button className="btn btn-ghost" onClick={() => { setText(item.content ?? ''); setEditing(false); }}>취소</button>
          </div>
        </>
      ) : (
        <pre className="draft-text">{item.content}</pre>
      )}
    </section>
  );
}

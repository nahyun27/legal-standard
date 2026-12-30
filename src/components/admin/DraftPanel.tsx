'use client';

/**
 * 사건 상세의 "서면 초안" — AI 초안 생성·다시 생성(추가 프롬프트 저장)·직접 수정·버전 비교.
 * 초안은 직원에게만 보인다. 고객에게 가는 서면은 기존처럼 파일로 올리고 변호사 검수를 거친다.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Copy, Download, Eye, GitCompare, Pencil, Sparkles, Upload } from 'lucide-react';
import DraftPreview, { BlankList, DRAFT_PREVIEW_EVENT, docxUrl, Rich, type Blank } from '@/components/admin/DraftPreview';
import { lineDiff } from '@/components/admin/diff';
import { api, fmtDate, upload } from '@/lib/api';

export interface Draft {
  id: number; version: number; content: string; source: 'ai' | 'human'; status: 'generating' | 'ready' | 'failed';
  error: string | null; model: string | null; extra_prompt: string | null; base_version: number | null;
  exemplar_ids: number[]; flagged_citations: { kind: string; ref: string }[]; leaks?: { kind: string; text: string }[]; blanks?: Blank[];
  input_tokens: number | null; output_tokens: number | null; latency_ms: number | null;
  created_by_name: string | null; created_at: string;
}

interface DraftList {
  items: Draft[];
  template: { title: string; placeholder: boolean; sections: string[]; allowed_citations: string[] };
  can_generate: boolean;
  can_adopt: boolean;
  /** 서면으로 확정한 버전 → 서면 파일 id */
  adopted: Record<string, number>;
  /** 담당 변호사 서명 이미지 주소(없으면 null → 서명 자리에 '(인)') */
  signature_url: string | null;
  lawyer_name: string | null;
  /** 변호사는 확정하면서 검수까지 끝낸다(검수 요청 없이) — 체크리스트·수임약정 서명 여부 */
  is_lawyer: boolean;
  case_status: string;
  checklist: string[];
  retainer_ok: boolean;
}

interface DraftingStatus { enabled: boolean; provider: string | null; model: string | null }

const short = (s: string, n = 40) => (s.length > n ? `${s.slice(0, n)}…` : s);

export default function DraftPanel({ caseId, onChange }: { caseId: number; onChange?: () => void }) {
  const [data, setData] = useState<DraftList | null>(null);
  const [st, setSt] = useState<DraftingStatus | null>(null);
  const [sel, setSel] = useState<number | null>(null);
  const [extra, setExtra] = useState('');
  const [fromSelected, setFromSelected] = useState(false);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState('');
  const [showDiff, setShowDiff] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [preview, setPreview] = useState(false);
  // 사건 화면 「검수 대상」의 미리보기 버튼 — 그 버전을 골라 미리보기를 연다
  useEffect(() => {
    const open = (e: Event) => { setSel((e as CustomEvent<number>).detail); setShowDiff(false); setPreview(true); };
    window.addEventListener(DRAFT_PREVIEW_EVENT, open);
    return () => window.removeEventListener(DRAFT_PREVIEW_EVENT, open);
  }, []);
  const [uploaded, setUploaded] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const d = await api<DraftList>(`/admin/cases/${caseId}/drafts`);
      setData(d);
      setSel((cur) => (cur !== null && d.items.some((x) => x.version === cur) ? cur : d.items[0]?.version ?? null));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [caseId]);

  useEffect(() => {
    load();
    api<DraftingStatus>('/admin/drafting/status').then(setSt).catch(() => setSt(null));
  }, [load]);

  const generating = data?.items.some((x) => x.status === 'generating') ?? false;
  useEffect(() => {
    if (!generating) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [generating, load]);

  const current = data?.items.find((x) => x.version === sel) ?? null;
  const base = current?.base_version ? data?.items.find((x) => x.version === current.base_version) ?? null : null;
  const diff = useMemo(() => (showDiff && current && base ? lineDiff(base.content, current.content) : null), [showDiff, current, base]);

  async function run(path: string, body: unknown, after?: () => void) {
    setBusy(true);
    setError(null);
    try {
      const d = await api<Draft>(`/admin/cases/${caseId}/${path}`, { method: 'POST', body: JSON.stringify(body) });
      after?.();
      await load();
      setSel(d.version);
      onChange?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function generate() {
    const baseVersion = fromSelected && current?.status === 'ready' ? current.version : undefined;
    run('drafts/generate', { extra_prompt: extra.trim() || undefined, base_version: baseVersion }, () => setExtra(''));
  }

  function startEdit() {
    setText(current?.content ?? '');
    setEditing(true);
    setShowDiff(false);
  }

  function saveEdit() {
    run('drafts', { content: text, base_version: current?.status === 'ready' ? current.version : undefined }, () => setEditing(false));
  }

  async function copy() {
    if (!current) return;
    try {
      await navigator.clipboard.writeText(current.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setError('복사하지 못했습니다. 본문을 직접 선택해 복사해 주세요.');
    }
  }

  /** 서면 확정 — checklist 를 함께 보내면(변호사) 검수 완료까지. 검수까지 끝났으면 true */
  async function adopt(ack: { ack_leaks: boolean; ack_blanks: boolean; checklist?: string[] }) {
    if (!current) return false;
    const r = await api<{ approved: boolean }>(`/admin/cases/${caseId}/drafts/${current.version}/adopt`, { method: 'POST', body: JSON.stringify(ack) });
    await load();
    onChange?.();
    return r.approved;
  }

  /** 빈칸 하나 채우기 — 그 자리만 바꾼 새 버전으로 저장되고 그 버전을 연다 */
  async function fillBlank(mark: string, value: string) {
    if (!current) return;
    const d = await api<Draft>(`/admin/cases/${caseId}/drafts/${current.version}/fill`, { method: 'POST', body: JSON.stringify({ mark, value }) });
    await load();
    setSel(d.version);
  }

  /** 직접 고친 파일을 올린 뒤 변호사가 바로 검수 완료 */
  async function approve(checklist: string[]) {
    await api(`/admin/cases/${caseId}/approve`, { method: 'POST', body: JSON.stringify({ checklist }) });
    setUploaded(null);
    await load();
    onChange?.();
  }

  /** Word로 받아 직접 고친 파일을 서면 파일로 올린다(사건 상세 「서면 올리기」와 같다) */
  async function uploadEdited(f: File) {
    await upload(`/admin/cases/${caseId}/files`, f, { kind: 'document' });
    setUploaded(f.name);
    await load();
    onChange?.();
  }

  async function submitReview() {
    await api(`/admin/cases/${caseId}/submit-review`, { method: 'POST' });
    setPreview(false);
    setUploaded(null);
    await load();
    onChange?.();
  }

  if (!data) return <section className="admin-card"><h2>서면 초안</h2>{error ? <p className="form-error">{error}</p> : <div className="spinner" />}</section>;

  const hasReady = data.items.some((x) => x.status === 'ready');

  return (
    <section className="admin-card draft-panel">
      <h2>서면 초안</h2>
      <p className="sub">
        {st?.enabled ? <>AI 초안 사용 가능 · {st.provider === 'fake' ? '개발용 가짜 모델' : st.model}</> : 'AI 초안 생성이 아직 설정되지 않았습니다. 직접 작성은 할 수 있습니다.'}
        {' · '}템플릿: {data.template.title}{data.template.placeholder && ' (임시안, 변호사 템플릿으로 교체 예정)'}
      </p>
      <p className="sub">초안은 고객에게 보이지 않습니다. 「미리보기」에서 서면 모양을 보고 {data.is_lawyer ? '검수 체크리스트를 확인하고 「확정하고 검수 완료」를 누르면 서면 파일이 되고 검수까지 끝납니다.' : '「이 버전으로 서면 확정」을 누르면 서면 파일이 되고, 검수를 요청할 수 있습니다.'} Word로 받아 직접 고쳤다면 「고친 파일 올려 확정」으로 올리면 됩니다.
        {' '}담당 변호사 이름·작성일·의뢰인 생년월일은 수임 확정·수임약정 서명 뒤 자동으로 채워지고, 서명란에는 {data.signature_url ? <>{data.lawyer_name ?? '담당'} 변호사의 등록 서명이 들어갑니다.</> : <>등록한 서명이 없으면 &lsquo;(인)&rsquo;이 들어갑니다(서명은 「설정」에서 등록).</>}</p>
      {error && <p className="form-error" role="alert">{error}</p>}
      <input ref={fileRef} type="file" hidden accept=".docx,.doc,.hwp,.hwpx,.pdf"
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) uploadEdited(f).catch((err) => setError((err as Error).message)); }} />
      {uploaded && (
        <div className="banner banner-good draft-uploaded">
          <CheckCircle2 size={16} /> <span>직접 고친 「{uploaded}」을 서면 파일로 올렸습니다.</span>
          {data.can_adopt && (data.is_lawyer
            ? <span className="sub">위 「지금 할 일」에서 체크리스트를 확인하고 검수를 마치세요.</span>
            : <button className="btn btn-primary btn-sm" onClick={() => submitReview().catch((err) => setError((err as Error).message))}>바로 검수 요청</button>)}
        </div>
      )}

      {data.can_generate && (
        <div className="draft-gen">
          <div className="field">
            <label htmlFor="draft-extra">추가 지시 (선택 · 버전에 함께 저장)</label>
            <textarea id="draft-extra" value={extra} maxLength={2000} onChange={(e) => setExtra(e.target.value)}
              placeholder="예: 청구원인을 3문단 이내로 줄이고, 내용증명 발송 경과를 앞에 넣어 주세요" />
          </div>
          <div className="action-row">
            {hasReady && (
              <label className="consent" style={{ margin: 0 }}>
                <input type="checkbox" checked={fromSelected} onChange={(e) => setFromSelected(e.target.checked)} disabled={current?.status !== 'ready'} />
                선택한 버전(v{current?.version})을 바탕으로 고쳐 쓰기
              </label>
            )}
            <button className="btn btn-primary" disabled={busy || generating || !st?.enabled} onClick={generate}>
              <Sparkles size={15} /> {generating ? '생성 중…' : hasReady ? '다시 생성' : 'AI 초안 생성'}
            </button>
            {!editing && (
              <button className="btn btn-ghost" disabled={busy || generating} onClick={startEdit}>
                <Pencil size={15} /> {current ? '직접 수정' : '직접 작성'}
              </button>
            )}
          </div>
        </div>
      )}

      {data.items.length > 0 && (
        <div className="draft-body">
          <ol className="draft-versions">
            {data.items.map((d) => (
              <li key={d.version}>
                <button className={d.version === sel ? 'on' : ''} onClick={() => { setSel(d.version); setEditing(false); setShowDiff(false); }}>
                  <b>v{d.version}</b>
                  <span className={`draft-src s-${d.source}`}>{d.source === 'ai' ? 'AI' : '직접 수정'}</span>
                  {data.adopted[String(d.version)] && <span className="draft-src s-adopted"><CheckCircle2 size={11} /> 서면 확정</span>}
                  {d.status === 'generating' && <span className="draft-src s-gen">생성 중</span>}
                  {d.status === 'failed' && <span className="draft-src s-fail">실패</span>}
                  <small>{d.created_by_name ?? '—'} · {fmtDate(d.created_at, true)}{d.base_version ? ` · v${d.base_version} 기반` : ''}</small>
                  {d.extra_prompt && <small className="draft-extra">“{short(d.extra_prompt)}”</small>}
                </button>
              </li>
            ))}
          </ol>

          <div className="draft-view">
            {editing ? (
              <>
                <textarea className="draft-editor" value={text} onChange={(e) => setText(e.target.value)} />
                <div className="action-row">
                  <button className="btn btn-primary" disabled={busy || !text.trim()} onClick={saveEdit}>새 버전으로 저장</button>
                  <button className="btn btn-ghost" disabled={busy} onClick={() => setEditing(false)}>취소</button>
                </div>
              </>
            ) : current ? (
              <>
                <div className="draft-meta">
                  {current.model && <span>모델 {current.model}</span>}
                  {current.latency_ms !== null && <span>{(current.latency_ms / 1000).toFixed(1)}초</span>}
                  {current.input_tokens !== null && <span>입력 {current.input_tokens.toLocaleString('ko-KR')} · 출력 {(current.output_tokens ?? 0).toLocaleString('ko-KR')} 토큰</span>}
                  {current.exemplar_ids.length > 0 && <span>예시 서면 {current.exemplar_ids.length}건 참고</span>}
                  <span className="draft-tools">
                    {base && <button className="link-btn" onClick={() => setShowDiff(!showDiff)}><GitCompare size={14} /> {showDiff ? '본문 보기' : `v${base.version}과 비교`}</button>}
                    {current.status === 'ready' && <button className="link-btn" onClick={copy}><Copy size={14} /> {copied ? '복사됨' : '복사'}</button>}
                    {current.status === 'ready' && <a className="link-btn" href={docxUrl(caseId, current.version)}><Download size={14} /> Word</a>}
                    {current.status === 'ready' && data.can_adopt && <button className="link-btn" onClick={() => fileRef.current?.click()}><Upload size={14} /> 고친 파일 올려 확정</button>}
                    {current.status === 'ready' && <button className="btn btn-primary btn-sm" onClick={() => setPreview(true)}><Eye size={14} /> 미리보기{data.can_adopt && !data.adopted[String(current.version)] ? '·확정' : ''}</button>}
                  </span>
                </div>
                {current.extra_prompt && <p className="draft-prompt"><b>추가 지시</b> {current.extra_prompt}</p>}
                {current.flagged_citations.length > 0 && (
                  <div className="banner banner-warn" style={{ display: 'block', marginBottom: 10 }}>
                    <b><AlertTriangle size={15} style={{ verticalAlign: -3 }} /> 허용 목록에 없는 인용 {current.flagged_citations.length}건</b>: 원문을 확인하세요.
                    <ul style={{ margin: '6px 0 0 18px' }}>{current.flagged_citations.map((f) => <li key={f.ref}>{f.ref}</li>)}</ul>
                  </div>
                )}
                {(current.leaks?.length ?? 0) > 0 && (
                  <div className="banner banner-warn" style={{ display: 'block', marginBottom: 10 }}>
                    <b><AlertTriangle size={15} style={{ verticalAlign: -3 }} /> 예시 서면에서 섞여 들어온 것 같은 낱말 {current.leaks!.length}개</b>: 이번 사건 정보에는 없고 참고한 예시 서면에만 있는 낱말입니다. 다른 의뢰인의 정보일 수 있으니 확인하고 고치세요.
                    <ul style={{ margin: '6px 0 0 18px' }}>{current.leaks!.map((l) => <li key={l.text}>{l.text} <small className="sub">({l.kind})</small></li>)}</ul>
                  </div>
                )}
                {current.status === 'ready' && !showDiff && (
                  <BlankList blanks={current.blanks ?? []}
                    onFill={['reviewing', 'in_progress'].includes(data.case_status) ? fillBlank : undefined}
                    locked={data.case_status === 'lawyer_review' ? '검수 중이라 서면을 고칠 수 없습니다. 채우려면 「지금 할 일」에서 반려해 서면 준비 단계로 되돌리세요.'
                      : ['approved', 'delivered'].includes(data.case_status) ? '검수가 끝나 서면을 고칠 수 없습니다. 최종본에는 이 자리가 빈칸으로 들어가 있으니, 「파일」에서 최종본을 받아 채운 뒤 제출하세요.' : undefined} />
                )}
                {current.status === 'generating' && <p className="sub"><span className="spinner inline" /> 초안을 만드는 중입니다. 1~2분 걸릴 수 있습니다.</p>}
                {current.status === 'failed' && <p className="form-error">{current.error ?? '생성에 실패했습니다.'}</p>}
                {current.status === 'ready' && (showDiff ? (
                  diff ? (
                    <pre className="draft-text draft-diff">
                      {diff.map((l, i) => <span key={i} className={`d-${l.type}`}>{l.type === 'add' ? '+ ' : l.type === 'del' ? '- ' : '  '}{l.text}{'\n'}</span>)}
                    </pre>
                  ) : <p className="sub">본문이 너무 길어 비교를 생략했습니다.</p>
                ) : <pre className="draft-text"><Rich text={current.content} blanks={current.blanks ?? []} sign={data.signature_url ? '(서명)' : '(인)'} /></pre>)}
              </>
            ) : null}
          </div>
        </div>
      )}
      {data.items.length === 0 && !editing && <p className="sub" style={{ marginTop: 8 }}>아직 초안이 없습니다.</p>}
      {preview && current?.status === 'ready' && (
        <DraftPreview caseId={caseId} version={current.version} title={data.template.title} content={current.content} sections={data.template.sections}
          leaks={current.leaks?.length ?? 0} blanks={current.blanks ?? []} canAdopt={data.can_adopt} adoptedFileId={data.adopted[String(current.version)] ?? null}
          signatureUrl={data.signature_url} isLawyer={data.is_lawyer} checklist={data.checklist} retainerOk={data.retainer_ok} inReview={data.case_status === 'lawyer_review'}
          onAdopt={adopt} onApprove={approve} onUploadEdited={uploadEdited} onSubmitReview={submitReview} onClose={() => setPreview(false)} />
      )}
      {data.items.length === 0 && editing && (
        <div className="draft-view">
          <textarea className="draft-editor" value={text} onChange={(e) => setText(e.target.value)} />
          <div className="action-row">
            <button className="btn btn-primary" disabled={busy || !text.trim()} onClick={saveEdit}>새 버전으로 저장</button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => setEditing(false)}>취소</button>
          </div>
        </div>
      )}
    </section>
  );
}

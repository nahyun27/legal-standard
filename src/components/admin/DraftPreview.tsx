'use client';

/** 초안 미리보기 — 실제로 나갈 Word 서면(변호사 기본양식 모양: 머리글·로고·쪽 번호·표 포함)을 그대로 그려 보여 주고,
 * Word 받기·인쇄(PDF 저장)·서면 확정을 한 곳에서. 그림은 docx-preview 가 백엔드가 만든 .docx(?marks=1)를 그린다.
 * [담당변호사 서명] 자리에는 담당 변호사가 등록한 서명 이미지를, 없으면 '(인)'(Word 와 같은 파일이라 같다).
 * 아직 값이 없는 자리(blanks — 백엔드 fill.blanks)는 화면에선 번호 붙은 빈칸(〔1〕) + 위쪽 설명, 인쇄·Word 에선 그냥 빈칸.
 * 파일을 못 받으면 글만으로 A4 모양을 그린다(layout — 줄 규칙은 backend/app/drafting/docx.py 의 일반 서면과 같다). */

import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, CircleDashed, Download, Printer, Upload, X } from 'lucide-react';
import { API_BASE, apiBlob } from '@/lib/api';
import ReviewChecklist from '@/components/admin/ReviewChecklist';

const HEADINGS = new Set([
  '신청취지', '청구취지', '신청이유', '청구원인', '소명방법', '입증방법', '증거방법', '첨부서류', '당사자', '당사자표시',
  '고소취지', '고소사실', '고소이유', '범죄사실', '피고소인', '고소인', '증거자료', '관련사건', '결론', '요지', '사건개요',
  '답변취지', '답변이유', '의견', '신청인', '피신청인', '채권자', '채무자', '소명자료', '별지', '목록', '청구금액',
]);
const TITLE_RE = /(신청서|소장|고소장|내용증명|통고서|답변서|의견서|준비서면|진정서|합의서|탄원서|계약서|확인서|서면)$/;

type Kind = 'title' | 'heading' | 'court' | 'body' | 'blank';

export function layout(text: string, sections: string[]): { kind: Kind; text: string }[] {
  const extra = new Set(sections.map((s) => s.replace(/\s+/g, '')));
  const lines = text.replace(/\r\n/g, '\n').split('\n');
  const first = Math.max(0, lines.findIndex((l) => l.trim()));
  return lines.map((raw, i) => {
    const line = /^\s*(#|\*\*)/.test(raw) ? raw.replace(/^[#*\s]+|[#*\s]+$/g, '') : raw.trimEnd();
    const s = line.replace(/\s+/g, '');
    if (!s) return { kind: 'blank', text: '' };
    const bare = s.replace(/^[[\]#*]+|[[\]#*]+$/g, '');
    if (i - first === 0 && s.length <= 24 && TITLE_RE.test(s)) return { kind: 'title', text: line.trim() };
    if (HEADINGS.has(bare) || extra.has(bare) || (s.length <= 14 && (HEADINGS.has(s.replace(/:$/, '')) || extra.has(s.replace(/:$/, ''))))) return { kind: 'heading', text: line.trim() };
    if (s.endsWith('귀중') && s.length <= 40) return { kind: 'court', text: line.trim() };
    return { kind: 'body', text: line };
  });
}

export const SIGN = '[담당변호사 서명]';

/** 사건 화면 「검수 대상」에서 초안 미리보기를 여는 이벤트(detail = 초안 버전) */
export const DRAFT_PREVIEW_EVENT = 'open-draft-preview';

/** 아직 채워지지 않은 자리 — mark 는 본문에 있는 표시 글자 그대로 */
export interface Blank { mark: string; label: string; why: string; auto: boolean }

const reEsc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** 본문을 글·서명 자리·빈칸 조각으로 나눈다 */
function pieces(text: string, blanks: Blank[]): ({ t: string } | { sign: true } | { blank: number })[] {
  const marks = [SIGN, ...blanks.map((b) => b.mark)];
  const re = new RegExp(`(${marks.map(reEsc).join('|')})`);
  return text.split(re).filter(Boolean).map((p) => {
    if (p === SIGN) return { sign: true as const };
    const n = blanks.findIndex((b) => b.mark === p);
    return n >= 0 ? { blank: n } : { t: p };
  });
}

/** 본문 한 덩어리 — 서명 자리(그림·'(인)')와 번호 붙은 빈칸을 그린다. 본문 보기·미리보기가 같이 쓴다 */
export function Rich({ text, blanks, sign }: { text: string; blanks: Blank[]; sign: React.ReactNode }) {
  if (!text.includes('[')) return <>{text}</>;
  return <>{pieces(text, blanks).map((p, i) => ('t' in p ? <span key={i}>{p.t}</span>
    : 'sign' in p ? <span key={i}>{sign}</span>
    : <span key={i} className={`blank-slot${blanks[p.blank].auto ? ' is-auto' : ''}`} title={`${blanks[p.blank].label} — ${blanks[p.blank].why}`}><sup>{p.blank + 1}</sup></span>))}</>;
}

/** 비어 있는 곳 목록 — 번호는 본문의 빈칸 번호와 같다.
 * onFill 이 있으면(서면 준비 단계까지) '직접' 빈칸마다 입력칸 → 그 자리만 바꾼 새 버전으로 저장. locked 면 왜 못 고치는지 안내. */
export function BlankList({ blanks, onFill, locked }: { blanks: Blank[]; onFill?: (mark: string, value: string) => Promise<void>; locked?: string }) {
  if (blanks.length === 0) return null;
  return (
    <div className="blank-list">
      <b><CircleDashed size={15} style={{ verticalAlign: -3 }} /> 비어 있는 곳 {blanks.length}개</b>
      <span className="sub"> — 서면(Word·인쇄·서면 확정)에는 빈칸으로 나갑니다.</span>
      {locked && <p className="blank-locked">{locked}</p>}
      <ol>{blanks.map((b, i) => (
        <li key={b.mark} value={i + 1}>
          <span className={`blank-tag${b.auto ? ' is-auto' : ''}`}>{b.auto ? '자동' : '직접'}</span> <b>{b.label}</b>{' '}
          {b.auto || !locked ? <span className="sub">{b.auto ? b.why : onFill ? '아래 칸에 적으면 그 자리만 바뀐 새 버전으로 저장됩니다.' : b.why}</span> : null}
          {!b.auto && onFill && <BlankFill onSave={(v) => onFill(b.mark, v)} />}
        </li>
      ))}</ol>
    </div>
  );
}

function BlankFill({ onSave }: { onSave: (value: string) => Promise<void> }) {
  const [v, setV] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function save() {
    if (!v.trim()) return;
    setBusy(true); setErr(null);
    try { await onSave(v.trim()); setV(''); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <span className="blank-fill">
      <input value={v} onChange={(e) => setV(e.target.value)} placeholder="채울 내용" maxLength={500}
        onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) { e.preventDefault(); save(); } }} />
      <button type="button" className="btn btn-ghost btn-sm" disabled={busy || !v.trim()} onClick={save}>채우기</button>
      {err && <span className="form-error">{err}</span>}
    </span>
  );
}

export const docxUrl = (caseId: number, version: number) => `${API_BASE}/api/v1/admin/cases/${caseId}/drafts/${version}/docx`;

const PRINT_CSS = `@page{size:A4;margin:0}body{margin:0;background:#fff}.docx-wrapper{background:#fff!important;padding:0!important}
section.docx{box-shadow:none!important;margin:0!important;break-after:page}.blank-slot sup{display:none}`;

const BLANK_MARK = /〔(\d+)〕/g;

/** docx-preview 로 그린 글에서 〔n〕 → 번호 붙은 빈칸(화면에서만, 인쇄에선 빈칸) */
function markBlanks(root: HTMLElement, blanks: Blank[]) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const hits: Text[] = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) if (BLANK_MARK.test((n as Text).data)) hits.push(n as Text);
  for (const t of hits) {
    const frag = document.createDocumentFragment();
    let last = 0;
    t.data.replace(BLANK_MARK, (m, num: string, at: number) => {
      if (at > last) frag.append(t.data.slice(last, at));
      const b = blanks[Number(num) - 1];
      const span = document.createElement('span');
      span.className = `blank-slot${b?.auto ? ' is-auto' : ''}`;
      if (b) span.title = `${b.label} — ${b.why}`;
      span.innerHTML = `<sup>${num}</sup>`;
      frag.append(span);
      last = at + m.length;
      return m;
    });
    if (last < t.data.length) frag.append(t.data.slice(last));
    t.replaceWith(frag);
  }
}

async function renderDocx(blob: Blob, body: HTMLElement, styles: HTMLElement) {
  const { renderAsync } = await import('docx-preview');
  await renderAsync(blob, body, styles, { inWrapper: true, breakPages: true, ignoreLastRenderedPageBreak: true, renderHeaders: true, renderFooters: true, experimental: true });
}

/** 실제 Word 서면 그림. 다 그리면 onReady(그 전까지는 글 모양을 보여 준다), 못 그리면 onFail */
function DocxPaper({ blob, blanks, onReady, onFail }: { blob: Blob; blanks: Blank[]; onReady: () => void; onFail: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const latest = useRef({ blanks, onReady, onFail });
  latest.current = { blanks, onReady, onFail };
  // 그리기는 파일이 바뀔 때만 — 부모가 다시 그려질 때마다(blanks 배열이 새로 와도) 지우고 다시 그리지 않게
  useEffect(() => {
    const host = ref.current;
    if (!host) return;
    let off = false;
    const el = document.createElement('div');
    host.replaceChildren(el);
    renderDocx(blob, el, el)
      .then(() => { if (off) return; markBlanks(el, latest.current.blanks); latest.current.onReady(); })
      .catch(() => { if (!off) latest.current.onFail(); });
    return () => { off = true; };
  }, [blob]);
  return <div ref={ref} className="dp-docx" />;
}

export default function DraftPreview({ caseId, version, title, content, sections, leaks, blanks, canAdopt, adoptedFileId, signatureUrl, isLawyer, checklist, retainerOk, inReview, onAdopt, onApprove, onUploadEdited, onSubmitReview, onClose }: {
  caseId: number; version: number; title: string; content: string; sections: string[]; leaks: number; blanks: Blank[];
  canAdopt: boolean; adoptedFileId: number | null; signatureUrl: string | null;
  /** 변호사면 확정하면서 검수까지(수임약정 서명 전이면 확정만) */
  isLawyer: boolean; checklist: string[]; retainerOk: boolean;
  /** 사건이 변호사 검수 중 — 확정한 버전이면 미리보기에서 바로 검수 완료 */
  inReview: boolean;
  onAdopt: (ack: { ack_leaks: boolean; ack_blanks: boolean; checklist?: string[] }) => Promise<boolean>;
  onApprove: (checklist: string[]) => Promise<void>; onUploadEdited: (f: File) => Promise<void>; onSubmitReview: () => Promise<void>; onClose: () => void;
}) {
  const rows = layout(content, sections);
  const signSrc = signatureUrl ? `${API_BASE}${signatureUrl}` : null;
  const fileRef = useRef<HTMLInputElement>(null);
  const [uploaded, setUploaded] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [ack, setAck] = useState(false);
  const [ackBlanks, setAckBlanks] = useState(false);
  const [checked, setChecked] = useState<string[]>([]);
  const [approved, setApproved] = useState(false);
  // 변호사 + 수임약정 서명 완료면 확정과 검수를 한 번에
  const review = isLawyer && retainerOk && checklist.length > 0;
  const allChecked = checklist.every((i) => checked.includes(i));
  const sign = signSrc ? <img className="dp-sign" src={signSrc} alt="담당 변호사 서명" /> : '(인)';
  const [err, setErr] = useState<string | null>(null);
  // 실제 Word 서면(빈칸 번호 표시) — 본문이 바뀌면(빈칸 채우기 등) 다시 받는다
  const [doc, setDoc] = useState<Blob | null>(null);
  const [docReady, setDocReady] = useState(false);
  useEffect(() => {
    let off = false;
    setDoc(null); setDocReady(false);
    apiBlob(`/admin/cases/${caseId}/drafts/${version}/docx?marks=1`).then((b) => { if (!off) setDoc(b); }).catch(() => { /* 글 모양 그대로 */ });
    return () => { off = true; };
  }, [caseId, version, content]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { document.removeEventListener('keydown', onKey); document.body.style.overflow = prev; };
  }, [onClose]);

  function print() {
    const w = window.open('', '_blank', 'width=900,height=1100');
    if (!w) { setErr('새 창이 막혔습니다. 브라우저에서 팝업을 허용해 주세요.'); return; }
    w.document.write(`<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>${title} v${version}</title><style>${PRINT_CSS}</style></head><body></body></html>`);
    w.document.close();
    // 인쇄는 빈칸 번호 없는 파일(Word 로 받는 것과 같은 것)로
    apiBlob(`/admin/cases/${caseId}/drafts/${version}/docx`)
      .then((b) => renderDocx(b, w.document.body, w.document.head))
      .then(() => { w.focus(); setTimeout(() => w.print(), 500); })
      .catch((e) => { w.close(); setErr((e as Error).message || '인쇄할 서면을 만들지 못했습니다.'); });
  }

  async function wrap(fn: () => Promise<void>) {
    setBusy(true); setErr(null);
    try { await fn(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <div className="dp-backdrop" role="dialog" aria-modal="true" aria-label={`초안 v${version} 미리보기`} onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="dp-modal">
        <header className="dp-bar">
          <b>{title} · v{version} 미리보기</b>
          <div className="dp-actions">
            <a className="btn btn-ghost btn-sm" href={docxUrl(caseId, version)}><Download size={14} /> Word(.docx)</a>
            <button type="button" className="btn btn-ghost btn-sm" onClick={print}><Printer size={14} /> 인쇄·PDF 저장</button>
            <button type="button" className="dp-close" onClick={onClose} aria-label="닫기"><X size={18} /></button>
          </div>
        </header>
        <div className="dp-scroll">
          {blanks.length > 0 && <div className="dp-blanks"><BlankList blanks={blanks} /></div>}
          {/* Word 서면 그림이 준비되기 전(또는 못 그리면)에는 글 모양으로 */}
          {doc && <div hidden={!docReady}><DocxPaper blob={doc} blanks={blanks} onReady={() => setDocReady(true)} onFail={() => setDoc(null)} /></div>}
          {!docReady && (
            <article className="dp-paper">
              {doc && <p className="sub dp-loading">Word 서면 모양으로 그리는 중…</p>}
              {rows.map((r, i) => (r.kind === 'blank' ? <p key={i} className="blank" aria-hidden>&nbsp;</p> : <p key={i} className={r.kind}><Rich text={r.text} blanks={blanks} sign={sign} /></p>))}
            </article>
          )}
        </div>
        <footer className="dp-foot">
          {err && <p className="form-error" role="alert" style={{ margin: 0 }}>{err}</p>}
          <input ref={fileRef} type="file" hidden accept=".docx,.doc,.hwp,.hwpx,.pdf"
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) wrap(async () => { await onUploadEdited(f); setUploaded(f.name); }); }} />
          {approved ? (
            <div className="dp-done">
              <CheckCircle2 size={18} /> <span>서면을 확정하고 검수를 마쳤습니다. 사건 화면 「지금 할 일」에서 발송·제출을 진행하세요.</span>
              <button type="button" className="btn btn-primary btn-sm" onClick={onClose}>닫기</button>
            </div>
          ) : uploaded || adoptedFileId ? (
            <>
              {(canAdopt || (inReview && !!adoptedFileId)) && review && <ReviewChecklist items={checklist} checked={checked} onChange={setChecked} />}
              <div className="dp-done">
                <CheckCircle2 size={18} /> <span>{uploaded ? <>직접 고친 「{uploaded}」을 서면 파일로 올렸습니다. 아래 「파일」에서 받을 수 있습니다.</> : inReview ? '이 버전으로 검수 중입니다. 검수 완료를 누르면 지금 정보로 서면 파일을 다시 만들어 최종본으로 고정합니다.' : '이 버전을 서면 파일로 확정했습니다. 아래 「파일」에서 받을 수 있습니다.'}</span>
                {(canAdopt || (inReview && !!adoptedFileId)) && (review
                  ? <button type="button" className="btn btn-primary btn-sm" disabled={busy || !allChecked} onClick={() => wrap(async () => { await onApprove(checked); setApproved(true); })}>검수 완료 ({checked.length}/{checklist.length})</button>
                  : !isLawyer && <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => wrap(onSubmitReview)}>바로 검수 요청</button>)}
              </div>
            </>
          ) : canAdopt ? (
            <>
              {review && <ReviewChecklist items={checklist} checked={checked} onChange={setChecked} />}
              <div className="dp-adopt">
                {leaks > 0 && (
                  <label className="consent dp-ack">
                    <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                    <span><AlertTriangle size={14} style={{ verticalAlign: -2 }} /> 예시 서면에서 섞여 든 것 같은 낱말 {leaks}개를 확인했고, 다른 의뢰인의 정보가 아닙니다</span>
                  </label>
                )}
                {blanks.length > 0 && (
                  <label className="consent dp-ack">
                    <input type="checkbox" checked={ackBlanks} onChange={(e) => setAckBlanks(e.target.checked)} />
                    <span><CircleDashed size={14} style={{ verticalAlign: -2 }} /> 비어 있는 곳 {blanks.length}개를 확인했고, 빈칸인 채로 확정합니다</span>
                  </label>
                )}
                <span className="sub">
                  {isLawyer && !retainerOk
                    ? '의뢰인이 수임약정에 서명하기 전이라 지금은 서면 확정만 됩니다. 서명 뒤 사건 화면 「지금 할 일」에서 검수를 마치세요.'
                    : 'Word로 받아 직접 고쳤다면 고친 파일을 올려 확정하세요.'}
                </span>
                <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => fileRef.current?.click()}><Upload size={15} /> 고친 파일 올려 확정</button>
                <button type="button" className="btn btn-primary" disabled={busy || (leaks > 0 && !ack) || (blanks.length > 0 && !ackBlanks) || (review && !allChecked)}
                  onClick={() => wrap(async () => { if (await onAdopt({ ack_leaks: ack, ack_blanks: ackBlanks, ...(review ? { checklist: checked } : {}) })) setApproved(true); })}>
                  {review ? `확정하고 검수 완료 (${checked.length}/${checklist.length})` : '이 버전으로 서면 확정'}
                </button>
              </div>
            </>
          ) : (
            <p className="sub" style={{ margin: 0 }}>{adoptedFileId ? '이 버전을 서면 파일로 확정했습니다. 검수가 시작된 뒤에는 서면을 바꿀 수 없습니다.' : '서면 확정은 수임을 확정한 뒤(서면 준비 단계)에 할 수 있습니다. 지금은 Word로 받거나 인쇄해 볼 수 있습니다.'}</p>
          )}
        </footer>
      </div>
    </div>
  );
}

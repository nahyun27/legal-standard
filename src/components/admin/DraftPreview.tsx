'use client';

/** 초안 미리보기 — A4 서면 모양으로 보여 주고, Word 받기·인쇄(PDF 저장)·서면 확정을 한 곳에서.
 * 줄 나누기 규칙은 backend/app/drafting/docx.py 와 같다(제목·소제목·'귀중' 줄은 가운데 굵게). 바꾸면 둘 다 바꿀 것.
 * [담당변호사 서명] 자리에는 담당 변호사가 등록한 서명 이미지를, 없으면 '(인)'을 그린다(Word 도 같다). */

import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Download, Printer, Upload, X } from 'lucide-react';
import { API_BASE } from '@/lib/api';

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

/** 글로만 보여 줄 때(본문 보기) 서명 자리 표시 */
export const signText = (text: string, hasSign: boolean) => text.split(SIGN).join(hasSign ? '(서명)' : '(인)');

export const docxUrl = (caseId: number, version: number) => `${API_BASE}/api/v1/admin/cases/${caseId}/drafts/${version}/docx`;

const PRINT_CSS = `@page{size:A4;margin:45mm 20mm 30mm}body{margin:0;font-family:Batang,'바탕','AppleMyungjo','Nanum Myeongjo',serif;font-size:12pt;line-height:1.6;color:#000}
p{margin:0;white-space:pre-wrap;text-align:justify;word-break:keep-all;overflow-wrap:anywhere}.title{text-align:center;font-weight:700;font-size:18pt;letter-spacing:.3em;margin-bottom:18pt}
.heading{text-align:center;font-weight:700;font-size:13pt;letter-spacing:.15em;margin:12pt 0 6pt}.court{text-align:center;font-weight:700;font-size:14pt;margin-top:12pt}img.sign{height:1.4cm;max-width:5cm;vertical-align:middle;object-fit:contain}`;

function paperHtml(rows: { kind: Kind; text: string }[], signSrc: string | null) {
  const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const sign = signSrc ? `<img class="sign" src="${esc(signSrc)}" alt="서명">` : '(인)';
  return rows.map((r) => (r.kind === 'blank' ? '<p>&nbsp;</p>' : `<p class="${r.kind}">${r.text.split(SIGN).map(esc).join(sign)}</p>`)).join('');
}

function Line({ text, signSrc }: { text: string; signSrc: string | null }) {
  if (!text.includes(SIGN)) return <>{text}</>;
  const parts = text.split(SIGN);
  return <>{parts.map((p, i) => (
    <span key={i}>{i > 0 && (signSrc ? <img className="dp-sign" src={signSrc} alt="담당 변호사 서명" /> : '(인)')}{p}</span>
  ))}</>;
}

export default function DraftPreview({ caseId, version, title, content, sections, leaks, canAdopt, adoptedFileId, signatureUrl, onAdopt, onUploadEdited, onSubmitReview, onClose }: {
  caseId: number; version: number; title: string; content: string; sections: string[]; leaks: number;
  canAdopt: boolean; adoptedFileId: number | null; signatureUrl: string | null;
  onAdopt: (ack: boolean) => Promise<void>; onUploadEdited: (f: File) => Promise<void>; onSubmitReview: () => Promise<void>; onClose: () => void;
}) {
  const rows = layout(content, sections);
  const signSrc = signatureUrl ? `${API_BASE}${signatureUrl}` : null;
  const fileRef = useRef<HTMLInputElement>(null);
  const [uploaded, setUploaded] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [ack, setAck] = useState(false);
  const [err, setErr] = useState<string | null>(null);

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
    w.document.write(`<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>${title} v${version}</title><style>${PRINT_CSS}</style></head><body>${paperHtml(rows, signSrc ? new URL(signSrc, location.href).href : null)}</body></html>`);
    w.document.close();
    w.focus();
    setTimeout(() => w.print(), signSrc ? 700 : 300);  // 서명 그림을 불러올 시간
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
          <article className="dp-paper">
            {rows.map((r, i) => (r.kind === 'blank' ? <p key={i} className="blank" aria-hidden>&nbsp;</p> : <p key={i} className={r.kind}><Line text={r.text} signSrc={signSrc} /></p>))}
          </article>
        </div>
        <footer className="dp-foot">
          {err && <p className="form-error" role="alert" style={{ margin: 0 }}>{err}</p>}
          <input ref={fileRef} type="file" hidden accept=".docx,.doc,.hwp,.hwpx,.pdf"
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) wrap(async () => { await onUploadEdited(f); setUploaded(f.name); }); }} />
          {uploaded || adoptedFileId ? (
            <div className="dp-done">
              <CheckCircle2 size={18} /> <span>{uploaded ? <>직접 고친 「{uploaded}」을 서면 파일로 올렸습니다.</> : '이 버전을 서면 파일로 확정했습니다.'} 아래 「파일」에서 받을 수 있습니다.</span>
              {canAdopt && <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => wrap(onSubmitReview)}>바로 검수 요청</button>}
            </div>
          ) : canAdopt ? (
            <div className="dp-adopt">
              {leaks > 0 && (
                <label className="consent dp-ack">
                  <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                  <span><AlertTriangle size={14} style={{ verticalAlign: -2 }} /> 예시 서면에서 섞여 든 것 같은 낱말 {leaks}개를 확인했고, 다른 의뢰인의 정보가 아닙니다</span>
                </label>
              )}
              <span className="sub">Word로 받아 직접 고쳤다면 고친 파일을 올려 확정하세요.</span>
              <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => fileRef.current?.click()}><Upload size={15} /> 고친 파일 올려 확정</button>
              <button type="button" className="btn btn-primary" disabled={busy || (leaks > 0 && !ack)} onClick={() => wrap(() => onAdopt(ack))}>이 버전으로 서면 확정</button>
            </div>
          ) : (
            <p className="sub" style={{ margin: 0 }}>서면 확정은 수임을 확정한 뒤(서면 준비 단계)에 할 수 있습니다. 지금은 Word로 받거나 인쇄해 볼 수 있습니다.</p>
          )}
        </footer>
      </div>
    </div>
  );
}

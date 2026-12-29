'use client';

/** 관리자 사건 화면의 문진 답변 — 고객이 본 화면 묶음(page)별로, 질문은 위에 작게·답은 아래에 크게.
 * 답은 질문 문구를 키로 저장된다(IntakeForm). 예전 사건처럼 문항 키로 저장된 것도 문구로 바꿔 보여 준다. */

import { questionsFor, type Question } from '@/data/intakeQuestions';

const fmtDate = (v: string) => (/^\d{4}-\d{2}-\d{2}$/.test(v) ? `${+v.slice(0, 4)}. ${+v.slice(5, 7)}. ${+v.slice(8)}.` : v);
const pageName = (p?: string) => (p ? p.replace(/^\d+:/, '') : '');

interface Group { name: string; rows: { q: Question | null; label: string; value: string }[] }

function groups(slug: string, answers: Record<string, string>): Group[] {
  const qs = questionsFor(slug);
  const byLabel = new Map(qs.map((q) => [q.label, q]));
  const byKey = new Map(qs.map((q) => [q.key, q]));
  const rows = Object.entries(answers).map(([k, v]) => {
    const q = byLabel.get(k) ?? byKey.get(k) ?? null;
    return { q, label: q?.label ?? k, value: v };
  });
  const order = (r: (typeof rows)[number]) => (r.q ? qs.indexOf(r.q) : 9999);
  rows.sort((a, b) => order(a) - order(b));
  const out: Group[] = [];
  for (const r of rows) {
    const name = pageName(r.q?.page) || (r.q ? '' : '기타');
    const last = out[out.length - 1];
    if (last && last.name === name) last.rows.push(r);
    else out.push({ name, rows: [r] });
  }
  return out;
}

const isLong = (q: Question | null, v: string) => q?.type === 'textarea' || v.includes('\n') || v.length > 42;

export default function IntakeAnswers({ slug, facts, answers, screening }: {
  slug: string; facts?: string; answers?: Record<string, string>; screening?: Record<string, string>;
}) {
  const gs = groups(slug, answers ?? {});
  return (
    <div className="qa">
      <div className="qa-facts">
        <span className="qa-q">사건 경위(고객이 직접 쓴 글)</span>
        <p>{facts?.trim() || '—'}</p>
      </div>
      {gs.map((g, gi) => (
        <div key={gi} className="qa-group">
          {g.name && <h3 className="qa-group-h">{g.name}</h3>}
          <dl className="qa-grid">
            {g.rows.map((r) => (
              <div key={r.label} className={`qa-item${isLong(r.q, r.value) ? ' is-wide' : ''}`}>
                <dt className="qa-q">{r.label}</dt>
                <dd>{r.q?.type === 'multi' ? (
                  <span className="qa-chips">{r.value.split(', ').filter(Boolean).map((x) => <span key={x}>{x.replace(/^기타: /, '')}</span>)}</span>
                ) : fmtDate(r.value)}</dd>
              </div>
            ))}
          </dl>
        </div>
      ))}
      {screening && Object.keys(screening).length > 0 && (
        <div className="qa-group">
          <h3 className="qa-group-h">수임 조건 확인</h3>
          <dl className="qa-grid">
            {Object.entries(screening).map(([k, v]) => <div key={k} className="qa-item"><dt className="qa-q">{k}</dt><dd>{v}</dd></div>)}
          </dl>
        </div>
      )}
    </div>
  );
}

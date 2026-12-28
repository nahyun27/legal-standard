'use client';

import { Check } from 'lucide-react';
import { OTHER, type Question } from '@/data/intakeQuestions';
import { koreanMoney } from '@/lib/format';

/**
 * 문진 질문 하나. 선택형은 버튼으로(드롭다운보다 한눈에 보이고 휴대폰에서 누르기 쉽다).
 * 답은 문자열 하나로 저장한다 — 여러 개는 ", "로 잇고, 기타는 "기타: 내용", 모름은 q.unknown 문구 그대로.
 */
const digits = (s: string) => s.replace(/\D/g, '');
const OTHER_PREFIX = '기타: ';

export default function IntakeQuestion({ q, value, onChange }: { q: Question; value: string; onChange: (v: string) => void }) {
  const id = `q-${q.key}`;
  const isUnknown = !!q.unknown && value === q.unknown;
  const choices = q.options ? [...q.options, ...(q.other ? [OTHER] : [])] : [];

  // 여러 개 고르기: "a, b, 기타: c"
  const picked = value ? value.split(', ') : [];
  const otherText = (q.type === 'multi' ? picked.find((x) => x.startsWith(OTHER_PREFIX)) : value.startsWith(OTHER_PREFIX) ? value : undefined)?.slice(OTHER_PREFIX.length);
  const otherOn = otherText !== undefined || (q.type === 'multi' ? picked.includes(OTHER) : value === OTHER);

  const pickOne = (o: string) => onChange(o === OTHER ? OTHER_PREFIX : o);
  const toggle = (o: string) => {
    const has = o === OTHER ? otherOn : picked.includes(o);
    const rest = picked.filter((x) => (o === OTHER ? !x.startsWith(OTHER_PREFIX) && x !== OTHER : x !== o));
    // "아직 없어요"처럼 없음을 뜻하는 답은 다른 답과 함께 고르지 않는다
    const none = (x: string) => /없어요$/.test(x);
    const next = has ? rest : none(o) ? [o] : [...rest.filter((x) => !none(x)), o === OTHER ? OTHER_PREFIX : o];
    onChange(next.join(', '));
  };
  const setOther = (raw: string) => {
    const t = raw.replace(/, /g, ','); // 여러 개 답의 구분자와 겹치지 않게
    if (q.type === 'multi') onChange([...picked.filter((x) => !x.startsWith(OTHER_PREFIX) && x !== OTHER), OTHER_PREFIX + t].join(', '));
    else onChange(OTHER_PREFIX + t);
  };

  let control: React.ReactNode;
  if (q.type === 'choice' || q.type === 'select' || q.type === 'multi') {
    const multi = q.type === 'multi';
    control = (
      <div className="opt-chips" role={multi ? 'group' : 'radiogroup'} aria-labelledby={`${id}-l`}>
        {choices.map((o) => {
          const on = o === OTHER ? otherOn : multi ? picked.includes(o) : value === o;
          return (
            <button key={o} type="button" role={multi ? 'checkbox' : 'radio'} aria-checked={on} className={`opt-chip${on ? ' on' : ''}`}
              onClick={() => (multi ? toggle(o) : pickOne(o))}>
              {multi ? <span className="opt-box" aria-hidden="true">{on && <Check size={12} />}</span> : <span className="opt-dot" aria-hidden="true" />}{o}
            </button>
          );
        })}
        {/* 기타를 고르면 칩 바로 옆에 입력칸이 붙어서 열린다 */}
        {otherOn && (
          <input className="other-input" aria-label={`${q.label}: 기타 내용`} value={otherText ?? ''} onChange={(e) => setOther(e.target.value)} placeholder="직접 적어 주세요" maxLength={200} autoFocus={!otherText} />
        )}
      </div>
    );
  } else if (q.type === 'textarea') {
    control = <textarea id={id} value={isUnknown ? '' : value} disabled={isUnknown} onChange={(e) => onChange(e.target.value)} placeholder={q.placeholder} maxLength={5000} style={{ minHeight: 80 }} />;
  } else if (q.type === 'number' || q.type === 'money') {
    const n = Number(digits(value));
    control = (
      <div className="money-input">
        <input id={id} type="text" inputMode="numeric" value={isUnknown ? '' : value} disabled={isUnknown} placeholder={q.placeholder} maxLength={20}
          onChange={(e) => onChange(digits(e.target.value) ? Number(digits(e.target.value)).toLocaleString('ko-KR') : '')} />
        {q.type === 'money' && <span className="money-unit">원</span>}
        {!isUnknown && n > 0 && <span className="money-read">{koreanMoney(n)}</span>}
      </div>
    );
  } else {
    control = <input id={id} type={q.type} value={isUnknown ? '' : value} disabled={isUnknown} placeholder={q.placeholder} maxLength={500} onChange={(e) => onChange(e.target.value)} />;
    if (q.type === 'date' && !isUnknown) {
      // 자주 쓰는 날짜는 한 번에 고른다(정확한 날만, "1주 전" 같은 어림값은 두지 않음)
      const ago = (n: number) => { const t = new Date(); t.setDate(t.getDate() - n); return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; };
      control = (
        <div className="date-row">
          {control}
          {([['오늘', 0], ['어제', 1], ['그저께', 2]] as const).map(([l, n]) => (
            <button key={l} type="button" className={`opt-chip date-quick${value === ago(n) ? ' on' : ''}`} onClick={() => onChange(ago(n))}>{l}</button>
          ))}
        </div>
      );
    }
  }
  const unknownChip = q.unknown && (
    <button type="button" className={`opt-chip opt-unknown${isUnknown ? ' on' : ''}`} aria-pressed={isUnknown} onClick={() => onChange(isUnknown ? '' : q.unknown!)}>
      {q.unknown}
    </button>
  );
  const chipType = ['choice', 'select', 'multi'].includes(q.type);

  const labelFor = ['choice', 'select', 'multi'].includes(q.type) ? undefined : id;
  return (
    <div className="field q-field">
      {/* 질문과 안내는 색 박스 하나에(문진 화면), 선택지는 그 아래 한 줄씩 */}
      <div className="q-head">
        <label id={`${id}-l`} htmlFor={labelFor}>{q.label}{q.required ? '' : ' (선택)'}</label>
        {q.hint && <span className="hint q-hint">{q.hint}</span>}
      </div>
      {control}
      {unknownChip && <div className={`unknown-row${chipType ? ' with-chips' : ''}`}>{unknownChip}</div>}
    </div>
  );
}

/** 필수 문항이 답해졌는지 — "기타"를 골랐으면 내용까지 적어야 한다 */
export function answered(q: Question, v: string | undefined): boolean {
  const s = (v ?? '').trim();
  if (!s) return false;
  if (s === OTHER || s === OTHER_PREFIX.trim()) return false;
  if (q.type === 'multi') return s.split(', ').some((x) => x && x !== OTHER_PREFIX && x !== OTHER);
  if (s.startsWith(OTHER_PREFIX)) return s.length > OTHER_PREFIX.length;
  return true;
}

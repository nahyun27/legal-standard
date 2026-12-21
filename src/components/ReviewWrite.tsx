'use client';

import { useEffect, useState } from 'react';
import { Star } from 'lucide-react';
import { api } from '@/lib/api';

type MyReview = { id: number; rating: number; title: string; body: string; status: 'pending' | 'approved' | 'hidden' };
const STATUS_TEXT = { pending: '검토 중이에요. 확인 후 공개됩니다.', approved: '공개된 후기예요.', hidden: '공개하지 않기로 한 후기예요.' } as const;

/** 서면을 받은 사건에서 후기 남기기. 쓰면 관리자 검토 뒤 공개된다. */
export default function ReviewWrite({ caseId }: { caseId: number }) {
  const [state, setState] = useState<{ can_write: boolean; review: MyReview | null } | null>(null);
  const [rating, setRating] = useState(5);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => { api<{ can_write: boolean; review: MyReview | null }>(`/cases/${caseId}/review`).then(setState).catch(() => setState(null)); }, [caseId]);
  if (!state || (!state.can_write && !state.review)) return null;

  if (state.review) {
    const r = state.review;
    return (
      <div className="card review-mine">
        <h3>내가 남긴 후기</h3>
        <p className="review-stars" aria-label={`별점 ${r.rating}점`}>{'★'.repeat(r.rating)}<span>{'★'.repeat(5 - r.rating)}</span></p>
        <b>{r.title}</b>
        <p>{r.body}</p>
        <p className="sub">{STATUS_TEXT[r.status]}</p>
      </div>
    );
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    try {
      const review = await api<MyReview>(`/cases/${caseId}/review`, { method: 'POST', body: JSON.stringify({ rating, title, body }) });
      setState({ can_write: false, review });
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }

  return (
    <form className="card review-form" onSubmit={submit}>
      <h3>이용 후기 남기기</h3>
      <p className="sub">진행하면서 좋았던 점이나 아쉬웠던 점을 알려 주세요. 검토한 뒤 이름을 가려(예: 홍○○) 공개합니다. 사건 결과나 금액은 적지 말아 주세요.</p>
      <div className="star-pick" role="radiogroup" aria-label="별점">
        {[1, 2, 3, 4, 5].map((n) => (
          <button key={n} type="button" role="radio" aria-checked={rating === n} aria-label={`${n}점`} className={n <= rating ? 'on' : ''} onClick={() => setRating(n)}>
            <Star size={28} fill={n <= rating ? 'currentColor' : 'none'} />
          </button>
        ))}
      </div>
      <div className="field">
        <label htmlFor="rv-title">한 줄 요약</label>
        <input id="rv-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={80} placeholder="예: 진행 상황을 꼼꼼하게 알려 주셨어요" required minLength={2} />
      </div>
      <div className="field">
        <label htmlFor="rv-body">자세한 후기</label>
        <textarea id="rv-body" value={body} onChange={(e) => setBody(e.target.value)} maxLength={1000} minLength={10} required style={{ minHeight: 110 }} />
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      <button type="submit" className="btn btn-primary" disabled={busy || title.trim().length < 2 || body.trim().length < 10}>후기 보내기</button>
    </form>
  );
}

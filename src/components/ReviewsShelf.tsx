'use client';

import { useEffect, useState } from 'react';
import { api } from '@/lib/api';

type PublicReview = { id: number; rating: number; title: string; body: string; service: string; name: string };

/**
 * 홈 이용 후기. 관리자가 승인한 실제 후기만 보여 주고, 하나도 없으면 구역 전체를 그리지 않는다.
 * (예시 후기를 만들어 넣지 않는다 — 변호사 광고 규정)
 */
export default function ReviewsShelf() {
  const [items, setItems] = useState<PublicReview[]>([]);
  useEffect(() => { api<{ items: PublicReview[] }>('/reviews?limit=12').then((r) => setItems(r.items)).catch(() => setItems([])); }, []);
  if (!items.length) return null;
  return (
    <section className="band band-mist" id="reviews">
      <div className="container">
        <h2>이용하신 분들의 이야기</h2>
        <p className="lead">서면을 받은 의뢰인이 직접 남긴 후기입니다.</p>
      </div>
      <div className="review-rail" tabIndex={0} aria-label="이용 후기 목록">
        {items.map((r) => (
          <article key={r.id} className="review-card">
            <p className="review-stars" aria-label={`별점 ${r.rating}점`}>{'★'.repeat(r.rating)}<span>{'★'.repeat(5 - r.rating)}</span></p>
            <h3>{r.title}</h3>
            <p className="review-body">{r.body}</p>
            <p className="review-meta"><span className="review-tag">{r.service}</span>{r.name}</p>
          </article>
        ))}
      </div>
      <div className="container">
        <p className="note">후기는 의뢰인 개인의 경험이며, 사건의 결과는 사실관계와 증거에 따라 달라집니다.</p>
      </div>
    </section>
  );
}

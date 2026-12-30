'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { useAuth } from '@/components/AuthProvider';
import { ChangePasswordForm } from '@/components/PasswordForms';
import { PageHero } from '@/components/ui';
import { api, fmtDate, formatPhone, type CaseDetail, type User } from '@/lib/api';
import { won } from '@/lib/format';

// 사건 카드 진행 막대(%) — 고객용 5단계 기준
const PROGRESS: Record<string, number> = { pending_payment: 8, reviewing: 25, in_progress: 50, lawyer_review: 70, approved: 85, delivered: 100, rejected: 100, canceled: 0 };
// 카드마다 "지금 할 일" 한 줄 — 의뢰인이 다음에 무엇을 하면 되는지
const NEXT_STEP: Record<string, string> = {
  pending_payment: '결제하면 담당 변호사가 수임 검토를 시작합니다',
  reviewing: '담당 변호사가 수임 여부를 검토하고 있어요',
  in_progress: '담당 변호사가 서면을 준비하고 있어요',
  lawyer_review: '담당 변호사가 서면을 최종 검토하고 있어요',
  approved: '서면이 확정됐어요 — 발송 전에 서면을 확인해 주세요',
  delivered: '완성된 서면을 확인할 수 있어요',
  rejected: '수임하지 않게 되어 결제 금액을 전부 돌려드렸어요',
  canceled: '취소한 사건이에요',
};
// 수임 확정 뒤 의뢰인이 수임약정에 아직 서명하지 않았으면 그게 '지금 할 일'(서명 전에는 검수를 마칠 수 없다)
const needsSign = (c: CaseDetail) => !!c.retainer?.required && !c.retainer.signed_at && ['in_progress', 'lawyer_review'].includes(c.status);
const PROVIDER_LABEL = { kakao: '카카오', naver: '네이버', dev: '개발용', password: '이메일' } as const;

export default function MyAccount() {
  const router = useRouter();
  const { user, ready, setUser, logout } = useAuth();
  const [busy, setBusy] = useState(false);
  const [cases, setCases] = useState<CaseDetail[] | null>(null);
  // 로그아웃·탈퇴로 user 가 비는 순간 아래 "비로그인이면 /login 으로" 가 먼저 돌아 홈 대신 로그인 화면으로 가는 것을 막는다
  const leaving = useRef(false);

  useEffect(() => {
    if (!ready || leaving.current) return;
    if (!user) router.replace('/login?next=/my');
    else if (!user.is_onboarded) router.replace('/signup?next=/my');
  }, [ready, user, router]);

  useEffect(() => {
    if (ready && user?.is_onboarded) api<CaseDetail[]>('/cases').then(setCases).catch(() => setCases([]));
  }, [ready, user]);

  if (!ready || !user || !user.is_onboarded) {
    return <div className="container auth-wrap"><div className="spinner" /></div>;
  }

  async function toggleMarketing() {
    setBusy(true);
    try {
      setUser(await api<User>('/auth/me', { method: 'PATCH', body: JSON.stringify({ marketing_consent: !user!.marketing_consent }) }));
    } finally {
      setBusy(false);
    }
  }

  async function signOut() {
    leaving.current = true;
    await logout();
    router.replace('/');
  }

  async function withdraw() {
    if (!confirm('회원 탈퇴하시겠습니까? 회원 정보가 삭제되며 되돌릴 수 없습니다.')) return;
    try {
      leaving.current = true;
      await api('/auth/me', { method: 'DELETE' });
    } catch (e) {
      leaving.current = false;
      alert((e as Error).message);  // 진행 중 사건이 있으면 서버가 막는다
      return;
    }
    setUser(null);
    router.replace('/');
  }

  return (
    <>
    <PageHero crumbs={[{ label: '내 사건' }]} title={`${user.name}님의 사건`} lead="접수한 사건의 진행 상황과 완성된 서면을 여기서 보실 수 있습니다." />
    <div className="container section">
      <div className="detail">
        <div>
          {cases === null ? (
            <div className="spinner" />
          ) : cases.length === 0 ? (
            <div className="card empty-cases">
              <h3>접수한 사건이 없습니다</h3>
              <p>필요한 서비스의 정찰가와 다음 단계 비용을 확인하고 온라인 문진으로 접수해 보세요.</p>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 18 }}>
                <Link href="/journeys" className="btn btn-primary">단계별 총비용 보기</Link>
                <Link href="/services" className="btn btn-ghost">전체 가격표</Link>
              </div>
            </div>
          ) : (
            <div className="grid" style={{ gap: 14 }}>
              {cases.map((c) => (
                <Link key={c.id} href={`/my/cases/${c.id}`} className={`card case-card${c.status === 'delivered' ? ' is-done' : ['rejected', 'canceled'].includes(c.status) ? ' is-stopped' : ''}`}>
                  <div className="case-card-top">
                    <span className={`status-pill s-${c.status}`}>{c.status_label}</span>
                    <span className="sub">{c.case_no}</span>
                  </div>
                  <h3>{c.service_name}</h3>
                  <p>{c.opponent_name ? `상대방 ${c.opponent_name} · ` : ''}접수 {fmtDate(c.created_at)}{c.due_at && !['delivered', 'rejected'].includes(c.status) ? ` · 납기 ${fmtDate(c.due_at)}` : ''}</p>
                  <span className="price price-sm" style={{ marginTop: 8 }}>{c.total ? won(c.total) : '개별 견적'}</span>
                  {needsSign(c)
                    ? <p className="case-next is-todo">수임약정에 서명해 주세요. 서명하셔야 담당 변호사가 서면을 확정하고 제출할 수 있어요 →</p>
                    : NEXT_STEP[c.status] && <p className={`case-next${c.status === 'pending_payment' ? ' is-todo' : ''}`}>{NEXT_STEP[c.status]} →</p>}
                  <div className="case-progress" aria-label="진행 정도"><span style={{ width: `${PROGRESS[c.status] ?? 0}%` }} /></div>
                </Link>
              ))}
            </div>
          )}
        </div>

        <aside className="card">
          <h3>내 정보</h3>
          <dl className="profile">
            <dt>이름</dt><dd>{user.name}</dd>
            <dt>휴대폰</dt><dd>{formatPhone(user.phone)}</dd>
            <dt>로그인</dt><dd>{PROVIDER_LABEL[user.social_provider]}{user.email ? ` · ${user.email}` : ''}</dd>
          </dl>
          <label className="consent" style={{ marginTop: 14 }}>
            <input type="checkbox" checked={!!user.marketing_consent} disabled={busy} onChange={toggleMarketing} />
            <span>서비스 소식·혜택 안내 받기</span>
          </label>
          {user.has_password && <ChangePasswordForm />}
          <div style={{ display: 'grid', gap: 8, marginTop: 20 }}>
            <button className="btn btn-ghost" onClick={signOut}>로그아웃</button>
            <button className="link-btn" onClick={withdraw}>회원 탈퇴</button>
          </div>
        </aside>
      </div>
    </div>
    </>
  );
}

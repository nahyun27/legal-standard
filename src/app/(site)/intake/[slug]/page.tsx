import { notFound } from 'next/navigation';
import IntakeForm from '@/components/IntakeForm';
import { PageHero } from '@/components/ui';
import { SERVICES, getService, serviceTitle } from '@/data/services';

export const metadata = { title: '온라인 문진', robots: { index: false, follow: false } };

export function generateStaticParams() {
  return SERVICES.filter((s) => s.stage === 'pilot').map((s) => ({ slug: s.slug }));
}

export default async function IntakePage({ params, searchParams }: PageProps<'/intake/[slug]'>) {
  const s = getService((await params).slug);
  const q = await searchParams;
  const from = Number(q.from);
  const track = typeof q.track === 'string' ? q.track : undefined; // 상품에 없는 선택지면 문진이 무시한다
  if (!s || s.stage !== 'pilot') notFound();

  // 제목은 설문과 같은 왼쪽 칸에 둔다 — 오른쪽 진행 상황 사이드바가 맨 위부터 붙는다
  const head = (
    <PageHero
      bare
      crumbs={[{ label: '서비스·가격', href: '/services' }, { label: serviceTitle(s), href: `/services/${s.slug}` }, { label: '온라인 문진' }]}
      title={`${serviceTitle(s)} 문진`}
      lead="입력하신 내용은 담당 변호사의 수임 검토에 쓰입니다. 표준 업무범위로 처리하기 어려운 사건이면 수임 검토 단계에서 안내하고 결제금액을 전액 반환합니다."
    />
  );
  return (
    <div className="container">
      <IntakeForm service={s} parentId={Number.isInteger(from) && from > 0 ? from : undefined} initialTrack={track} head={head} />
    </div>
  );
}

import LegalDoc from '@/components/LegalDoc';
import { PageHead } from '@/components/ui';
import { EFFECTIVE, LEGAL_VERSION } from '@/data/legal/meta';
import { REFUND, REFUND_LEAD } from '@/data/legal/refund';
import { pageMeta } from '@/lib/seo';

export const metadata = pageMeta({ title: '청약철회·환불 규정', description: '모두의 변호사 청약철회·환불 규정', path: '/refund' });

/** 청약철회·환불 규정 최종안(법무법인 2026-12-22, 이용약관 제10·11조의 세부 기준). 본문은 src/data/legal/refund.ts. */
export default function Page() {
  return (
    <>
      <PageHead title="청약철회·환불 규정" />
      <div className="container prose">
        <p className="lead-note"><b>{REFUND_LEAD}</b></p>
        <p className="notice">시행일: {EFFECTIVE} · 버전 {LEGAL_VERSION}</p>
        <LegalDoc source={REFUND} />
      </div>
    </>
  );
}

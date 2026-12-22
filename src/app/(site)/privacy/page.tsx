import LegalDoc from '@/components/LegalDoc';
import { PageHead } from '@/components/ui';
import { EFFECTIVE, LEGAL_VERSION } from '@/data/legal/meta';
import { PRIVACY } from '@/data/legal/privacy';
import { pageMeta } from '@/lib/seo';

export const metadata = pageMeta({ title: '개인정보처리방침', description: '모두의 변호사 개인정보처리방침', path: '/privacy' });

/**
 * 개인정보처리방침 최종안(법무법인 2026-12-22). 본문은 src/data/legal/privacy.ts.
 * 실제 처리와 같아야 한다: 위탁사(AWS 서울·Bedrock, Google Workspace, 토스페이먼츠, 솔라피), 수집 항목, 보유 기간.
 * 연동을 바꾸면(모델·리전·결제대행사 등) 이 문서와 결제 전 동의 문구(backend/app/api/cases.py)를 같이 고친다.
 */
export default function Page() {
  return (
    <>
      <PageHead title="개인정보처리방침" />
      <div className="container prose">
        <p className="notice">시행일: {EFFECTIVE} · 버전 {LEGAL_VERSION}</p>
        <LegalDoc source={PRIVACY} />
      </div>
    </>
  );
}

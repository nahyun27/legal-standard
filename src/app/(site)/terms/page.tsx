import LegalDoc from '@/components/LegalDoc';
import { PageHead } from '@/components/ui';
import { EFFECTIVE, LEGAL_VERSION } from '@/data/legal/meta';
import { TERMS } from '@/data/legal/terms';
import { pageMeta } from '@/lib/seo';

export const metadata = pageMeta({ title: '이용약관', description: '모두의 변호사 서비스 이용약관', path: '/terms' });

/**
 * 이용약관 최종안(법무법인 2026-12-22). 본문은 src/data/legal/terms.ts — 문구를 고칠 때는 변호사 원문과 같게.
 * 실제 동작과 같아야 하는 조항: 착수 시점(제8조), 수임 불성립·착수 전 취소 시 전액 반환(제10·11조),
 * 7일 안에 수임약정 미서명 시 자동 취소(제7조 ⑥), 계약 내용 확인서(제9조 ⑥), 결제 전 동의(제6조 ④, 제10조 ②).
 */
export default function Page() {
  return (
    <>
      <PageHead title="이용약관" />
      <div className="container prose">
        <p className="notice">시행일: {EFFECTIVE} · 버전 {LEGAL_VERSION}</p>
        <LegalDoc source={TERMS} />
      </div>
    </>
  );
}

import { Eye, KeyRound, ListChecks, LockKeyhole, ShieldCheck, UserCheck } from 'lucide-react';

/**
 * 개인정보 보호 — 실제로 구현된 것만 적는다(backend: core/mfa.py, core/cookies.py, api/admin.py 감사 기록, cases.own_case).
 * 저장 암호화(KMS 등)는 인프라 설정을 확인한 뒤에만 추가할 것.
 */
const ITEMS = [
  { icon: KeyRound, title: '직원 로그인 2단계 인증', body: '변호사와 관리자는 비밀번호에 더해 휴대폰 인증 앱(OTP)의 일회용 번호를 입력해야 들어올 수 있습니다.' },
  { icon: UserCheck, title: '역할별 접근 권한', body: '변호사는 사건 업무 화면만, 회원 정보는 관리자만 볼 수 있도록 화면과 서버에서 권한을 나눴습니다.' },
  { icon: ListChecks, title: '열람 기록 보관', body: '직원이 사건이나 회원 정보를 열어 보거나 자료를 내려받으면 누가, 언제 했는지 기록으로 남습니다.' },
  { icon: LockKeyhole, title: '본인 사건만 열람', body: '사건 내용과 자료는 접수한 본인과 담당자만 볼 수 있습니다. 다른 사람의 사건 주소를 입력해도 열리지 않습니다.' },
  { icon: ShieldCheck, title: '안전한 로그인 유지', body: '로그인 정보는 화면의 스크립트가 읽을 수 없는 방식으로 보관하고, 30분마다 새로 발급해 오래 쓰이지 않게 합니다.' },
  { icon: Eye, title: '필요한 만큼만 표시', body: '관리 화면의 회원 목록에서는 휴대폰 번호를 가려 보여 주고, 자세히 볼 때만 기록을 남기고 전체를 보여 줍니다.' },
];

export default function PrivacyGuard() {
  return (
    <section className="band" id="privacy">
      <div className="container">
        <h2>개인정보 보호</h2>
        <p className="lead">사건 내용은 가장 민감한 정보입니다. 꼭 필요한 사람만, 기록이 남는 방식으로 다룹니다.</p>
        <div className="grid grid-3 privacy-grid">
          {ITEMS.map(({ icon: Icon, title, body }) => (
            <div key={title} className="privacy-card">
              <span className="privacy-icon"><Icon size={22} /></span>
              <h3>{title}</h3>
              <p>{body}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

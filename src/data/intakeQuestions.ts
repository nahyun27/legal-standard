/**
 * 상품별 문진 문항 — 서면에 들어갈 요건사실 기준으로 만든다(개발계획 §5-3 "문진을 요건사실 체크리스트와 1:1로").
 * 답변은 사건의 intake.answers 에 질문 라벨 그대로 저장되어 관리자 검수 화면에 표시된다.
 * 문항 문구는 초안 — 담당 변호사 검토 후 확정할 것.
 */
import { CIVIL_QUESTIONS } from './intake/civil';
import { CRIMINAL_QUESTIONS } from './intake/criminal';
import { FAMILY_QUESTIONS } from './intake/family';

export interface Question {
  key: string;
  label: string;
  /** 실시간 요약에 쓸 짧은 이름(없으면 label) */
  summary?: string;
  /**
   * choice = 버튼으로 하나 고르기, multi = 여러 개 고르기(", "로 이어 저장), money = 금액(한글 단위로 다시 보여 줌).
   * select 는 예전 정의와의 호환용 — 화면에서는 choice 와 똑같이 버튼으로 보인다.
   */
  type: 'text' | 'textarea' | 'date' | 'select' | 'choice' | 'multi' | 'number' | 'money';
  required?: boolean;
  hint?: string;
  options?: string[];
  placeholder?: string;
  /** "기타(직접 입력)" 선택지를 붙인다 — 고르면 입력칸이 열리고 "기타: …"로 저장 */
  other?: boolean;
  /** 날짜·금액·입력칸 옆의 "모르겠어요"류 버튼 — 누르면 이 문구가 답이 된다(필수 문항도 통과) */
  unknown?: string;
  /** 앞 질문의 답에 따라 보인다 — 숨은 질문의 답은 저장하지 않는다 */
  showIf?: { key: string; in: string[] };
  /** 같은 page 값의 이웃 문항은 한 화면에 함께 보인다 */
  page?: string;
  /** 이 화면에 개수(고소사실 수) 고르기를 함께 둔다 */
  withUnits?: boolean;
}

export const OTHER = '기타(직접 입력)';

/** 지금 답 기준으로 보여야 하는 질문인지(앞 질문이 숨어 있으면 이 질문도 숨는다) */
export function isVisible(q: Question, all: Question[], answers: Record<string, string>): boolean {
  if (!q.showIf) return true;
  const parent = all.find((x) => x.key === q.showIf!.key);
  if (parent && !isVisible(parent, all, answers)) return false;
  const v = answers[q.showIf.key] ?? '';
  const picked = v.split(', ');
  return q.showIf.in.some((o) => picked.includes(o));
}

const MONEY_CAUSE = ['대여금', '물품대금', '용역·공사대금', '임대차 보증금', '임금·퇴직금', '기타'];

export const INTAKE_QUESTIONS: Record<string, Question[]> = {
  // 내용증명 — 한 화면에서 답에 따라 다음 질문이 열린다. 안내 문구는 "몰라도 괜찮다"를 먼저 말한다.
  'certified-letter': [
    { key: 'cause', label: '받을 돈의 원인', type: 'choice', required: true, options: MONEY_CAUSE },
    { key: 'installments', summary: '나눠 건넴', label: '여러 번에 나눠 건넸나요?', type: 'choice', required: true,
      options: ['한 번에 건넸어요', '여러 번 — 날짜별 금액을 알아요', '여러 번 — 정확한 내역은 몰라요'] },
    { key: 'installment_detail', summary: '날짜별 금액', required: true, label: '건넨 날짜와 금액', type: 'textarea', showIf: { key: 'installments', in: ['여러 번 — 날짜별 금액을 알아요'] },
      placeholder: '예: 2025. 3. 2. 300만 원 / 2025. 4. 10. 200만 원', hint: '한 줄에 한 번씩 적어 주세요.' },
    { key: 'arose_on', label: '돈을 건넨(거래한) 날', type: 'date', required: true, unknown: '기억나지 않아요',
      showIf: { key: 'installments', in: ['한 번에 건넸어요'] }, hint: '정확하지 않으면 "기억나지 않아요"를 누르고 아래 경위에 대략 적어 주세요.' },
    { key: 'method', summary: '건넨 방법', label: '어떤 방법으로 건넸나요?', type: 'multi', options: ['계좌이체', '현금', '카드 결제·대신 납부'], other: true,
      hint: '여러 방법이었다면 모두 골라 주세요.' },
    { key: 'due_on', summary: '갚기로 한 날', label: '언제까지 갚기로 했나요?', type: 'date', required: true, unknown: '정하지 않았어요',
      hint: '정하지 않았어도 괜찮습니다. 이 내용증명에서 기한을 정해 요구할 수 있습니다.' },
    { key: 'interest', summary: '이자 약속', label: '이자를 받기로 약속했나요?', type: 'choice', required: true,
      options: ['빌려준 날부터 받기로 했어요', '갚기로 한 날이 지나면 받기로 했어요', '따로 정하지 않았어요'],
      hint: '약속이 없어도 갚을 날이 지나면 법정이율(보통 연 5%, 상거래는 연 6%)로 지연이자를 청구할 수 있습니다.' },
    { key: 'interest_rate', summary: '약속 이율', required: true, label: '약속한 이율(연 %)', type: 'text', showIf: { key: 'interest', in: ['빌려준 날부터 받기로 했어요', '갚기로 한 날이 지나면 받기로 했어요'] },
      placeholder: '예: 연 12%', unknown: '정확히 모르겠어요', hint: '월 1%로 약속했다면 연 12%입니다. 연 20%를 넘는 부분은 청구할 수 없습니다.' },
    { key: 'demanded', summary: '변제 요청', label: '갚아 달라고 요청해 봤나요?', type: 'choice', required: true, options: ['요청했어요', '아직 안 했어요'],
      hint: '요청한 적이 없어도 괜찮습니다. 이 내용증명이 첫 공식 요청이 됩니다.' },
    { key: 'demand_how', summary: '요청 방법', label: '어떻게 요청했나요?', type: 'multi', options: ['카카오톡', '문자', '전화', '직접 만나서'], other: true,
      showIf: { key: 'demanded', in: ['요청했어요'] }, hint: '대화 캡처가 있으면 증거 자료 단계에서 올려 주세요.' },
    { key: 'reaction', summary: '상대방 반응', label: '상대방은 어떻게 반응했나요?', type: 'choice', other: true, showIf: { key: 'demanded', in: ['요청했어요'] },
      options: ['갚을 수 없다고 했어요', '곧 갚겠다며 미뤄요', '일부만 갚겠다고 해요', '답이 없어요', '연락이 끊겼어요(차단 등)'] },
    { key: 'repaid', summary: '일부 변제', label: '일부라도 돌려받았나요?', type: 'choice', required: true, options: ['받은 돈이 없어요', '일부 받았어요'] },
    { key: 'repaid_detail', summary: '돌려받은 내역', required: true, label: '돌려받은 날짜와 금액', type: 'text', showIf: { key: 'repaid', in: ['일부 받았어요'] },
      placeholder: '예: 2025. 6. 1. 100만 원', unknown: '정확히 모르겠어요' },
    { key: 'opponent_address', label: '상대방 주소', type: 'text', required: true,
      hint: '내용증명은 우편으로 보내므로 주소가 필요합니다. 모르면 마지막으로 알던 주소를 적어 주세요.' },
    { key: 'deadline_days', summary: '변제 기한', label: '받은 날부터 언제까지 갚으라고 할까요?', type: 'choice', required: true, options: ['7일', '14일', '30일'] },
    { key: 'tone', label: '문서 어조', type: 'choice', required: true, options: ['원만한 해결', '표준', '강경 대응'],
      hint: '관계를 이어가야 하는 상대라면 원만하게, 여러 번 미뤘다면 강경하게. 어느 쪽이든 사실과 요구만 적고 과장하거나 위협하지 않습니다.' },
    { key: 'evidence_kinds', summary: '증거', label: '가지고 있는 증거', type: 'multi', options: ['차용증·계약서', '계좌이체 내역', '대화·문자 캡처', '녹음', '아직 없어요'], other: true },
  ],
  'payment-order': [
    { key: 'cause', label: '받을 돈의 원인', type: 'select', required: true, options: MONEY_CAUSE },
    { key: 'arose_on', label: '돈을 건넨(거래한) 날', type: 'date', required: true },
    { key: 'due_on', label: '갚기로 한 날', type: 'date', hint: '지연손해금 계산의 기준이 됩니다.' },
    { key: 'paid_back', label: '일부라도 받은 금액', type: 'number', placeholder: '없으면 0' },
    { key: 'interest', label: '약정한 이자·지연이율', type: 'text', placeholder: '예: 연 5%, 약정 없음' },
    { key: 'opponent_address', label: '채무자 주소', type: 'text', required: true, hint: '지급명령은 송달되어야 효력이 생깁니다. 정확할수록 빠릅니다.' },
    { key: 'opponent_id', label: '채무자 생년월일 또는 사업자번호(아는 경우)', type: 'text' },
    { key: 'certified_sent', label: '내용증명을 보냈나요?', type: 'select', options: ['보냈다', '안 보냈다'] },
  ],
  complaint: complaintQuestions(),
};

function complaintQuestions(): Question[] {
  return [
    { key: 'crime', label: '피해 유형', type: 'select', required: true, options: ['사기', '횡령·배임', '명예훼손', '모욕', '폭행·상해', '협박', '스토킹', '기타'] },
    { key: 'occurred_on', label: '피해가 일어난 날', type: 'date', required: true, hint: '친고죄(모욕 등)는 범인을 알게 된 날부터 6개월 안에 고소해야 합니다.' },
    { key: 'damage', label: '피해 금액(재산 피해인 경우)', type: 'number' },
    { key: 'opponent_info', label: '상대방에 대해 아는 정보', type: 'textarea', placeholder: '이름, 연락처, 계좌번호, 닉네임·아이디, 주소 등 아는 대로' },
    { key: 'police', label: '이미 신고·상담한 수사기관(있으면)', type: 'text' },
  ];
}

/** 변호사 질문지(2026-12, 최초 런칭 12개)를 옮긴 문항 — 위의 예전 초안보다 우선한다 */
const LAWYER_QUESTIONS: Record<string, Question[]> = { ...CIVIL_QUESTIONS, ...CRIMINAL_QUESTIONS, ...FAMILY_QUESTIONS };

export const questionsFor = (slug: string) => LAWYER_QUESTIONS[slug] ?? INTAKE_QUESTIONS[slug] ?? [];

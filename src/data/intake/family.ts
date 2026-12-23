/**
 * 가사 상품 문진 — 담당 변호사의 「의뢰인 질문지 초안」(가사_문진) 순서를 그대로 따른다.
 * 의뢰인 이름·연락처·상대방 이름·파일 업로드·약관 동의는 신청 화면 공통 단계에서 받으므로 여기서는 묻지 않는다.
 * 주민등록번호는 받지 않는다(서면에는 [확인 필요]로 남겨 의뢰인이 직접 적는다).
 * "체크" 문항(안내 확인)은 '확인했어요' 버튼 하나짜리 필수 choice 로 옮겼다.
 */
import type { Question } from '@/data/intakeQuestions';

const OK = ['확인했어요'];
const ack = (key: string, summary: string, label: string, hint?: string): Question => ({
  key, summary, label, type: 'choice', required: true, options: OK, hint,
});

const HOW_MET = ['직장 동료', '동호회', '지인 소개·지인', '앱·SNS'];
const FILE_HOW = ['전자소송(본인 명의 공동인증서·간편인증)', '법원에 직접 방문 접수'];
const EVIDENCE_HOW_HINT = '몰래 녹음(내가 빠진 대화), 배우자 휴대폰·계정 무단 열람, 위치추적기 등으로 얻은 자료는 처벌될 수 있고 증거로 쓰기 어려울 수 있습니다. 해당하면 담당자가 먼저 살펴봅니다.';

export const FAMILY_QUESTIONS: Record<string, Question[]> = {
  // ───────────────────────── 이혼조정신청 (F01-1) ─────────────────────────
  'divorce-mediation': [
    // 0단계 사전 확인
    { page: '1:먼저 확인할 것', key: 'spouse_agrees', summary: '상대방 이혼 동의', label: '상대방도 이혼에 동의하나요?', type: 'choice', required: true,
      options: ['동의해요', '반대해요', '잘 모르겠어요'],
      hint: '상대방이 동의한다면 법원에 함께 가서 하는 협의이혼도 고를 수 있습니다. 어느 쪽이 나을지 담당자가 함께 봐 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'violence', summary: '가정폭력·대면 곤란', label: '가정폭력이 있었거나, 상대방과 직접 마주치기 어려운 사정이 있나요?', type: 'choice', required: true,
      options: ['아니요', '네, 있어요'],
      hint: '"네"라면 조정보다 보호명령 같은 조치가 먼저일 수 있어 상담으로 바로 연결해 드립니다. 말씀해 주셔서 괜찮습니다.' },
    { page: '1:먼저 확인할 것', key: 'opponent_contact_known', summary: '상대방 주소·연락처', label: '상대방 주소나 연락처를 알고 있나요?', type: 'choice', required: true,
      options: ['주소를 알아요', '연락처만 알아요', '둘 다 몰라요'],
      hint: '둘 다 모르면 상담으로 연결해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'prior_case', summary: '이전 이혼 사건', label: '이미 이혼소송이나 조정을 낸 적이 있나요? (상대방이 낸 것 포함)', type: 'choice', required: true,
      options: ['없어요', '있어요'] },
    { page: '1:먼저 확인할 것', key: 'prior_case_detail', summary: '이전 사건 정보', label: '법원과 사건번호', type: 'text', required: true, showIf: { key: 'prior_case', in: ['있어요'] },
      placeholder: '예: ○○가정법원 2026드단0000', unknown: '사건번호는 몰라요' },
    ack('ack_attend', '본인 출석 확인', '조정기일에는 본인이 직접 법원에 출석해야 할 수 있습니다.', '가사조정은 본인 출석이 원칙입니다.'),

    // 1단계 신청인
    { page: '2:신청인', key: 'applicant_address', summary: '내 주소', label: '내 주소', type: 'text', required: true },
    { page: '2:신청인', key: 'applicant_registry', summary: '내 등록기준지', label: '내 등록기준지', type: 'text', required: true, unknown: '잘 몰라요',
      hint: '가족관계증명서 맨 위에 적혀 있습니다. 모르면 비워 두셔도 서류를 보고 채웁니다.' },
    { page: '2:신청인', key: 'applicant_job', summary: '내 직업', label: '내 직업', type: 'text', required: true },
    { page: '2:신청인', key: 'applicant_income', summary: '내 월 소득', label: '내 월 소득(세전)', type: 'money', required: true, unknown: '소득이 없어요',
      hint: '양육비·재산분할을 정할 때 참고합니다.' },

    // 2단계 상대방
    { page: '3:상대방', key: 'opponent_address', summary: '상대방 주소', label: '상대방이 지금 사는 주소', type: 'text', required: true, unknown: '몰라요' },
    { page: '3:상대방', key: 'opponent_registry', summary: '상대방 등록기준지', label: '상대방 등록기준지', type: 'text', unknown: '몰라요' },
    { page: '3:상대방', key: 'opponent_phone', summary: '상대방 연락처', label: '상대방 연락처', type: 'text', unknown: '몰라요' },
    { page: '3:상대방', key: 'opponent_job', summary: '상대방 직업', label: '상대방 직업(아는 범위)', type: 'text', unknown: '몰라요' },
    { page: '3:상대방', key: 'opponent_income', summary: '상대방 월 소득', label: '상대방 월 소득(아는 범위)', type: 'money', unknown: '몰라요' },

    // 3단계 혼인·자녀
    { page: '4:혼인·자녀', key: 'marriage_date', summary: '혼인신고일', label: '혼인신고일', type: 'date', required: true, unknown: '정확히 기억나지 않아요',
      hint: '혼인관계증명서에 적혀 있습니다.' },
    { page: '4:혼인·자녀', key: 'living', summary: '동거 여부', label: '지금 같이 살고 있나요?', type: 'choice', required: true, options: ['같이 살아요', '따로 살아요(별거)'] },
    { page: '4:혼인·자녀', key: 'separated_on', summary: '별거 시작일', label: '따로 살기 시작한 날', type: 'date', required: true, unknown: '대략만 알아요',
      showIf: { key: 'living', in: ['따로 살아요(별거)'] } },
    { page: '4:혼인·자녀', key: 'last_shared_address', summary: '마지막 공동 주소', label: '마지막으로 함께 살았던 주소', type: 'text', required: true,
      hint: '어느 법원에 낼지 정할 때 씁니다.' },
    { page: '4:혼인·자녀', key: 'has_children', summary: '자녀', label: '자녀가 있나요?', type: 'choice', required: true,
      options: ['없어요', '미성년 자녀가 있어요', '성년 자녀만 있어요'] },
    { page: '4:혼인·자녀', key: 'children', summary: '자녀 정보', label: '자녀 이름·생년월일·지금 누구와 사는지', type: 'textarea', required: true,
      showIf: { key: 'has_children', in: ['미성년 자녀가 있어요', '성년 자녀만 있어요'] },
      placeholder: '예: 홍길동 / 2016. 5. 1. / 나와 함께 삶', hint: '한 줄에 한 명씩 적어 주세요.' },

    // 4단계 이혼하려는 이유
    { page: '5:이혼하려는 이유', key: 'grounds', summary: '이혼 사유', label: '해당하는 이유를 모두 골라 주세요', type: 'multi', required: true,
      options: ['배우자의 외도', '집을 나가 돌아오지 않음·생활비를 주지 않음', '배우자나 시가·처가의 폭언·폭행 등 심한 부당대우',
        '내 부모가 배우자에게 심한 부당대우를 받음', '3년 이상 생사를 알 수 없음', '성격 차이·갈등 등 그 밖의 사정'] },
    { page: '5:이혼하려는 이유', key: 'timeline', summary: '혼인 생활 경과', label: '혼인 생활과 갈등을 시간 순서대로 적어 주세요', type: 'textarea', required: true,
      placeholder: '예: 2020. 3. 처음 크게 다툼: 생활비 문제\n2023. 8. 상대방이 집을 나감',
      hint: '한 줄에 "날짜: 있었던 일"로 적어 주세요. 정확한 날짜가 아니어도 괜찮습니다. 힘든 기억이라면 꼭 필요한 것만 적어도 됩니다.' },
    { page: '5:이혼하려는 이유', key: 'breaking_point', summary: '결정적 계기', label: '혼인이 깨지게 된 결정적인 계기', type: 'textarea', required: true },
    { page: '5:이혼하려는 이유', key: 'evidence_kinds', summary: '가진 증거', label: '갖고 있는 증거', type: 'multi', required: true,
      options: ['메시지', '사진', '녹음(내가 참여한 대화)', '진단서', '경찰 신고 기록', '금융 거래 내역', '아직 없어요'], other: true,
      hint: EVIDENCE_HOW_HINT },

    // 5단계 청구 항목
    { page: '6:청구 항목', key: 'want_alimony', summary: '위자료 청구', label: '위자료를 청구하나요?', type: 'choice', required: true,
      options: ['청구해요', '청구하지 않아요', '담당자와 상의할게요'] },
    { page: '6:청구 항목', key: 'alimony_amount', summary: '위자료 금액', label: '희망하는 위자료 금액', type: 'money', required: true, showIf: { key: 'want_alimony', in: ['청구해요'] },
      unknown: '담당자와 상의할게요', hint: '청구한 금액이 그대로 정해진다는 보장은 없습니다.' },
    { page: '6:청구 항목', key: 'want_division', summary: '재산분할 청구', label: '재산분할을 청구하나요?', type: 'choice', required: true,
      options: ['청구해요', '청구하지 않아요', '담당자와 상의할게요'] },
    { page: '6:청구 항목', key: 'custody_wish', summary: '친권자·양육자', label: '친권자·양육자로 누구를 원하나요?', type: 'choice', required: true,
      showIf: { key: 'has_children', in: ['미성년 자녀가 있어요'] },
      options: ['나', '상대방', '친권은 함께, 양육은 나'], other: true,
      hint: '미성년 자녀가 있으면 친권자·양육자, 양육비, 면접교섭을 반드시 함께 정해야 합니다.' },
    { page: '6:청구 항목', key: 'support_amount', summary: '양육비(월)', label: '희망하는 양육비(자녀 1명당 월)', type: 'money', required: true,
      showIf: { key: 'has_children', in: ['미성년 자녀가 있어요'] }, unknown: '양육비 산정기준표대로 할게요' },
    { page: '6:청구 항목', key: 'visitation', summary: '면접교섭', label: '면접교섭은 어떻게 하길 원하나요?', type: 'choice', required: true,
      showIf: { key: 'has_children', in: ['미성년 자녀가 있어요'] },
      options: ['정해서 하고 싶어요', '원하지 않아요'] },
    { page: '6:청구 항목', key: 'visitation_detail', summary: '면접교섭 방식', label: '면접교섭 횟수·요일·시간, 자고 오는지, 방학 때', type: 'textarea', required: true,
      showIf: { key: 'visitation', in: ['정해서 하고 싶어요'] }, placeholder: '예: 매월 둘째·넷째 토요일 10시~18시, 숙박 없음, 방학 때 한 번 2박 3일' },
    { page: '6:청구 항목', key: 'visitation_refuse_reason', summary: '면접교섭 거부 사유', label: '원하지 않는 이유', type: 'textarea', required: true,
      showIf: { key: 'visitation', in: ['원하지 않아요'] } },

    // 6단계 재산 (재산분할 청구 시)
    { page: '7:재산', key: 'assets_real_estate', summary: '부동산', label: '부동산: 명의자, 주소, 시가(대략), 대출 잔액', type: 'textarea',
      showIf: { key: 'want_division', in: ['청구해요', '담당자와 상의할게요'] }, unknown: '없어요',
      hint: '부부 각자 명의 재산을 모두 적어 주세요. 정확히 모르면 대략으로, 아는 만큼만 적어도 됩니다.' },
    { page: '7:재산', key: 'assets_financial', summary: '예금·보험·주식·퇴직금·연금', label: '예금·보험·주식·퇴직금·연금: 명의자, 기관, 금액', type: 'textarea',
      showIf: { key: 'want_division', in: ['청구해요', '담당자와 상의할게요'] }, unknown: '없어요' },
    { page: '7:재산', key: 'assets_other', summary: '자동차·기타 재산', label: '자동차, 그 밖의 재산(사업체, 가상자산 등): 명의자, 내용, 금액', type: 'textarea',
      showIf: { key: 'want_division', in: ['청구해요', '담당자와 상의할게요'] }, unknown: '없어요' },
    { page: '7:재산', key: 'debts', summary: '빚', label: '빚: 명의자, 채권자, 잔액, 용도(생활비·집 마련 등)', type: 'textarea',
      showIf: { key: 'want_division', in: ['청구해요', '담당자와 상의할게요'] }, unknown: '없어요' },
    { page: '7:재산', key: 'separate_property', summary: '혼인 전·상속·증여 재산', label: '혼인 전부터 있던 재산, 상속·증여받은 재산: 명의자, 내용', type: 'textarea',
      showIf: { key: 'want_division', in: ['청구해요', '담당자와 상의할게요'] }, unknown: '없어요' },
    { page: '7:재산', key: 'contribution', summary: '재산 형성 기여', label: '재산을 모으는 데 각자 어떻게 기여했나요?', type: 'textarea',
      showIf: { key: 'want_division', in: ['청구해요', '담당자와 상의할게요'] },
      placeholder: '예: 10년간 맞벌이, 육아는 주로 내가, 집 살 때 친정에서 5천만 원 지원' },

    // 7단계 자녀 양육 (미성년 자녀)
    { page: '8:자녀 양육', key: 'caregiver', summary: '주 양육자', label: '지금까지 주로 누가 자녀를 돌봤나요?', type: 'choice', required: true,
      showIf: { key: 'has_children', in: ['미성년 자녀가 있어요'] }, options: ['주로 나', '주로 상대방', '함께'], other: true },
    { page: '8:자녀 양육', key: 'care_plan', summary: '양육 계획', label: '이혼 후 양육 계획(사는 곳, 돌봄을 도와줄 사람, 학교)', type: 'textarea', required: true,
      showIf: { key: 'has_children', in: ['미성년 자녀가 있어요'] } },
    { page: '8:자녀 양육', key: 'child_wish', summary: '자녀 의사', label: '자녀가 원하는 것', type: 'textarea', unknown: '잘 모르겠어요',
      showIf: { key: 'has_children', in: ['미성년 자녀가 있어요'] }, hint: '자녀가 13세 이상이면 법원이 자녀의 의견을 듣습니다.' },

    // 9단계 확인 (서류 첨부는 공통 업로드 단계)
    ack('ack_litigation', '소송 이행 확인', '조정이 성립하지 않으면 소송으로 넘어갈 수 있고, 이때 인지 차액과 별도 비용이 생깁니다.'),
    ack('ack_report', '이혼신고 확인', '조정이 성립하면 1개월 안에 이혼신고를 해야 합니다.'),
    ack('ack_court_review', '보정·가사조사 확인', '법원이 서류 보완(보정명령)을 요청하거나 가사조사를 할 수 있습니다.'),
    { page: '9:접수 방법', key: 'filing_method', summary: '접수 방법', label: '법원에 어떻게 접수하시겠어요?', type: 'choice', required: true, options: FILE_HOW,
      hint: '고른 방법에 맞춰 인지·송달료 납부 방법까지 단계별 접수 안내문을 드립니다.' },
  ],

  // ───────────────────── 협의이혼 재산분할협의서 (F02-1) ─────────────────────
  'divorce-agreement': [
    // 0단계 사전 확인
    { page: '1:먼저 확인할 것', key: 'agreement_status', summary: '합의 정도', label: '배우자와 재산분할 합의를 했나요?', type: 'choice', required: true,
      options: ['네, 어떻게 나눌지 다 정했어요', '일부만 정했어요', '이혼은 합의했지만 재산분할은 아직이에요', '이혼 자체도 합의가 안 됐어요'],
      hint: '이혼 자체를 합의하지 못했다면 이 상품 대신 이혼조정신청을 안내해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'court_status', summary: '협의이혼 진행', label: '법원에 협의이혼의사확인 신청을 했나요?', type: 'choice', required: true,
      options: ['아직 신청 전이에요', '신청했어요', '확인을 받았어요(확인서등본 받음)'] },
    { page: '1:먼저 확인할 것', key: 'court_applied', summary: '신청 법원·날짜', label: '신청한 법원과 신청일(이혼안내 받은 날)', type: 'text', required: true,
      showIf: { key: 'court_status', in: ['신청했어요'] }, placeholder: '예: ○○가정법원, 2026. 11. 2.' },
    { page: '1:먼저 확인할 것', key: 'court_confirmed_on', summary: '확인서등본 받은 날', label: '확인서등본을 받은 날', type: 'date', required: true,
      showIf: { key: 'court_status', in: ['확인을 받았어요(확인서등본 받음)'] },
      hint: '받은 날부터 3개월 안에 이혼신고를 하지 않으면 법원 확인이 효력을 잃습니다.' },
    { page: '1:먼저 확인할 것', key: 'minor_children', summary: '미성년 자녀', label: '미성년 자녀(임신 중인 자녀 포함)가 있나요?', type: 'choice', required: true,
      options: ['없어요', '있어요'],
      hint: '있으면 숙려기간이 3개월이고, 양육·친권 협의서(법원 양식)를 따로 냅니다. 양육비는 이 협의서가 아니라 법원이 정합니다.' },
    { page: '1:먼저 확인할 것', key: 'spouse_can_sign', summary: '배우자 서명 가능', label: '배우자가 이 협의서 내용을 확인하고 직접 서명할 수 있나요?', type: 'choice', required: true,
      options: ['네, 할 수 있어요', '아니요·잘 모르겠어요'],
      hint: '부부가 함께 서명해야 성립합니다. 어렵다면 상담으로 연결해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'risk_flags', summary: '살펴볼 사정', label: '해당하는 것을 모두 골라 주세요', type: 'multi', required: true,
      options: ['배우자의 폭력·강요가 있어요', '개인사업체·법인 지분이 있어요', '해외 재산이 있어요', '다른 사람 명의로 해 둔 재산이 있어요',
        '빚이 재산보다 많거나 세금 체납이 있어요', '배우자가 재산을 숨긴다고 의심돼요', '해당 없어요'],
      hint: '하나라도 해당하면 담당자가 먼저 살펴봅니다.' },
    ack('ack_effect', '효력 안내 확인', '이 협의서는 협의이혼이 실제로 이루어져야 효력이 생기고, 그 자체로는 강제집행할 수 없습니다.'),

    // 1단계 합의 내용 적기 (경로 A·B)
    { page: '2:이미 합의한 내용', key: 'agreement_text', summary: '합의 내용', label: '배우자와 합의한 재산분할 내용을 자유롭게 적어 주세요', type: 'textarea', required: true,
      showIf: { key: 'agreement_status', in: ['네, 어떻게 나눌지 다 정했어요', '일부만 정했어요'] },
      placeholder: '예: 아파트는 내가 갖고 대출도 내가 갚는다. 대신 배우자에게 2억 원을 주는데 1억은 이혼하고 한 달 안에, 나머지는 내년 9월까지 준다. 배우자 주식은 결혼 전부터 있던 거라 빼기로 했다.',
      hint: '"누가 / 무엇을 / 언제까지 / 얼마"를 적으면 추가 질문이 줄어듭니다. 주고받은 메시지 캡처는 파일 단계에서 올려 주세요.' },
    { page: '2:이미 합의한 내용', key: 'undecided_items', summary: '아직 못 정한 항목', label: '아직 합의하지 못한 항목을 골라 주세요', type: 'multi', required: true,
      showIf: { key: 'agreement_status', in: ['일부만 정했어요'] },
      options: ['부동산', '대출', '정산금', '예금·주식·보험', '자동차', '빚', '퇴직금', '연금', '위자료', '분할에서 뺄 재산'] },

    // 2단계 본인 (갑)
    { page: '3:본인', key: 'self_address', summary: '내 주소', label: '내 주소', type: 'text', required: true },
    { page: '3:본인', key: 'self_job', summary: '내 직업', label: '내 직업', type: 'text' },
    { page: '3:본인', key: 'self_income', summary: '내 월 소득', label: '내 월 소득(세전)', type: 'money', hint: '협의서에는 들어가지 않습니다. 정산금을 낼 수 있는지 살펴보는 데만 씁니다.' },

    // 3단계 배우자 (을)
    { page: '4:배우자', key: 'spouse_address', summary: '배우자 주소', label: '배우자가 지금 실제로 사는 주소', type: 'text', required: true },
    { page: '4:배우자', key: 'spouse_phone', summary: '배우자 연락처', label: '배우자 연락처', type: 'text', required: true },
    { page: '4:배우자', key: 'spouse_job', summary: '배우자 직업', label: '배우자 직업(아는 범위)', type: 'text', unknown: '몰라요' },
    { page: '4:배우자', key: 'spouse_income', summary: '배우자 월 소득', label: '배우자 월 소득(아는 범위)', type: 'money', unknown: '몰라요' },

    // 4단계 혼인·자녀
    { page: '5:혼인·자녀', key: 'marriage_date', summary: '혼인신고일', label: '혼인신고일', type: 'date', required: true, hint: '혼인관계증명서 기준입니다.' },
    { page: '5:혼인·자녀', key: 'living', summary: '동거 여부', label: '지금 같이 살고 있나요?', type: 'choice', required: true, options: ['같이 살아요', '따로 살아요(별거)'] },
    { page: '5:혼인·자녀', key: 'separated_on', summary: '별거 시작일', label: '따로 살기 시작한 날', type: 'date', required: true, unknown: '대략만 알아요',
      showIf: { key: 'living', in: ['따로 살아요(별거)'] }, hint: '별거 뒤에 생긴 재산·빚을 살필 때 참고합니다.' },
    { page: '5:혼인·자녀', key: 'children', summary: '자녀 정보', label: '자녀 이름·생년월일', type: 'textarea', required: true,
      showIf: { key: 'minor_children', in: ['있어요'] }, placeholder: '예: 홍길동 / 2018. 4. 3.', hint: '한 줄에 한 명씩 적어 주세요.' },

    // 5단계 재산과 빚
    { page: '6:재산과 빚', key: 'real_estate', summary: '부동산', label: '부동산(집·토지·분양권·입주권): 명의자(나/배우자/공동 지분), 주소, 시가, 담보대출(은행·잔액), 놓은 전세·월세 보증금', type: 'textarea',
      unknown: '없어요', hint: '협의서 작성일 기준으로 부부 각자 명의 재산과 빚을 모두 적어 주세요. 목록에 없는 재산이 나중에 드러나면 추가로 나눠야 할 수 있습니다.' },
    { page: '6:재산과 빚', key: 'lease_deposit', summary: '내가 맡긴 보증금', label: '세입자로 맡긴 전세·월세 보증금: 명의자, 주소, 보증금, 전세대출 잔액', type: 'textarea', unknown: '없어요' },
    { page: '6:재산과 빚', key: 'deposits', summary: '예금·적금', label: '예금·적금·청약·CMA: 명의자, 기관, 잔액', type: 'textarea', unknown: '없어요' },
    { page: '6:재산과 빚', key: 'securities', summary: '주식·펀드·가상자산', label: '주식·펀드·가상자산: 명의자, 기관(거래소), 평가액', type: 'textarea', unknown: '없어요' },
    { page: '6:재산과 빚', key: 'insurance', summary: '보험', label: '보험(저축성·연금·종신 등): 계약자, 보험사, 해지환급금', type: 'textarea', unknown: '없어요',
      hint: '해지환급금을 모르면 "모름"이라고 적어 주세요. 보험사 앱·고객센터에서 확인할 수 있습니다.' },
    { page: '6:재산과 빚', key: 'vehicles', summary: '자동차', label: '자동차: 명의자, 차종·연식, 차량번호, 시가, 할부 잔액', type: 'textarea', unknown: '없어요' },
    { page: '6:재산과 빚', key: 'retirement', summary: '퇴직금·퇴직연금', label: '퇴직금·퇴직연금(DB·DC·IRP): 명의자, 직장, 지금 퇴직하면 받을 예상액', type: 'textarea', unknown: '없어요' },
    { page: '6:재산과 빚', key: 'public_pension', summary: '공적연금', label: '공적연금(국민·공무원·사학·군인) 가입: 나와 배우자 각각, 혼인 기간 중 가입 기간(대략)', type: 'textarea', required: true,
      hint: '혼인 기간이 5년 미만이면 국민연금 분할연금 대상이 아닙니다.' },
    { page: '6:재산과 빚', key: 'other_assets', summary: '그 밖의 재산', label: '그 밖의 재산(사업체, 회원권, 귀금속, 빌려준 돈 등): 명의자, 내용, 금액', type: 'textarea', unknown: '없어요' },
    { page: '6:재산과 빚', key: 'debts', summary: '빚', label: '빚: 명의자, 채권자, 종류(주택담보·전세·신용·카드론 등), 잔액, 용도', type: 'textarea', unknown: '없어요' },
    { page: '6:재산과 빚', key: 'separate_property', summary: '분할 제외 재산', label: '혼인 전부터 있던 재산이나 상속·증여받은 재산이 있나요?', type: 'choice', required: true,
      options: ['없어요', '있고, 분할에서 빼기로 배우자와 합의했어요', '있지만 빼는 데 배우자가 동의하지 않았어요'] },
    { page: '6:재산과 빚', key: 'separate_property_detail', summary: '제외 재산 내용', label: '어떤 재산이고 왜 빼나요?(혼인 전 보유·상속·증여)', type: 'textarea', required: true,
      showIf: { key: 'separate_property', in: ['있고, 분할에서 빼기로 배우자와 합의했어요', '있지만 빼는 데 배우자가 동의하지 않았어요'] } },
    ack('ack_asset_list', '재산목록 확인', '적은 재산과 빚 말고 빠진 것이 없습니다.', '다음 화면에서 재산목록과 합계를 표로 다시 보여 드립니다.'),

    // 6단계 나누는 방법 — 1단계 자유 기재에 이미 있으면 담당자가 그대로 쓰고, 기본값 항목은 비워 두면 기본값으로 채운다
    { page: '7:나누는 방법', key: 're_owner', summary: '부동산 귀속', label: '부동산은 누가 갖기로 했나요?', type: 'choice', other: true,
      options: ['나', '배우자', '팔아서 나눠요', '공동 소유를 유지해요', '부동산이 없어요'],
      hint: '여러 채라면 "기타"에 부동산별로 적어 주세요. 팔아서 나누거나 공동 소유를 유지하면 담당자가 먼저 살펴봅니다.' },
    { page: '7:나누는 방법', key: 're_transfer_when', summary: '이전등기 시기', label: '소유권 이전등기는 언제 하나요?', type: 'choice', required: true, other: true,
      showIf: { key: 're_owner', in: ['나', '배우자'] },
      options: ['이혼일부터 30일 이내', '정산금(첫 회)을 받을 때 동시에'],
      hint: '법원 확인일·신고일을 미리 알 수 없어서 "이혼일(이혼신고가 수리된 날)"을 기준으로 정합니다.' },
    { page: '7:나누는 방법', key: 're_loan', summary: '부동산 대출', label: '부동산 대출은 누가 갚나요? 은행에 채무자 변경이 되는지 확인했나요?', type: 'choice', required: true, other: true,
      showIf: { key: 're_owner', in: ['나', '배우자'] },
      options: ['갖는 사람이 갚아요: 은행에 확인했어요', '갖는 사람이 갚아요: 아직 확인 안 했어요', '대출이 없어요'],
      hint: '은행이 승낙하기 전까지는 은행에 대한 채무자가 바뀌지 않습니다.' },
    { page: '7:나누는 방법', key: 're_loan_deadline', summary: '채무자 변경 기한', label: '채무자 변경(또는 대환)을 마칠 기한', type: 'date', required: true,
      showIf: { key: 're_loan', in: ['갖는 사람이 갚아요: 은행에 확인했어요', '갖는 사람이 갚아요: 아직 확인 안 했어요'] }, unknown: '이혼일부터 3개월 이내' },
    { page: '7:나누는 방법', key: 'settlement_dir', summary: '정산금 방향', label: '정산금: 누가 누구에게 주나요?', type: 'choice',
      options: ['내가 배우자에게 줘요', '배우자가 나에게 줘요', '주고받는 돈이 없어요'] },
    { page: '7:나누는 방법', key: 'settlement_total', summary: '정산금 총액', label: '정산금 총액', type: 'money', required: true,
      showIf: { key: 'settlement_dir', in: ['내가 배우자에게 줘요', '배우자가 나에게 줘요'] } },
    { page: '7:나누는 방법', key: 'settlement_schedule', summary: '지급 방법', label: '정산금은 어떻게 주나요?', type: 'choice', required: true,
      showIf: { key: 'settlement_dir', in: ['내가 배우자에게 줘요', '배우자가 나에게 줘요'] }, options: ['한 번에', '나누어서'] },
    { page: '7:나누는 방법', key: 'settlement_due', summary: '지급 기한', label: '지급 기한(나누어 주면 회차별 기한과 금액)', type: 'textarea', required: true,
      showIf: { key: 'settlement_dir', in: ['내가 배우자에게 줘요', '배우자가 나에게 줘요'] },
      placeholder: '예: 1회 이혼일부터 30일 이내 1억 원\n2회 2027. 9. 30. 1억 원', hint: '회차별 금액을 더하면 총액과 같아야 합니다.' },
    { page: '7:나누는 방법', key: 'settlement_account', summary: '받을 계좌', label: '정산금을 받을 계좌(받는 사람 명의): 은행, 계좌번호', type: 'text', required: true,
      showIf: { key: 'settlement_dir', in: ['내가 배우자에게 줘요', '배우자가 나에게 줘요'] } },
    { page: '7:나누는 방법', key: 'late_interest', summary: '지연 이자', label: '늦게 주면 이자(지연손해금)를 붙일까요?', type: 'choice', other: true,
      showIf: { key: 'settlement_dir', in: ['내가 배우자에게 줘요', '배우자가 나에게 줘요'] }, options: ['연 12%', '연 5%(법정이율)'],
      hint: '고르지 않으면 연 12%로 적습니다. 약정이 없으면 법정이율 연 5%만 받을 수 있습니다.' },
    { page: '7:나누는 방법', key: 'financial_split', summary: '금융재산', label: '예금·주식·보험은 어떻게 하나요?', type: 'choice', other: true,
      options: ['각자 명의대로', '일부를 상대방에게 넘겨요'], hint: '고르지 않으면 "각자 명의대로"로 적습니다.' },
    { page: '7:나누는 방법', key: 'financial_transfer', summary: '넘길 금융재산', label: '무엇을 언제까지 넘기나요?', type: 'textarea', required: true,
      showIf: { key: 'financial_split', in: ['일부를 상대방에게 넘겨요'] }, placeholder: '예: ○○생명 보험 계약자를 이혼일부터 30일 이내에 나로 변경' },
    { page: '7:나누는 방법', key: 'vehicle_split', summary: '자동차', label: '자동차는 어떻게 하나요?', type: 'choice',
      options: ['각자 명의대로', '상대방에게 넘겨요'], hint: '고르지 않으면 "각자 명의대로"로 적습니다.' },
    { page: '7:나누는 방법', key: 'vehicle_transfer', summary: '넘길 자동차', label: '어떤 차를 언제까지 넘기나요?', type: 'text', required: true,
      showIf: { key: 'vehicle_split', in: ['상대방에게 넘겨요'] }, placeholder: '예: 12가3456, 이혼일부터 30일 이내' },
    { page: '7:나누는 방법', key: 'debt_split', summary: '빚 처리', label: '빚은 어떻게 하나요?', type: 'choice', other: true,
      options: ['각자 명의대로'], hint: '다르게 정했다면 "기타"에 어떤 빚을 누가 갚는지 적어 주세요(담당자가 살펴봅니다). 고르지 않으면 각자 명의대로 적습니다.' },
    { page: '7:나누는 방법', key: 'retirement_split', summary: '퇴직금 처리', label: '퇴직금·퇴직연금은 어떻게 하나요?', type: 'choice', other: true,
      options: ['정산에 반영하고 각자 갖기'], hint: '따로 정했다면 "기타"에 적어 주세요. 고르지 않으면 "정산에 반영하고 각자"로 적습니다.' },
    { page: '7:나누는 방법', key: 'pension_split', summary: '공적연금 분할', label: '공적연금 분할은 어떻게 하나요?', type: 'choice', other: true,
      options: ['법에서 정한 대로(혼인 기간분 반반)', '서로 청구하지 않아요'],
      hint: '비율을 따로 정했다면 "기타"에 "나 ○% : 배우자 ○%"로 적어 주세요. 법과 다르게 정하면 공단에 신고해야 합니다.' },
    { page: '7:나누는 방법', key: 'alimony', summary: '위자료', label: '위자료는 어떻게 하나요?', type: 'choice',
      options: ['서로 청구하지 않아요', '한쪽이 돈으로 줘요', '부동산으로 위자료를 줘요'],
      hint: '부동산을 "위자료"로 넘기면 양도소득세가 나올 수 있어 담당자가 먼저 살펴봅니다. 고르지 않으면 "서로 청구하지 않음"으로 적습니다.' },
    { page: '7:나누는 방법', key: 'alimony_detail', summary: '위자료 금액·기한', label: '누가 누구에게, 얼마를, 언제까지', type: 'text', required: true,
      showIf: { key: 'alimony', in: ['한쪽이 돈으로 줘요'] }, placeholder: '예: 배우자가 나에게 2천만 원, 이혼일부터 30일 이내' },
    { page: '7:나누는 방법', key: 'cost_bearer', summary: '이전 비용 부담', label: '이전에 드는 세금·비용은 누가 내나요?', type: 'choice', other: true,
      options: ['넘겨받는 사람', '반반'], hint: '고르지 않으면 "넘겨받는 사람"으로 적습니다.' },
    { page: '7:나누는 방법', key: 'hidden_assets', summary: '숨긴 재산 처리', label: '목록에 없던 재산이 나중에 발견되면 어떻게 할까요?', type: 'choice', required: true,
      options: ['그 재산 가액의 50%를 상대방에게 줘요', '다시 협의해요'] },
    { page: '7:나누는 방법', key: 'notarize', summary: '공정증서', label: '정산금 지급을 공정증서로 받아 둘까요?', type: 'choice', required: true,
      showIf: { key: 'settlement_dir', in: ['내가 배우자에게 줘요', '배우자가 나에게 줘요'] }, options: ['네, 받아 둘게요', '아니요'],
      hint: '협의서만으로는 강제집행할 수 없습니다. 정산금을 받는 쪽이라면 공정증서를 권합니다(부부가 공증사무소에 함께 출석).' },
    { page: '7:나누는 방법', key: 'notarize_detail', summary: '공정증서 기한·비용', label: '공정증서를 언제까지 만들고, 비용은 누가 내나요?', type: 'text', required: true,
      showIf: { key: 'notarize', in: ['네, 받아 둘게요'] }, placeholder: '예: 협의서 작성일부터 30일 이내, 비용은 주는 사람' },

    // 7단계 합의 내용 확인
    ack('ack_matches', '배우자와 같은 내용', '정리된 내용이 배우자와 합의한 내용과 같고, 배우자도 이 내용에 동의합니다.',
      '접수 후 협의서 조항 순서대로 정리표와 분할 결과표를 보여 드리고 한 번 더 확인받습니다.'),

    // 9단계 확인 · 동의 (자료 첨부는 공통 업로드 단계)
    ack('ack_void', '무효 조건 확인', '협의이혼이 이루어지지 않으면(소송으로 이혼하는 경우 포함) 이 협의서는 효력이 없습니다.'),
    ack('ack_3months', '신고 기한 확인', '확인서등본을 받은 날부터 3개월 안에 이혼신고를 하지 않으면 법원 확인이 효력을 잃습니다.'),
    ack('ack_no_enforce', '강제집행 불가 확인', '협의서만으로는 강제집행할 수 없습니다(정산금은 공정증서, 이전등기는 상대방 협조 또는 소송).'),
    ack('ack_final', '청산·2년 기한 확인', '협의서에 정한 것 외에는 서로 더 청구하지 않으며, 재산분할은 이혼한 날부터 2년이 지나면 청구할 수 없습니다.'),
    ack('ack_truthful', '사실대로 기재', '재산과 빚을 사실대로 빠짐없이 적었습니다.'),
    ack('ack_tax', '세금 안내 확인', '취득세 등은 재산을 받는 사람이 신고·납부합니다. 세금 문제는 세무 상담을 권합니다.'),
    { page: '9:마무리 확인', key: 'sign_date', summary: '서명 예정일', label: '부부가 협의서에 서명할 예정일', type: 'date', required: true, unknown: '아직 정하지 않았어요',
      hint: '2통을 출력해 각자 서명(날인)하고 1통씩 보관합니다. 법원 확인기일 전에 서명을 마치는 것이 좋습니다.' },
  ],

  // ───────────────────── 상간자소송 원고 (F03-1 소장) ─────────────────────
  'paramour-plaintiff': [
    // 0단계 사전 확인
    { page: '1:먼저 확인할 것', key: 'divorce_too', summary: '이혼도 진행', label: '배우자와 이혼(소송·조정)도 진행할 예정인가요?', type: 'choice', required: true,
      options: ['네', '아니요', '고민 중이에요'],
      hint: '이혼도 진행한다면 이혼 사건과 함께 가정법원에서 진행하는 방법을 안내해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'discovered_on', summary: '처음 안 날', label: '배우자의 부정행위를 처음 알게 된 날', type: 'date', required: true, unknown: '대략만 알아요',
      hint: '알게 된 날부터 3년(부정행위를 한 날부터 10년) 안에 소송을 내야 합니다. 기한이 가까우면 바로 알려 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'separated_then', summary: '당시 별거·이혼 논의', label: '부정행위가 시작될 무렵, 배우자와 별거 중이었거나 이혼을 이야기하고 있었나요?', type: 'choice', required: true,
      options: ['아니요', '네'],
      hint: '이미 혼인관계가 사실상 끝난 뒤의 일이라면 청구가 어려울 수 있어 담당자가 먼저 살펴봅니다.' },
    { page: '1:먼저 확인할 것', key: 'separated_since', summary: '별거·논의 시작', label: '언제부터였나요?', type: 'date', required: true, unknown: '대략만 알아요',
      showIf: { key: 'separated_then', in: ['네'] } },
    { page: '1:먼저 확인할 것', key: 'opponent_known', summary: '상대방 인적사항', label: '상대방에 대해 무엇을 알고 있나요?', type: 'choice', required: true,
      options: ['이름과 주소', '이름과 휴대전화번호', '이름만', '아무것도 몰라요'],
      hint: '최소한 이름과 (주소 또는 전화번호)가 필요합니다. 모르면 상담으로 연결해 드립니다.' },
    ack('ack_evidence', '증거 수집 주의', '증거를 불법적인 방법(몰래 녹음·무단 휴대폰 열람·위치추적 등)으로 모으면 처벌될 수 있습니다.'),

    // 1단계 원고
    { page: '2:원고', key: 'plaintiff_address', summary: '내 주소', label: '내 주소', type: 'text', required: true, hint: '어느 법원에 낼지 정할 때도 씁니다.' },

    // 2단계 피고(상대방)
    { page: '3:피고', key: 'opponent_address', summary: '상대방 주소', label: '상대방 주소', type: 'text', required: true, unknown: '몰라요',
      hint: '주소를 모르면 접수 후 법원을 통해 확인하는 절차가 있어 기간이 더 걸릴 수 있습니다.' },
    { page: '3:피고', key: 'opponent_phone', summary: '상대방 전화', label: '상대방 휴대전화번호', type: 'text', unknown: '몰라요' },
    { page: '3:피고', key: 'opponent_profile', summary: '상대방 나이·직업', label: '상대방 나이(대략)와 직업·직장', type: 'text', unknown: '몰라요' },
    { page: '3:피고', key: 'opponent_married', summary: '상대방 기혼 여부', label: '상대방도 결혼한 사람인가요?', type: 'choice', options: ['네', '아니요', '몰라요'] },

    // 3단계 혼인관계
    { page: '4:혼인관계', key: 'marriage_date', summary: '혼인신고일', label: '혼인신고일', type: 'date', required: true, unknown: '정확히 기억나지 않아요' },
    { page: '4:혼인관계', key: 'children', summary: '자녀', label: '자녀 수와 나이', type: 'text', unknown: '자녀가 없어요', placeholder: '예: 2명(10살, 7살)' },
    { page: '4:혼인관계', key: 'spouse_name', summary: '배우자 이름', label: '배우자 이름', type: 'text', required: true,
      hint: '소장에는 "소외 ○○○"으로 한 번 적고 이후 "소외인"으로 씁니다.' },
    { page: '4:혼인관계', key: 'marriage_now', summary: '현재 관계', label: '지금 배우자와의 관계', type: 'choice', required: true,
      options: ['함께 살며 혼인을 유지하고 있어요', '별거 중이에요', '이혼 소송·조정 중이에요', '이혼했어요'] },
    { page: '4:혼인관계', key: 'divorced_on', summary: '이혼일', label: '이혼한 날', type: 'date', required: true, showIf: { key: 'marriage_now', in: ['이혼했어요'] } },
    { page: '4:혼인관계', key: 'spouse_settled', summary: '배우자와 합의', label: '배우자로부터 이미 위자료를 받았거나 합의한 내용이 있나요?', type: 'choice', required: true,
      options: ['없어요', '있어요'] },
    { page: '4:혼인관계', key: 'spouse_settled_detail', summary: '합의 내용·금액', label: '받은(합의한) 내용과 금액', type: 'text', required: true,
      showIf: { key: 'spouse_settled', in: ['있어요'] }, hint: '상대방이 배상할 금액에 영향을 줄 수 있어 담당자가 살펴봅니다.' },

    // 4단계 부정행위 경위
    { page: '5:부정행위 경위', key: 'how_met', summary: '두 사람의 관계', label: '배우자와 상대방은 어떻게 아는 사이인가요?', type: 'choice', required: true,
      options: [...HOW_MET, '몰라요'], other: true },
    { page: '5:부정행위 경위', key: 'affair_period', summary: '부정행위 기간', label: '부정행위가 있었던 기간', type: 'text', required: true,
      placeholder: '예: 2025. 3.경부터 2026. 2.경까지 / 2025. 3.경부터 지금까지 계속', unknown: '정확히 몰라요' },
    { page: '5:부정행위 경위', key: 'affair_timeline', summary: '있었던 일', label: '어떤 일이 있었는지 시간 순서대로 적어 주세요', type: 'textarea', required: true,
      placeholder: '예: 2025. 5. 3.: 둘이 1박 2일 여행(숙박 내역)\n2025. 7. 20.: 애정 표현 메시지',
      hint: '한 줄에 "날짜: 있었던 일"로 적어 주세요(만남, 숙박, 여행, 메시지 등). 떠올리기 힘든 내용은 꼭 필요한 것만 적어도 됩니다.' },
    { page: '5:부정행위 경위', key: 'how_discovered', summary: '알게 된 경위', label: '어떻게 알게 되었나요?', type: 'textarea', required: true },
    { page: '5:부정행위 경위', key: 'reaction', summary: '발각 후 반응', label: '들킨 뒤 상대방·배우자는 어떻게 반응했나요?', type: 'textarea',
      placeholder: '예: 배우자는 인정하고 사과함, 상대방은 연락을 끊지 않음' },

    // 5단계 상대방이 결혼 사실을 알았는지
    { page: '6:상대방이 결혼 사실을 알았는지', key: 'knew_married', summary: '기혼 사실 인지', label: '상대방은 배우자가 결혼한 사람이라는 것을 알았나요?', type: 'choice', required: true,
      options: ['알았어요', '몰랐을 수도 있어요', '잘 모르겠어요'],
      hint: '상대방이 결혼 사실을 알았거나 알 수 있었어야 청구할 수 있습니다.' },
    { page: '6:상대방이 결혼 사실을 알았는지', key: 'knew_basis', summary: '그렇게 보는 근거', label: '그렇게 생각하는 근거', type: 'multi', required: true,
      options: ['같은 직장', '메시지에 가족 이야기가 나옴', '결혼반지·SNS 가족사진', '나와 직접 만나거나 연락한 적이 있음'], other: true },
    { page: '6:상대방이 결혼 사실을 알았는지', key: 'told_to_stop', summary: '관계 중단 요구', label: '알게 된 뒤 상대방에게 관계를 끊으라고 한 적이 있나요?', type: 'choice',
      options: ['없어요', '있어요: 그 뒤 관계가 끝났어요', '있어요: 그 뒤에도 계속됐어요'] },
    { page: '6:상대방이 결혼 사실을 알았는지', key: 'told_to_stop_detail', summary: '중단 요구 경위', label: '언제, 어떻게 요구했고 상대방은 어떻게 했나요?', type: 'textarea',
      showIf: { key: 'told_to_stop', in: ['있어요: 그 뒤 관계가 끝났어요', '있어요: 그 뒤에도 계속됐어요'] } },

    // 6단계 피해와 청구 금액
    { page: '7:피해와 청구 금액', key: 'harm_kinds', summary: '겪은 피해', label: '이 일로 겪은 어려움', type: 'multi',
      options: ['정신과·심리 상담 진료', '불면', '휴직·업무 어려움', '자녀가 힘들어함'], other: true,
      hint: '진단서나 진료기록이 있으면 파일 단계에서 올려 주세요.' },
    { page: '7:피해와 청구 금액', key: 'harm_detail', summary: '피해 내용', label: '더 적고 싶은 내용', type: 'textarea' },
    { page: '7:피해와 청구 금액', key: 'marriage_result', summary: '혼인관계 결과', label: '이 일로 혼인관계는 어떻게 되었나요?', type: 'choice', required: true,
      options: ['깨졌어요(이혼·별거)', '유지하고 있어요', '회복하려고 노력 중이에요'] },
    { page: '7:피해와 청구 금액', key: 'claim_amount', summary: '청구 금액', label: '청구할 위자료 금액', type: 'money', required: true, unknown: '담당자와 상의할게요',
      hint: '이 금액으로 법원에 내는 인지대를 계산합니다. 3,000만 원 이하면 소액사건으로 진행됩니다. 청구한 금액이 전부 인정된다는 보장은 없습니다.' },

    // 7단계 증거 — 파일은 공통 업로드 단계에서 받고, 얻은 방법만 묻는다
    { page: '8:증거', key: 'evidence_kinds', summary: '부정행위 증거', label: '갖고 있는 부정행위 증거', type: 'multi', required: true,
      options: ['메시지', '사진', '숙박·카드 내역', '블랙박스', '배우자가 쓴 각서·자인서', '아직 없어요'], other: true },
    { page: '8:증거', key: 'evidence_source', summary: '증거를 얻은 방법', label: '증거를 어떻게 얻었나요?', type: 'multi', required: true,
      options: ['배우자가 보여줬어요', '내 휴대폰으로 온 것', '집 공용 기기에서 확인', '직접 촬영'], other: true, hint: EVIDENCE_HOW_HINT },

    // 8단계 확인 · 동의
    ack('ack_attend', '본인 출석 확인', '변론기일에 원고 본인이 출석해야 할 수 있습니다.'),
    ack('ack_address', '주소 확인 기간', '상대방 주소를 모르면 주소 확인 절차로 기간이 더 걸릴 수 있습니다.'),
    ack('ack_result', '금액·집행 안내', '청구 금액 전부가 인정되지 않을 수 있으며, 판결 후 상대방이 돈을 주지 않으면 강제집행은 별도 절차입니다.'),
    { page: '9:마무리 확인', key: 'filing_method', summary: '접수 방법', label: '법원에 어떻게 접수하시겠어요?', type: 'choice', required: true, options: FILE_HOW,
      hint: '고른 방법에 맞춰 인지·송달료 납부 방법까지 단계별 접수 안내문을 드립니다.' },
  ],

  // ───────────────────── 상간자소송 피고 (F04-1 답변서) ─────────────────────
  'paramour-defendant': [
    // 0단계 사전 확인
    { page: '1:먼저 확인할 것', key: 'doc_received', summary: '받은 서류', label: '법원에서 받은 서류는 무엇인가요?', type: 'choice', required: true,
      options: ['소장 부본', '이행권고결정', '변론기일통지서', '판결문', '잘 모르겠어요'],
      hint: '이행권고결정이면 답변서가 아니라 이의신청서를 2주 안에 먼저 내야 합니다. 판결문이면 상담으로 연결해 드립니다. 모르겠으면 첫 장 사진을 파일 단계에서 올려 주세요.' },
    { page: '1:먼저 확인할 것', key: 'served_on', summary: '서류 받은 날', label: '그 서류를 받은 날', type: 'date', required: true,
      hint: '소장 부본은 받은 날부터 30일, 이행권고결정은 2주 안에 대응해야 합니다. 기한을 넘기면 원고 청구대로 판결·확정될 수 있습니다.' },
    { page: '1:먼저 확인할 것', key: 'already_answered', summary: '이미 낸 서면', label: '이미 답변서나 이의신청서를 낸 적이 있나요?', type: 'choice', required: true, options: ['없어요', '있어요'],
      hint: '있으면 준비서면으로 바꿔 진행하도록 상담으로 연결해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'related_cases', summary: '관련 사건', label: '이 일과 관련해 다른 사건(형사고소, 원고 부부의 이혼소송 등)이 진행 중인가요?', type: 'choice', required: true,
      options: ['없어요', '있어요', '잘 모르겠어요'] },
    { page: '1:먼저 확인할 것', key: 'related_cases_detail', summary: '관련 사건 내용', label: '어떤 사건인가요?', type: 'text', required: true, showIf: { key: 'related_cases', in: ['있어요'] } },
    ack('ack_contact', '접촉 주의', '원고나 원고의 배우자에게 직접 연락해 소송을 취하하라고 압박하거나, 사실과 다른 진술을 부탁하면 재판에 불리하고 처벌될 수도 있습니다.'),

    // 1단계 피고(본인)
    { page: '2:피고', key: 'defendant_address', summary: '내 주소', label: '내 주소', type: 'text', required: true,
      hint: '소장에 적힌 주소와 다르면 법원에 주소를 바꿔 신고하는 방법을 안내해 드립니다.' },
    { page: '2:피고', key: 'defendant_married', summary: '내 기혼 여부', label: '나도 결혼한 사람인가요?', type: 'choice', options: ['아니요', '네'] },

    // 2단계 원고·사건
    { page: '3:원고·사건', key: 'case_no', summary: '사건번호', label: '사건번호·법원·재판부', type: 'text', required: true, placeholder: '예: 2026가단00000, ○○지방법원 민사○단독',
      unknown: '서류 사진으로 확인해 주세요', hint: '받은 서류 첫 장 위쪽에 있습니다.' },
    { page: '3:원고·사건', key: 'plaintiff_claim', summary: '원고 청구금액', label: '원고가 청구한 금액', type: 'money', required: true, unknown: '서류 사진으로 확인해 주세요' },
    { page: '3:원고·사건', key: 'plaintiff_spouse_name', summary: '원고 배우자 이름', label: '원고의 배우자(소장에 "소외 ○○○"으로 적힌 사람) 이름', type: 'text', required: true },

    // 3단계 원고 배우자와의 관계
    { page: '4:원고 배우자와의 관계', key: 'how_met', summary: '아는 사이', label: '원고의 배우자와 어떻게 아는 사이인가요?', type: 'choice', required: true, options: HOW_MET, other: true },
    { page: '4:원고 배우자와의 관계', key: 'relation_period', summary: '관계 시기', label: '처음 알게 된 때 / 가까워진 때 / 관계가 끝난 때', type: 'textarea', required: true,
      placeholder: '예: 2024. 1.경 처음 알게 됨 / 2024. 6.경 가까워짐 / 2025. 3.경 끝남(또는 지금도 계속)', hint: '대략적인 시기면 충분합니다.' },
    { page: '4:원고 배우자와의 관계', key: 'who_led', summary: '관계를 이끈 쪽', label: '관계는 누가 먼저 원하고 이끌었나요?', type: 'choice', options: ['원고의 배우자', '나', '서로 비슷했어요'] },
    { page: '4:원고 배우자와의 관계', key: 'who_led_detail', summary: '주도 경위', label: '조금 더 적고 싶은 내용', type: 'textarea', showIf: { key: 'who_led', in: ['원고의 배우자', '나', '서로 비슷했어요'] } },
    { page: '4:원고 배우자와의 관계', key: 'ended', summary: '관계 정리', label: '원고가 알게 된 뒤 관계를 정리했나요?', type: 'choice', required: true, options: ['정리했어요', '아직 이어지고 있어요'] },
    { page: '4:원고 배우자와의 관계', key: 'ended_on', summary: '정리한 날', label: '정리한 날', type: 'date', required: true, unknown: '대략만 알아요', showIf: { key: 'ended', in: ['정리했어요'] } },

    // 4단계 원고 주장에 대한 입장
    { page: '5:원고 주장에 대한 입장', key: 'admit', summary: '관계 인정 여부', label: '원고의 배우자와 연인 관계(성적 관계 포함)였던 것을 인정하나요?', type: 'choice', required: true,
      options: ['인정해요', '일부만 인정해요', '인정하지 않아요'],
      hint: '법원에서 인정한 사실은 나중에 뒤집기 어렵습니다. 확실하지 않다면 "인정해요"를 고르지 마세요. 답하지 않은 내용은 인정한 것으로 처리되지 않도록 답변서에 정리합니다.' },
    { page: '5:원고 주장에 대한 입장', key: 'admit_confirm', summary: '인정 재확인', label: '"인정"은 나중에 뒤집기 어렵다는 점을 알고 선택했습니다.', type: 'choice', required: true, options: OK,
      showIf: { key: 'admit', in: ['인정해요'] } },
    { page: '5:원고 주장에 대한 입장', key: 'dispute_detail', summary: '사실과 다른 부분', label: '어떤 부분이 사실과 다른가요?', type: 'textarea', required: true,
      showIf: { key: 'admit', in: ['일부만 인정해요', '인정하지 않아요'] },
      placeholder: '예: 만난 건 맞지만 연인 관계는 아니었음 / 기간이 소장보다 훨씬 짧음' },
    { page: '5:원고 주장에 대한 입장', key: 'rebuttal_memo', summary: '반박 메모', label: '소장 내용 중 특히 반박하고 싶은 내용을 자유롭게 적어 주세요', type: 'textarea',
      placeholder: '예: 소장에 ○○라고 적혀 있는데, 실제로는 ○○입니다. 증거: ○○',
      hint: '길이 제한은 없습니다. 증거가 있으면 파일 단계에서 함께 올려 주세요.' },

    // 5단계 결혼 사실을 알았는지
    { page: '6:결혼 사실을 알았는지', key: 'knew_married', summary: '기혼 사실 인지', label: '관계를 시작할 때 원고의 배우자가 결혼한 사람이라는 걸 알았나요?', type: 'choice', required: true,
      options: ['알았어요', '몰랐어요', '중간에 알게 됐어요'] },
    { page: '6:결혼 사실을 알았는지', key: 'learned_on', summary: '알게 된 날', label: '결혼 사실을 알게 된 날', type: 'date', required: true, unknown: '대략만 알아요',
      showIf: { key: 'knew_married', in: ['중간에 알게 됐어요'] } },
    { page: '6:결혼 사실을 알았는지', key: 'why_not_know', summary: '몰랐던 이유', label: '왜 몰랐나요?', type: 'multi', required: true,
      showIf: { key: 'knew_married', in: ['몰랐어요', '중간에 알게 됐어요'] },
      options: ['미혼이라고 소개했어요', '이혼했다고 말했어요', '결혼반지·가족 이야기가 없었어요', '앱 등으로 만나 신상을 몰랐어요'], other: true },
    { page: '6:결혼 사실을 알았는지', key: 'could_have_known', summary: '알 수 있었던 사정', label: '결혼 사실을 알 수 있었던 사정이 있었나요?', type: 'multi', required: true,
      showIf: { key: 'knew_married', in: ['몰랐어요', '중간에 알게 됐어요'] },
      options: ['같은 직장', 'SNS에 가족사진', '주변에서 들었어요', '없었어요'],
      hint: '알 수 있었던 사정이 있으면 책임이 인정될 수도 있어 담당자가 함께 살펴봅니다.' },
    { page: '6:결혼 사실을 알았는지', key: 'after_learning', summary: '알게 된 뒤 대응', label: '알게 된 뒤 어떻게 했나요?', type: 'textarea', required: true,
      showIf: { key: 'knew_married', in: ['중간에 알게 됐어요'] } },

    // 6단계 원고 부부의 혼인 상태
    { page: '7:원고 부부의 혼인 상태', key: 'their_status_then', summary: '당시 원고 부부', label: '관계를 가질 무렵, 원고 부부는 별거 중이었거나 이혼 절차 중이었나요?', type: 'choice', required: true,
      options: ['별거 중이었어요', '이혼 소송·조정 중이었어요', '아니요', '몰라요'] },
    { page: '7:원고 부부의 혼인 상태', key: 'separated_since', summary: '별거 시작', label: '별거는 언제부터였나요?', type: 'date', required: true, unknown: '대략만 알아요',
      showIf: { key: 'their_status_then', in: ['별거 중이었어요'] } },
    { page: '7:원고 부부의 혼인 상태', key: 'status_source', summary: '알게 된 근거', label: '그 사실을 무엇으로 알았나요?', type: 'choice', required: true,
      showIf: { key: 'their_status_then', in: ['별거 중이었어요', '이혼 소송·조정 중이었어요'] },
      options: ['원고 배우자의 말', '객관적인 자료(주소가 따로임, 이혼 소장, 메시지 등)'],
      hint: '말뿐이라면 법원에서 인정되기 어려울 수 있어 담당자가 함께 살펴봅니다.' },
    { page: '7:원고 부부의 혼인 상태', key: 'their_status_now', summary: '현재 원고 부부', label: '원고 부부는 지금 어떤 상태인가요?', type: 'choice',
      options: ['이혼했어요', '이혼 소송·조정 중이에요', '혼인을 유지하고 있어요', '몰라요'] },

    // 7단계 기간·금액
    { page: '8:기간·금액', key: 'plaintiff_knew_on', summary: '원고가 안 때', label: '원고가 이 관계와 나를 처음 알게 된 때는 언제쯤인가요?', type: 'date', unknown: '몰라요',
      hint: '그때부터 3년이 지나 소송이 들어왔다면 시효를 주장할 수 있는지 확인합니다.' },
    { page: '8:기간·금액', key: 'plaintiff_knew_basis', summary: '그렇게 보는 근거', label: '그렇게 생각하는 근거', type: 'textarea' },
    { page: '8:기간·금액', key: 'spouse_paid', summary: '배우자의 위자료', label: '원고가 배우자로부터 위자료를 받았거나 합의한 사실을 알고 있나요?', type: 'choice',
      options: ['네', '아니요', '몰라요'] },
    { page: '8:기간·금액', key: 'spouse_paid_detail', summary: '받은 내용·금액', label: '알고 있는 내용과 금액', type: 'text', required: true, showIf: { key: 'spouse_paid', in: ['네'] } },
    { page: '8:기간·금액', key: 'too_much_reasons', summary: '금액이 많은 이유', label: '원고가 청구한 금액이 많다고 생각하는 이유', type: 'multi', required: true,
      options: ['교제 기간이 짧아요', '원고의 배우자가 주도했어요', '알려진 직후 관계를 끝냈어요', '원고 부부가 혼인을 유지하고 있어요'], other: true },
    { page: '8:기간·금액', key: 'settle_intent', summary: '합의 의사', label: '원고와 합의(조정)할 생각이 있나요?', type: 'choice', options: ['있어요', '없어요'],
      hint: '답변서에는 쓰지 않습니다. 조정에 대비해 담당자만 참고합니다.' },
    { page: '8:기간·금액', key: 'settle_amount', summary: '가능한 금액', label: '합의할 수 있는 금액', type: 'money', showIf: { key: 'settle_intent', in: ['있어요'] }, unknown: '아직 모르겠어요' },

    // 8단계 증거 — 파일은 공통 업로드 단계에서 받는다(받은 소장·원고 증거 전체 + 내게 유리한 증거)
    { page: '9:증거', key: 'evidence_kinds', summary: '내게 유리한 증거', label: '나에게 유리한 증거가 있나요?', type: 'multi',
      options: ['메시지', '근무기록·출장 기록', '사진', '아직 없어요'], other: true,
      hint: '받은 소장과 원고 증거 전체도 파일 단계에서 함께 올려 주세요.' },
    { page: '9:증거', key: 'evidence_source', summary: '증거를 얻은 방법', label: '증거를 어떻게 얻었나요?', type: 'multi',
      options: ['내 휴대폰으로 온 것', '직접 촬영', '회사·기관에서 발급'], other: true,
      hint: '다른 방법으로 얻은 자료는 담당자가 먼저 살펴봅니다.' },

    // 9단계 확인 · 동의
    { page: '10:마무리 확인', key: 'filing_method', summary: '제출 방법', label: '법원에 어떻게 제출하시겠어요?', type: 'choice', required: true,
      options: ['전자소송(본인 명의 인증 필요)', '법원 방문·우편'], hint: '고른 방법에 맞춰 제출 안내문(답변서 부본 수 포함)을 드립니다.' },
    ack('ack_attend', '본인 출석 확인', '변론기일·조정기일에 피고 본인이 출석해야 할 수 있습니다.'),
    ack('ack_result', '결과 안내 확인', '답변서를 내도 원고 청구가 받아들여질 수 있고, 지면 위자료와 소송비용을 부담하며, 판결 후 지급하지 않으면 강제집행을 당할 수 있습니다.'),
    ack('ack_more', '추가 대응 안내', '원고가 다시 서면(준비서면)을 내면 추가로 대응해야 할 수 있습니다.'),
  ],
};

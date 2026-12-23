/**
 * 형사 상품 문진 — 담당 변호사의 「의뢰인 질문지 초안」(08_문진·확인사항/형사/문진)을 문항 순서대로 옮겼다.
 * 각 질문 주석의 번호(0-1, 1-1 …)는 변호사 질문지의 번호다.
 * 파일 업로드·약관 동의·전자서명은 문진 밖(증거 자료 단계·결제/동의 화면)에서 받으므로 여기서는
 * "어떤 자료가 있는지"만 묻는다. 주민등록번호는 묻지 않는다(생년월일로 대신).
 */
import type { Question } from '@/data/intakeQuestions';

const OK = ['확인했어요'];
const RELATION = ['모르는 사람', '지인', '거래 상대', '직장', '가족·연인(전·현)', '온라인에서만 앎'];

export const CRIMINAL_QUESTIONS: Record<string, Question[]> = {
  // ─────────────────────────── 고소장 (C01-1 / 변호사용 C01-2 고소이유서) ───────────────────────────
  complaint: [
    // 0단계 사전 확인
    { key: 'crime_type', summary: '피해 유형', label: '어떤 피해를 입었나요? (여러 개 고를 수 있어요)', type: 'multi', required: true, page: 'crime', withUnits: true,
      options: ['사기(돈·물건)', '횡령·배임', '폭행·상해', '협박', '스토킹', '명예훼손·모욕(온라인 포함)', '성범죄', '재물손괴·절도'], other: true,
      hint: '해당하는 것을 모두 골라 주세요. 고른 피해마다 필요한 질문이 이어집니다. 성범죄·스토킹·가정폭력은 담당자가 따로 연락드려 함께 살핍니다.' },
    { key: 'loss_amount', summary: '피해 금액', label: '재산 피해 금액', type: 'money', unknown: '재산 피해는 없어요', page: 'crime',
      showIf: { key: 'crime_type', in: ['사기(돈·물건)', '횡령·배임', '재물손괴·절도'] },
      hint: '정찰가는 피해 금액 2억 원 이하 사건에 적용됩니다.' },
    { page: '1:먼저 확인할 것', key: 'last_damage_on', summary: '마지막 피해일', label: '피해를 입은 날(여러 번이면 마지막 날)', type: 'date', required: true, unknown: '정확히 기억나지 않아요',
      hint: '대략적인 시기는 아래 사건 경위에 적어 주셔도 됩니다.' },
    { page: '1:먼저 확인할 것', key: 'known_offender_on', summary: '범인을 안 날', label: '가해자가 누구인지 알게 된 날', type: 'date', required: true, unknown: '아직 누구인지 몰라요',
      hint: '모욕 등 일부 범죄(친고죄)는 범인을 알게 된 날부터 6개월 안에 고소해야 해서, 이 날짜로 기한을 확인해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'offender_known', summary: '가해자 신원', label: '가해자가 누구인지 알고 있나요?', type: 'choice', required: true,
      options: ['이름·연락처 등을 알아요', '닉네임·계좌번호·전화번호만 알아요', '전혀 몰라요'],
      hint: '몰라도 괜찮습니다. "성명불상"으로 고소할 수 있고, 아는 단서를 적으면 수사기관이 찾습니다.' },
    { page: '1:먼저 확인할 것', key: 'victim_role', summary: '피해자', label: '본인이 직접 피해자인가요?', type: 'choice', required: true,
      options: ['네, 제가 피해자예요', '가족이 피해자예요', '회사가 피해자예요', '다른 사람이 피해자예요'],
      hint: '피해자가 아닌 분의 신고는 "고발"이 되고, 미성년 피해자는 법정대리인이 고소합니다. 이런 경우 담당자가 확인해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'victim_family_relation', summary: '피해자와의 관계', label: '피해자와 어떤 관계인가요?', type: 'text', required: true,
      showIf: { key: 'victim_role', in: ['가족이 피해자예요', '다른 사람이 피해자예요'] }, placeholder: '예: 미성년 자녀의 어머니' },
    { page: '1:먼저 확인할 것', key: 'prior_report', summary: '이전 신고', label: '같은 일로 이미 신고·고소·진정을 한 적이 있나요?', type: 'choice', required: true,
      options: ['없어요', '있어요'] },
    { page: '1:먼저 확인할 것', key: 'prior_report_detail', summary: '이전 신고 내용', label: '어디에 했고 결과는 어땠나요?', type: 'textarea', required: true,
      showIf: { key: 'prior_report', in: ['있어요'] }, placeholder: '예: ○○경찰서, 사건번호 2026-000, 불송치 결정 / 고소 취소함',
      hint: '이미 불송치·불기소 결정을 받았다면 고소장 대신 이의신청·항고가 맞을 수 있어 안내해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'lineal_ascendant', summary: '직계존속 여부', label: '가해자가 본인이나 배우자의 부모·조부모인가요?', type: 'choice', required: true,
      options: ['아니에요', '네'], hint: '이 경우 법에서 고소를 제한합니다(성폭력·가정폭력은 예외). "네"라면 담당자가 확인해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'ack_false_accusation', summary: '무고 안내 확인', label: '사실과 다른 내용으로 고소하면 무고죄로 처벌될 수 있습니다. 직접 겪은 일과 짐작하는 내용을 구분해 적어 주세요.',
      type: 'choice', required: true, options: OK },

    // 1단계 고소인
    { page: '2:고소인', key: 'complainant_name', summary: '고소인 이름', label: '고소인 이름', type: 'text', required: true,
      hint: '회사가 피해자라면 회사 이름(상호)을 적어 주세요.' },
    { page: '2:고소인', key: 'complainant_birth', summary: '고소인 생년월일', label: '고소인 생년월일', type: 'date', required: true },
    { page: '2:고소인', key: 'complainant_address', summary: '고소인 주소', label: '고소인 주소', type: 'text', required: true },
    { page: '2:고소인', key: 'complainant_job', summary: '고소인 직업', label: '직업', type: 'text', placeholder: '예: 회사원' },
    { page: '2:고소인', key: 'complainant_phone', summary: '고소인 연락처', label: '연락처', type: 'text', required: true },
    { page: '2:고소인', key: 'complainant_email', summary: '이메일', label: '이메일', type: 'text' },
    { page: '2:고소인', key: 'company_info', summary: '회사 정보', label: '회사 상호 / 대표자 / 담당자', type: 'text', required: true,
      showIf: { key: 'victim_role', in: ['회사가 피해자예요'] }, placeholder: '예: 주식회사 ○○ / 대표이사 ○○○ / 담당 ○○○' },

    // 2단계 피고소인
    { page: '3:피고소인', key: 'offender_name', summary: '피고소인 이름', label: '가해자 이름', type: 'text', unknown: '몰라요',
      showIf: { key: 'offender_known', in: ['이름·연락처 등을 알아요'] } },
    { page: '3:피고소인', key: 'offender_birth', summary: '피고소인 생년월일', label: '가해자 생년월일(대략적인 나이도 괜찮아요)', type: 'text', unknown: '몰라요',
      showIf: { key: 'offender_known', in: ['이름·연락처 등을 알아요'] } },
    { page: '3:피고소인', key: 'offender_address', summary: '피고소인 주소', label: '가해자 주소', type: 'text', unknown: '몰라요',
      showIf: { key: 'offender_known', in: ['이름·연락처 등을 알아요'] } },
    { page: '3:피고소인', key: 'offender_job', summary: '피고소인 직업', label: '가해자 직업·직장', type: 'text', unknown: '몰라요',
      showIf: { key: 'offender_known', in: ['이름·연락처 등을 알아요'] } },
    { page: '3:피고소인', key: 'offender_phone', summary: '피고소인 연락처', label: '가해자 연락처', type: 'text', unknown: '몰라요',
      showIf: { key: 'offender_known', in: ['이름·연락처 등을 알아요'] } },
    { page: '3:피고소인', key: 'offender_clues', summary: '특정 단서', label: '가해자에 대해 아는 단서', type: 'textarea', required: true,
      showIf: { key: 'offender_known', in: ['닉네임·계좌번호·전화번호만 알아요', '전혀 몰라요'] },
      placeholder: '계좌번호·은행 / 전화번호 / 아이디·닉네임·URL / 차량번호 / 인상착의 등 아는 대로',
      hint: '하나만 있어도 수사기관이 가해자를 찾는 데 도움이 됩니다.' },
    { page: '3:피고소인', key: 'multiple_offenders', summary: '가해자 여러 명', label: '가해자가 여러 명인가요?', type: 'choice', options: ['한 명이에요', '여러 명이에요'] },
    { page: '3:피고소인', key: 'offenders_roles', summary: '각자 한 일', label: '가해자마다 누가 무엇을 했나요?', type: 'textarea',
      showIf: { key: 'multiple_offenders', in: ['여러 명이에요'] }, placeholder: '예: 甲: 투자 권유 / 乙: 계좌로 돈을 받음' },
    { page: '3:피고소인', key: 'relationship', summary: '당사자 관계', label: '가해자와 어떤 관계인가요?', type: 'choice', required: true, options: RELATION },

    // 3단계 피해 유형별 핵심 사실
    { page: '4:피해 내용 자세히', key: 'fraud_deception', summary: '속인 말', label: '상대방이 무슨 말로 속였나요? 실제로는 어땠나요?', type: 'textarea', required: true,
      showIf: { key: 'crime_type', in: ['사기(돈·물건)'] },
      placeholder: '속인 말·약속 / 사실과 달랐던 점 / 처음부터 속였다고 보는 이유',
      hint: '"처음부터 갚을 생각이나 능력이 없었다"고 보는 사정(다른 사람에게도 빌림, 연락 두절 등)이 중요합니다.' },
    { page: '4:피해 내용 자세히', key: 'fraud_transfers', summary: '건넨 돈·물건', label: '건넨 돈·물건(날짜·금액·방법)', type: 'textarea', required: true,
      showIf: { key: 'crime_type', in: ['사기(돈·물건)'] }, placeholder: '예: 2026. 3. 2. 300만 원 계좌이체 / 2026. 4. 10. 200만 원 현금',
      hint: '한 줄에 한 번씩 적어 주세요.' },
    { page: '4:피해 내용 자세히', key: 'embezzle_detail', summary: '맡긴 것·처리', label: '무엇을 맡겼고, 상대방이 어떻게 처리했나요?', type: 'textarea', required: true,
      showIf: { key: 'crime_type', in: ['횡령·배임'] }, placeholder: '맡긴 것·맡긴 일 / 상대방의 지위 / 빼돌린 방법 / 금액' },
    { page: '4:피해 내용 자세히', key: 'assault_injury', summary: '다친 곳', label: '어디를 어떻게 맞았고 얼마나 다쳤나요?', type: 'textarea', required: true,
      showIf: { key: 'crime_type', in: ['폭행·상해'] } },
    { page: '4:피해 내용 자세히', key: 'assault_diagnosis', summary: '진단서', label: '진단서가 있나요?', type: 'choice', required: true,
      showIf: { key: 'crime_type', in: ['폭행·상해'] }, options: ['있어요', '없어요', '아직 진료 중이에요'],
      hint: '진단서가 있으면 치료 기간(예: 전치 2주)을 아래 피해 칸에 적어 주세요.' },
    { page: '4:피해 내용 자세히', key: 'threat_events', summary: '말·행동 내역', label: '어떤 말과 행동이 몇 번 있었나요?(날짜·내용·수단)', type: 'textarea', required: true,
      showIf: { key: 'crime_type', in: ['협박', '스토킹'] }, placeholder: '예: 2026. 5. 1. 문자 "…" / 2026. 5. 3. 집 앞에 찾아옴',
      hint: '한 줄에 한 번씩 적어 주세요. 횟수가 많으면 표(범죄일람표)로 정리해 드립니다.' },
    { page: '4:피해 내용 자세히', key: 'defame_where', summary: '게시 장소', label: '어디에 썼거나 말했나요?', type: 'text', required: true,
      showIf: { key: 'crime_type', in: ['명예훼손·모욕(온라인 포함)'] }, placeholder: '예: ○○ 카페 게시판(URL), 단체 대화방' },
    { page: '4:피해 내용 자세히', key: 'defame_text', summary: '표현 원문', label: '그 표현을 그대로 옮겨 주세요', type: 'textarea', required: true,
      showIf: { key: 'crime_type', in: ['명예훼손·모욕(온라인 포함)'] } },
    { page: '4:피해 내용 자세히', key: 'defame_audience', summary: '본 사람 범위', label: '그 글이나 말을 본·들은 사람은 어느 정도인가요?', type: 'choice',
      showIf: { key: 'crime_type', in: ['명예훼손·모욕(온라인 포함)'] }, options: ['누구나 볼 수 있는 곳', '여러 명이 있는 대화방·모임', '한두 명에게만'], unknown: '잘 모르겠어요' },
    { page: '4:피해 내용 자세히', key: 'defame_identifiable', summary: '본인 특정', label: '그 글이 본인을 가리킨다는 것을 다른 사람이 알 수 있나요? 어떻게요?', type: 'textarea',
      showIf: { key: 'crime_type', in: ['명예훼손·모욕(온라인 포함)'] }, placeholder: '예: 실명·사진·직장이 함께 적힘' },
    { page: '4:피해 내용 자세히', key: 'defame_truth', summary: '사실 여부', label: '적힌 내용은 사실인가요?', type: 'choice',
      showIf: { key: 'crime_type', in: ['명예훼손·모욕(온라인 포함)'] }, options: ['거짓이에요', '일부 사실이에요', '사실이에요', '욕설·비하라서 해당 없어요'] },
    { page: '4:피해 내용 자세히', key: 'other_detail', summary: '있었던 일', label: '어떤 일이 있었나요?', type: 'textarea', required: true,
      showIf: { key: 'crime_type', in: ['성범죄', '재물손괴·절도', '기타(직접 입력)'] } },

    // 4단계 범죄사실
    { page: '5:범죄사실', key: 'when', summary: '언제', label: '언제 있었던 일인가요?', type: 'text', required: true,
      placeholder: '예: 2026. 3. 2. 오후 3시경 / 모르면 "3월 중순경"', hint: '여러 번이면 한 줄에 하나씩 적어 주세요.' },
    { page: '5:범죄사실', key: 'where', summary: '어디서', label: '어디서 있었던 일인가요?', type: 'text', required: true,
      placeholder: '주소·장소, 온라인이면 사이트·앱 이름', hint: '이 장소로 고소장을 낼 경찰서를 찾아 드립니다.' },
    { page: '5:범죄사실', key: 'timeline', summary: '사건 경위', label: '사건 경위를 시간 순서대로 적어 주세요', type: 'textarea', required: true,
      placeholder: '예: 2026. 1. 처음 알게 됨 → 2026. 3. 2. 돈을 빌려 달라고 함 → …',
      hint: '직접 겪은 일과 다른 사람에게 전해 들은 일을 나눠 적어 주세요.' },
    { page: '5:범죄사실', key: 'witnesses', summary: '목격자', label: '목격자나 함께 피해를 본 사람이 있나요?', type: 'text', unknown: '없어요', placeholder: '이름·연락처' },

    // 5단계 피해
    { page: '6:피해', key: 'loss_basis', summary: '계산 근거·회수액', label: '금액 계산 근거와 돌려받은 금액', type: 'textarea',
      placeholder: '예: 3회 이체 합계 500만 원, 그중 50만 원 돌려받음' },
    { page: '6:피해', key: 'harm', summary: '신체·정신 피해', label: '몸이나 마음에 생긴 피해', type: 'textarea', placeholder: '예: 불면으로 정신건강의학과 진료 중' },
    { page: '6:피해', key: 'treated', summary: '진료 여부', label: '병원 진료나 상담을 받았나요?', type: 'choice', options: ['받았어요', '받지 않았어요'] },
    { page: '6:피해', key: 'offender_attitude', summary: '가해자 태도', label: '사건 뒤 가해자는 어떻게 했나요?', type: 'multi',
      options: ['사과·변제를 약속했어요', '부인해요', '연락이 끊겼어요', '추가로 괴롭혀요'], other: true },

    // 6단계 증거
    { page: '7:증거', key: 'evidence_kinds', summary: '증거', label: '가지고 있는 증거', type: 'multi', required: true,
      options: ['계약서·이체내역', '대화 캡처(앞뒤 맥락 포함)', '녹음(본인이 참여한 대화)', '사진·영상', '진단서', '게시물 캡처(URL·일시가 보이게)', '아직 없어요'], other: true,
      hint: '파일은 다음 증거 자료 단계에서 올려 주세요. 원본은 경찰 조사 때 가져가시면 됩니다.' },
    { page: '7:증거', key: 'evidence_source', summary: '증거 확보 방법', label: '증거는 어떻게 얻었나요?', type: 'multi', required: true,
      options: ['내 휴대폰·계정에 있던 것', '직접 촬영·녹음', '기관에서 발급', '다른 사람에게 받음'], other: true,
      hint: '다른 사람끼리의 대화 몰래 녹음, 남의 휴대폰·계정 접속, 위치추적기 부착은 처벌될 수 있어요. 해당될 수 있으면 담당자가 확인해 드립니다.' },
    { page: '7:증거', key: 'investigation_requests', summary: '수사 요청', label: '수사기관이 확보해 주었으면 하는 자료', type: 'textarea',
      placeholder: '예: ○○역 3번 출구 CCTV(3. 2. 15시경) / 가해자 계좌 명의인 / 전화번호 가입자',
      hint: '위치와 기간을 함께 적으면 좋습니다. 없으면 비워 두세요.' },

    // 7단계 관련 절차·처벌 의사
    { page: '8:관련 절차·처벌 의사', key: 'related_proceedings', summary: '관련 절차', label: '가해자와 민사소송, 합의, 내용증명 등이 있었나요?', type: 'choice', required: true, options: ['없어요', '있어요'] },
    { page: '8:관련 절차·처벌 의사', key: 'related_proceedings_detail', summary: '관련 절차 내용', label: '어떤 절차였나요?', type: 'textarea', required: true,
      showIf: { key: 'related_proceedings', in: ['있어요'] } },
    { page: '8:관련 절차·처벌 의사', key: 'counter_complaint', summary: '맞고소 가능성', label: '가해자가 본인을 고소했거나 고소할 가능성이 있나요?', type: 'choice',
      options: ['아니에요', '네'], unknown: '잘 모르겠어요' },
    { page: '8:관련 절차·처벌 의사', key: 'priority', summary: '처벌 의사', label: '처벌과 피해 회복 중 무엇이 더 중요한가요?', type: 'choice',
      options: ['엄한 처벌', '피해가 회복되면 선처할 수 있어요', '아직 모르겠어요'], hint: '서면에 그대로 쓰지 않고 진행 방향을 정하는 데 참고합니다.' },

    // 8단계 확인
    { page: '9:접수 방법·확인', key: 'filing_method', summary: '접수 방법', label: '고소장은 어떻게 접수하시겠어요?', type: 'choice', required: true, options: ['경찰서 방문', '우편'],
      hint: '고른 방법에 맞춰 접수 안내서를 드립니다.' },
    { page: '9:접수 방법·확인', key: 'ack_complaint', summary: '절차 안내 확인', label: '접수 뒤 고소인 조사에 출석해야 하고, 고소를 취소하면 같은 일로 다시 고소할 수 없으며, 불송치·불기소로 끝날 수 있다는 점을 확인했어요.',
      type: 'choice', required: true, options: OK },
  ],

  // ─────────────────── 불송치 이의신청 · 항고 · 재정신청 (C02-1 / C02-2 / C02-3) ───────────────────
  objection: [
    // 0단계 받은 통지
    { page: '1:받은 통지', key: 'notice_type', summary: '받은 통지', label: '어떤 통지를 받았나요?', type: 'choice', required: true,
      options: ['경찰의 불송치 결정 통지', '검사의 불기소처분 통지', '항고 기각 통지', '그 밖의 통지(수사중지 등)', '잘 모르겠어요'],
      hint: '불송치는 이의신청서, 불기소는 항고장, 항고 기각은 재정신청서로 씁니다. 모르겠으면 통지서 사진을 올려 주시면 확인해 드립니다.' },
    { page: '1:받은 통지', key: 'notice_received_on', summary: '통지 받은 날', label: '그 통지를 받은 날', type: 'date', required: true,
      hint: '기한이 이 날부터 계산됩니다: 이의신청 3개월, 항고 30일, 재정신청 10일. 기한이 짧으면 먼저 처리해 드립니다.' },
    { page: '1:받은 통지', key: 'role', summary: '사건에서의 지위', label: '그 사건에서 본인은 누구인가요?', type: 'choice', required: true,
      options: ['고소인', '피해자(고소는 하지 않음)', '고발인', '피의자'],
      hint: '고발인·피의자라면 신청할 수 있는지 담당자가 확인해 드립니다.' },
    { page: '1:받은 통지', key: 'reasons_doc', summary: '결정 이유서', label: '결정 이유가 적힌 서류를 받았나요?', type: 'choice', required: true, options: ['받았어요', '못 받았어요'],
      hint: '못 받았어도 괜찮습니다. 받는 방법(불기소 이유 설명 청구 등)을 안내해 드리고 함께 진행합니다.' },
    { page: '1:받은 통지', key: 'already_appealed', summary: '이미 불복', label: '같은 결정에 대해 이미 이의신청·항고·재정신청을 했나요?', type: 'choice', required: true, options: ['아니에요', '했어요'] },
    { page: '1:받은 통지', key: 'already_appealed_result', summary: '이전 불복 결과', label: '언제 무엇을 했고 결과는 어땠나요?', type: 'text', required: true,
      showIf: { key: 'already_appealed', in: ['했어요'] } },
    { page: '1:받은 통지', key: 'settled_or_withdrawn', summary: '합의·취소 이력', label: '피의자와 합의했거나 고소를 취소한 적이 있나요?', type: 'choice', required: true, options: ['아니에요', '네'] },

    // 1단계 신청인
    { page: '2:신청인', key: 'applicant_name', summary: '신청인 이름', label: '신청인 이름', type: 'text', required: true },
    { page: '2:신청인', key: 'applicant_birth', summary: '신청인 생년월일', label: '생년월일', type: 'date', required: true },
    { page: '2:신청인', key: 'applicant_address', summary: '신청인 주소', label: '주소', type: 'text', required: true },
    { page: '2:신청인', key: 'applicant_phone', summary: '신청인 연락처', label: '연락처', type: 'text', required: true },
    { page: '2:신청인', key: 'applicant_email', summary: '이메일', label: '이메일', type: 'text' },
    { page: '2:신청인', key: 'contact_changed', summary: '연락처 변경', label: '고소할 때와 주소·연락처가 달라졌나요?', type: 'choice', options: ['아니에요', '달라졌어요'],
      hint: '달라졌다면 위에 새 주소·연락처를 적어 주시면 됩니다.' },

    // 2단계 원래 사건
    { page: '3:원래 사건', key: 'case_number', summary: '사건번호', label: '사건번호', type: 'text', required: true, unknown: '통지서 사진으로 확인해 주세요', placeholder: '통지서에 적힌 번호' },
    { page: '3:원래 사건', key: 'agency', summary: '처리 기관', label: '처리한 기관과 담당', type: 'text', required: true, placeholder: '예: ○○경찰서 수사과 / ○○지방공소청 ○○○ 검사' },
    { page: '3:원래 사건', key: 'suspect_name', summary: '피의자', label: '피의자 이름', type: 'text', required: true, unknown: '성명불상' },
    { page: '3:원래 사건', key: 'charge', summary: '죄명', label: '죄명', type: 'text', required: true, placeholder: '예: 사기' },
    { page: '3:원래 사건', key: 'complained_on', summary: '고소한 날', label: '고소한 날', type: 'date', unknown: '기억나지 않아요' },
    { page: '3:원래 사건', key: 'complaint_summary', summary: '고소 내용', label: '고소한 내용을 간단히 적어 주세요', type: 'textarea', required: true,
      hint: '처음 낸 고소장이 있으면 증거 자료 단계에서 올려 주세요. 여기에는 요지만 적어도 됩니다.' },
    { page: '3:원래 사건', key: 'investigation_progress', summary: '수사 경과', label: '고소 뒤 수사는 어떻게 진행됐나요?(아는 범위에서)', type: 'textarea',
      placeholder: '예: 고소인 조사 1회, 카톡 캡처 제출, 피의자 조사 여부는 모름' },

    // 3단계 결정 이유
    { page: '4:결정 이유', key: 'decision_kind', summary: '결정 종류', label: '결정의 종류', type: 'choice', required: true,
      options: ['혐의없음(증거 부족)', '혐의없음(범죄가 되지 않음)', '죄가 안 됨', '공소권 없음', '각하', '기소유예'], unknown: '잘 모르겠어요',
      hint: '통지서의 "주문" 또는 "결정" 칸에 적혀 있습니다.' },
    { page: '4:결정 이유', key: 'decision_reason', summary: '결정 이유 요지', label: '결정 이유의 요지', type: 'textarea', required: true, unknown: '이유서를 올릴게요',
      hint: '이유서를 올려 주시면 요약해 드립니다. 직접 적는다면 적힌 문장을 그대로 옮겨 주세요.' },

    // 4단계 다투는 점
    { page: '5:다투는 점', key: 'fact_errors', summary: '사실과 다른 부분', label: '결정 이유 중 사실과 다른 부분', type: 'textarea', required: true,
      placeholder: '예: 결정서에는 "돈을 갚으려 했다"고 되어 있으나 실제로는 3개월간 연락이 없었습니다. 증거: 문자 캡처' },
    { page: '5:다투는 점', key: 'insufficient_investigation', summary: '부족한 수사', label: '수사가 부족했다고 보는 부분', type: 'multi', required: true,
      options: ['참고인을 조사하지 않음', '낸 증거를 검토하지 않음', '계좌·통신·CCTV를 확인하지 않음', '대질조사를 하지 않음', '피의자 말만 받아들임', '잘 모르겠어요'], other: true },
    { page: '5:다투는 점', key: 'legal_errors', summary: '법 적용 문제', label: '법 적용이 잘못되었다고 보는 점', type: 'textarea', unknown: '잘 모르겠어요(담당자가 검토해 주세요)' },
    { page: '5:다투는 점', key: 'memo', summary: '하고 싶은 말', label: '그 밖에 하고 싶은 말', type: 'textarea', hint: '자유롭게 적어 주세요. 정리해서 서면에 반영합니다.' },

    // 5단계 새 증거·수사 요청
    { page: '6:새 증거·수사 요청', key: 'new_evidence', summary: '새 증거', label: '결정 뒤 새로 확보한 증거가 있나요?', type: 'choice', required: true, options: ['없어요', '있어요'],
      hint: '같은 주장만 되풀이하면 결과가 바뀌기 어려워요. 새 증거가 있으면 큰 도움이 됩니다.' },
    { page: '6:새 증거·수사 요청', key: 'new_evidence_detail', summary: '새 증거 내용', label: '어떤 증거인가요?', type: 'textarea', required: true,
      showIf: { key: 'new_evidence', in: ['있어요'] }, hint: '파일은 증거 자료 단계에서 올려 주세요.' },
    { page: '6:새 증거·수사 요청', key: 'further_requests', summary: '추가 수사 요청', label: '추가로 요청할 수사', type: 'textarea',
      placeholder: '조사할 사람(이름·연락처·알고 있는 내용) / 확보할 자료(위치·기간)' },
    { page: '6:새 증거·수사 요청', key: 'appeal_arguments', summary: '항고 때 주장', label: '항고 때 주장한 내용과 항고 기각 이유', type: 'textarea', required: true,
      showIf: { key: 'notice_type', in: ['항고 기각 통지'] },
      hint: '항고장과 항고 기각 통지를 증거 자료 단계에서 올려 주시면 함께 정리합니다.' },

    // 6단계 서류
    { page: '7:서류', key: 'docs_ready', summary: '준비된 서류', label: '가지고 있는 서류', type: 'multi', required: true,
      options: ['받은 통지서', '결정 이유가 적힌 서류', '처음 낸 고소장과 증거 목록', '새 증거', '아직 없어요'],
      hint: '파일은 다음 증거 자료 단계에서 올려 주세요.' },

    // 7단계 확인
    { page: '8:접수 방법·확인', key: 'filing_method', summary: '제출 방법', label: '어떻게 제출하시겠어요?', type: 'choice', required: true, options: ['방문', '우편'],
      hint: '우편은 기한 안에 도착해야 합니다. 제출처를 함께 안내해 드립니다.' },
    { page: '8:접수 방법·확인', key: 'ack_objection', summary: '절차 안내 확인', label: '기한을 넘기면 원칙적으로 다툴 수 없고, 신청이 받아들여지지 않을 수 있으며(재정신청 기각 시 비용 부담 결정 가능), 재정신청은 취소하면 다시 할 수 없다는 점을 확인했어요.',
      type: 'choice', required: true, options: OK },
  ],

  // ─────────────────────────────── 엄벌탄원서 (C03-1) ───────────────────────────────
  petition: [
    // 0단계 사전 확인
    { page: '1:먼저 확인할 것', key: 'stage', summary: '사건 단계', label: '사건이 지금 어느 단계인가요?', type: 'choice', required: true,
      options: ['경찰 수사 중', '검사 단계', '1심 재판 중', '항소심 재판 중', '판결이 선고됨'], unknown: '잘 모르겠어요',
      hint: '단계에 따라 탄원서를 낼 곳이 달라집니다. 모르겠으면 확인 방법을 안내해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'case_number', summary: '사건번호', label: '사건번호', type: 'text', required: true, unknown: '몰라요', placeholder: '예: 2026고단0000',
      hint: '사건번호가 있어야 탄원서가 해당 사건 기록에 들어갑니다. 몰라도 확인 방법을 알려 드려요.' },
    { page: '1:먼저 확인할 것', key: 'next_hearing_on', summary: '다음 재판(선고)일', label: '다음 재판 날짜(선고일)', type: 'date', required: true, unknown: '정해지지 않았거나 몰라요',
      hint: '선고 전에 도착해야 해서, 날짜가 가까우면 먼저 처리해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'petitioner_type', summary: '탄원인', label: '탄원서를 내는 사람은 누구인가요?', type: 'choice', required: true,
      options: ['피해자 본인', '피해자의 가족', '지인·동료', '여러 명이 함께'], hint: '여러 명이 함께 낸다면 연명부 양식을 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'settlement_history', summary: '합의·처벌불원 이력', label: '가해자와 합의했거나 처벌을 원하지 않는다는 서류를 써 준 적이 있나요?', type: 'choice', required: true,
      options: ['아니에요', '합의가 진행 중이에요', '네'], hint: '탄원 내용과 어긋날 수 있어서 담당자가 먼저 확인해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'ack_disclosure', summary: '열람 안내 확인', label: '탄원서는 가해자 측이 볼 수 있으므로 새 주소·직장 등 알리고 싶지 않은 정보는 적지 않습니다.',
      type: 'choice', required: true, options: OK },

    // 1단계 탄원인
    { page: '2:탄원인', key: 'petitioner_name', summary: '탄원인 이름', label: '탄원인 이름', type: 'text', required: true },
    { page: '2:탄원인', key: 'petitioner_birth', summary: '탄원인 생년월일', label: '생년월일', type: 'date', required: true },
    { page: '2:탄원인', key: 'petitioner_phone', summary: '탄원인 연락처', label: '연락처', type: 'text', required: true },
    { page: '2:탄원인', key: 'petitioner_address', summary: '탄원인 주소', label: '주소', type: 'text', unknown: '적지 않을게요', hint: '가해자 측이 볼 수 있으니 적지 않아도 됩니다.' },
    { page: '2:탄원인', key: 'relation_to_victim', summary: '피해자와의 관계', label: '피해자와 어떤 관계인가요?', type: 'text', required: true,
      showIf: { key: 'petitioner_type', in: ['피해자의 가족', '지인·동료', '여러 명이 함께'] }, placeholder: '예: 피해자의 어머니' },

    // 2단계 사건 정보
    { page: '3:사건 정보', key: 'agency', summary: '담당 기관', label: '담당 기관(수사관서, 법원·재판부)', type: 'text', required: true, unknown: '몰라요',
      placeholder: '예: ○○지방법원 형사○단독 / ○○경찰서 여성청소년과' },
    { page: '3:사건 정보', key: 'offender_name', summary: '가해자 이름', label: '가해자(피의자·피고인) 이름', type: 'text', required: true },
    { page: '3:사건 정보', key: 'charge', summary: '죄명', label: '죄명', type: 'text', required: true, unknown: '몰라요', placeholder: '예: 상해' },
    { page: '3:사건 정보', key: 'relationship', summary: '가해자와의 관계', label: '가해자와 어떤 관계인가요?', type: 'choice', required: true,
      options: ['모르는 사람', '지인', '직장', '가족·연인(전·현)'], other: true },

    // 3단계 피해 사실
    { page: '4:피해 사실', key: 'damage_facts', summary: '피해 사실', label: '언제, 어디서, 어떤 피해를 입었나요?', type: 'textarea', required: true,
      hint: '요지만 적어 주세요. 고소장·공소장 내용과 어긋나지 않게 정리해 드립니다.' },
    { page: '4:피해 사실', key: 'statement_diff', summary: '진술과 다른 점', label: '수사나 재판에서 이미 말한 내용과 다른 점이 있나요?', type: 'choice', required: true, options: ['없어요', '있어요'] },
    { page: '4:피해 사실', key: 'statement_diff_detail', summary: '다른 점 내용', label: '어떤 점이 다른가요?', type: 'textarea', required: true, showIf: { key: 'statement_diff', in: ['있어요'] } },

    // 4단계 피해 이후의 고통과 변화
    { page: '5:피해 이후의 고통과 변화', key: 'physical_harm', summary: '몸의 피해', label: '몸에 남은 피해와 치료(기간·후유증)', type: 'textarea' },
    { page: '5:피해 이후의 고통과 변화', key: 'mental_harm', summary: '정신적 고통', label: '마음의 고통(불면, 불안, 사람을 피하게 됨 등)', type: 'textarea', required: true },
    { page: '5:피해 이후의 고통과 변화', key: 'mental_treated', summary: '진료 여부', label: '병원 진료나 상담을 받았나요?', type: 'choice', options: ['받고 있어요', '받았어요', '받지 않았어요'] },
    { page: '5:피해 이후의 고통과 변화', key: 'life_changes', summary: '생활의 변화', label: '일상, 직장, 학업, 가족에게 생긴 변화', type: 'textarea', required: true, placeholder: '예: 휴직, 퇴사, 이사, 경제적 손실' },
    { page: '5:피해 이후의 고통과 변화', key: 'money_loss', summary: '금전 피해', label: '금전 피해 금액', type: 'money', unknown: '금전 피해는 없어요' },
    { page: '5:피해 이후의 고통과 변화', key: 'money_recovered', summary: '돌려받은 금액', label: '돌려받은 금액', type: 'money', unknown: '돌려받지 못했어요(또는 해당 없음)' },

    // 5단계 가해자의 태도
    { page: '6:가해자의 태도', key: 'offender_conduct', summary: '가해자 태도', label: '사건 뒤 가해자는 어떻게 했나요?', type: 'multi', required: true,
      options: ['사과 없음', '범행 부인·책임 떠넘김', '피해자 탓', '연락·접근·협박', '주변에 소문', '형식적인 사과·합의 종용', '진지한 사과'] },
    { page: '6:가해자의 태도', key: 'conduct_events', summary: '구체적인 일', label: '구체적으로 있었던 일(날짜·내용)', type: 'textarea', placeholder: '예: 2026. 6. 3. 합의하자며 직장에 찾아옴' },
    { page: '6:가해자의 태도', key: 'restitution', summary: '피해 회복', label: '피해 회복(변제·공탁)이 있었나요?', type: 'choice', required: true, options: ['없어요', '일부 있었어요', '공탁했어요'] },
    { page: '6:가해자의 태도', key: 'refuse_deposit', summary: '공탁금 수령 거부', label: '공탁금을 받을 뜻이 없다는 의견을 탄원서에 적을까요?', type: 'choice', required: true,
      showIf: { key: 'restitution', in: ['공탁했어요'] }, options: ['네, 적어 주세요', '아니요, 적지 않을게요'] },

    // 6단계 바라는 점
    { page: '7:바라는 점', key: 'wishes', summary: '바라는 점', label: '수사기관이나 법원에 바라는 것', type: 'multi', required: true, options: ['엄한 처벌', '접근 금지 등 보호', '피해 회복'] },
    { page: '7:바라는 점', key: 'retaliation_fear', summary: '보복 우려', label: '다시 피해를 입거나 보복당할까 봐 걱정되는 점', type: 'textarea' },
    { page: '7:바라는 점', key: 'memo', summary: '전하고 싶은 말', label: '꼭 전하고 싶은 말', type: 'textarea',
      hint: '자유롭게 적어 주세요. 욕설·비방, 확인되지 않은 내용은 오히려 불리할 수 있어 정리 과정에서 뺍니다.' },

    // 7단계 자료
    { page: '8:자료', key: 'attachments', summary: '첨부 자료', label: '함께 낼 자료', type: 'multi',
      options: ['진단서·진료기록·상담 확인서', '사건 뒤 추가 피해 자료(메시지, 게시글 등)', '없어요'],
      hint: '파일은 증거 자료 단계에서 올려 주세요. 제출할 때 신분증 사본을 함께 내도록 안내해 드립니다.' },

    // 8단계 확인
    { page: '9:접수 방법·확인', key: 'filing_method', summary: '제출 방법', label: '어떻게 제출하시겠어요?', type: 'choice', required: true, options: ['방문', '우편'] },
    { page: '9:접수 방법·확인', key: 'ack_petition', summary: '안내 확인', label: '탄원서는 원하는 결과를 보장하지 않고, 적은 내용은 사실이며(거짓·비방 내용의 책임은 작성자에게 있음), 가해자 측이 볼 수 있다는 점을 확인했어요.',
      type: 'choice', required: true, options: OK },
  ],

  // ─────────────────────────────── 배상명령신청 (C04-1) ───────────────────────────────
  restitution: [
    // 0단계 사전 확인
    { page: '1:먼저 확인할 것', key: 'trial_stage', summary: '재판 단계', label: '가해자가 형사재판을 받고 있나요?', type: 'choice', required: true,
      options: ['1심 재판 중', '항소심 재판 중', '수사 중(아직 재판 전)', '판결이 선고됨'], unknown: '잘 모르겠어요',
      hint: '배상명령은 형사재판 중에만 신청할 수 있어요. 재판 전이면 기소될 때까지 기다리고, 선고 뒤라면 민사 절차를 안내해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'next_hearing_on', summary: '다음 재판일', label: '다음 재판 날짜', type: 'date', required: true, unknown: '몰라요',
      hint: '재판 변론이 끝나기 전까지 신청해야 해서, 날짜가 가까우면 먼저 처리해 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'argument_closed', summary: '변론 종결', label: '변론이 끝나고 선고만 남았나요?', type: 'choice', required: true, options: ['아니에요', '네, 선고만 남았어요'], unknown: '잘 모르겠어요' },
    { page: '1:먼저 확인할 것', key: 'crime_type', summary: '범죄 유형', label: '어떤 범죄의 피해자인가요?', type: 'choice', required: true,
      options: ['사기·공갈', '횡령·배임', '절도·강도', '상해·폭행치상', '과실치상', '재물손괴', '성범죄', '그 밖의 범죄'],
      hint: '법에 정해진 범죄만 신청할 수 있어요. 그 밖의 범죄는 가해자와 합의한 금액이 있을 때 가능합니다.' },
    { page: '1:먼저 확인할 것', key: 'agreed_amount', summary: '합의된 금액', label: '가해자와 합의한 배상 금액이 있나요?', type: 'choice', required: true,
      showIf: { key: 'crime_type', in: ['그 밖의 범죄'] }, options: ['있어요', '없어요'] },
    { page: '1:먼저 확인할 것', key: 'named_victim', summary: '공소장 피해자', label: '공소장에 본인이 피해자로 적혀 있나요?', type: 'choice', required: true,
      options: ['네', '피해자의 상속인이에요'], unknown: '아니거나 모르겠어요', hint: '모르면 확인하는 방법을 알려 드립니다.' },
    { page: '1:먼저 확인할 것', key: 'civil_case', summary: '민사 절차', label: '같은 피해로 민사소송·지급명령을 냈거나 판결을 받았나요?', type: 'choice', required: true,
      options: ['아니에요', '진행 중이에요', '판결·공정증서가 있어요'], hint: '같은 피해로 민사소송이 진행 중이면 신청할 수 없어 담당자가 확인합니다.' },
    { page: '1:먼저 확인할 것', key: 'recovered', summary: '변제·합의·공탁', label: '가해자에게서 돌려받은 돈, 합의, 공탁이 있나요?', type: 'choice', required: true,
      options: ['없어요', '일부 돌려받았어요', '합의했어요', '공탁됐어요'] },
    { page: '1:먼저 확인할 것', key: 'recovered_detail', summary: '받은 금액·합의 내용', label: '받은 금액이나 합의 내용', type: 'text', required: true,
      showIf: { key: 'recovered', in: ['일부 돌려받았어요', '합의했어요', '공탁됐어요'] }, placeholder: '예: 2026. 9. 1. 100만 원 / 합의서에 "추가 청구 안 함" 조항 있음',
      hint: '받은 금액은 빼고 계산합니다. 합의하면서 청구를 포기했다면 신청이 어려울 수 있어요.' },

    // 1단계 신청인
    { page: '2:신청인', key: 'applicant_name', summary: '신청인 이름', label: '신청인 이름', type: 'text', required: true },
    { page: '2:신청인', key: 'applicant_birth', summary: '신청인 생년월일', label: '생년월일', type: 'date', required: true },
    { page: '2:신청인', key: 'applicant_address', summary: '신청인 주소', label: '주소', type: 'text', required: true },
    { page: '2:신청인', key: 'applicant_phone', summary: '신청인 연락처', label: '연락처', type: 'text', required: true },
    { page: '2:신청인', key: 'family_proxy', summary: '가족 대리', label: '가족이 대신 신청하나요?', type: 'choice', options: ['아니에요', '네(배우자·부모·자녀·형제자매)'],
      hint: '가족이 대신 하려면 법원 허가가 필요해 담당자가 확인합니다.' },

    // 2단계 형사사건
    { page: '3:형사사건', key: 'court', summary: '법원·재판부', label: '재판 중인 법원과 재판부', type: 'text', required: true, unknown: '몰라요', placeholder: '예: ○○지방법원 형사○단독' },
    { page: '3:형사사건', key: 'case_number', summary: '사건번호', label: '형사사건 번호와 사건명', type: 'text', required: true, unknown: '몰라요', placeholder: '예: 2026고단0000 사기',
      hint: '재판 통지서나 대법원 사건검색 화면을 올려 주셔도 됩니다.' },
    { page: '3:형사사건', key: 'investigation_number', summary: '수사 사건번호', label: '수사기관 사건번호', type: 'text', unknown: '몰라요',
      showIf: { key: 'case_number', in: ['몰라요'] }, hint: '이 번호로 법원 사건번호를 찾는 방법을 안내해 드립니다.' },

    // 3단계 피고인
    { page: '4:피고인', key: 'defendant_name', summary: '피고인 이름', label: '피고인 이름', type: 'text', required: true },
    { page: '4:피고인', key: 'defendant_address', summary: '피고인 주소', label: '피고인 주소(아는 범위)', type: 'text', unknown: '몰라요' },
    { page: '4:피고인', key: 'multiple_defendants', summary: '피고인 여러 명', label: '피고인이 여러 명인가요?', type: 'choice', options: ['한 명이에요', '여러 명이에요'] },
    { page: '4:피고인', key: 'defendants_claimed', summary: '청구 대상', label: '누구누구에게 청구하나요?', type: 'text', required: true,
      showIf: { key: 'multiple_defendants', in: ['여러 명이에요'] }, hint: '청구하는 피고인 수만큼 신청서 부본이 필요합니다.' },

    // 4단계 피해 내용
    { page: '5:피해 내용', key: 'damage_facts', summary: '피해 사실', label: '피해 사실(공소장 중 본인 부분)', type: 'textarea', required: true,
      hint: '일시·방법·피해를 적어 주세요. 공소장 사본이 있으면 증거 자료 단계에서 올려 주세요.' },
    { page: '5:피해 내용', key: 'damage_kinds', summary: '피해 종류', label: '어떤 피해를 청구하나요?', type: 'multi', required: true,
      options: ['직접적인 재산 피해(빼앗긴 돈, 부서진 물건)', '치료비', '위자료'] },
    { page: '5:피해 내용', key: 'property_items', summary: '재산 피해 내역', label: '재산 피해 내역(날짜·금액·내용)', type: 'textarea', required: true,
      showIf: { key: 'damage_kinds', in: ['직접적인 재산 피해(빼앗긴 돈, 부서진 물건)'] }, placeholder: '예: 2026. 3. 2. 300만 원 이체 / 2026. 3. 9. 200만 원 이체',
      hint: '한 줄에 하나씩 적어 주세요. 합계를 계산해 드립니다.' },
    { page: '5:피해 내용', key: 'property_total', summary: '재산 피해 합계', label: '재산 피해 합계', type: 'money', required: true,
      showIf: { key: 'damage_kinds', in: ['직접적인 재산 피해(빼앗긴 돈, 부서진 물건)'] } },
    { page: '5:피해 내용', key: 'medical_cost', summary: '치료비', label: '쓴 치료비', type: 'money', required: true,
      showIf: { key: 'damage_kinds', in: ['치료비'] }, hint: '영수증 합계를 적어 주세요.' },
    { page: '5:피해 내용', key: 'solatium', summary: '위자료', label: '바라는 위자료 금액', type: 'money', required: true,
      showIf: { key: 'damage_kinds', in: ['위자료'] }, hint: '위자료는 금액을 두고 다툼이 생기기 쉬워 받아들여지지 않을 수 있습니다.' },
    { page: '5:피해 내용', key: 'solatium_reason', summary: '위자료 이유', label: '위자료를 청구하는 이유', type: 'textarea', showIf: { key: 'damage_kinds', in: ['위자료'] } },

    // 5단계 청구 금액
    { page: '6:청구 금액', key: 'claim_amount', summary: '청구 금액', label: '청구할 금액(피해 합계 − 돌려받은 금액)', type: 'money', required: true,
      hint: '공소장에 적힌 피해 금액보다 많으면 각하될 수 있어, 담당자가 함께 맞춰 봅니다.' },
    { page: '6:청구 금액', key: 'delay_interest', summary: '지연이자', label: '지연이자도 청구하나요?', type: 'choice', options: ['아니요, 원금만', '네'],
      hint: '이자는 범위가 명백하지 않다는 이유로 각하될 수 있어 담당자가 검토합니다.' },

    // 6단계 증거
    { page: '7:증거', key: 'evidence_kinds', summary: '증거', label: '가지고 있는 자료', type: 'multi', required: true,
      options: ['이체내역·영수증·견적서', '치료비 영수증·진단서', '공소장 사본 등 사건 자료', '합의서·변제받은 자료', '아직 없어요'],
      hint: '파일은 다음 증거 자료 단계에서 올려 주세요. 피해 금액을 증명하는 자료가 가장 중요합니다.' },

    // 7단계 확인
    { page: '8:접수 방법·확인', key: 'filing_method', summary: '제출 방법', label: '어떻게 제출하시겠어요?', type: 'choice', required: true, options: ['법원 방문', '우편'],
      hint: '신청서와 피고인 수만큼의 부본을 함께 냅니다. 인지는 붙이지 않습니다.' },
    { page: '8:접수 방법·확인', key: 'ack_restitution', summary: '안내 확인', label: '유죄 판결이 선고될 때만 배상명령이 내려지고, 각하되면 불복할 수 없어 민사소송으로 청구해야 하며, 확정되면 인정된 금액 범위에서는 다시 청구할 수 없고, 강제집행은 별도 절차라는 점을 확인했어요.',
      type: 'choice', required: true, options: OK },
  ],
};

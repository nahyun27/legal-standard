/**
 * 운영 주체 정보. 변협 광고규정상 모든 광고물에 법무법인 명칭 병기·광고책임변호사 표시가 필요하므로
 * (사업기획서 X-3, XI) 헤더·푸터·상품 페이지가 전부 여기 값을 쓴다.
 * 값이 null 인 항목은 화면에 나오지 않는다(통신판매업 신고 전·대표번호 개통 전).
 * 주사무소: 2026-12 이전한 한강대로 416(서울스퀘어) 21층.
 * 전화: 법인 대표번호를 고객 창구로 쓴다(약관 제19조·환불 규정·방침 13. — 번호를 바꾸면 src/data/legal/* 도 함께).
 * 통신판매업: 신고증을 받으면 mailOrderNo·mailOrderAgency 를 넣는다 — 하단에 번호와 공정위 사업자정보 확인 링크가 나온다.
 */
export const FIRM = {
  brand: '모두의 변호사',
  brandEn: 'MODU LAWYER',
  name: '법무법인(유한) 에스제이파트너스',
  representative: '대표변호사 옥준원',
  adResponsibleLawyer: '광고책임변호사 윤승진',
  // 방안 A(인증 후)에서만 노출 — 변협 광고규정 §6 검토변호사 성명 표시
  aiReviewLawyer: '○○○ 변호사',
  aiSystemRegNo: '등록번호 기재란',
  address: '서울특별시 중구 한강대로 416, 21층 (서울스퀘어)',
  bizNo: '397-86-02911',
  mailOrderNo: null as string | null,
  mailOrderAgency: null as string | null, // 신고기관(예: 서울특별시 중구청)
  tel: '02-598-1645' as string | null,
  // 호스팅서비스 제공자(전자상거래법 시행령 제11조의4)
  hosting: 'Amazon Web Services',
  email: 'admin@modulawyer.co.kr',
  hours: '평일 09:00–18:00 (온라인 접수는 상시)',
  // 개인정보 보호책임자(개인정보보호법 제31조)
  privacyOfficer: '개인정보 보호책임자 윤승진 (담당변호사)',
} as const;

export const TAGLINE = '수임료를 먼저 보여드리는 법률서비스';

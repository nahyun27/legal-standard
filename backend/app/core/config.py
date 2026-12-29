from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_JWT_SECRETS = {"", "please-change-me", "change-me-in-production"}


class Settings(BaseSettings):
    PROJECT_NAME: str = "Modu Lawyer API"
    API_V1_PREFIX: str = "/api/v1"
    ENV: Literal["local", "test", "production"] = "local"

    DATABASE_URL: str = "postgresql+psycopg2://legal:legal1234@localhost:5434/legal_standard"

    JWT_SECRET_KEY: str = Field(default="please-change-me")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 14

    # https 서비스면 반드시 True. http(로컬)에서 True 면 브라우저가 쿠키를 버린다.
    COOKIE_SECURE: bool = False
    CORS_ORIGINS: list[str] = ["http://localhost:3000"]

    # 브라우저는 프론트와 같은 주소의 /api/v1 로 백엔드를 부른다(next.config rewrites, 운영은 Nginx).
    # FRONTEND_BASE_URL: 로그인 후 되돌아갈 주소의 앞부분. 비우면 상대 경로로 돌려보내 접속한 주소(localhost·LAN IP·도메인) 그대로 간다.
    # BACKEND_BASE_URL: 소셜 로그인 콜백 주소의 앞부분 = 브라우저가 /api/v1 에 접근하는 공개 주소(카카오·네이버 콘솔에 등록하는 값).
    FRONTEND_BASE_URL: str = ""
    BACKEND_BASE_URL: str = "http://localhost:3000"

    KAKAO_CLIENT_ID: str | None = None
    KAKAO_CLIENT_SECRET: str | None = None
    NAVER_CLIENT_ID: str | None = None
    NAVER_CLIENT_SECRET: str | None = None

    DEV_LOGIN_ENABLED: bool = False

    # 토스페이먼츠. 시크릿 키가 비어 있으면 시뮬레이션 모드(결제창 없이 바로 결제완료 처리).
    # 시뮬레이션 여부는 오직 이 서버 설정으로만 정한다 — 클라이언트가 보내는 값으로 정하면 결제 우회 구멍이 된다(KCPEC 2026-09 교훈).
    TOSS_SECRET_KEY: str | None = None
    TOSS_CLIENT_KEY: str | None = None
    TOSS_API_BASE: str = "https://api.tosspayments.com"

    # 사건 파일(증거·서면) 저장 위치. 공개 static 경로에 두지 않고, 다운로드는 항상 권한 확인 API 를 거친다.
    STORAGE_DIR: str = "storage"
    MAX_UPLOAD_MB: int = 20

    # 실비 계산 단가 — 오픈 전 법원 송달료 고시·우체국 요금으로 반드시 확인할 것(바뀌면 여기만 고친다).
    COURT_SERVICE_UNIT_KRW: int = 5_640  # 송달료 1회분(전자소송 포털 기준, 2026-12)
    CERTIFIED_LETTER_POSTAGE_KRW: int = 5_000

    # 운영 규칙
    MAX_OPEN_CASES_PER_LAWYER: int = 40   # 기획서 IX "변호사 1인당 처리 한도" — 재무모델 월 180건 처리능력 기준의 진행 건수 상한
    PENDING_REMIND_HOURS: int = 24        # 결제 대기 사건에 한 번 안내를 보내는 시점
    PENDING_EXPIRE_DAYS: int = 7          # 이 기간이 지난 결제 대기 사건은 자동 취소
    PUBLIC_METRICS_MIN_CASES: int = 30    # 실측 지표는 이 건수 이상 쌓였을 때만 공개(소수 표본으로 과장되지 않게)
    # 결제 전 동의(청약철회 제한·수임 조건) 문안 버전. 문안을 바꾸면 올려서 누가 어느 버전에 동의했는지 남긴다.
    CONSENT_VERSION: str = "2026-12-22"
    # 전자 수임약정 문안 버전(app/core/retainer.py). 문안을 바꾸면 올린다 — 서명 기록에 버전과 본문 해시가 남는다.
    RETAINER_VERSION: str = "2026-12-23.3"
    # 분야별 사건위임계약서(K01·K02·K03·K13)의 빈칸 중 사건 정보로 채울 수 없는 값 — 법무법인 확정 필요
    APPEARANCE_PAY_DAYS_BEFORE: int = 3  # 출석 요금을 기일·조사일 며칠 전까지 내야 하는지({{출석요금_납부기한}})
    SUSPECT_INTERVIEW_INCLUDED: int = 1  # 피의사건 '수사단계 출석 변호'에 포함된 피의자신문 참여 횟수({{신문참여_횟수}})
    RETAINER_SPECIAL_TERMS: str = "없음."  # {{특약사항}}
    FIRM_NAME: str = "법무법인(유한) 에스제이파트너스"
    # 서면 초안의 소송대리인 표시(변호사 기본양식에 적힌 그대로). 비어 있는 항목은 초안에 쓰지 않는다
    FIRM_ADDRESS: str = "서울 중구 한강대로 416, 21층(남대문로5가, 서울스퀘어)"
    FIRM_TEL: str = "02-598-1645"
    FIRM_FAX: str = "02-586-7717"

    # 관리자 2단계 인증(TOTP). 운영 환경에서는 이 값과 무관하게 항상 켜진다.
    ADMIN_MFA_REQUIRED: bool = False
    ADMIN_MFA_HOURS: int = 12

    # 알림 — 비어 있는 채널은 건너뛰고 기록만 남긴다
    # 메일: SES_REGION 이 있으면 AWS SES(서버의 IAM 역할로 보냄 — 비밀번호 없음), 없고 SMTP_HOST 가 있으면 SMTP.
    SES_REGION: str | None = None
    MAIL_FROM: str | None = None           # 예) 모두의 변호사 <no-reply@modulawyer.co.kr>
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM: str | None = None
    SOLAPI_API_KEY: str | None = None      # SMS(솔라피). 알림톡은 템플릿 심사 후 같은 업체로 전환
    SOLAPI_API_SECRET: str | None = None
    SMS_SENDER: str | None = None          # 사전 등록된 발신번호

    # 국가법령정보센터 Open API 인증값(OC). 없으면 인용 확인은 "확인 불가"로 표시
    LAW_API_OC: str | None = None

    # AI 서면 초안 — 비어 있으면 꺼짐(직원 화면에 "아직 설정되지 않았습니다"로 표시).
    # bedrock: 법인 AWS 계정의 Bedrock 을 서버 IAM 역할로 부른다(키 없음 — SES 와 같은 방식). fake: 개발·테스트용 고정 문장.
    # 사건 정보는 학습에 쓰이지 않는 경로로만 보낸다(기획서 X-4). AI 이용은 정액 라이선스 원칙(변호사법 §34).
    LLM_PROVIDER: Literal["", "bedrock", "fake"] = ""
    BEDROCK_REGION: str = "us-east-1"  # AI 처리는 미국 리전만(us. inference profile) — 개인정보처리방침 7. "이전되는 국가: 미국"과 같아야 한다
    # 모델 ID(또는 inference profile ID)는 법인 AWS 콘솔 Bedrock(미국 리전)에서 확인해서 넣는다(기본값 없음). 운영값은 deploy/server-deploy.sh.
    # 리전 간 inference profile 이면 요청이 국외에서 처리될 수 있다 — 개인정보처리방침 국외 이전 기재 여부를 함께 정할 것.
    BEDROCK_MODEL_ID: str = ""
    # 생각(thinking)을 켜면 그 토큰도 이 한도에 들어간다. 실제 쓴 만큼만 과금된다.
    LLM_MAX_TOKENS: int = 32000
    # 한 번 생성에 넣는 예시 서면 수와 글자 수 상한(입력 비용·지연 통제)
    # 6건·6만 자 ≈ 입력 6~9만 토큰. 사건과 비슷한 것부터 고른다(drafting/retrieve.py)
    DRAFT_MAX_EXEMPLARS: int = 6
    DRAFT_EXEMPLAR_CHAR_BUDGET: int = 60_000

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=True, extra="ignore")

    @model_validator(mode="after")
    def _guard_production(self) -> "Settings":
        # KCPEC 에서는 기본 시크릿을 경고만 했는데, 그대로 배포되면 누구나 로그인 토큰을 위조할 수 있다 —
        # 여기서는 운영 환경이면 기동 자체를 막는다.
        if self.ENV == "production":
            if self.JWT_SECRET_KEY in INSECURE_JWT_SECRETS or len(self.JWT_SECRET_KEY) < 32:
                raise ValueError("운영 환경에서는 JWT_SECRET_KEY 를 32자 이상 랜덤값으로 설정해야 합니다.")
            if not self.COOKIE_SECURE:
                raise ValueError("운영 환경에서는 COOKIE_SECURE=true 여야 합니다.")
            if not self.TOSS_SECRET_KEY:
                raise ValueError("운영 환경에서는 TOSS_SECRET_KEY 가 필요합니다(시뮬레이션 결제 금지).")
        return self

    @property
    def dev_login_allowed(self) -> bool:
        """개발용 로그인은 운영 환경에서 설정값과 무관하게 항상 꺼진다."""
        return self.DEV_LOGIN_ENABLED and self.ENV != "production"

    @property
    def payment_simulated(self) -> bool:
        return not self.TOSS_SECRET_KEY

    @property
    def mail_enabled(self) -> bool:
        return bool(self.SES_REGION or self.SMTP_HOST)

    @property
    def drafting_enabled(self) -> bool:
        if self.LLM_PROVIDER == "fake":
            return True
        return self.LLM_PROVIDER == "bedrock" and bool(self.BEDROCK_MODEL_ID)

    @property
    def mfa_required(self) -> bool:
        return self.ADMIN_MFA_REQUIRED or self.ENV == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

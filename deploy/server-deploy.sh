#!/bin/bash
# 운영 서버에서 root 로 실행하는 배포 스크립트. GitHub Actions(.github/workflows/ci.yml 의 deploy)가 SSM 으로 부른다.
# 호출 쪽이 먼저 git pull 을 하고 이 파일을 실행하므로, 이 스크립트를 고친 내용도 그 배포부터 바로 적용된다.
#
# 하는 일: 비밀값(SSM Parameter Store /legalstandard/*)으로 backend/.env 재생성 → 의존성·DB 마이그레이션
#          → 프런트 빌드·광고 금칙어 검사 → 서비스 재시작 → 응답 확인. 어느 단계든 실패하면 멈춘다.
# 비밀값은 화면·로그에 찍지 않는다(이름과 "있음/없음"만).
set -euo pipefail
export AWS_DEFAULT_REGION=ap-northeast-2
APP=/home/ubuntu/legal-standard
ENVF=$APP/backend/.env

getp() { aws ssm get-parameter --name "/legalstandard/$1" --with-decryption --query Parameter.Value --output text 2>/dev/null || true; }

# ---- 0. 대표 주소(2026-11 legalstandard.co.kr → modulawyer.co.kr) ---------------
# 새 도메인 인증서가 없으면, DNS 가 이 서버를 가리킬 때 발급한다(80번 기본 서버가 /.well-known 을 /var/www/certbot 에서 준다).
# 인증서가 있어야 새 주소로 전환한다 — 그 전에는 이전 주소 그대로 동작한다.
NEW=modulawyer.co.kr
MYIP=$(curl -s --max-time 3 http://checkip.amazonaws.com || true)
if [ ! -d /etc/letsencrypt/live/$NEW ]; then
  # 서버 자체 DNS 캐시는 "레코드 없음"을 한동안 기억하므로 공용 DNS 에 직접 묻는다
  a4() { dig +short +time=3 A "$1" @1.1.1.1 2>/dev/null | tail -1 || true; }
  if [ -n "$MYIP" ] && [ "$(a4 $NEW)" = "$MYIP" ] && [ "$(a4 www.$NEW)" = "$MYIP" ]; then
    certbot certonly --webroot -w /var/www/certbot -d $NEW -d www.$NEW --cert-name $NEW -n --agree-tos --keep-until-expiring \
      && echo "인증서 발급: $NEW" || echo "인증서 발급 실패: $NEW (이전 주소로 계속)"
  else
    echo "인증서 대기: $NEW 의 DNS 가 아직 이 서버($MYIP)를 가리키지 않음"
  fi
fi
if [ -d /etc/letsencrypt/live/$NEW ]; then SITE=https://$NEW; else SITE=https://legalstandard.co.kr; fi
echo "대표 주소: $SITE"

# ---- 1. backend/.env ---------------------------------------------------------
TOSS_SK=$(getp TOSS_SECRET_KEY)
TOSS_CK=$(getp TOSS_CLIENT_KEY)
case "$TOSS_SK" in test_sk_*|live_sk_*) ;; *) echo "TOSS_SECRET_KEY 없음/형식 오류"; exit 1;; esac
case "$TOSS_CK" in test_ck_*|live_ck_*) ;; *) echo "TOSS_CLIENT_KEY 없음/형식 오류"; exit 1;; esac
DBPW=$(cat /home/ubuntu/.legal_db_pw)
# JWT 서명키는 처음 한 번만 만든다(바꾸면 모든 로그인이 풀린다)
JWT=$(grep -s '^JWT_SECRET_KEY=' "$ENVF" | cut -d= -f2- || true)
[ ${#JWT} -ge 32 ] || JWT=$(openssl rand -hex 32)
KAKAO_ID=$(getp KAKAO_CLIENT_ID)
KAKAO_SECRET=$(getp KAKAO_CLIENT_SECRET)

umask 077
{
  cat <<EOF
ENV=production
DATABASE_URL=postgresql+psycopg2://legal:${DBPW}@127.0.0.1:5432/legal_standard
JWT_SECRET_KEY=${JWT}
COOKIE_SECURE=true
CORS_ORIGINS=["${SITE}"]
FRONTEND_BASE_URL=${SITE}
BACKEND_BASE_URL=${SITE}
DEV_LOGIN_ENABLED=false
TOSS_SECRET_KEY=${TOSS_SK}
TOSS_CLIENT_KEY=${TOSS_CK}
STORAGE_DIR=${APP}/backend/storage
MAX_UPLOAD_MB=20
EOF
  # 메일(비밀번호 재설정·관리자 이메일 인증·사건 알림) — AWS SES. 서버 IAM 역할(legalstandard-ec2 의 ses-send)로 보내므로 비밀번호가 없다.
  cat <<EOF
SES_REGION=ap-northeast-2
MAIL_FROM=모두의 변호사 <no-reply@modulawyer.co.kr>
EOF
  # AI(서면 초안·예시 서면 AI 확인) — 법인 AWS Bedrock 을 서버 IAM 역할(legalstandard-ec2 의 bedrock-invoke)로 부른다. 키 없음.
  # us inference profile(미국 리전에서만 처리) — 개인정보처리방침 7.·결제 전 동의의 "이전되는 국가: 미국"과 같아야 한다.
  # 바꾸면(리전·profile) 방침·동의 문구와 IAM 정책(bedrock-invoke)을 함께 고친다.
  cat <<EOF
LLM_PROVIDER=bedrock
BEDROCK_REGION=us-east-1
BEDROCK_MODEL_ID=us.anthropic.claude-opus-4-6-v1
EOF
  if [ -n "$KAKAO_ID" ] && [ -n "$KAKAO_SECRET" ]; then
    printf 'KAKAO_CLIENT_ID=%s\nKAKAO_CLIENT_SECRET=%s\n' "$KAKAO_ID" "$KAKAO_SECRET"
  fi
} > "$ENVF.tmp"
chown ubuntu:ubuntu "$ENVF.tmp" && mv "$ENVF.tmp" "$ENVF" && chmod 600 "$ENVF"
echo ".env: toss ${TOSS_SK%%_sk_*} · mail ses · ai bedrock · kakao $([ -n "$KAKAO_ID" ] && echo 있음 || echo 없음)"
unset TOSS_SK TOSS_CK DBPW JWT KAKAO_ID KAKAO_SECRET

# 프런트 공개 설정 — NEXT_PUBLIC_* 는 빌드에 고정되므로 빌드 전에 맞춘다(나머지 줄은 건드리지 않는다)
FENV=$APP/.env.production
grep -q '^NEXT_PUBLIC_SITE_URL=' "$FENV" && sed -i "s#^NEXT_PUBLIC_SITE_URL=.*#NEXT_PUBLIC_SITE_URL=${SITE}#" "$FENV" || echo "NEXT_PUBLIC_SITE_URL=${SITE}" >> "$FENV"
chown ubuntu:ubuntu "$FENV"

# Nginx — 저장소의 설정을 반영. 검사(nginx -t)에 실패하면(예: 인증서가 아직 없음) 이전 설정으로 되돌리고 계속한다
NGX=/etc/nginx/sites-available/legalstandard.conf
if [ "$SITE" = "https://$NEW" ] && ! cmp -s "$APP/deploy/nginx/legalstandard.conf" "$NGX"; then
  cp "$NGX" "$NGX.bak"
  cp "$APP/deploy/nginx/legalstandard.conf" "$NGX"
  if nginx -t 2>/dev/null; then systemctl reload nginx; echo "nginx: 새 설정 반영"
  else cp "$NGX.bak" "$NGX"; echo "nginx: 새 설정 검사 실패 — 이전 설정 유지"; fi
fi

# ---- 2. 빌드 ------------------------------------------------------------------
sudo -u ubuntu bash -lc '
set -euo pipefail
cd ~/legal-standard && git log --oneline -1
cd backend && venv/bin/pip install -q -r requirements.txt && venv/bin/alembic upgrade head 2>&1 | tail -1 && cd ..
npm ci --no-audit --no-fund --loglevel=error
NODE_OPTIONS=--max-old-space-size=1536 npm run build > /tmp/legalstandard-build.log 2>&1 || { tail -30 /tmp/legalstandard-build.log; exit 1; }
grep -E "Compiled" /tmp/legalstandard-build.log | head -1
npm run check:copy 2>&1 | tail -1
'

# ---- 3. 재시작·확인 -------------------------------------------------------------
systemctl restart legalstandard-backend legalstandard-frontend
for i in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3002/api/v1/auth/providers || true)
  [ "$code" = 200 ] && break
  sleep 3
done
systemctl is-active legalstandard-backend legalstandard-frontend
[ "$code" = 200 ] || { echo "API 응답 없음($code)"; journalctl -u legalstandard-backend -n 20 --no-pager; exit 1; }
curl -s -o /dev/null -w "home %{http_code}\n" http://127.0.0.1:3002/
echo "배포 완료"

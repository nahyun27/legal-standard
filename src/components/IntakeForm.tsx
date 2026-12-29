'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { Check, CloudCheck, Paperclip, X } from 'lucide-react';
import { useAuth } from '@/components/AuthProvider';
import IntakeConsents, { requiredOk, useIntakeConsents } from '@/components/IntakeConsents';
import PaymentConsent from '@/components/PaymentConsent';
import IntakeQuestion, { answered } from '@/components/IntakeQuestion';
import { isVisible, questionsFor, type Question } from '@/data/intakeQuestions';
import type { Service } from '@/data/types';
import { bandFor, optionOf, optionTitle, orderOptions, serviceTitle } from '@/data/services';
import { api, fmtSize, upload, type CaseDetail, type Quote } from '@/lib/api';
import { koreanMoney, priceText, won, unitFee } from '@/lib/format';
import { countPdfPages } from '@/lib/pdfPages';
import { NO_CONSENTS, consentsOk, startPayment, type Consents, type PayMethod } from '@/lib/payment';

/**
 * 구조화 온라인 문진 → 사건 접수 → 증거 업로드 → 결제 (사업기획서 V "판매": 접수·결제·문진·수령 온라인 일원화).
 * 문진 작성은 로그인 없이 하고(이탈 방지), 결제 직전에 로그인·가입 마무리를 요구한다.
 * 입력은 sessionStorage 에 둬서 로그인하러 다녀와도 남는다 — 탭을 닫으면 지워진다(민감정보라 오래 남기지 않음).
 * 첨부 파일은 브라우저 보안상 저장할 수 없어 로그인 후 다시 골라야 한다.
 * 금액은 서버 견적(/catalog/quote)만 보여주고, 결제도 서버가 사건에 고정한 금액으로만 한다.
 * 두 방식이 있는 상품은 첫 단계에서 방식(서면만 받기 / 변호사에게 맡기기)을 고른다 — 상품 페이지에서 고른 방식이 기본값.
 */
const STEPS = ['당사자 정보', '사건 내용', '증거 자료', '총액 확인'] as const;
const STEP_DESC = [
  '의뢰인과 상대방을 적어 주세요.',
  '있었던 일과 문항에 답해 주세요. 답한 내용은 오른쪽 요약에 바로 반영됩니다.',
  '계약서·대화 내용·입금 내역 등 가지고 있는 자료를 올려 주세요.',
  '수임료와 실비를 항목별로 확인하고 접수합니다.',
] as const;

interface Draft {
  step: number;
  clientName: string;
  phone: string;
  opponent: string;
  amount: string;
  facts: string;
  answers: Record<string, string>;
  track?: string;
  units?: number;
  screening?: Record<string, string>;
}

const EMPTY: Draft = { step: 0, clientName: '', phone: '', opponent: '', amount: '', facts: '', answers: {} };
const digits = (s: string) => s.replace(/\D/g, '');

/** parentId: "다음 단계 이어서 신청"이면 이전 사건 id — 상대방·청구액·사실관계를 채워서 시작한다 */
const SHARED_KEYS = new Set([
  'sender_name', 'sender_phone', 'sender_track', 'recipient_name', 'creditor_name', 'debtor_name', 'tenant_name', 'landlord_name', 'applicant_name',
  'complainant_name', 'complainant_phone', 'applicant_phone', 'petitioner_name', 'petitioner_phone', 'offender_name', 'suspect_name', 'defendant_name',
]);
const SELF_ONLY_KEYS = new Set(['filing_method', 'send_method']);

export default function IntakeForm({ service, parentId, initialTrack, head }: { service: Service; parentId?: number; initialTrack?: string; head?: React.ReactNode }) {
  const key = `intake:${service.slug}${parentId ? `:from${parentId}` : ''}`;
  const questions = questionsFor(service.slug);
  // 지금 답하는 질문(여기까지 진행). 뒤 질문도 흐리게 미리 보이고, 앞 질문은 펼친 채 그 자리에서 고친다
  const [qIdx, setQIdx] = useState(0);
  // 사용자가 직접 뒤 질문을 눌러 옮겨 간 경우에는 자동 스크롤·자동 커서를 하지 않는다
  const jumped = useRef(false);
  const [sheet, setSheet] = useState(false);
  const router = useRouter();
  const { user, ready } = useAuth();
  const [d, setD] = useState<Draft>(EMPTY);
  // 앞 답에 따라 열리는 질문 — 숨은 질문은 검사·저장하지 않는다
  // 첫 단계(당사자 정보·진행 방식)에서 이미 받은 것은 다시 묻지 않는다. 접수·발송 방법은 직접 제출하는 경우에만 묻는다.
  const [files, setFiles] = useState<File[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const sumRef = useRef<HTMLDListElement>(null);
  const isQuote = service.price?.kind === 'quote';
  const options = orderOptions(service);
  const track = optionOf(service, d.track) ?? (options.length === 1 ? options[0] : undefined);
  const visibleQs = questions.filter((q) => isVisible(q, questions, d.answers) && !SHARED_KEYS.has(q.key) && (!SELF_ONLY_KEYS.has(q.key) || track?.key === 'self'));
  const trackKey = track?.key; // 견적 요청의 의존값 — 선택지 객체는 렌더마다 새로 만들어지므로 키로 비교한다
  const units = service.unitCount ? Math.min(Math.max(1, d.units ?? 1), service.unitCount.max) : 1;
  const screenAnswers = d.screening ?? {};
  const screenFail = service.screenQuestions?.find((q) => screenAnswers[q.key] && screenAnswers[q.key] !== q.required);
  const screenOk = !service.screenQuestions || service.screenQuestions.every((q) => screenAnswers[q.key] === q.required);
  const [pagesNote, setPagesNote] = useState<string | null>(null);
  const [consents, setConsents] = useState<Consents>(NO_CONSENTS);
  const [agreeIn, setAgreeIn] = useState<Record<string, boolean>>({});
  // 동의 항목은 상품·방식에 따라 서버가 정한다(법무법인 동의서 최종안)
  const consentItems = useIntakeConsents(service.slug, track?.key);
  const [method, setMethod] = useState<PayMethod>('card');
  const [parentNo, setParentNo] = useState<string | null>(null);

  useEffect(() => {
    try {
      const saved = sessionStorage.getItem(key);
      const restored: Draft = saved ? { ...EMPTY, ...JSON.parse(saved) } : EMPTY;
      // 상품 페이지에서 방식을 고르고 들어왔으면 그 방식을 우선한다
      const first = orderOptions(service)[0]?.key;
      const fromUrl = initialTrack && optionOf(service, initialTrack) ? initialTrack : undefined;
      setD({ ...restored, track: fromUrl ?? restored.track ?? first });
    } catch {}
    setLoaded(true);
  }, [key, initialTrack, service]);

  useEffect(() => {
    if (!loaded) return;
    try { sessionStorage.setItem(key, JSON.stringify(d)); } catch {}
  }, [d, key, loaded]);

  // 이전 사건에서 이어서 신청 — 비어 있는 칸만 이전 사건 정보로 채운다(문진 재입력 없이 다음 단계로)
  useEffect(() => {
    if (!loaded || !parentId || !user) return;
    api<CaseDetail>(`/cases/${parentId}`).then((p) => {
      setParentNo(p.case_no);
      setD((cur) => ({
        ...cur,
        opponent: cur.opponent || p.opponent_name || '',
        amount: cur.amount || (p.claim_amount ? p.claim_amount.toLocaleString('ko-KR') : ''),
        facts: cur.facts || `[${p.case_no} ${p.service_name}에서 이어서]\n${p.intake.facts ?? ''}`,
        answers: { ...(p.intake.answers ?? {}), ...cur.answers },
      }));
    }).catch(() => {});
  }, [loaded, parentId, user]);

  // 로그인돼 있으면 가입 때 받은 이름·연락처를 채워 준다(비어 있을 때만)
  useEffect(() => {
    if (loaded && user?.is_onboarded) {
      setD((p) => ({ ...p, clientName: p.clientName || user.name || '', phone: p.phone || user.phone || '' }));
    }
  }, [loaded, user]);

  // 총액 단계에 들어오면 서버 견적을 받는다
  useEffect(() => {
    if (d.step !== 3) return;
    const claim = digits(d.amount);
    const q = new URLSearchParams({ service: service.slug });
    if (trackKey) q.set('track', trackKey);
    if (units > 1) q.set('units', String(units));
    if (claim) q.set('claim_amount', claim);
    setQuote(null);
    api<Quote>(`/catalog/quote?${q}`, {}, false)
      .then(setQuote)
      .catch((e) => setError((e as Error).message));
  }, [d.step, d.amount, service.slug, trackKey, units]);

  const set = (k: keyof Draft) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setD({ ...d, [k]: k === 'amount' ? (digits(e.target.value) ? Number(digits(e.target.value)).toLocaleString('ko-KR') : '') : e.target.value });
  const go = (s: number) => { setError(null); setD({ ...d, step: s }); };
  const hereQuery = new URLSearchParams();
  if (parentId) hereQuery.set('from', String(parentId));
  if (track && options.length > 1) hereQuery.set('track', track.key);
  const here = `/intake/${service.slug}${hereQuery.size ? `?${hereQuery}` : ''}`;

  function addFiles(list: FileList | null) {
    if (!list) return;
    // FileList 는 input 과 연결된 실시간 객체라, 아래에서 input 을 비우면 같이 비워진다 — 먼저 배열로 복사한다
    const picked = Array.from(list);
    setFiles((prev) => [...prev, ...picked].slice(0, 30));
    if (fileInput.current) fileInput.current.value = '';
    // 계약서 검토: 올린 PDF 의 장수를 세어 장수 구간을 맞춰 둔다(여러 개면 합산). 못 세면 고른 구간 그대로
    if (service.bands) {
      Promise.all(picked.map(countPdfPages)).then((ns) => {
        const counted = ns.filter((n): n is number => n !== null);
        if (!counted.length) return;
        const pages = counted.reduce((a, n) => a + n, 0);
        const band = bandFor(service, pages);
        if (!band) return;
        setD((cur) => ({ ...cur, track: band.key }));
        setPagesNote(`올린 PDF 는 모두 ${pages}장으로 보여 「${band.label}」 구간으로 맞췄습니다. 표지·목차는 빼고 계산하므로 담당 변호사가 수임 검토 때 다시 확인합니다.`);
      });
    }
  }

  async function submit() {
    setError(null);
    try {
      setBusy('접수하는 중…');
      const c = await api<CaseDetail>('/cases', {
        method: 'POST',
        body: JSON.stringify({
          service_slug: service.slug,
          track: track?.key ?? null,
          units,
          screening: service.screenQuestions ? screenAnswers : {},
          client_name: d.clientName,
          phone: d.phone,
          opponent_name: d.opponent || null,
          claim_amount: digits(d.amount) ? Number(digits(d.amount)) : null,
          facts: d.facts,
          // 질문 라벨로 저장 — 관리자 검수 화면에 그대로 보인다
          answers: Object.fromEntries(visibleQs.filter((q) => answered(q, d.answers[q.key])).map((q) => [q.label, d.answers[q.key]])),
          parent_case_id: parentId ?? null,
          intake_consents: Object.fromEntries((consentItems ?? []).map((i) => [i.key, !!agreeIn[i.key]])),
          source: document.referrer ? new URL(document.referrer).hostname.slice(0, 100) : null,
        }),
      });
      for (const [i, f] of files.entries()) {
        setBusy(`자료 올리는 중… (${i + 1}/${files.length})`);
        await upload(`/cases/${c.id}/files`, f);
      }
      if (isQuote) {
        sessionStorage.removeItem(key);
        router.push(`/my/cases/${c.id}`);
        return;
      }
      setBusy('결제창을 여는 중…');
      const result = await startPayment(c.id, consents, method);
      if (result === 'canceled') { setBusy(null); return; }
      if (result !== 'redirected') {
        sessionStorage.removeItem(key);
        router.push(`/my/cases/${c.id}?paid=1`);
      }
    } catch (e) {
      setError((e as Error).message);
      setBusy(null);
    }
  }

  const step = d.step;
  // 사건 내용은 한 화면에 한 질문씩(토스처럼) — 청구 금액 → 문진 문항 → 마지막에 자유 서술
  // 같은 묶음(page)의 질문은 함께 보여 주되, 지금 보이는 질문이 4개를 넘으면 나눈다. 안내 확인(ack_)은 한 묶음으로 모은다.
  // 한 번에 한 질문씩(2026-12-28 요청 — 여러 개를 한 덩어리로 두면 아래 질문은 손으로 내려야 한다). 피해 유형·피해 금액만 함께
  const GROUP_MAX = 1;
  const groupOf = (q: Question) => q.page ?? (q.key.startsWith('ack_') ? '0:안내 확인' : undefined);
  const items: string[] = [...(service.claimRequired ? ['@amount'] : [])];
  const groups = new Map<string, Question[]>();
  // 묶음별로 보이는 질문 수를 먼저 세어 고르게 나눈다(5개면 3+2, 4개 이하는 한 화면)
  const total = new Map<string, number>();
  for (const q of visibleQs) { const g = groupOf(q); if (g) total.set(g, (total.get(g) ?? 0) + 1); }
  const seen = new Map<string, number>();
  for (const q of visibleQs) {
    const g = groupOf(q);
    if (!g) { items.push(q.key); groups.set(q.key, [q]); continue; }
    const n = total.get(g)!;
    const per = g.startsWith('crime') ? n : Math.ceil(n / Math.ceil(n / GROUP_MAX));
    const k = seen.get(g) ?? 0; seen.set(g, k + 1);
    const id = `pg:${g}#${Math.floor(k / per)}`;
    if (!groups.has(id)) { groups.set(id, []); items.push(id); }
    groups.get(id)!.push(q);
  }
  items.push('@facts');
  const qsOf = (id: string) => groups.get(id) ?? [];
  const qi = Math.min(qIdx, items.length - 1);
  const itemOk = (k: string) =>
    k === '@amount' ? !!digits(d.amount)
    : k === '@facts' ? true // 마지막 자유 서술은 선택(앞 질문으로 충분하면 비워도 된다)
    : qsOf(k).every((q) => !q.required || answered(q, d.answers[q.key]));
  // 진행률: 앞 답에 따라 질문이 늘고 줄어도 덜 흔들리게 %로 보여 준다
  const pct = Math.round((items.filter((k, i) => i < qi || (i === qi && itemOk(k) && k === '@facts')).length / items.length) * 100);
  // 1단계에서 '다음'이 안 눌리는 이유 — 무엇을 얼마나 채워야 하는지 버튼 옆에 적는다
  const need0 = d.clientName.trim().length < 2 ? '의뢰인 성명을 2자 이상 적어 주세요'
    : digits(d.phone).length < 10 ? '연락처를 숫자 10자리 이상 적어 주세요'
    : !isQuote && !track ? '진행 방식을 골라 주세요'
    : !screenOk ? (service.screenQuestions?.some((q) => !screenAnswers[q.key]) ? '정찰가 조건 확인에 모두 답해 주세요' : '조건에 맞지 않아 정찰가로 진행할 수 없어요') : '';
  const canNext =
    step === 0 ? d.clientName.trim().length >= 2 && digits(d.phone).length >= 10 && (isQuote || !!track) && screenOk
    : step === 1 ? items.every(itemOk)
    : true;
  // i번째 질문으로: 위쪽 고정 띠(헤더·모바일 단계 띠)에 가리지 않는 자리로 스크롤하고, 입력칸이면 바로 커서를 둔다(날짜는 제외)
  // force: 요약 줄을 눌러 고치러 온 경우 — 답이 있어도 그 칸(고르는 질문이면 고른 버튼)에 커서를 두고 잠깐 강조한다
  const showQ = (i: number, force = false) => {
    const el = document.querySelector<HTMLElement>(`[data-qi="${i}"]`);
    if (!el) return;
    const f = el.querySelector<HTMLElement>('input:not([type=date]):not([disabled]), textarea:not([disabled])')
      ?? (force ? el.querySelector<HTMLElement>('.opt-chip.on, .opt-chip, input, select') : null);
    if (f && (force || !(f as HTMLInputElement).value)) f.focus({ preventScroll: true });
    else if (document.activeElement instanceof HTMLElement && document.activeElement.closest('[data-qi]')) document.activeElement.blur();
    // PC 에서는 헤더·사이드바를 고정하고 본문(main)만 스크롤한다(CSS) — 그때는 main 을, 아니면 창을 스크롤한다
    const main = el.closest('main');
    const inMain = !!main && getComputedStyle(main).overflowY === 'auto';
    const band = document.querySelector<HTMLElement>('.intake-band');
    const header = document.querySelector<HTMLElement>('.header');
    const covered = inMain ? 0 : band && getComputedStyle(band).display !== 'none'
      ? (parseFloat(getComputedStyle(band).top) || 0) + band.offsetHeight
      : header?.offsetHeight ?? 72;
    const viewH = inMain ? main!.clientHeight : window.innerHeight;
    const y = el.getBoundingClientRect().top - (inMain ? main!.getBoundingClientRect().top - main!.scrollTop : -window.scrollY)
      - Math.max(covered + 32, viewH * 0.22);
    (inMain ? main! : window).scrollTo({ top: Math.max(0, y), behavior: 'smooth' });
    if (force) { el.classList.add('is-flash'); setTimeout(() => el.classList.remove('is-flash'), 1400); }
  };
  // 저장해 둔 답을 불러왔으면(새로고침·로그인 다녀옴) 아직 답하지 않은 첫 질문부터 이어서
  const resumed = useRef(false);
  useEffect(() => {
    if (!loaded || resumed.current || step !== 1) return;
    resumed.current = true;
    const k = items.findIndex((id) => !hasAnswer(id));
    const to = k < 0 ? items.length - 1 : k;
    if (to > 0) { jumped.current = true; setQIdx(to); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, step]);
  useEffect(() => {
    if (step !== 1 || qi === 0) return;
    if (jumped.current) { jumped.current = false; return; }
    const t = setTimeout(() => showQ(qi), 30);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qi, step]);
  const curKey = step === 1 ? (qsOf(items[qi])[0]?.key ?? items[qi]) : '';
  const curAnswer = d.answers[curKey] ?? '';
  useEffect(() => {
    const row = sumRef.current?.querySelector<HTMLElement>(`[data-k="${curKey}"]`);
    if (row && sumRef.current) sumRef.current.scrollTo({ top: row.offsetTop - 40, behavior: 'smooth' });
  }, [curKey, curAnswer]);
  // 요약 줄을 누르면 그 질문으로 가서 펼친다
  const jumpTo = (key: string) => {
    if (step !== 1) { setSheet(false); go(1); setTimeout(() => jumpTo2(key), 120); return; }
    jumpTo2(key);
  };
  const jumpTo2 = (key: string) => {
    const i = items.findIndex((id) => id === key || qsOf(id).some((q) => q.key === key));
    if (i < 0) return;
    setSheet(false);
    setTimeout(() => showQ(i, true), 60);
  };
  // 당사자 정보(1단계) 줄을 누르면 1단계로 돌아가 그 칸으로
  const jumpFirst = (sel: string) => {
    setSheet(false);
    if (step !== 0) go(0);
    setTimeout(() => {
      const el = document.querySelector<HTMLElement>(sel);
      el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      el?.focus({ preventScroll: true });
    }, 80);
  };
  const allDone = step === 1 && items.every(itemOk);
  const advance = (from: number) => setQIdx((cur) => Math.min(Math.max(cur, from + 1), items.length - 1));
  const hasAnswer = (id: string) => id === '@amount' ? !!digits(d.amount) : id === '@facts' ? !!d.facts.trim() : qsOf(id).some((q) => !!d.answers[q.key]);
  const groupTitle = (id: string) => id.replace(/#\d+$/, '').split(':').slice(2).join(':');
  const fmtDate = (v: string) => /^\d{4}-\d{2}-\d{2}$/.test(v) ? `${+v.slice(0, 4)}년 ${+v.slice(5, 7)}월 ${+v.slice(8)}일` : v;
  const consentOk = requiredOk(consentItems, agreeIn) && (isQuote || consentsOk(consents));
  const setAnswer = (k: string, v: string) => setD({ ...d, answers: { ...d.answers, [k]: v } });

  // Enter·제출: 사건 내용 단계에서는 지금 질문이 끝났으면 다음 질문으로(앞 질문을 고치던 중이면 바로 다음 질문으로 옮겨 간다)
  function onEnter() {
    if (step === 1) {
      const at = (document.activeElement as HTMLElement | null)?.closest('[data-qi]')?.getAttribute('data-qi');
      const i = at == null ? -1 : Number(at);
      if (i >= 0 && i < items.length - 1) {
        if (itemOk(items[i])) { if (i >= qi) advance(i); else showQ(i + 1); }
        return;
      }
    }
    if (canNext && step < STEPS.length - 1) go(step + 1);
  }

  return (
    <div className="detail detail-page intake-layout">
    <div className="intake-main">
    {head}
    <div className="card intake-card">
      {/* 단계 표시 — 지나온 단계는 눌러서 돌아갈 수 있다 */}
      <div className={`intake-band${allDone ? ' is-done' : ''}`}>
      <ol className="intake-steps">
        {STEPS.map((label, i) => (
          <li key={label} className={i < step ? 'done' : i === step ? 'now' : ''}>
            <button type="button" disabled={i > step || !!busy} onClick={() => go(i)}>
              <span>{i < step ? <Check size={13} /> : i + 1}</span>{label}
            </button>
          </li>
        ))}
      </ol>
      <p className="band-now"><b>{step + 1}/{STEPS.length}</b> {STEPS[step]}{step === 1 && <span> · {allDone ? '모두 작성했어요' : `${pct}% 작성`}</span>}</p>
      <div className="progress"><span style={{ width: `${((step + (step === 1 ? pct / 100 : 1)) / STEPS.length) * 100}%` }} /></div>
      </div>

      {parentNo && <p className="notice" style={{ marginBottom: 16 }}>{parentNo} 사건의 정보로 채웠습니다. 바뀐 내용만 고쳐 주세요.</p>}
      <form key={step} className={`intake-step${step === 1 ? ' q-flow' : ''}`} onSubmit={(e) => { e.preventDefault(); onEnter(); }}
        onKeyDown={(e) => {
          // '다음 단계로'가 꺼져 있으면 브라우저가 입력칸의 Enter 를 무시한다(꺼진 제출 버튼) — 직접 받는다.
          // 한글 조합 중 Enter 는 글자 확정이라 건너뛴다
          const t = e.target as HTMLElement;
          if (e.key !== 'Enter' || e.nativeEvent.isComposing || e.keyCode === 229 || t.tagName !== 'INPUT') return;
          const type = (t as HTMLInputElement).type;
          if (type === 'checkbox' || type === 'radio' || type === 'file' || type === 'submit' || type === 'button') return;
          e.preventDefault();
          onEnter();
        }}>
        {step === 0 && (
          <>
            {service.intakeNotice && <p className="notice intake-notice">{service.intakeNotice}</p>}
            {service.screenQuestions && (
              <fieldset className="field screen-qs">
                <legend className="label">정찰가로 맡는 조건 확인</legend>
                {service.screenQuestions.map((q) => (
                  <div key={q.key} className="screen-q">
                    <span>{q.question}</span>
                    <div className="seg-mini" role="radiogroup" aria-label={q.question}>
                      {q.options.map((o) => (
                        <button key={o} type="button" role="radio" aria-checked={screenAnswers[q.key] === o}
                          onClick={() => setD((cur) => ({ ...cur, screening: { ...cur.screening, [q.key]: o } }))}>{o}</button>
                      ))}
                    </div>
                  </div>
                ))}
                {screenFail && (
                  <p className="banner banner-warn" style={{ display: 'block' }}>
                    「{screenFail.question}」 조건에 맞지 않아 정찰가로 맡기 어렵습니다. 사건 내용을 보고 변호사가 직접 견적을 드리는{' '}
                    <Link href="/intake/advanced" style={{ textDecoration: 'underline', fontWeight: 700 }}>심화 사건 상담</Link>으로 신청해 주세요.
                  </p>
                )}
              </fieldset>
            )}
            {options.length > 1 && (
              <div className="field">
                <span className="label">{optionTitle(service)}</span>
                <div className="track-pick" role="radiogroup" aria-label={optionTitle(service)}>
                  {options.map((o) => (
                    <button key={o.key} type="button" role="radio" aria-checked={track?.key === o.key} onClick={() => setD((cur) => ({ ...cur, track: o.key }))}>
                      <span className="who">{o.label}{o.retainer && <span className="retainer">수임약정</span>}{o.note && <i>{o.note}</i>}</span>
                      <span className="pr">{o.amount.toLocaleString('ko-KR')}<small>원</small></span>
                    </button>
                  ))}
                </div>
                <span className="hint">
                  {service.bands
                    ? '다음 단계에서 계약서 PDF 를 올리면 장수를 세어 구간을 맞춰 드립니다.'
                    : track?.retainer
                      ? '수임이 확정되면 전자 수임약정을 맺고 변호사가 변호사 명의로 진행합니다.'
                      : '완성된 서면과 제출 안내서를 받아 본인 이름으로 제출합니다. 법원·우체국 실비는 제출할 때 직접 내시면 됩니다.'}
                </span>
              </div>
            )}
            <div className="field"><label htmlFor="cn">의뢰인 성명</label><input id="cn" value={d.clientName} onChange={set('clientName')} required autoComplete="name" /></div>
            <div className="field"><label htmlFor="ph">연락처</label><input id="ph" value={d.phone} onChange={set('phone')} required type="tel" autoComplete="tel" placeholder="010-0000-0000" /></div>
            <div className="field">
              <label htmlFor="op">상대방 성명(상호)</label><input id="op" value={d.opponent} onChange={set('opponent')} />
              <span className="hint">
                이해충돌 확인에 사용합니다. 정확할수록 수임 검토가 빨라집니다.
                {service.area === 'criminal' && ' 이름을 모르면 "성명불상"이라고 적고, 다음 단계에서 아이디·전화번호·계좌번호처럼 아는 단서를 적어 주세요.'}
              </span>
            </div>
          </>
        )}
        {step === 1 && (
          <>
            <div className="q-progress"><span>{pct}%</span><div className="q-bar"><i style={{ width: `${pct}%` }} /></div></div>
            {/* 로에버식: 질문을 모두 세로로 보여 주되 지금 질문만 또렷하게, 뒤 질문은 흐리게. 답하면 다음 질문으로 스크롤된다.
                앞 질문은 접지 않고 그 자리에서 고친다. 고르는 질문은 고르면, 입력하는 질문은 Enter 를 누르거나 칸에서 나가면 넘어간다. */}
            {items.map((id, i) => (
              <section
                key={id}
                data-qi={i}
                className={`q-block${i === qi ? ' is-now' : i < qi ? ' is-done' : ' is-later'}`}
                onFocusCapture={() => { if (i > qi) { jumped.current = true; setQIdx(i); } }}
                onBlur={(e) => {
                  if (i !== qi || e.currentTarget.contains(e.relatedTarget as Node | null)) return;
                  if (itemOk(id) && hasAnswer(id)) advance(i);
                }}
              >
                {id.startsWith('pg:') && !id.startsWith('pg:crime') && id.endsWith('#0') && <p className="q-group">{groupTitle(id)}</p>}
                {id === '@amount' && (
                  <div className="field q-field">
                    <div className="q-head"><label htmlFor="am">청구 금액(소가)</label><span className="hint q-hint">인지대·송달료 등 실비 계산에 사용합니다.</span></div>
                    <input id="am" value={d.amount} onChange={set('amount')} inputMode="numeric" placeholder="예: 5,000,000" required />
                    {digits(d.amount) ? <span className="hint"><b className="money-read">{koreanMoney(Number(digits(d.amount)))}</b></span> : null}
                  </div>
                )}
                {id === '@facts' && (
                  <div className="field q-field">
                    <div className="q-head"><label htmlFor="fa">마지막으로, 변호사가 꼭 알아야 할 내용이 있나요? (선택)</label><span className="hint q-hint">앞에서 답하지 못한 사정, 날짜순 경위, 걱정되는 점을 자유롭게 적어 주세요.</span></div>
                    <textarea id="fa" value={d.facts} onChange={set('facts')} placeholder="예: 3월에 빌려주고 6월까지 갚기로 했는데, 연락을 피하고 있어요." maxLength={10000} />
                    <span className="hint">{d.facts.length.toLocaleString()} / 10,000자</span>
                  </div>
                )}
                {qsOf(id).map((q) => (
                  <div key={q.key}>
                    <IntakeQuestion
                      q={q}
                      value={d.answers[q.key] ?? ''}
                      onChange={(v) => {
                        setAnswer(q.key, v);
                        // 하나 고르는 질문은 고르면 바로 다음 질문으로(기타 직접 입력은 제외). 묶음이면 묶음의 필수 질문을 다 답했을 때
                        if (!(q.type === 'choice' || q.type === 'select') || !v || v.startsWith('기타: ')) return;
                        if (q.withUnits) return; // 개수 고르기가 붙은 질문은 개수를 고르거나 Enter 로 넘어간다
                        const done = qsOf(id).every((x) => !x.required || answered(x, x.key === q.key ? v : d.answers[x.key]));
                        if (done) setTimeout(() => (i >= qi ? advance(i) : showQ(i + 1)), 220);
                      }}
                    />
                {q.withUnits && service.unitCount && (
              <div className="field">
                <label htmlFor="un">{service.unitCount.label} 수</label>
                <select id="un" value={units} onChange={(e) => { const n = Number(e.target.value); setD((cur) => ({ ...cur, units: n })); if (itemOk(id)) setTimeout(() => (i >= qi ? advance(i) : showQ(i + 1)), 220); }}>
                  {Array.from({ length: service.unitCount.max }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}개</option>)}
                </select>
                <span className="hint">
                  가격은 {service.unitCount.label} 1개 기준이고, 1개 늘 때마다 기준 가격의 50%가 더해집니다(예: 사기와 명예훼손을 함께 고소하면 2개 → 1.5배).{' '}
                  {service.unitCount.max}개를 넘으면 심화 사건 상담으로 신청해 주세요.
                </span>
              </div>
                )}
                  </div>
                ))}
                {qsOf(id).some((q) => q.key === 'loss_amount') && Number(digits(d.answers.loss_amount ?? '')) > 200_000_000 && (
                  <p className="notice warn">피해 금액이 2억 원을 넘으면 정찰가로 진행하기 어렵습니다. <a href="/services/advanced" className="link">심화 사건 상담</a>으로 신청해 주세요.</p>
                )}
              </section>
            ))}
          </>
        )}
        {step === 2 && (
          <div className="field">
            <label>증거 자료</label>
            <div className="dropzone" onClick={() => fileInput.current?.click()} onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); addFiles(e.dataTransfer.files); }}>
              <Paperclip size={18} /> 파일을 끌어 놓거나 눌러서 선택하세요
              <small>계약서·차용증, 이체내역, 대화 캡처 등 · 파일당 20MB · PDF·이미지·문서·음성</small>
            </div>
            <input ref={fileInput} type="file" multiple hidden onChange={(e) => addFiles(e.target.files)} />
            {files.length > 0 && (
              <ul className="file-list">
                {files.map((f, i) => (
                  <li key={`${f.name}-${i}`}>
                    <span>{f.name}</span><small>{fmtSize(f.size)}</small>
                    <button type="button" aria-label={`${f.name} 빼기`} onClick={() => setFiles(files.filter((_, k) => k !== i))}><X size={14} /></button>
                  </li>
                ))}
              </ul>
            )}
            {pagesNote && <p className="notice" style={{ marginTop: 10 }}>{pagesNote}</p>}
            <span className="hint">지금 없어도 접수 후 내 사건 페이지에서 추가할 수 있습니다.</span>
            {ready && !user && (
              // 파일은 브라우저 보안상 로그인하러 다녀오면 다시 골라야 한다 — 미리 로그인을 권한다
              <p className="banner banner-warn" style={{ marginTop: 12 }}>
                결제 전에 로그인이 필요합니다. 지금 로그인하면 고른 파일을 다시 선택하지 않아도 됩니다.{' '}
                <Link href={`/login?next=${encodeURIComponent(here)}`} style={{ textDecoration: 'underline', fontWeight: 700 }}>먼저 로그인하기</Link>
              </p>
            )}
          </div>
        )}
        {step === 3 && (
          isQuote ? (
            <p className="notice" style={{ marginBottom: 16 }}>심화 사건은 담당 변호사가 내용을 검토한 뒤 개별 견적을 안내해 드립니다. 견적을 확인하신 뒤 진행 여부를 정하시면 됩니다.</p>
          ) : !quote ? (
            <div className="spinner" style={{ margin: '24px auto' }} />
          ) : (
            // 영수증처럼: 항목 … 금액, 총액만 크게
            <div className="receipt">
              <p className="receipt-name">{quote.service_name}</p>
              <dl>
                <div><dt>수임료(공급가액)</dt><dd>{won(quote.fee)}</dd></div>
                <div><dt>부가세</dt><dd>{won(quote.vat)}</dd></div>
                {quote.costs.map((c) => (
                  <div key={c.label}><dt>{c.label}<small>{c.note}</small></dt><dd>{won(c.amount)}</dd></div>
                ))}
              </dl>
              <div className="receipt-total"><span>결제 총액</span><b>{won(quote.total)}</b></div>
            </div>
          )
        )}
        {step === 3 && !isQuote && quote && service.costs && (
          // 실비 별도 안내(시안 v6 결제 전 화면) — 방식에 따라 내는 방법이 다르다
          <p className="notice" style={{ marginBottom: 16 }}>
            {trackKey === 'atty' && quote.costs.length
              ? '위 실비는 예상액으로 함께 결제합니다. 진행 중 실비가 더 필요하면 미리 안내해 드립니다.'
              : trackKey === 'atty'
                ? `실비(${service.costs.join(', ')})는 결제 금액에 포함되어 있지 않습니다. 필요한 금액은 진행하면서 미리 안내해 드립니다.`
                : `실비는 결제 금액에 포함되어 있지 않습니다. 이 상품에서 주로 드는 실비(${service.costs.join(', ')})는 서면을 제출할 때 직접 납부합니다.`}
          </p>
        )}
        {step === 3 && consentItems && (
          <IntakeConsents items={consentItems} value={agreeIn} onChange={setAgreeIn} />
        )}
        {step === 3 && !isQuote && user?.is_onboarded && (
          <PaymentConsent value={consents} onChange={setConsents} method={method} onMethod={setMethod} service={service.slug} track={track?.key} />
        )}

        {error && <p className="form-error" role="alert">{error}</p>}
        {busy && <p className="sub" role="status" style={{ marginBottom: 10 }}>{busy}</p>}

        <div className="form-actions">
          <button type="button" className="btn btn-ghost" disabled={step === 0 || !!busy} onClick={() => go(step - 1)}>이전</button>
          {step < STEPS.length - 1 ? (
            // 맨 아래 '다음' 하나 — 질문을 다 채우기 전에는 비활성. 무엇이 남았는지 옆에 보여 주고, 누르면 그 질문으로 간다
            <span className="next-wrap">
              {step === 0 && !canNext && <span className="next-why">{need0}</span>}
              {step === 1 && !canNext && items.findIndex((k) => !itemOk(k)) >= 0 && (
                <button type="button" className="next-missing" onClick={() => showQ(items.findIndex((k) => !itemOk(k)))}>
                  아직 답하지 않은 질문이 {items.filter((k) => !itemOk(k)).length}개 있어요 →
                </button>
              )}
              <button type="submit" className="btn btn-primary" disabled={!canNext}>{step === 1 ? '다음 단계로' : '다음'}</button>
            </span>
          ) : !ready ? (
            <button type="button" className="btn btn-primary" disabled>결제하기</button>
          ) : !user ? (
            <Link href={`/login?next=${encodeURIComponent(here)}`} className="btn btn-primary">로그인하고 {isQuote ? '상담 요청하기' : '결제하기'}</Link>
          ) : !user.is_onboarded ? (
            <Link href={`/signup?next=${encodeURIComponent(here)}`} className="btn btn-primary">가입 마무리하고 {isQuote ? '상담 요청하기' : '결제하기'}</Link>
          ) : (
            <button type="button" className="btn btn-primary" disabled={!!busy || (!isQuote && !quote) || !consentOk} onClick={submit}>
              {isQuote ? '상담 요청하기' : quote ? `${won(quote.total)} 결제하기` : '결제하기'}
            </button>
          )}
        </div>
        {step === STEPS.length - 1 && ready && !user && (
          <p className="sub" style={{ marginTop: 12 }}>
            입력하신 내용은 로그인 후에도 그대로 남아 있습니다.{files.length > 0 && ' 첨부 파일은 로그인 후 다시 선택해 주세요.'}
          </p>
        )}
        {step === STEPS.length - 1 && !isQuote && (
          <p className="sub" style={{ marginTop: 12 }}>수임이 확정되지 않으면 결제금액은 전액 반환됩니다.</p>
        )}
      </form>
    </div>
    </div>
    {sheet && <div className="sheet-dim" onClick={() => setSheet(false)} />}
    <aside className={`price-panel intake-summary${sheet ? ' is-sheet' : ''}`}>
      {sheet && <button type="button" className="sheet-close" onClick={() => setSheet(false)} aria-label="요약 닫기">닫기</button>}
      <div className="detail-block">
        <span className="eyebrow" style={{ marginBottom: 6 }}>작성 진행 상황</span>
        <h3>{serviceTitle(service)}</h3>
        <ol className="prog-steps">
          {STEPS.map((label, i) => {
            const state = i < step ? 'done' : i === step ? 'now' : 'wait';
            return (
              <li key={label} className={state}>
                <button type="button" disabled={i > step || !!busy} onClick={() => go(i)}>
                  <span className="prog-dot">{i < step ? <Check size={12} /> : i + 1}</span>
                  <span className="prog-label">{label}</span>
                  <span className="prog-state">{state === 'done' ? '완료' : state === 'now' ? '작성 중' : '대기'}</span>
                </button>
                {state === 'now' && <p>{STEP_DESC[i]}</p>}
              </li>
            );
          })}
        </ol>
        <div className="sum-head"><span className="eyebrow" style={{ marginBottom: 0 }}>실시간 요약</span><span className="sum-tip">줄을 누르면 그 질문으로 가서 고칠 수 있어요</span></div>
        <dl className="sum-list live-sum" ref={sumRef}>
          {options.length > 1 && <div className="can-jump" role="button" tabIndex={0} onClick={() => jumpFirst('.track-pick [aria-checked="true"]')} onKeyDown={(e) => { if (e.key === 'Enter') jumpFirst('.track-pick [aria-checked="true"]'); }}><dt>{optionTitle(service)}</dt><dd>{track?.label ?? '—'}</dd></div>}
          {service.unitCount && <div><dt>{service.unitCount.label}</dt><dd>{units}개</dd></div>}
          <div className="can-jump" role="button" tabIndex={0} onClick={() => jumpFirst('#cn')} onKeyDown={(e) => { if (e.key === 'Enter') jumpFirst('#cn'); }}><dt>의뢰인</dt><dd>{d.clientName || '—'}</dd></div>
          <div className="can-jump" role="button" tabIndex={0} onClick={() => jumpFirst('#op')} onKeyDown={(e) => { if (e.key === 'Enter') jumpFirst('#op'); }}><dt>상대방</dt><dd>{d.opponent || '—'}</dd></div>
          {(service.claimRequired || d.amount) && <div data-k="@amount" className="can-jump" role="button" tabIndex={0} onClick={() => jumpTo('@amount')} onKeyDown={(e) => { if (e.key === 'Enter') jumpTo('@amount'); }}><dt>청구 금액</dt><dd>{digits(d.amount) ? koreanMoney(Number(digits(d.amount))) : '—'}</dd></div>}
          {visibleQs.filter((q) => answered(q, d.answers[q.key])).map((q) => (
            // 새로 답한 줄은 미끄러져 들어오고, 답이 바뀌면 값이 한 번 반짝인다(key 를 값으로)
            <div key={q.key} className={`${step === 1 && qsOf(items[qi]).some((x) => x.key === q.key) ? 'is-cur' : ''} can-jump`} data-k={q.key}
              role="button" tabIndex={0} title="눌러서 고치기"
              onClick={() => jumpTo(q.key)} onKeyDown={(e) => { if (e.key === 'Enter') jumpTo(q.key); }}>
              <dt>{q.summary ?? q.label}</dt><dd key={d.answers[q.key]}>{d.answers[q.key].split(', ').filter((v) => v && v !== '기타:' && v !== '기타: ').map((v) => fmtDate(v.replace(/^기타: /, ''))).join(' · ')}</dd>
            </div>
          ))}
          <div><dt>첨부 자료</dt><dd>{files.length ? `${files.length}개` : '—'}</dd></div>
        </dl>
        <div className="sum-total">
          <span>{isQuote ? '수임료' : step === 3 && quote ? '결제 총액' : '정찰가'}</span>
          <b key={`${track?.key}-${units}-${quote?.total ?? ''}`} className="sum-pop">{isQuote ? '개별 견적' : step === 3 && quote ? won(quote.total) : track ? won(unitFee(track.amount, units)) : priceText(service)}</b>
        </div>
        {!isQuote && step < 3 && <p className="sub" style={{ marginTop: 6 }}>가격은 부가세 포함이에요. 실비가 있으면 마지막 단계에서 계산합니다.</p>}
        <p className="autosave"><CloudCheck size={14} /> 입력 내용이 이 브라우저에 자동 저장됩니다</p>
      </div>
    </aside>
    {/* 모바일: 요약은 문진 아래로 내리고, 가격은 하단 띠로 늘 보여 준다 */}
    <div className="intake-mbar">
      <span>{isQuote ? '수임료' : step === 3 && quote ? '결제 총액' : '정찰가'} <b>{isQuote ? '개별 견적' : step === 3 && quote ? won(quote.total) : track ? won(unitFee(track.amount, units)) : priceText(service)}</b></span>
      <button type="button" onClick={() => setSheet(true)}>요약 보기</button>
    </div>
    </div>
  );
}

'use client';

/** 관리자 '처리할 일'·'새 소식'. 관리자 틀이 1분마다 읽어 대시보드·상단 알림 종이 함께 쓴다.
 * 새 소식의 읽음 여부는 이 브라우저에서 마지막으로 알림을 연 시각으로 판단한다(서버에 남기지 않음). */

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { Bell, CheckCircle2, CreditCard, FileUp, MessageSquareQuote, PenLine, Sparkles, TriangleAlert, XCircle } from 'lucide-react';
import { api } from '@/lib/api';

export type Tone = 'urgent' | 'warn' | 'normal' | 'info';

export interface TodoItem {
  key: string; tone: Tone; title: string; desc: string; href: string; count: number;
  cases: { id: number; case_no: string; service: string; client: string | null; note: string | null }[];
}

export interface FeedItem {
  id: number; action: string; label: string; at: string; who: string | null; extra: string | null; tone: 'normal' | 'warn';
  case: { id: number; case_no: string; service: string } | null; href: string | null;
}

export interface InboxData { todo: TodoItem[]; feed: FeedItem[]; urgent: number; total: number; at: string }

const POLL_MS = 60_000;

const Ctx = createContext<{ data: InboxData | null; refresh: () => void; seen: string; markSeen: () => void } | null>(null);
export const useInbox = () => useContext(Ctx)!;

export function InboxProvider({ staffId, children }: { staffId: number; children: React.ReactNode }) {
  const [data, setData] = useState<InboxData | null>(null);
  const key = `admin:feed-seen:${staffId}`;
  const [seen, setSeen] = useState('');
  const pathname = usePathname();

  const refresh = useCallback(() => { api<InboxData>('/admin/inbox').then(setData).catch(() => {}); }, []);

  useEffect(() => { setSeen(localStorage.getItem(key) ?? ''); }, [key]);
  // 화면을 옮길 때마다(사건을 처리하고 돌아오면 바로 빠지게) + 보고 있는 동안 1분마다
  useEffect(() => { refresh(); }, [pathname, refresh]);
  useEffect(() => {
    const tick = () => { if (document.visibilityState === 'visible') refresh(); };
    const t = setInterval(tick, POLL_MS);
    document.addEventListener('visibilitychange', tick);
    return () => { clearInterval(t); document.removeEventListener('visibilitychange', tick); };
  }, [refresh]);

  // 다른 탭에 있어도 알 수 있게 탭 제목 앞에 할 일 수
  useEffect(() => {
    const base = document.title.replace(/^\(\d+\)\s*/, '');
    document.title = data && data.total > 0 ? `(${data.total}) ${base}` : base;
  }, [data, pathname]);

  const markSeen = useCallback(() => {
    const latest = data?.feed[0]?.at;
    if (!latest) return;
    localStorage.setItem(key, latest);
    setSeen(latest);
  }, [data, key]);

  return <Ctx.Provider value={{ data, refresh, seen, markSeen }}>{children}</Ctx.Provider>;
}

export const isUnread = (f: FeedItem, seen: string) => !seen || new Date(f.at) > new Date(seen);

export function ago(at: string) {
  const m = Math.floor((Date.now() - new Date(at).getTime()) / 60_000);
  if (m < 1) return '방금';
  if (m < 60) return `${m}분 전`;
  if (m < 60 * 24) return `${Math.floor(m / 60)}시간 전`;
  return `${Math.floor(m / 60 / 24)}일 전`;
}

const FEED_ICON: Record<string, typeof Bell> = {
  'payment.confirm': CreditCard, 'case.retainer_sign': PenLine, 'file.upload': FileUp, 'review.create': MessageSquareQuote,
  'case.cancel': XCircle, 'draft.generate': Sparkles, 'payment.mismatch': TriangleAlert, 'payment.canceled_external': TriangleAlert,
};

export function FeedList({ items, seen, compact = false, onPick }: { items: FeedItem[]; seen: string; compact?: boolean; onPick?: () => void }) {
  if (items.length === 0) return <p className="sub feed-empty">최근 2주 동안 새 소식이 없습니다.</p>;
  return (
    <ul className={`feed${compact ? ' is-compact' : ''}`}>
      {items.map((f) => {
        const Icon = FEED_ICON[f.action] ?? Bell;
        const body = (
          <>
            <span className={`feed-ic a-${f.action.replace('.', '-')}${f.tone === 'warn' ? ' is-warn' : ''}`}><Icon size={15} /></span>
            <span className="feed-body">
              <span className="feed-line"><b>{f.label}</b>{f.who && <> · {f.who}</>}{f.extra && <span className="feed-extra"> · {f.extra}</span>}</span>
              <small>{f.case ? `${f.case.case_no} · ${f.case.service}` : ''}</small>
            </span>
            <time dateTime={f.at}>{ago(f.at)}</time>
          </>
        );
        const cls = isUnread(f, seen) ? 'unread' : '';
        return <li key={f.id} className={cls}>{f.href ? <Link href={f.href} onClick={onPick}>{body}</Link> : <div>{body}</div>}</li>;
      })}
    </ul>
  );
}

/** 왼쪽 위 알림 종 — 읽지 않은 새 소식 수. 열면 새 소식과 처리할 일 수를 보여 주고, 닫을 때 읽음으로. */
export function InboxBell() {
  const { data, seen, markSeen } = useInbox();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const unread = data ? data.feed.filter((f) => isUnread(f, seen)).length : 0;

  const close = useCallback(() => { setOpen(false); markSeen(); }, [markSeen]);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) close(); };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close(); };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey); };
  }, [open, close]);

  return (
    <div className="inbox-bell" ref={box}>
      <button type="button" className={`bell-btn${unread ? ' has-new' : ''}`} aria-label={`알림${unread ? ` ${unread}건 새로 옴` : ''}`} aria-expanded={open}
        onClick={() => (open ? close() : setOpen(true))}>
        <Bell size={18} />
        {unread > 0 && <span className="bell-badge">{unread > 9 ? '9+' : unread}</span>}
      </button>
      {open && (
        <div className="bell-panel" role="dialog" aria-label="알림">
          <div className="bell-head">
            <b>새 소식</b>
            {data && data.total > 0
              ? <Link href="/admin" onClick={close} className={`bell-todo${data.urgent ? ' is-urgent' : ''}`}>처리할 일 {data.total}건 →</Link>
              : <span className="bell-todo is-clear"><CheckCircle2 size={14} /> 처리할 일 없음</span>}
          </div>
          {data ? <FeedList items={data.feed.slice(0, 12)} seen={seen} compact onPick={close} /> : <div className="spinner" />}
        </div>
      )}
    </div>
  );
}

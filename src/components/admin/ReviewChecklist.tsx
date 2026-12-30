'use client';

/** 검수 체크리스트 — 맨 위 「전체 확인」으로 한 번에 체크·해제. 사건 상세 검수 카드와 초안 미리보기(확정·검수 완료)가 같이 쓴다. */
export default function ReviewChecklist({ items, checked, onChange }: { items: string[]; checked: string[]; onChange: (next: string[]) => void }) {
  const all = items.length > 0 && items.every((i) => checked.includes(i));
  return (
    <div className="checklist">
      <label className="consent checklist-all">
        <input type="checkbox" checked={all} onChange={(e) => onChange(e.target.checked ? [...items] : [])} />
        <b>전체 확인</b> <span className="sub">{items.filter((i) => checked.includes(i)).length}/{items.length}</span>
      </label>
      {items.map((item) => (
        <label key={item} className="consent">
          <input type="checkbox" checked={checked.includes(item)} onChange={(e) => onChange(e.target.checked ? [...checked, item] : checked.filter((x) => x !== item))} />
          {item}
        </label>
      ))}
    </div>
  );
}

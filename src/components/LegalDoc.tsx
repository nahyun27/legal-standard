import Link from 'next/link';
import { Fragment, type ReactNode } from 'react';

/**
 * 법무법인이 보낸 약관·방침 원문을 거의 그대로 옮겨 둔 글(src/data/legal/*)을 그린다.
 * 줄 단위 표기: '## ' 제목, '### ' 작은 제목(조), '1. ' 번호 목록(호), '- ' 글머리 목록, '| ' 표(첫 줄 머리글), 나머지는 문단.
 * 글 안의 [글자](/경로) 는 사이트 안 링크가 된다.
 */
function inline(s: string): ReactNode {
  const parts = s.split(/(\[[^\]]+\]\(\/[^)]*\))/);
  return parts.map((p, i) => {
    const m = p.match(/^\[([^\]]+)\]\((\/[^)]*)\)$/);
    return m ? <Link key={i} href={m[2]}>{m[1]}</Link> : <Fragment key={i}>{p}</Fragment>;
  });
}

type Block = { kind: 'h2' | 'h3' | 'p' | 'ol' | 'ul' | 'table'; lines: string[] };

function blocks(src: string): Block[] {
  const out: Block[] = [];
  for (const raw of src.split('\n')) {
    const line = raw.trim();
    if (!line) continue;
    const kind: Block['kind'] = line.startsWith('### ') ? 'h3' : line.startsWith('## ') ? 'h2'
      : /^1\. /.test(line) ? 'ol' : line.startsWith('- ') ? 'ul' : line.startsWith('| ') ? 'table' : 'p';
    const text = kind === 'h3' ? line.slice(4) : kind === 'h2' ? line.slice(3) : kind === 'ol' || kind === 'ul' ? line.slice(2).trim() : line;
    const last = out[out.length - 1];
    if (last && last.kind === kind && (kind === 'ol' || kind === 'ul' || kind === 'table')) last.lines.push(text);
    else out.push({ kind, lines: [text] });
  }
  return out;
}

const cells = (row: string) => row.replace(/^\|\s*/, '').split(/\s\|\s/).map((c) => c.trim());

export default function LegalDoc({ source }: { source: string }) {
  return (
    <div className="legal">
      {blocks(source).map((b, i) => {
        switch (b.kind) {
          case 'h2': return <h2 key={i}>{b.lines[0]}</h2>;
          case 'h3': return <h3 key={i}>{b.lines[0]}</h3>;
          case 'ol': return <ol key={i}>{b.lines.map((l, j) => <li key={j}>{inline(l)}</li>)}</ol>;
          case 'ul': return <ul key={i}>{b.lines.map((l, j) => <li key={j}>{inline(l)}</li>)}</ul>;
          case 'table': {
            const [head, ...rows] = b.lines.map(cells);
            return (
              <div key={i} className="table-wrap">
                <table className="table legal-table">
                  <thead><tr>{head.map((c, j) => <th key={j} scope="col">{c}</th>)}</tr></thead>
                  <tbody>{rows.map((r, j) => <tr key={j}>{r.map((c, k) => k === 0 ? <th key={k} scope="row">{inline(c)}</th> : <td key={k}>{inline(c)}</td>)}</tr>)}</tbody>
                </table>
              </div>
            );
          }
          default: return <p key={i} className={/^[①-⑳]/.test(b.lines[0]) ? 'hang' : undefined}>{inline(b.lines[0])}</p>;
        }
      })}
    </div>
  );
}

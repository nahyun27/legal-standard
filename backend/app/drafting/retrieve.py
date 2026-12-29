"""사건과 비슷한 예시 서면 고르기(낱말 겹침 검색, BM25).

이 사건의 문진 답변·경위와 낱말이 많이 겹치는 예시가 위로 온다. 한국어는 조사·어미가 붙어 낱말이 바뀌므로
낱말을 두 글자씩 끊어(바이그램) 비교한다 — "대여금을"·"대여금은" 도 "대여"·"여금" 으로 맞는다.
[갑]·[주소] 같은 자리표시와 서면마다 늘 나오는 낱말(신청취지·채권자 등)은 IDF 로 저절로 가벼워진다.
AI·외부 호출 없음. 예시 본문을 여러 번 끊지 않게 (id, 본문) 기준으로 메모리에 담아 둔다.
"""

import math
import re
from collections import Counter

K1, B = 1.2, 0.75
_WORD = re.compile(r"[가-힣]+|[A-Za-z]+|\d+")
_PLACEHOLDER = re.compile(r"\[[^\]\n]{1,12}\]")
_cache: dict[int, tuple[object, Counter, int]] = {}


def terms(text: str) -> Counter:
    text = _PLACEHOLDER.sub(" ", text or "")
    out: Counter = Counter()
    for w in _WORD.findall(text):
        if w.isdigit():
            continue  # 금액·날짜 숫자는 사건마다 달라 비슷함의 근거가 못 된다
        if len(w) == 1:
            out[w] += 1
        else:
            out.update(w[i:i + 2] for i in range(len(w) - 1))
    return out


def _doc_terms(ex) -> tuple[Counter, int]:
    key = hash(ex.content)  # 고친 시각 없이 본문만 바뀐 경우도 다시 끊는다
    hit = _cache.get(ex.id)
    if hit and hit[0] == key:
        return hit[1], hit[2]
    tf = terms(ex.content)
    n = sum(tf.values())
    if len(_cache) > 2000:
        _cache.clear()
    _cache[ex.id] = (key, tf, n)
    return tf, n


def case_query(intake: dict | None) -> str:
    """사건에서 비교에 쓸 글: 문진 답변 값 + 의뢰인이 적은 경위 + 조건 확인 답변. 이름·연락처는 넣지 않는다."""
    intake = intake or {}
    parts: list[str] = []

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
        elif isinstance(v, str):
            parts.append(v)

    walk(intake.get("answers") or {})
    walk(intake.get("screening") or {})
    if intake.get("facts"):
        parts.append(str(intake["facts"]))
    return "\n".join(parts)


def rank(query: str, exemplars: list) -> list[tuple[float, object]]:
    """BM25 점수 높은 순. 점수가 같으면 최근에 올린 것(id 큰 것)이 먼저."""
    q = terms(query)
    docs = [(ex, *_doc_terms(ex)) for ex in exemplars]
    if not docs:
        return []
    avg = sum(n for _, _, n in docs) / len(docs) or 1
    df: Counter = Counter()
    for _, tf, _ in docs:
        df.update(t for t in q if t in tf)
    N = len(docs)
    scored = []
    for ex, tf, n in docs:
        s = 0.0
        for t, qf in q.items():
            f = tf.get(t)
            if not f:
                continue
            idf = math.log(1 + (N - df[t] + 0.5) / (df[t] + 0.5))
            s += idf * (f * (K1 + 1)) / (f + K1 * (1 - B + B * n / avg)) * min(qf, 3)
        scored.append((s, ex))
    scored.sort(key=lambda x: (-x[0], -x[1].id))
    return scored

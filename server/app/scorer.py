"""규칙 스코어러: 신호별 위험도(0~1)를 합쳐 0~100 점수와 근거를 만든다.

블로그(rule-v2)는 신호를 독립된 증거로 보고 noisy-OR로 합친다: 1 - Π(1 - 가중치 × 위험도).
가중치는 그 신호 하나만으로 올라갈 수 있는 최대치(≤0.5)라서, 신호 하나로는 '보통'까지만 가고
강한 신호가 두 개 이상 겹쳐야 '높음'(70+)이 된다. 기준값은 실제 검색 결과 블로그 180개의
분포(2026-11-29)로 맞췄다. 높음 약 3%, 보통 약 23%.

요약문·본문(글 단위)은 아직 가중합을 쓴다.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass

SCORING_VERSION = "rule-v2"


def _ramp(x: float, low: float, high: float) -> float:
    """x <= low 이면 0, x >= high 이면 1, 사이는 선형."""
    return max(0.0, min(1.0, (x - low) / (high - low)))


@dataclass(frozen=True)
class Rule:
    signal: str
    weight: float
    low: float
    high: float
    reason: Callable[[float], str]


RULES = [
    Rule("posts_per_day_30d", 0.50, 2.0, 6.0, lambda v: f"최근 30일 하루 평균 {v:.1f}개 포스팅"),
    Rule("affiliate_ratio", 0.50, 0.0, 0.6, lambda v: f"제휴 링크가 있는 글 비율 {v:.0%}"),
    Rule("machine_style", 0.45, 0.0, 1.0, lambda v: "구어 표현 없이 정형화된 '~습니다' 문체"),
    Rule("numbered_heading_ratio", 0.40, 0.3, 0.8, lambda v: "글마다 '1. 2. 3.' 번호 소제목 틀"),
    Rule(
        "template_heading_score", 0.35, 0.0, 0.5, lambda v: "목차·총정리·마무리 등 템플릿형 소제목"
    ),
    Rule(
        "title_similarity", 0.30, 0.28, 0.45, lambda v: f"제목이 정형화된 틀 반복 (유사도 {v:.2f})"
    ),
    Rule("category_entropy", 0.25, 2.0, 3.3, lambda v: "서로 관련 없는 주제를 폭넓게 다룸"),
    Rule(
        "keyword_density", 0.25, 0.10, 0.20, lambda v: f"제목 키워드를 본문에 과하게 반복 ({v:.2f})"
    ),
]
BLOG_PERSONAL_DISCOUNT = 0.4  # 경험 글 비율만큼 점수를 최대 40% 깎는다
PERSONAL_DISCOUNT = 0.15
REASON_THRESHOLD = 0.5


def level_for(score: int) -> str:
    if score < 40:
        return "low"
    if score < 70:
        return "medium"
    return "high"


SNIPPET_SCORING_VERSION = "snippet-v1"
SNIPPET_RULES = [
    Rule("sponsored", 0.35, 0.0, 1.0, lambda v: "협찬·제휴 문구가 보임"),
    Rule("hashtag_count", 0.30, 3, 10, lambda v: f"해시태그를 많이 나열 ({v:.0f}개)"),
    Rule("template_title", 0.20, 0.0, 1.0, lambda v: "총정리·TOP·추천 순위 같은 정형화된 제목"),
    Rule(
        "keyword_density",
        0.15,
        0.15,
        0.40,
        lambda v: f"제목 키워드를 요약문에 과하게 반복 ({v:.2f})",
    ),
]


ARTICLE_SCORING_VERSION = "article-v1"
ARTICLE_RULES = [
    Rule("sponsored", 0.35, 0.0, 1.0, lambda v: "협찬·제휴 문구나 제휴 링크가 있음"),
    Rule(
        "template_heading_score", 0.25, 0.0, 1.0, lambda v: "목차·총정리·마무리 등 템플릿형 소제목"
    ),
    Rule(
        "keyword_density", 0.20, 0.03, 0.10, lambda v: f"제목 키워드를 본문에 과하게 반복 ({v:.2f})"
    ),
    Rule("hashtag_count", 0.20, 3, 10, lambda v: f"해시태그를 많이 나열 ({v:.0f}개)"),
]


def score_article(signals: dict) -> tuple[int, list[str]]:
    return _score(signals, ARTICLE_RULES, noisy_or=False)


def score_snippet(signals: dict) -> tuple[int, list[str]]:
    return _score(signals, SNIPPET_RULES, noisy_or=False)


def score_blog(signals: dict) -> tuple[int, list[str]]:
    return _score(signals, RULES, noisy_or=True)


def _score(signals: dict, rules: list[Rule], *, noisy_or: bool) -> tuple[int, list[str]]:
    contributions = []
    for rule in rules:
        value = signals.get(rule.signal, 0.0)
        risk = _ramp(value, rule.low, rule.high)
        contributions.append((rule.weight * risk, risk, rule, value))

    personal = signals.get("personal_marker_ratio", 0.0)
    if noisy_or:
        total = 1 - math.prod(1 - c for c, *_ in contributions)
        total *= 1 - BLOG_PERSONAL_DISCOUNT * personal
    else:
        total = sum(c for c, *_ in contributions) - PERSONAL_DISCOUNT * personal
    score = round(max(0.0, min(1.0, total)) * 100)

    # low 판정에 위험 근거를 붙이면 초록 배지와 어긋나므로 medium 이상에서만 보여준다.
    reasons = [
        rule.reason(value)
        for _, risk, rule, value in sorted(contributions, key=lambda c: c[0], reverse=True)
        if risk >= REASON_THRESHOLD and level_for(score) != "low"
    ]
    if personal >= REASON_THRESHOLD:
        reasons.append("직접 경험을 담은 표현이 자주 등장 (감점 요인)")
    return score, reasons[:4]

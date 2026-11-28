import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.cache import LOCK_KEY, LOCK_TTL_SEC, SCORE_KEY
from app.config import settings
from app.db import Blog, CafeArticle, Feedback
from app.naver import parse_blog_post_url, parse_cafe_article_url
from app.parsers import PostContent
from app.scorer import level_for, score_article, score_snippet
from app.signals import extract_article_signals, extract_snippet_signals


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    app.state.sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    yield
    await app.state.redis.aclose()
    await engine.dispose()


app = FastAPI(title="ai-content-filter", version="0.1.0", lifespan=lifespan)
# Chrome에서 확장의 사이트 접근을 제한하면 host_permissions 예외가 빠져 CORS preflight가 생긴다.
# 확장 출처만 허용하고 웹페이지 출처는 계속 막는다.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"chrome-extension://[a-p]{32}",
    allow_methods=["GET", "POST"],
    allow_headers=["content-type"],
)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


def get_redis(request: Request) -> Redis:
    return request.app.state.redis


async def _enqueue_with_celery(blog_ids: list[str]) -> None:
    from app.worker import analyze_blog_task

    def send() -> None:
        for blog_id in blog_ids:
            analyze_blog_task.delay(blog_id)

    await run_in_threadpool(send)


def get_enqueue():
    """분석 태스크 등록 함수. 테스트에서는 이 의존성을 바꿔 끼운다."""
    return _enqueue_with_celery


async def rate_limit(request: Request) -> None:
    """IP당 분당 요청 수 제한 (고정 1분 창). 공개 서버에서 수집 대기열을 넘치게 하는 남용을 막는다.

    Caddy 뒤에서는 uvicorn --proxy-headers가 X-Forwarded-For로 실제 IP를 채운다.
    """
    redis: Redis = request.app.state.redis
    ip = request.client.host if request.client else "unknown"
    key = f"ratelimit:{ip}"
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, 60)
    if count > settings.rate_limit_per_min:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
            headers={"Retry-After": str(max(1, await redis.ttl(key)))},
        )


SessionDep = Annotated[AsyncSession, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]
EnqueueDep = Annotated[object, Depends(get_enqueue)]


# --- health ---------------------------------------------------------------


@app.get("/healthz")
async def healthz(session: SessionDep, redis: RedisDep, response: Response) -> dict:
    checks = {}
    try:
        await session.execute(text("SELECT 1"))
        checks["db"] = "ok"
    except Exception:
        checks["db"] = "error"
    try:
        await redis.ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "error"

    healthy = all(v == "ok" for v in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if healthy else "degraded", **checks}


# --- scores ---------------------------------------------------------------


class ScoreRequestItem(BaseModel):
    url: str = Field(max_length=2048)


class ScoreBatchRequest(BaseModel):
    items: list[ScoreRequestItem] = Field(min_length=1, max_length=settings.max_batch_size)


class ScoreResult(BaseModel):
    url: str
    status: Literal["ready", "pending", "invalid", "unavailable"]
    blog_id: str | None = None
    score: int | None = None
    level: Literal["low", "medium", "high"] | None = None
    reasons: list[str] = []
    source: Literal["blog", "cafe"] = "blog"
    # full: 수집한 글로 판정, snippet: 검색 결과의 제목·요약문만으로 판정
    basis: Literal["full", "snippet"] = "full"


class ScoreBatchResponse(BaseModel):
    results: list[ScoreResult]


@app.post("/v1/scores:batch", dependencies=[Depends(rate_limit)])
async def score_batch(
    body: ScoreBatchRequest, redis: RedisDep, enqueue: EnqueueDep
) -> ScoreBatchResponse:
    refs = [parse_blog_post_url(item.url) for item in body.items]
    blog_ids = sorted({ref.blog_id for ref in refs if ref})

    cached: dict[str, dict] = {}
    if blog_ids:
        values = await redis.mget([SCORE_KEY.format(b) for b in blog_ids])
        cached = {b: json.loads(v) for b, v in zip(blog_ids, values, strict=True) if v}
        # 락을 잡은 블로그만 등록해서, 여러 사용자가 동시에 검색해도 분석은 한 번만 돈다.
        to_enqueue = [
            b
            for b in blog_ids
            if b not in cached
            and await redis.set(LOCK_KEY.format(b), "1", nx=True, ex=LOCK_TTL_SEC)
        ]
        if to_enqueue:
            try:
                await enqueue(to_enqueue)
            except Exception:
                # 등록에 실패한 락이 남으면 TTL 동안 계속 pending으로만 보인다.
                await redis.delete(*(LOCK_KEY.format(b) for b in to_enqueue))
                raise

    results = []
    for item, ref in zip(body.items, refs, strict=True):
        hit = cached.get(ref.blog_id) if ref else None
        if ref is None:
            results.append(ScoreResult(url=item.url, status="invalid"))
        elif hit and hit.get("status") == "unavailable":
            results.append(ScoreResult(url=item.url, status="unavailable", blog_id=ref.blog_id))
        elif hit:
            results.append(
                ScoreResult(
                    url=item.url,
                    status="ready",
                    blog_id=ref.blog_id,
                    score=hit["score"],
                    level=level_for(hit["score"]),
                    reasons=hit.get("reasons", []),
                )
            )
        else:
            results.append(ScoreResult(url=item.url, status="pending", blog_id=ref.blog_id))
    return ScoreBatchResponse(results=results)


class SnippetItem(BaseModel):
    url: str = Field(max_length=2048)
    title: str = Field(max_length=300)
    snippet: str = Field(max_length=2000)


class SnippetScoreRequest(BaseModel):
    items: list[SnippetItem] = Field(min_length=1, max_length=settings.max_batch_size)


@app.post("/v1/snippets:score", dependencies=[Depends(rate_limit)])
async def score_snippets(body: SnippetScoreRequest) -> ScoreBatchResponse:
    """카페 글처럼 수집할 수 없는 글을 검색 결과 문구로 판정한다.

    문구는 클라이언트가 보내 조작될 수 있으므로 저장·캐시하지 않고 요청마다 계산한다.
    """
    results = []
    for item in body.items:
        if parse_cafe_article_url(item.url) is None:
            results.append(
                ScoreResult(url=item.url, status="invalid", source="cafe", basis="snippet")
            )
            continue
        score, reasons = score_snippet(extract_snippet_signals(item.title, item.snippet))
        results.append(
            ScoreResult(
                url=item.url,
                status="ready",
                score=score,
                level=level_for(score),
                reasons=reasons,
                source="cafe",
                basis="snippet",
            )
        )
    return ScoreBatchResponse(results=results)


class ArticleScoreRequest(BaseModel):
    url: str = Field(max_length=2048)
    title: str = Field(max_length=300)
    paragraphs: list[Annotated[str, Field(max_length=5000)]] = Field(max_length=1000)
    headings: list[Annotated[str, Field(max_length=300)]] = Field(default=[], max_length=200)
    links: list[Annotated[str, Field(max_length=2048)]] = Field(default=[], max_length=500)


@app.post("/v1/articles:score", dependencies=[Depends(rate_limit)])
async def score_article_body(body: ArticleScoreRequest) -> ScoreResult:
    """사용자가 연 카페 글의 본문으로 판정한다. 본문도 클라이언트가 보내므로 저장하지 않는다."""
    if parse_cafe_article_url(body.url) is None:
        return ScoreResult(url=body.url, status="invalid", source="cafe", basis="full")
    post = PostContent(
        title=body.title, paragraphs=body.paragraphs, headings=body.headings, links=body.links
    )
    score, reasons = score_article(extract_article_signals(post))
    return ScoreResult(
        url=body.url,
        status="ready",
        score=score,
        level=level_for(score),
        reasons=reasons,
        source="cafe",
        basis="full",
    )


# --- feedback -------------------------------------------------------------


class FeedbackRequest(BaseModel):
    url: str = Field(max_length=2048)
    label: Literal["spam", "ok"]
    client_id: str | None = Field(default=None, max_length=200)
    # 사용자가 본 판정. 요약문·본문 판정별 오탐을 나눠 보려고 함께 받는다.
    basis: Literal["full", "snippet"] | None = None
    score: int | None = Field(default=None, ge=0, le=100)


@app.post(
    "/v1/feedback", status_code=status.HTTP_201_CREATED, dependencies=[Depends(rate_limit)]
)
async def create_feedback(body: FeedbackRequest, session: SessionDep) -> dict:
    if ref := parse_blog_post_url(body.url):
        await session.execute(
            insert(Blog)
            .values(blog_id=ref.blog_id)
            .on_conflict_do_nothing(index_elements=["blog_id"])
        )
        target_type = "blog"
        target_id = await session.scalar(select(Blog.id).where(Blog.blog_id == ref.blog_id))
    elif cafe_ref := parse_cafe_article_url(body.url):
        await session.execute(
            insert(CafeArticle)
            .values(cafe=cafe_ref.cafe, article_id=cafe_ref.article_id)
            .on_conflict_do_nothing(index_elements=["cafe", "article_id"])
        )
        target_type = "cafe"
        target_id = await session.scalar(
            select(CafeArticle.id).where(
                CafeArticle.cafe == cafe_ref.cafe, CafeArticle.article_id == cafe_ref.article_id
            )
        )
    else:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "네이버 블로그·카페 글 URL이 아닙니다"
        )

    client_hash = hashlib.sha256(body.client_id.encode()).hexdigest() if body.client_id else None
    context = body.model_dump(include={"basis", "score"}, exclude_none=True) or None
    feedback = Feedback(
        target_type=target_type,
        target_id=target_id,
        client_hash=client_hash,
        label=body.label,
        context=context,
    )
    session.add(feedback)
    await session.commit()
    return {"id": feedback.id}

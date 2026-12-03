from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ACF_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/acf"
    redis_url: str = "redis://localhost:6379/0"
    max_batch_size: int = 30
    # IP당 분당 POST 요청 수. 검색 한 번에 배치 1회 + 재조회 최대 20회 정도라 일반 사용엔 넉넉하다.
    rate_limit_per_min: int = 60

    score_cache_ttl_sec: int = 60 * 60 * 24 * 3
    unavailable_cache_ttl_sec: int = 60 * 60
    # 속도 우선: 표본 3개(정확도 소폭 하락), 호스트당 0.5초 간격.
    # 워커 4개 기준 네이버에 최대 초당 8건.
    crawl_min_interval_sec: float = 0.5
    sample_posts: int = 3
    naver_rss_base: str = "https://rss.blog.naver.com"
    naver_post_base: str = "https://m.blog.naver.com"


settings = Settings()

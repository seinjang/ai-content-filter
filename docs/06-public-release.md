# 공개 배포 가이드

리얼로그를 누구나 설치해 쓸 수 있도록 서버를 공개하고 Chrome 웹 스토어에 등록하는 절차.

## 구성

```mermaid
flowchart LR
    EXT["Chrome 확장"] -- "HTTPS /v1/*" --> CADDY
    USER["브라우저"] -- "HTTPS / , /privacy" --> CADDY
    subgraph VPS["한국 리전 VPS (docker compose)"]
        CADDY["Caddy<br/>자동 HTTPS"] --> API["api"]
        CADDY --> SITE["site/<br/>소개·개인정보처리방침"]
        API --> REDIS[("redis")]
        API --> PG[("postgres")]
        WORKER["worker"] --> REDIS
        WORKER --> PG
    end
    WORKER -- "RSS·공개 글" --> NAVER["네이버 블로그"]
```

- 도메인 하나로 API(`/v1/*`, `/healthz`)와 정적 페이지를 함께 서비스한다.
- 한국 리전을 쓰는 이유: 워커가 네이버 블로그를 수집하므로 해외 IP보다 차단 위험이 낮다.

| 파일 | 역할 |
|---|---|
| `infra/docker-compose.prod.yml` | 운영 스택. DB·Redis 포트를 열지 않고 Caddy만 80/443 공개 |
| `infra/Caddyfile` | HTTPS 인증서 자동 발급, `/v1/*` → api, 나머지 → `site/` |
| `infra/.env.example` | `ACF_DOMAIN`, `POSTGRES_PASSWORD` |
| `site/` | 소개 페이지, 개인정보처리방침 (`/privacy`) |

## 운영 설정 (개발 환경과 다른 점)

| 항목 | 개발 | 운영 |
|---|---|---|
| DB 비밀번호 | `postgres` | `.env`의 무작위 값 |
| Postgres·Redis 포트 | 호스트에 공개 | 비공개 (컨테이너 네트워크만) |
| HTTPS | 없음 | Caddy 자동 발급 |
| API 요청 제한 | IP당 분당 60회 | 같음 (`ACF_RATE_LIMIT_PER_MIN`) |
| API 접근 로그 | 켜짐 | 꺼짐 (IP를 남기지 않음) |
| 컨테이너 로그 | 제한 없음 | 서비스별 10MB × 3개 |
| Redis 메모리 | 제한 없음 | 256MB, TTL 있는 키만 밀어냄 (Celery 대기열 보호) |
| 재시작 | 수동 | `unless-stopped` |

**요청 제한:** 공개 서버에서 수집 대기열을 넘치게 하는 남용을 막는다. 검색 한 번에 배치 요청 1회와 재조회 최대 20회 정도라 일반 사용에는 넉넉하다. 초과하면 `429`와 `Retry-After`를 돌려준다. Caddy 뒤에서 `--proxy-headers`로 실제 접속 IP를 쓴다.

## 1. 서버 준비

1. **VPS 만들기:** AWS Lightsail 서울 리전(또는 Oracle Cloud 춘천·서울)에서 Ubuntu 인스턴스를 만든다. 워커 4개와 Postgres를 함께 돌리므로 메모리 2GB 이상을 권장한다.
2. **고정 IP 연결:** 인스턴스에 고정(정적) IP를 붙인다.
3. **방화벽:** 22(SSH), 80, 443만 연다.
4. **도메인 연결:** 도메인 DNS에 A 레코드(`@` 또는 `api` 등)를 고정 IP로 추가한다.
5. **Docker 설치:**
   ```bash
   curl -fsSL https://get.docker.com | sudo sh
   sudo usermod -aG docker $USER   # 다시 로그인
   ```

### 대안: 로컬 PC + Tailscale Funnel (현재 운영 방식)

무료 VPS를 구하지 못해 초기 피드백 단계에서는 운영자 PC를 서버로 쓴다. 공유기 포트를 열지 않고, Tailscale Funnel이 고정 HTTPS 주소(`https://<기기명>.<tailnet>.ts.net`)로 받아 로컬 Caddy(HTTP)로 넘긴다. TLS는 이 PC에서 풀리므로 중계 구간 내용은 Tailscale이 볼 수 없다.

```mermaid
flowchart LR
    EXT["Chrome 확장"] -- "HTTPS" --> TS["Tailscale Funnel 중계"] --> PC["운영자 PC<br/>tailscaled → 127.0.0.1:80"] --> CADDY["Caddy (HTTP)"]
```

1. Tailscale 설치·로그인. 관리 콘솔에서 HTTPS 인증서와 Funnel을 허용한다 (처음 `tailscale funnel`을 실행하면 허용 링크가 나온다).
2. `infra/.env`: `ACF_DOMAIN=:80`, `ACF_BIND=127.0.0.1` (Caddy가 HTTP만 받고, 이 PC 밖에서는 직접 접속할 수 없다).
3. 스택 실행 (아래 2. 배포와 같은 명령) 후 `tailscale funnel --bg 80`. 설정은 재부팅 후에도 유지된다.
4. PC 절전 끄기, Docker Desktop "로그인 시 시작" 켜기. 컨테이너는 `unless-stopped`라 Docker가 뜨면 같이 뜬다.

PC가 꺼져 있으면 확장은 판정 실패를 표시한다. 사용자가 늘면 VPS로 옮기고 `extension/.env.production` 주소만 바꿔 다시 배포한다 (주소가 바뀌면 웹 스토어 업데이트가 필요하다).

## 2. 배포

```bash
git clone https://github.com/seinjang/ai-content-filter.git
cd ai-content-filter/infra
cp .env.example .env
# .env 편집: ACF_DOMAIN=도메인, POSTGRES_PASSWORD=$(openssl rand -hex 24)
docker compose -f docker-compose.prod.yml --env-file .env up -d --build
```

확인:

```bash
curl https://도메인/healthz           # {"status":"ok","db":"ok","redis":"ok"}
curl -I https://도메인/privacy        # 200
```

DNS가 아직 퍼지지 않았으면 Caddy가 인증서를 받지 못한다. `docker compose -f docker-compose.prod.yml logs caddy`로 확인하고, DNS 반영 후 `restart caddy`.

## 3. 업데이트

```bash
cd ai-content-filter && git pull
cd infra && docker compose -f docker-compose.prod.yml --env-file .env up -d --build
```

마이그레이션은 `migrate` 서비스가 자동으로 적용한다. 판정 규칙(`SCORING_VERSION`)을 바꿨다면 이전 점수 캐시를 지운다.

```bash
docker compose -f docker-compose.prod.yml exec redis sh -c \
  "redis-cli --scan --pattern 'score:blog:*' | xargs -r redis-cli del"
```

## 4. 백업

판정 이력과 피드백은 기준 보정 데이터라 잃으면 복구할 수 없다. 하루 한 번 덤프를 받는다 (crontab 예시).

```bash
0 4 * * * cd ~/ai-content-filter/infra && docker compose -f docker-compose.prod.yml exec -T postgres pg_dump -U postgres acf | gzip > ~/backup/acf-$(date +\%F).sql.gz
```

## 5. 확장 운영 빌드

확장은 빌드 시점의 `WXT_API_BASE`로 서버 주소와 권한(`host_permissions`)을 정한다.

| 빌드 | API 주소 | host_permissions |
|---|---|---|
| `WXT_API_BASE` 없음, `npm run build:local` | `http://127.0.0.1:8000` | localhost, 127.0.0.1 |
| `WXT_API_BASE=https://도메인` | 그 주소 | 그 도메인 하나 |

```bash
cd extension
echo "WXT_API_BASE=https://도메인" > .env.production   # 도메인 확정 후 커밋
npm run zip                                             # .output/*-chrome.zip 생성
```

`.env.production`은 비밀값이 아니라 공개 서버 주소이므로 저장소에 커밋한다. 커밋한 뒤에는 `npm run build`도 운영 서버를 가리키므로, 로컬 서버로 개발할 때는 `npm run dev`나 `npm run build:local`(결과물 `.output/chrome-mv3-dev`)을 쓴다.

## 6. Chrome 웹 스토어 등록

개발자 등록비(1회 $5)를 내고 [Chrome 웹 스토어 개발자 대시보드](https://chrome.google.com/webstore/devconsole)에서 zip을 올린다.

### 스토어 등록 정보

| 항목 | 내용 |
|---|---|
| 이름 | 리얼로그 |
| 요약 (132자 이내) | 네이버 검색 결과의 블로그·카페 글에 광고·양산형 의심도 배지를 붙여, 직접 경험을 담은 진짜 후기를 골라 보도록 돕습니다. |
| 카테고리 | 도구 (Tools) |
| 언어 | 한국어 |
| 아이콘 | `extension/public/icon/128.png` |
| 개인정보처리방침 URL | `https://도메인/privacy` |
| 홈페이지 URL | `https://도메인/` |

**상세 설명:**

```
네이버에서 맛집·제품 후기를 찾다 보면 광고 글이나 하루에 수십 개씩 찍어내는 양산형 글이 먼저 나와 진짜 후기를 찾기 어렵습니다. 리얼로그는 네이버 검색 결과의 블로그·카페 글 옆에 양산형 의심도를 배지로 표시해 줍니다.

■ 이렇게 보여요
· 양산형 의심 낮음 / 보통 / 높음 세 단계 배지
· 배지를 누르면 판정 근거 확인 (예: 하루 평균 7개 포스팅, 제휴 링크 비율, 정형화된 소제목·문체)
· 카페 글은 검색 요약문으로 먼저 판정하고, 글을 열면 본문으로 다시 판정

■ 이렇게 판정해요
· 블로그의 게시 빈도, 주제 분산, 제목·소제목 틀, 제휴 링크, 키워드 반복, 문체를 함께 봅니다.
· 직접 경험을 담은 표현이 많으면 점수를 낮춥니다.
· 근거 하나만으로는 '높음'이 되지 않고, 여러 근거가 겹쳐야 '높음'이 됩니다.

■ 판정이 틀렸다면
배지에서 "양산형 맞음 / 아님"을 눌러 주세요. 의견은 판정 기준 개선에만 쓰입니다.

■ 개인정보
회원 가입이 없고, 검색어·방문 기록·계정 정보를 수집하지 않습니다. 자세한 내용은 개인정보처리방침을 확인해 주세요.

※ 리얼로그는 네이버와 관련 없는 개인 프로젝트이며, 판정은 자동 추정이므로 참고용으로 사용해 주세요.
```

### 개인정보 보호 탭 답변

| 항목 | 답변 |
|---|---|
| 단일 목적 | 네이버 검색 결과의 블로그·카페 글에 광고·양산형 의심도를 표시 |
| `storage` 권한 사유 | 판정 결과를 최대 6시간 캐시해 같은 글의 서버 요청을 줄이고, 사용자 설정(API 서버 주소)을 저장 |
| 호스트 권한 사유 | 판정 서버(`https://도메인`)에 글 주소를 보내 의심도를 받아오기 위함 |
| 콘텐츠 스크립트 (search.naver.com, cafe.naver.com) | 검색 결과의 글 링크를 찾아 배지를 표시하고, 사용자가 연 카페 글 본문을 판정 |
| 원격 코드 사용 | 아니요 (서버에서 받는 것은 점수 데이터뿐) |
| 수집하는 데이터 유형 | 웹사이트 콘텐츠 (검색 결과 글 주소·제목·요약문, 사용자가 연 카페 글 본문) |
| 데이터 사용 확인 | 판매하지 않음, 단일 목적과 무관한 용도로 쓰지 않음, 신용 평가·대출 목적으로 쓰지 않음 |

### 스크린샷 (1280×800, 최소 1장, 최대 5장)

1. 네이버 블로그 검색 결과에 배지가 붙은 화면
2. '높음' 배지를 눌러 판정 근거 패널을 연 화면
3. 카페 검색 결과의 '요약' 배지 화면
4. 카페 글을 열어 본문 판정 배지가 붙은 화면

서버를 공개한 뒤 운영 빌드로 촬영한다.

## 출시 체크리스트

- [ ] 도메인 구매, DNS A 레코드 연결
- [ ] VPS 생성, `docker-compose.prod.yml` 배포, `/healthz`·`/privacy` 확인
- [ ] 백업 cron 등록
- [ ] `extension/.env.production` 작성·커밋, `npm run zip`
- [ ] 운영 빌드를 직접 설치해 블로그·카페 판정 확인
- [ ] 스크린샷 촬영
- [ ] 웹 스토어 개발자 등록, 등록 정보·개인정보 탭 작성, 심사 제출

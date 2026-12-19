# blog-hub · 안다미로 블로그 아카이브

네이버 블로그 **오늘의 지식 백과**(`fintech-andamiro`)의 글 목록을 한곳에 모은 **구글 검색 색인 허브**입니다. GitHub Pages로 서빙되며, 네이버 블로그 RSS를 바탕으로 글이 자동으로 갱신됩니다.

- 사이트 주소: <https://andamiro789-wq.github.io/blog-hub/>
- 원문 블로그: <https://blog.naver.com/fintech-andamiro>
- RSS: <https://rss.blog.naver.com/fintech-andamiro.xml>

## 왜 필요한가요?

네이버 블로그는 구글 서치 콘솔에 사이트 소유권을 직접 등록할 수 없습니다. 대신 GitHub Pages로 만든 이 허브 페이지를 서치 콘솔에 등록하면, 구글봇이 허브를 방문해 각 글의 제목·요약·원문 링크를 따라 네이버 블로그 글로 들어올 수 있습니다.

## 파일 구성

| 파일 | 설명 |
| --- | --- |
| `scripts/update_feed.py` | RSS와 보조 글 목록에서 글을 모아 `posts.json`·`index.html`·`sitemap.xml` 을 만드는 스크립트 (파이썬 표준 라이브러리만 사용) |
| `posts.json` | 현재 블로그 글 데이터(제목·발행일·카테고리·요약·태그·썸네일·원문 링크) |
| `index.html` | 반응형 글 아카이브 페이지(검색·카테고리 필터 포함) |
| `sitemap.xml` | 구글 서치 콘솔 제출용 사이트맵 |
| `robots.txt` | 전체 허용 및 사이트맵 위치 안내 |
| `github-workflow-sync-rss.yml.txt` | `.github/workflows/sync-rss.yml` 로 옮겨야 할 자동 갱신 워크플로 내용(매일 09:00·21:00 KST) |

> **자동 갱신 워크플로 상태**: GitHub 연결 앱에 `workflows` 권한이 없어 `.github/workflows/sync-rss.yml` 파일은 푸시가 거부되었습니다(`refusing to allow a GitHub App to create or update workflow ... without workflows permission`). 대신 같은 내용을 루트의 `github-workflow-sync-rss.yml.txt` 에 보관해 두었습니다. 자동 갱신을 켜려면 GitHub 웹에서 **Add file → Create new file** 로 `.github/workflows/sync-rss.yml` 파일을 만들고 이 텍스트 파일의 내용을 그대로 붙여넣어 커밋하세요.

## 동작 방식

1. **RSS** (`rss.blog.naver.com/fintech-andamiro.xml`) — 최신 50개 글의 제목·카테고리·발행시각·요약·태그·대표 이미지를 가져옵니다.
2. **글 목록 API** (`PostTitleListAsync.naver`) — RSS에 없는 오래된 글을 `logNo` 기준으로 찾습니다(현재 전체 88개 중 38개).
3. **모바일 글 페이지** (`m.blog.naver.com/fintech-andamiro/{logNo}`) — 목록 API에 없는 발행시각·카테고리 이름·요약을 보완합니다.
4. 기존 `posts.json` 과 `logNo` 기준으로 병합하고 최신순으로 정렬해 `index.html`, `sitemap.xml` 을 다시 만듭니다.

- 요약은 HTML 태그를 지우고 150자 내외로 자릅니다.
- 입력이 같으면 결과물이 같게 만들어, 새 글이 없을 때는 커밋이 생기지 않습니다.

## 직접 갱신하기

```bash
python3 scripts/update_feed.py
```

## 구글 서치 콘솔 연동 안내

1. <https://search.google.com/search-console> 에 접속해 **URL 접두어** 속성을 추가합니다.
   - `https://andamiro789-wq.github.io/blog-hub/`
2. **소유권 확인**은 둘 중 하나로 합니다.
   - **HTML 태그 방법**: 서치 콘솔이 주는 `<meta name="google-site-verification" content="...">` 의 `content` 값을 `scripts/update_feed.py` 맨 위의 `GOOGLE_SITE_VERIFICATION = ""` 에 넣고 `python3 scripts/update_feed.py` 를 실행해 `index.html` 을 다시 만든 뒤 커밋·푸시합니다.
   - **HTML 파일 방법**: 서치 콘솔에서 받은 `google********.html` 파일을 이 저장소 루트에 그대로 올리면 `https://andamiro789-wq.github.io/blog-hub/google********.html` 에서 바로 확인됩니다.
3. **Sitemaps** 메뉴에 `sitemap.xml` 을 제출합니다: `https://andamiro789-wq.github.io/blog-hub/sitemap.xml`
4. **URL 검사**에 `https://andamiro789-wq.github.io/blog-hub/` 를 넣고 **색인 요청**을 누릅니다.
5. 며칠 뒤 구글에서 `site:andamiro789-wq.github.io/blog-hub` 로 확인합니다.

### 참고 사항

- `sitemap.xml` 에는 허브 주소만 넣습니다. 사이트맵 규칙상 소유권을 확인한 도메인의 URL 만 넣는 것이 안전하며, 네이버 블로그 글 링크는 허브 페이지의 링크를 통해 구글봇이 따라갑니다.
- 썸네일은 네이버 이미지 서버(`blogthumb.pstatic.net`)를 그대로 쓰지만, 다른 사이트에서의 hotlink 가 막히지 않도록 `referrerpolicy="no-referrer"` 를 붙였습니다. 이미지를 못 불러오면 카드에서 썸네일만 조용히 빠집니다.
- GitHub Actions 예약 실행은 저장소에 60일 동안 활동이 없으면 자동으로 꺼집니다. 꺼졌다면 Actions 탭에서 워크플로를 다시 활성화하세요.

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""안다미로 블로그 아카이브(blog-hub) 갱신 스크립트.

네이버 블로그(fintech-andamiro) RSS에서 최신 글을 읽고, RSS에 없는 글은
네이버 블로그 글 목록 API로 찾아 모바일 글 페이지에서 정보를 보완한 뒤,
기존 posts.json과 병합(최신순 정렬)하여 index.html 과 sitemap.xml 을 만든다.

- 파이썬 표준 라이브러리만 사용한다.
- 결과물은 입력이 같으면 매번 같은 내용으로 생성된다(불필요한 커밋 방지).

사용법:
    python3 scripts/update_feed.py
"""

from __future__ import annotations

import email.utils
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

# --------------------------------------------------------------------------
# 설정
# --------------------------------------------------------------------------
BLOG_ID = "fintech-andamiro"
BLOG_NAME = "오늘의 지식 백과"
BLOG_URL = f"https://blog.naver.com/{BLOG_ID}"
RSS_URL = f"https://rss.blog.naver.com/{BLOG_ID}.xml"
POST_LIST_URL = (
    "https://blog.naver.com/PostTitleListAsync.naver"
    f"?blogId={BLOG_ID}&currentPage={{page}}&countPerPage={{count}}"
)
MOBILE_POST_URL = f"https://m.blog.naver.com/{BLOG_ID}/{{log_no}}"

SITE_URL = "https://andamiro789-wq.github.io/blog-hub/"
SITE_TITLE = "안다미로 블로그 아카이브 | 주식·경제·IT·자동차·생활 정보"
SITE_NAME = "안다미로 블로그 아카이브"
SITE_DESCRIPTION = (
    "안다미로의 네이버 블로그 '오늘의 지식 백과' 글 목록입니다. "
    "주식·경제·부동산·세금·정부 지원금·자동차·IT·생활 정보 글을 "
    "제목·요약·원문 링크로 모았습니다."
)

# 구글 서치 콘솔의 'HTML 태그' 인증을 쓰려면 content 값을 여기에 넣는다.
# (예: GOOGLE_SITE_VERIFICATION = "abc123..." -> <meta name="google-site-verification" ...>)
GOOGLE_SITE_VERIFICATION = ""

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 AndamiroBlogHub/1.0"
)
KST = timezone(timedelta(hours=9))

SUMMARY_LEN = 150          # 요약 최대 길이(글자)
POSTS_PER_PAGE = 30        # 글 목록 API 페이지당 개수
MAX_LIST_PAGES = 20        # 글 목록 API 최대 페이지
MAX_DETAIL_FETCH = 100     # 한 번 실행에서 모바일 글 페이지를 읽을 최대 개수
FETCH_DELAY = 0.25         # 요청 간격(초)
HTTP_TIMEOUT = 25
HTTP_RETRIES = 3

ROOT = Path(__file__).resolve().parent.parent
POSTS_PATH = ROOT / "posts.json"
INDEX_PATH = ROOT / "index.html"
SITEMAP_PATH = ROOT / "sitemap.xml"

FIELD_ORDER = [
    "log_no",
    "title",
    "url",
    "published",
    "date",
    "category",
    "category_no",
    "summary",
    "tags",
    "thumbnail",
]


# --------------------------------------------------------------------------
# 네트워크
# --------------------------------------------------------------------------
def http_get(url: str) -> bytes:
    """GET 요청 후 본문 바이트를 돌려준다. 실패하면 몇 번 다시 시도한다."""
    last_err: Exception | None = None
    for attempt in range(HTTP_RETRIES):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/xml,text/xml,text/html,application/json,*/*",
                    "Accept-Language": "ko-KR,ko;q=0.9",
                },
            )
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                return resp.read()
        except Exception as err:  # noqa: BLE001 - 재시도 후 마지막 오류를 올린다
            last_err = err
            if attempt + 1 < HTTP_RETRIES:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GET 실패: {url} ({last_err})")


# --------------------------------------------------------------------------
# 문자열 정리
# --------------------------------------------------------------------------
def strip_html(raw: str) -> str:
    """HTML 태그를 지우고 공백을 정리한다."""
    text = raw or ""
    text = re.sub(r"<img\b[^>]*>", " ", text, flags=re.I)
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[\u200b-\u200d\ufeff]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def clean_title(raw: str) -> str:
    text = strip_html(raw)
    return text.strip(" \"'")


def clean_category(raw: str) -> str:
    text = strip_html(raw)
    return text.split("#")[0].strip()


def truncate(text: str, limit: int = SUMMARY_LEN) -> str:
    """문장 경계를 우선해 limit 글자 내외로 자른다."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # 1) 문장 끝(. ! ?)이 앞쪽에 있으면 거기서 자른다.
    ends = [cut.rfind(mark) for mark in (". ", "? ", "! ")]
    idx = max(ends)
    if idx >= int(limit * 0.55):
        head = cut[: idx + 1].strip()
        # 문장 끝에 딸려 온 번호·기호(예: "1.", "·", "- ")를 걷어낸다.
        head = re.sub(
            r"(?:\s*(?:\d+[.)]|\(\d+\)|[·•▶■\-–—]))+$", "", head
        ).strip()
        if head.endswith((".", "!", "?")):
            return head
        if head:
            return head + "…"
    # 2) 아니면 단어 경계에서 자른다.
    space = cut.rfind(" ")
    if space >= int(limit * 0.7):
        cut = cut[:space]
    cut = cut.rstrip(" ,;:·-")
    cut = re.sub(r"\s*\d+[.)]$", "", cut).strip()
    return cut + "…"


def make_summary(raw: str, limit: int = SUMMARY_LEN) -> str:
    text = strip_html(raw)
    # 앞쪽 장식 기호(📌, 🔹 등)를 걷어낸다.
    text = re.sub(r"^[^\w가-힣]+", "", text).strip()
    # 원본이 말줄임표로 잘려 있었는지 기억해 둔다.
    cut_by_source = bool(re.search(r"(?:\.{2,}|…)\s*$", text))
    # 이미지 태그를 지우고 남은 말줄임표와 꼬리 번호(예: "2")를 정리한다.
    text = re.sub(r"(?:\.{2,}|…)", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+\d{1,2}$", "", text).strip()
    out = truncate(text, limit)
    if cut_by_source and out and not out.endswith((".", "!", "?", "…")):
        out = out.rstrip(" ,;:·-") + "…"
    return out


def extract_image(raw: str) -> str:
    m = re.search(r"<img\b[^>]+src=[\"']([^\"']+)[\"']", raw or "", flags=re.I)
    return html.unescape(m.group(1)).strip() if m else ""


def normalize_post(post: dict) -> dict:
    out = {}
    for key in FIELD_ORDER:
        if key == "tags":
            value = post.get("tags") or []
            if isinstance(value, str):
                value = [t.strip() for t in value.split(",") if t.strip()]
            out[key] = [str(t).strip() for t in value if str(t).strip()]
        else:
            out[key] = str(post.get(key) or "")
    out["log_no"] = str(out["log_no"])
    if not out["log_no"]:
        m = re.search(r"/(\d{6,})", out["url"])
        if m:
            out["log_no"] = m.group(1)
    if not out["url"] and out["log_no"]:
        out["url"] = f"{BLOG_URL}/{out['log_no']}"
    return out


# --------------------------------------------------------------------------
# 수집: RSS
# --------------------------------------------------------------------------
def parse_rss(xml_bytes: bytes) -> tuple[str, str, list[dict]]:
    root = ET.fromstring(xml_bytes)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("RSS에 channel 이 없습니다")
    channel_title = (channel.findtext("title") or "").strip()
    channel_desc = (channel.findtext("description") or "").strip()

    posts: list[dict] = []
    for item in channel.findall("item"):
        title = clean_title(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        guid = (item.findtext("guid") or "").strip()
        m = re.search(r"/(\d{6,})", guid) or re.search(r"/(\d{6,})", link)
        if not m:
            continue
        log_no = m.group(1)
        desc = item.findtext("description") or ""
        pub = (item.findtext("pubDate") or "").strip()
        try:
            dt = email.utils.parsedate_to_datetime(pub)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=KST)
            dt = dt.astimezone(KST)
            published = dt.isoformat(timespec="seconds")
            date = dt.date().isoformat()
        except Exception:  # noqa: BLE001
            published, date = "", ""
        tags = [t.strip() for t in (item.findtext("tag") or "").split(",") if t.strip()]
        posts.append(
            normalize_post(
                {
                    "log_no": log_no,
                    "title": title,
                    "url": f"{BLOG_URL}/{log_no}",
                    "published": published,
                    "date": date,
                    "category": clean_category(item.findtext("category") or ""),
                    "summary": make_summary(desc),
                    "tags": tags,
                    "thumbnail": extract_image(desc),
                }
            )
        )
    return channel_title, channel_desc, posts


# --------------------------------------------------------------------------
# 수집: 글 목록 API (RSS에 없는 글 찾기)
# --------------------------------------------------------------------------
def parse_add_date(value: str) -> str:
    """'2026. 12. 17.' 형태를 '2026-12-17' 로 바꾼다. 실패하면 ''."""
    m = re.match(r"\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})", value or "")
    if not m:
        return ""
    y, mo, d = (int(g) for g in m.groups())
    return f"{y:04d}-{mo:02d}-{d:02d}"


def fetch_post_list() -> list[dict]:
    """PostTitleListAsync 를 페이지별로 읽어 모든 글의 기본 정보를 돌려준다."""
    entries: list[dict] = []
    seen: set[str] = set()
    total = 0
    page = 1
    while page <= MAX_LIST_PAGES:
        raw = http_get(POST_LIST_URL.format(page=page, count=POSTS_PER_PAGE)).decode(
            "utf-8", "replace"
        )
        if page == 1:
            mt = re.search(r'"totalCount":"?(\d+)', raw)
            total = int(mt.group(1)) if mt else 0
        page_count = 0
        for chunk in raw.split('{"sellerServiceStatus"')[1:]:
            ml = re.search(r'"logNo":"(\d+)"', chunk)
            if not ml:
                continue
            log_no = ml.group(1)
            page_count += 1
            if log_no in seen:
                continue
            seen.add(log_no)
            mt2 = re.search(r'"title":"([^"]*)"', chunk)
            title = clean_title(urllib.parse.unquote_plus(mt2.group(1))) if mt2 else ""
            md = re.search(r'"addDate":"([^"]*)"', chunk)
            mc = re.search(r'"categoryNo":"(\d+)"', chunk)
            entries.append(
                {
                    "log_no": log_no,
                    "title": title,
                    "date": parse_add_date(md.group(1) if md else ""),
                    "category_no": mc.group(1) if mc else "",
                }
            )
        if page_count == 0:
            break
        if total and len(seen) >= total:
            break
        page += 1
        time.sleep(FETCH_DELAY)
    return entries


# --------------------------------------------------------------------------
# 수집: 모바일 글 페이지 (발행 시각·카테고리·요약 보완)
# --------------------------------------------------------------------------
def meta_content(raw: str, prop: str) -> str:
    pat = re.escape(prop)
    m = re.search(
        r'<meta\b[^>]*property=["\']' + pat + r'["\'][^>]*content=["\']([^"\']*)["\']',
        raw,
        flags=re.I,
    ) or re.search(
        r'<meta\b[^>]*content=["\']([^"\']*)["\'][^>]*property=["\']' + pat + r'["\']',
        raw,
        flags=re.I,
    )
    return html.unescape(m.group(1)).strip() if m else ""


def fetch_mobile_detail(log_no: str) -> dict | None:
    try:
        raw = http_get(MOBILE_POST_URL.format(log_no=log_no)).decode("utf-8", "replace")
    except Exception as err:  # noqa: BLE001
        print(f"  ! 상세 수집 실패 {log_no}: {err}")
        return None

    detail: dict = {}
    title = clean_title(meta_content(raw, "og:title"))
    if title:
        detail["title"] = title
    desc = meta_content(raw, "og:description")
    if desc:
        detail["summary"] = make_summary(desc)
    image = meta_content(raw, "og:image")
    if image:
        detail["thumbnail"] = image

    m = re.search(r'addDate="(\d{13})"', raw)
    if m:
        dt = datetime.fromtimestamp(int(m.group(1)) / 1000, tz=KST)
        detail["published"] = dt.isoformat(timespec="seconds")
        detail["date"] = dt.date().isoformat()
    else:
        m = re.search(
            r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*(\d{1,2}):(\d{2})", raw
        )
        if m:
            y, mo, d, hh, mm = (int(g) for g in m.groups())
            dt = datetime(y, mo, d, hh, mm, tzinfo=KST)
            detail["published"] = dt.isoformat(timespec="seconds")
            detail["date"] = dt.date().isoformat()

    m = re.search(
        r"categoryNo=(\d+)[^\"']*?categoryName=([^\"'&#]+)", raw
    )
    if m:
        detail["category_no"] = m.group(1)
        name = urllib.parse.unquote_plus(m.group(2)).split("#")[0].strip()
        if name:
            detail["category"] = name
    return detail


# --------------------------------------------------------------------------
# 기존 데이터 불러오기·병합
# --------------------------------------------------------------------------
def load_existing() -> dict[str, dict]:
    if not POSTS_PATH.exists():
        return {}
    try:
        data = json.loads(POSTS_PATH.read_text(encoding="utf-8"))
    except Exception as err:  # noqa: BLE001
        print(f"! posts.json 을 읽지 못했습니다({err}). 빈 목록에서 시작합니다.")
        return {}
    items = data.get("posts", []) if isinstance(data, dict) else data
    out: dict[str, dict] = {}
    for post in items:
        if isinstance(post, dict) and post.get("log_no"):
            p = normalize_post(post)
            out[p["log_no"]] = p
    return out


def merge_rss(existing: dict, rss_post: dict) -> dict:
    merged = dict(existing)
    for key in (
        "log_no",
        "title",
        "url",
        "published",
        "date",
        "category",
        "summary",
        "thumbnail",
    ):
        if rss_post.get(key):
            merged[key] = rss_post[key]
    if rss_post.get("tags"):
        merged["tags"] = rss_post["tags"]
    merged.setdefault("category_no", "")
    merged.setdefault("tags", [])
    return normalize_post(merged)


# --------------------------------------------------------------------------
# 출력: posts.json / index.html / sitemap.xml
# --------------------------------------------------------------------------
def fmt_date(date_str: str) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", date_str or "")
    if not m:
        return date_str or ""
    return f"{m.group(1)}. {int(m.group(2))}. {int(m.group(3))}."


def build_index_html(posts: list[dict]) -> str:
    e = lambda s: html.escape(str(s or ""), quote=True)  # noqa: E731
    total = len(posts)
    latest = posts[0]["published"] if posts else ""
    latest_date = posts[0]["date"] if posts else ""

    # 카테고리별 개수
    cat_counts: dict[str, int] = {}
    for p in posts:
        cat = p["category"] or "미분류"
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
    categories = sorted(cat_counts.items(), key=lambda kv: (-kv[1], kv[0]))

    chips = [f'<button type="button" class="chip is-active" data-cat="" aria-pressed="true">전체 <span>{total}</span></button>']
    for cat, cnt in categories:
        chips.append(
            f'<button type="button" class="chip" data-cat="{e(cat)}" aria-pressed="false">'
            f"{e(cat)} <span>{cnt}</span></button>"
        )

    cards = []
    ld_posts = []
    for p in posts:
        url = p["url"]
        title = p["title"]
        cat = p["category"] or "미분류"
        search_blob = " ".join(
            [title, p["summary"], cat, " ".join(p["tags"])]
        ).lower()
        thumb_html = ""
        if p["thumbnail"]:
            thumb_html = (
                f'<a class="thumb" href="{e(url)}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">'
                f'<img src="{e(p["thumbnail"])}" alt="" loading="lazy" decoding="async" '
                f'referrerpolicy="no-referrer" onerror="this.parentElement.remove()"></a>'
            )
        tags_html = ""
        if p["tags"]:
            tags_html = (
                '<p class="tags">'
                + " ".join(f'<span>#{e(t)}</span>' for t in p["tags"][:6])
                + "</p>"
            )
        cards.append(
            f'<article class="card" data-cat="{e(cat)}" data-search="{e(search_blob)}">'
            f"{thumb_html}"
            '<div class="card-body">'
            f'<div class="meta"><span class="badge">{e(cat)}</span>'
            f'<time datetime="{e(p["published"] or p["date"])}">{e(fmt_date(p["date"]))}</time></div>'
            f'<h2 class="title"><a href="{e(url)}" target="_blank" rel="noopener">{e(title)}</a></h2>'
            f'<p class="summary">{e(p["summary"])}</p>'
            f"{tags_html}"
            f'<p class="more"><a href="{e(url)}" target="_blank" rel="noopener" '
            f'aria-label="{e(title)} 네이버 블로그 원문 보기">네이버 블로그에서 보기 →</a></p>'
            "</div></article>"
        )

        ld_item = {
            "@type": "BlogPosting",
            "headline": title,
            "url": url,
            "datePublished": p["published"] or p["date"],
            "articleSection": cat,
            "description": p["summary"],
            "keywords": ", ".join(p["tags"]) if p["tags"] else None,
            "image": p["thumbnail"] or None,
        }
        ld_posts.append({k: v for k, v in ld_item.items() if v})

    jsonld = {
        "@context": "https://schema.org",
        "@type": "Blog",
        "name": SITE_NAME,
        "url": SITE_URL,
        "description": SITE_DESCRIPTION,
        "inLanguage": "ko-KR",
        "isPartOf": {
            "@type": "WebSite",
            "name": SITE_NAME,
            "url": SITE_URL,
        },
        "blogPost": ld_posts,
    }
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )

    verification_meta = ""
    if GOOGLE_SITE_VERIFICATION:
        verification_meta = (
            f'<meta name="google-site-verification" content="{e(GOOGLE_SITE_VERIFICATION)}">\n'
        )

    latest_iso = f'<time datetime="{e(latest)}">{e(fmt_date(latest_date))}</time>' if latest else ""

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(SITE_TITLE)}</title>
<meta name="description" content="{e(SITE_DESCRIPTION)}">
<meta name="robots" content="index, follow">
{verification_meta}<link rel="canonical" href="{e(SITE_URL)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{e(SITE_NAME)}">
<meta property="og:title" content="{e(SITE_TITLE)}">
<meta property="og:description" content="{e(SITE_DESCRIPTION)}">
<meta property="og:url" content="{e(SITE_URL)}">
<meta property="og:locale" content="ko_KR">
<meta name="twitter:card" content="summary">
<link rel="alternate" type="application/rss+xml" title="{e(BLOG_NAME)} RSS" href="{e(RSS_URL)}">
<link rel="sitemap" type="application/xml" href="{e(SITE_URL)}sitemap.xml">
<script type="application/ld+json">{jsonld_text}</script>
<style>
:root {{
  --bg: #f4f6f8;
  --surface: #ffffff;
  --ink: #17212b;
  --muted: #5b6774;
  --line: #e2e8ee;
  --accent: #0a8f4d;
  --accent-ink: #066b39;
  --accent-soft: #e6f5ec;
  --hero-from: #0f2e24;
  --hero-to: #16563f;
  --shadow: 0 1px 2px rgba(16, 24, 40, .05), 0 4px 14px rgba(16, 24, 40, .06);
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #0f1418;
    --surface: #171d23;
    --ink: #e7edf3;
    --muted: #9aa7b4;
    --line: #27313b;
    --accent: #38c17a;
    --accent-ink: #7fe0aa;
    --accent-soft: #173225;
    --hero-from: #0b1f18;
    --hero-to: #123a2b;
    --shadow: 0 1px 2px rgba(0, 0, 0, .4), 0 4px 14px rgba(0, 0, 0, .35);
  }}
}}
* {{ box-sizing: border-box; }}
html {{ -webkit-text-size-adjust: 100%; }}
body {{
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Pretendard",
    "Noto Sans KR", "Malgun Gothic", "맑은 고딕", "Segoe UI", Roboto, sans-serif;
  line-height: 1.6;
  word-break: keep-all;
  overflow-wrap: anywhere;
}}
a {{ color: inherit; }}
.wrap {{ width: min(1120px, 100%); margin: 0 auto; padding: 0 20px; }}

.site-header {{
  background: linear-gradient(135deg, var(--hero-from), var(--hero-to));
  color: #f3fbf6;
  padding: 40px 0 30px;
}}
.site-header .eyebrow {{
  margin: 0 0 8px;
  font-size: .84rem;
  letter-spacing: .04em;
  color: #b7e4cd;
  font-weight: 600;
}}
.site-header h1 {{ margin: 0 0 10px; font-size: clamp(1.55rem, 4vw, 2.2rem); line-height: 1.25; letter-spacing: -.01em; }}
.site-header .lede {{ margin: 0 0 18px; max-width: 760px; color: #d3ebe0; font-size: .98rem; }}
.stats {{ display: flex; flex-wrap: wrap; align-items: center; gap: 10px 18px; font-size: .9rem; color: #d3ebe0; }}
.stats strong {{ color: #ffffff; }}
.btn {{
  display: inline-block;
  padding: 9px 16px;
  border-radius: 999px;
  background: #ffffff;
  color: #0d3b2b;
  font-weight: 700;
  font-size: .88rem;
  text-decoration: none;
  transition: transform .12s ease, box-shadow .12s ease;
}}
.btn:hover {{ transform: translateY(-1px); box-shadow: 0 4px 12px rgba(0,0,0,.18); }}

.toolbar {{
  margin: 26px 0 6px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}}
#q {{
  width: 100%;
  max-width: 420px;
  padding: 11px 15px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface);
  color: var(--ink);
  font: inherit;
  font-size: .94rem;
}}
#q:focus {{ outline: 2px solid var(--accent); outline-offset: 1px; border-color: transparent; }}
.chips {{ display: flex; flex-wrap: wrap; gap: 8px; }}
.chip {{
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--muted);
  padding: 7px 12px;
  border-radius: 999px;
  font: inherit;
  font-size: .82rem;
  cursor: pointer;
  transition: background .12s ease, color .12s ease, border-color .12s ease;
}}
.chip span {{ opacity: .7; margin-left: 2px; font-variant-numeric: tabular-nums; }}
.chip:hover {{ border-color: var(--accent); color: var(--accent-ink); }}
.chip.is-active {{ background: var(--accent); border-color: var(--accent); color: #ffffff; }}
.chip.is-active span {{ opacity: .9; }}

.result-count {{ margin: 14px 0 14px; font-size: .84rem; color: var(--muted); }}

.posts {{
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(310px, 1fr));
  gap: 18px;
  padding-bottom: 40px;
}}
.card {{
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 14px;
  overflow: hidden;
  box-shadow: var(--shadow);
  transition: transform .14s ease, box-shadow .14s ease;
}}
.card:hover {{ transform: translateY(-2px); box-shadow: 0 2px 4px rgba(16,24,40,.06), 0 10px 24px rgba(16,24,40,.10); }}
.card[hidden] {{ display: none !important; }}
.thumb {{ display: block; aspect-ratio: 16 / 9; background: var(--accent-soft); overflow: hidden; }}
.thumb img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
.card-body {{ display: flex; flex-direction: column; flex: 1; padding: 16px 18px 14px; }}
.meta {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 8px; font-size: .78rem; color: var(--muted); }}
.badge {{
  display: inline-block;
  max-width: 70%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent-ink);
  font-weight: 600;
  font-size: .76rem;
}}
.title {{ margin: 0 0 8px; font-size: 1.04rem; line-height: 1.42; letter-spacing: -.005em; }}
.title a {{ text-decoration: none; color: var(--ink); }}
.title a:hover {{ color: var(--accent-ink); text-decoration: underline; text-underline-offset: 3px; }}
.summary {{ margin: 0 0 10px; font-size: .9rem; color: var(--muted); line-height: 1.68; }}
.tags {{ margin: 0 0 10px; display: flex; flex-wrap: wrap; gap: 5px 8px; font-size: .76rem; color: var(--muted); }}
.tags span {{ opacity: .85; }}
.more {{ margin: auto 0 0; font-size: .82rem; }}
.more a {{ color: var(--accent-ink); font-weight: 600; text-decoration: none; }}
.more a:hover {{ text-decoration: underline; text-underline-offset: 2px; }}

.empty {{ margin: 10px 0 50px; padding: 30px 0; text-align: center; color: var(--muted); }}

.site-footer {{ border-top: 1px solid var(--line); background: var(--surface); padding: 22px 0 30px; font-size: .82rem; color: var(--muted); }}
.site-footer p {{ margin: 4px 0; }}
.site-footer a {{ color: var(--accent-ink); }}

@media (max-width: 560px) {{
  .site-header {{ padding: 28px 0 22px; }}
  .wrap {{ padding: 0 14px; }}
  .posts {{ grid-template-columns: 1fr; gap: 14px; }}
  #q {{ max-width: none; }}
}}
</style>
</head>
<body>
<header class="site-header">
  <div class="wrap">
    <p class="eyebrow">{e(BLOG_NAME)} · 네이버 블로그 아카이브</p>
    <h1>{e(SITE_NAME)}</h1>
    <p class="lede">주식·경제·부동산·세금·정부 지원금부터 자동차·IT·생활 정보까지, 네이버 블로그에 올린 글을 한곳에 모았습니다. 제목을 누르면 네이버 블로그 원문으로 이동합니다.</p>
    <div class="stats">
      <span>글 <strong>{total}</strong>개</span>
      <span>최근 글 {latest_iso}</span>
      <a class="btn" href="{e(BLOG_URL)}" target="_blank" rel="noopener">네이버 블로그 바로가기 →</a>
    </div>
  </div>
</header>
<main class="wrap">
  <div class="toolbar">
    <input type="search" id="q" placeholder="제목·요약·태그 검색" aria-label="글 검색" autocomplete="off">
    <nav class="chips" id="chips" aria-label="카테고리 필터">
      {"".join(chips)}
    </nav>
  </div>
  <p class="result-count" id="count" aria-live="polite">전체 {total}개 글</p>
  <section class="posts" id="posts" aria-label="글 목록">
{"".join(cards)}
  </section>
  <p class="empty" id="empty" hidden>검색 결과가 없습니다.</p>
</main>
<footer class="site-footer">
  <div class="wrap">
    <p>이 페이지는 <a href="{e(RSS_URL)}">네이버 블로그 RSS</a>에서 하루 두 번(09:00·21:00 KST) 자동으로 갱신됩니다. 글 전문은 <a href="{e(BLOG_URL)}" target="_blank" rel="noopener">네이버 블로그</a>에서 확인하세요.</p>
    <p><a href="{e(SITE_URL)}sitemap.xml">sitemap.xml</a> · <a href="robots.txt">robots.txt</a></p>
  </div>
</footer>
<script>
(function () {{
  var q = document.getElementById("q");
  var chips = document.getElementById("chips");
  var cards = Array.prototype.slice.call(document.querySelectorAll(".card"));
  var countEl = document.getElementById("count");
  var empty = document.getElementById("empty");
  var activeCat = "";
  function apply() {{
    var term = (q.value || "").trim().toLowerCase();
    var shown = 0;
    cards.forEach(function (card) {{
      var okCat = !activeCat || card.getAttribute("data-cat") === activeCat;
      var okTerm = !term || (card.getAttribute("data-search") || "").indexOf(term) !== -1;
      var show = okCat && okTerm;
      card.hidden = !show;
      if (show) shown++;
    }});
    countEl.textContent = (term || activeCat ? "검색 결과 " : "전체 ") + shown + "개 글";
    empty.hidden = shown !== 0;
  }}
  chips.addEventListener("click", function (ev) {{
    var btn = ev.target.closest ? ev.target.closest(".chip") : null;
    if (!btn) return;
    activeCat = btn.getAttribute("data-cat") || "";
    Array.prototype.forEach.call(chips.querySelectorAll(".chip"), function (b) {{
      var on = b === btn;
      b.classList.toggle("is-active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    }});
    apply();
  }});
  q.addEventListener("input", apply);
}})();
</script>
</body>
</html>
"""


def build_sitemap_xml(posts: list[dict]) -> str:
    lastmod = posts[0]["date"] if posts else ""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        "  <url>",
        f"    <loc>{html.escape(SITE_URL)}</loc>",
    ]
    if lastmod:
        lines.append(f"    <lastmod>{html.escape(lastmod)}</lastmod>")
    lines += [
        "    <changefreq>daily</changefreq>",
        "    <priority>1.0</priority>",
        "  </url>",
        "</urlset>",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# 메인
# --------------------------------------------------------------------------
def main() -> int:
    print("== 안다미로 블로그 아카이브 갱신 시작 ==")
    posts_by_no: dict[str, dict] = load_existing()
    print(f"기존 posts.json: {len(posts_by_no)}개")

    rss_ok = False
    rss_posts: list[dict] = []
    rss_error = ""
    try:
        rss_bytes = http_get(RSS_URL)
        channel_title, _channel_desc, rss_posts = parse_rss(rss_bytes)
        rss_ok = True
        print(f"RSS 수집: {len(rss_posts)}개 (블로그명: {channel_title or BLOG_NAME})")
    except Exception as err:  # noqa: BLE001
        rss_error = str(err)
        print(f"! RSS 수집 실패: {err}")

    if rss_ok:
        for rp in rss_posts:
            existing = posts_by_no.get(rp["log_no"], {})
            posts_by_no[rp["log_no"]] = merge_rss(existing, rp)

    list_entries: list[dict] = []
    try:
        list_entries = fetch_post_list()
        print(f"글 목록 API: {len(list_entries)}개")
    except Exception as err:  # noqa: BLE001
        print(f"! 글 목록 API 실패: {err}")

    if not rss_ok and not list_entries and not posts_by_no:
        print("! RSS와 글 목록 API가 모두 실패했고 기존 데이터도 없습니다. 중단합니다.")
        return 1

    detail_fetched = 0
    detail_ok = 0
    added_from_list = 0
    for entry in list_entries:
        log_no = entry["log_no"]
        cur = posts_by_no.get(log_no)
        if cur is None:
            added_from_list += 1
            cur = normalize_post(
                {
                    "log_no": log_no,
                    "title": entry.get("title", ""),
                    "url": f"{BLOG_URL}/{log_no}",
                    "published": "",
                    "date": entry.get("date", ""),
                    "category": "",
                    "category_no": entry.get("category_no", ""),
                    "summary": "",
                    "tags": [],
                    "thumbnail": "",
                }
            )
            posts_by_no[log_no] = cur
        elif entry.get("category_no") and not cur.get("category_no"):
            cur["category_no"] = entry["category_no"]

        needs_detail = (
            not cur.get("summary") or not cur.get("category") or not cur.get("published")
        )
        if needs_detail and detail_fetched < MAX_DETAIL_FETCH:
            time.sleep(FETCH_DELAY)
            detail = fetch_mobile_detail(log_no)
            detail_fetched += 1
            if detail:
                detail_ok += 1
                for key in (
                    "title",
                    "summary",
                    "thumbnail",
                    "published",
                    "date",
                    "category",
                    "category_no",
                ):
                    if detail.get(key):
                        cur[key] = detail[key]
                posts_by_no[log_no] = normalize_post(cur)

    posts = [normalize_post(p) for p in posts_by_no.values() if p.get("title")]

    def sort_key(p: dict):
        stamp = p.get("published") or (p.get("date") + "T00:00:00+09:00" if p.get("date") else "")
        try:
            num = int(p.get("log_no") or 0)
        except ValueError:
            num = 0
        return (stamp, num)

    posts.sort(key=sort_key, reverse=True)

    if not posts:
        print("! 반영할 글이 없습니다. 파일을 쓰지 않고 종료합니다.")
        return 1

    # posts.json
    payload = {
        "site": SITE_URL,
        "blog": {
            "id": BLOG_ID,
            "name": BLOG_NAME,
            "url": BLOG_URL,
            "rss": RSS_URL,
        },
        "count": len(posts),
        "latest": posts[0].get("published", ""),
        "posts": posts,
    }
    POSTS_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # index.html / sitemap.xml
    INDEX_PATH.write_text(build_index_html(posts), encoding="utf-8")
    SITEMAP_PATH.write_text(build_sitemap_xml(posts), encoding="utf-8")

    print(
        f"완료: 글 {len(posts)}개 "
        f"(RSS {len(rss_posts)}개, 목록에서 추가 {added_from_list}개, "
        f"상세 보완 {detail_ok}/{detail_fetched}개)"
    )
    print(f"  - {POSTS_PATH.relative_to(ROOT)}")
    print(f"  - {INDEX_PATH.relative_to(ROOT)}")
    print(f"  - {SITEMAP_PATH.relative_to(ROOT)}")
    if not rss_ok:
        print(f"  (참고: 이번 실행에서 RSS는 실패했습니다: {rss_error})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

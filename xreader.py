#!/usr/bin/env python3
"""xreader — Extract X/Twitter post content using xAI's Grok API."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import urllib.request
import urllib.error
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional


__version__ = "0.1.0"

API_ENDPOINT = "https://api.x.ai/v1/responses"
MODEL = "grok-4-fast-non-reasoning"
CACHE_DIR = Path.home() / ".xreader"
CACHE_DB = CACHE_DIR / "cache.db"

EXTRACTION_PROMPT = (
    "Read this X post and extract the complete text content, author username, "
    "author display name, date posted, engagement metrics if visible (likes, "
    "reposts, replies, views), and whether it's part of a thread. If it's a "
    "thread, extract all posts in order.\n\n"
    "Respond ONLY with valid JSON in this exact format (no markdown fencing):\n"
    "{\n"
    '  "author_username": "@handle",\n'
    '  "author_display_name": "Display Name",\n'
    '  "text": "full post text",\n'
    '  "date": "date string",\n'
    '  "is_thread": false,\n'
    '  "thread_posts": [],\n'
    '  "metrics": {"likes": 0, "reposts": 0, "replies": 0, "views": 0}\n'
    "}\n\n"
    "If it's a thread, populate thread_posts as an array of objects with "
    '"position" (1-indexed), "text", and "date" fields. '
    "The main text field should contain the first post's text.\n\n"
    "Post URL: "
)


@dataclass
class PostMetrics:
    likes: int = 0
    reposts: int = 0
    replies: int = 0
    views: int = 0


@dataclass
class ThreadPost:
    position: int = 0
    text: str = ""
    date: str = ""


@dataclass
class PostResult:
    url: str = ""
    author: str = ""
    author_display_name: str = ""
    text: str = ""
    date: str = ""
    is_thread: bool = False
    thread_posts: list = field(default_factory=list)
    metrics: PostMetrics = field(default_factory=PostMetrics)
    error: Optional[str] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("error", None)
        return d


def normalize_url(url: str) -> str:
    """Normalize X/Twitter URLs to a canonical form."""
    url = url.strip().rstrip("/")
    # Convert twitter.com to x.com
    url = re.sub(r"https?://(www\.)?(twitter\.com|x\.com)", "https://x.com", url)
    # Remove query params and fragments
    url = re.sub(r"[?#].*$", "", url)
    return url


def cache_key(url: str) -> str:
    """Generate cache key from normalized URL."""
    return hashlib.sha256(normalize_url(url).encode()).hexdigest()


def init_cache():
    """Initialize SQLite cache database."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(CACHE_DB))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cache "
        "(key TEXT PRIMARY KEY, url TEXT, response TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
    )
    conn.commit()
    return conn


def get_cached(url: str) -> Optional[str]:
    """Get cached response for URL."""
    try:
        conn = init_cache()
        cur = conn.execute("SELECT response FROM cache WHERE key = ?", (cache_key(url),))
        row = cur.fetchone()
        conn.close()
        return row[0] if row else None
    except Exception:
        return None


def set_cached(url: str, response: str):
    """Cache response for URL."""
    try:
        conn = init_cache()
        conn.execute(
            "INSERT OR REPLACE INTO cache (key, url, response) VALUES (?, ?, ?)",
            (cache_key(url), normalize_url(url), response),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass


def call_xai(url: str, api_key: str) -> str:
    """Call xAI Responses API with x_search tool to extract post content."""
    payload = json.dumps({
        "model": MODEL,
        "input": [
            {"role": "user", "content": EXTRACTION_PROMPT + url}
        ],
        "tools": [
            {"type": "x_search"}
        ],
    }).encode()

    req = urllib.request.Request(
        API_ENDPOINT,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "xreader/0.1.0",
            "Accept": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode())
            # Extract text from the Responses API output format
            for item in data.get("output", []):
                if item.get("type") == "message":
                    for content in item.get("content", []):
                        if isinstance(content, dict) and content.get("type") == "output_text":
                            return content.get("text", "")
                        elif isinstance(content, str):
                            return content
            # Fallback: try to find any output_text in nested structures
            for item in data.get("output", []):
                content = item.get("content")
                if isinstance(content, list):
                    for c in content:
                        if isinstance(c, dict) and c.get("type") == "output_text":
                            return c.get("text", "")
            raise RuntimeError(f"No text output in response: {json.dumps(data)[:500]}")
    except urllib.error.HTTPError as e:
        body = e.read().decode() if e.fp else ""
        raise RuntimeError(f"xAI API error {e.code}: {body}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error: {e.reason}") from e


def parse_response(raw: str, url: str) -> PostResult:
    """Parse xAI API response into PostResult."""
    # Strip markdown fencing if present
    cleaned = re.sub(r"^```(?:json)?\s*", "", raw.strip())
    cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        return PostResult(url=url, text=raw, error="Failed to parse JSON response")

    metrics_data = data.get("metrics", {})
    metrics = PostMetrics(
        likes=metrics_data.get("likes", 0),
        reposts=metrics_data.get("reposts", 0),
        replies=metrics_data.get("replies", 0),
        views=metrics_data.get("views", 0),
    )

    thread_posts = []
    for tp in data.get("thread_posts", []):
        thread_posts.append(ThreadPost(
            position=tp.get("position", 0),
            text=tp.get("text", ""),
            date=tp.get("date", ""),
        ))

    return PostResult(
        url=url,
        author=data.get("author_username", ""),
        author_display_name=data.get("author_display_name", ""),
        text=data.get("text", ""),
        date=data.get("date", ""),
        is_thread=data.get("is_thread", False),
        thread_posts=thread_posts,
        metrics=metrics,
    )


def extract_post(url: str, *, api_key: str = None, use_cache: bool = True) -> PostResult:
    """Extract content from an X/Twitter post URL.

    Args:
        url: X/Twitter post URL.
        api_key: xAI API key. Defaults to XAI_API_KEY env var.
        use_cache: Whether to use cached results.

    Returns:
        PostResult with extracted content.
    """
    if api_key is None:
        api_key = os.environ.get("XAI_API_KEY", "")
    if not api_key:
        return PostResult(url=url, error="XAI_API_KEY not set")

    normalized = normalize_url(url)

    # Check cache
    if use_cache:
        cached = get_cached(normalized)
        if cached:
            return parse_response(cached, normalized)

    # Call API
    try:
        raw = call_xai(normalized, api_key)
    except RuntimeError as e:
        return PostResult(url=normalized, error=str(e))

    # Cache result
    if use_cache:
        set_cached(normalized, raw)

    return parse_response(raw, normalized)


def format_text(result: PostResult) -> str:
    """Format result as plain text."""
    if result.error:
        return f"Error: {result.error}"

    lines = []
    lines.append(f"{result.author_display_name} ({result.author})")
    lines.append(f"Date: {result.date}")
    lines.append("")
    lines.append(result.text)

    if result.is_thread and result.thread_posts:
        lines.append("")
        lines.append("--- Thread ---")
        for tp in result.thread_posts:
            lines.append(f"\n[{tp.position}] {tp.text}")
            if tp.date:
                lines.append(f"    ({tp.date})")

    m = result.metrics
    if any([m.likes, m.reposts, m.replies, m.views]):
        lines.append("")
        parts = []
        if m.likes:
            parts.append(f"♥ {m.likes:,}")
        if m.reposts:
            parts.append(f"🔁 {m.reposts:,}")
        if m.replies:
            parts.append(f"💬 {m.replies:,}")
        if m.views:
            parts.append(f"👁 {m.views:,}")
        lines.append("  ".join(parts))

    lines.append(f"\n{result.url}")
    return "\n".join(lines)


def format_markdown(result: PostResult) -> str:
    """Format result as markdown."""
    if result.error:
        return f"**Error:** {result.error}"

    lines = []
    lines.append(f"## {result.author_display_name} ({result.author})")
    lines.append(f"*{result.date}*")
    lines.append("")
    lines.append(f"> {result.text}")

    if result.is_thread and result.thread_posts:
        lines.append("")
        lines.append("### Thread")
        for tp in result.thread_posts:
            lines.append(f"\n**[{tp.position}]** {tp.text}")
            if tp.date:
                lines.append(f"*{tp.date}*")

    m = result.metrics
    if any([m.likes, m.reposts, m.replies, m.views]):
        lines.append("")
        parts = []
        if m.likes:
            parts.append(f"**♥** {m.likes:,}")
        if m.reposts:
            parts.append(f"**🔁** {m.reposts:,}")
        if m.replies:
            parts.append(f"**💬** {m.replies:,}")
        if m.views:
            parts.append(f"**👁** {m.views:,}")
        lines.append(" · ".join(parts))

    lines.append(f"\n[View on X]({result.url})")
    return "\n".join(lines)


def format_json(result: PostResult) -> str:
    """Format result as JSON."""
    return json.dumps(result.to_dict(), indent=2, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(
        description="xreader — Extract X/Twitter post content via xAI Grok API",
        epilog="Set XAI_API_KEY environment variable with your xAI API key.",
    )
    parser.add_argument("urls", nargs="+", help="X/Twitter post URL(s)")
    parser.add_argument(
        "--format", "-f",
        choices=["text", "markdown", "json"],
        default="text",
        dest="fmt",
        help="Output format (default: text)",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Bypass cache and fetch fresh",
    )
    parser.add_argument(
        "--version", "-v",
        action="version",
        version=f"xreader {__version__}",
    )

    args = parser.parse_args()

    # Load .env file if present (simple key=value parser)
    env_file = Path(__file__).parent / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

    formatter = {"text": format_text, "markdown": format_markdown, "json": format_json}[args.fmt]

    results = []
    for url in args.urls:
        result = extract_post(url, use_cache=not args.no_cache)
        results.append(result)

    if args.fmt == "json" and len(results) > 1:
        print(json.dumps([r.to_dict() for r in results], indent=2, ensure_ascii=False))
    else:
        for i, result in enumerate(results):
            if i > 0:
                print("\n" + "=" * 60 + "\n")
            print(formatter(result))

    # Exit with error if any result had an error
    if any(r.error for r in results):
        sys.exit(1)


if __name__ == "__main__":
    main()

# xreader

Extract X/Twitter post content from the command line using xAI's Grok API.

Grok has native access to X posts — no scraping, no browser automation, no Twitter API tokens. Just pass a URL and get the content.

## Features

- **CLI & Python module** — use from the terminal or import in your code
- **Zero dependencies** — pure Python standard library
- **Multiple formats** — plain text, markdown, or JSON output
- **Thread support** — automatically extracts full threads
- **Local caching** — SQLite cache avoids duplicate API calls
- **Batch processing** — pass multiple URLs at once

## Installation

```bash
git clone https://github.com/NYTEMODEONLY/xreader.git
cd xreader
```

No `pip install` needed — zero external dependencies.

## Setup

You need an xAI API key. Get one at [console.x.ai](https://console.x.ai/).

```bash
# Option 1: Environment variable
export XAI_API_KEY=your-key-here

# Option 2: .env file in the xreader directory
cp .env.example .env
# Edit .env with your key
```

## CLI Usage

```bash
# Basic — plain text output
python3 xreader.py https://x.com/elonmusk/status/123456789

# Markdown output
python3 xreader.py https://x.com/user/status/123456 --format markdown

# JSON output
python3 xreader.py https://x.com/user/status/123456 --format json

# Multiple posts
python3 xreader.py URL1 URL2 URL3

# Skip cache (fresh fetch)
python3 xreader.py https://x.com/user/status/123456 --no-cache
```

## Python Module

```python
from xreader import extract_post

result = extract_post("https://x.com/user/status/123456")

print(result.text)           # Post content
print(result.author)         # @username
print(result.date)           # Date posted
print(result.is_thread)      # True if thread
print(result.metrics.likes)  # Engagement metrics
print(result.thread_posts)   # List of ThreadPost objects (if thread)

# Pass API key explicitly
result = extract_post(url, api_key="xai-...")

# Skip cache
result = extract_post(url, use_cache=False)
```

## Output Example

```
Elon Musk (@elonmusk)
Date: Mar 15, 2026

The thing about X is that it's basically the town square of the internet.

♥ 42,000  🔁 5,200  💬 3,100  👁 12,000,000

https://x.com/elonmusk/status/123456789
```

## Caching

Results are cached in `~/.xreader/cache.db` (SQLite). Posts don't change, so cache is indefinite.

- Cache is keyed by normalized URL (twitter.com → x.com, strips query params)
- Use `--no-cache` to force a fresh API call
- Delete `~/.xreader/cache.db` to clear all cache

## How It Works

xreader uses xAI's **Responses API** (`/v1/responses`) with the built-in `x_search` tool. This gives Grok native, real-time access to X/Twitter content — no scraping, no browser automation, no Twitter API tokens required.

**Model:** `grok-4-fast-non-reasoning`

> **Important:** The `x_search` built-in tool requires a **grok-4 family** model. Older models (grok-3, grok-3-mini) do not support server-side tools and will return hallucinated content instead of real post data.

## Cost

xAI API pricing applies. Each extraction costs a few cents depending on post length. Caching ensures you never pay twice for the same post. Long threads cost more due to higher token output.

## Contributing

PRs welcome. Keep it simple — zero dependencies is a feature.

## License

MIT

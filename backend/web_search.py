"""SearXNG client. The service is optional and only queried with user consent."""
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import config


class SearchError(RuntimeError):
    pass


def search(query, limit=None):
    limit = limit or config.WEB_SEARCH_RESULTS
    params = urlencode({"q": query, "format": "json", "language": "en", "safesearch": 1})
    url = f"{config.SEARXNG_URL.rstrip('/')}/search?{params}"
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "CourseMate/1.0"})
    try:
        with urlopen(request, timeout=config.WEB_SEARCH_TIMEOUT) as response:
            payload = json.load(response)
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise SearchError(f"SearXNG search failed: {exc}") from exc

    hits = []
    for result in payload.get("results", []):
        title = str(result.get("title") or result.get("url") or "Web result").strip()
        result_url = str(result.get("url") or "").strip()
        snippet = str(result.get("content") or "").strip()
        if not result_url or not snippet:
            continue
        hits.append({
            "text": f"{title}\n{snippet}",
            "source": title,
            "source_url": result_url,
            "file_id": None,
            "similarity": 1.0,
            "source_type": "web",
        })
        if len(hits) >= limit:
            break
    return hits

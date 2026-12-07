"""Web search, fetch, and lookup tools (extracted from tools/__init__.py).

Provides DuckDuckGo HTML search, webpage fetching, weather, news headlines,
and time zone lookup. All names are re-exported from
``celina_pkg.tools.__init__`` for backward compatibility.
"""

import datetime
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse
from zoneinfo import ZoneInfo

import defusedxml.ElementTree as ET  # defusedxml: prevents XXE and other XML attacks on untrusted input (audit B314)

from celina_pkg import config, net_policy


class _DDGParser(HTMLParser):
    """DuckDuckGo HTML search result parser."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._cur_title = ""
        self._cur_href = ""
        self._cur_snippet = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._in_title = True
            self._cur_title = ""
            raw_href = attr_map.get("href") or ""
            if "uddg=" in raw_href:
                qs = parse_qs(urlparse(raw_href).query)
                uddg_vals = qs.get("uddg", [raw_href])
                self._cur_href = unquote(str(uddg_vals[0]) if uddg_vals else raw_href)
            else:
                self._cur_href = raw_href
        elif tag in {"a", "div", "span"} and "result__snippet" in cls:
            self._in_snippet = True
            self._cur_snippet = ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
            self.results.append(
                {"title": self._cur_title.strip(), "url": self._cur_href.strip(), "snippet": ""},
            )
        elif self._in_snippet and tag in {"a", "div", "span"}:
            self._in_snippet = False
            if self.results:
                self.results[-1]["snippet"] = self._cur_snippet.strip()

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._cur_title += data
        elif self._in_snippet:
            self._cur_snippet += data


class _PlainTextParser(HTMLParser):
    """Strips HTML tags, keeping only visible text chunks."""

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            text = data.strip()
            if text:
                self.chunks.append(text)


_BROWSER_UA = "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:136.0) Gecko/20100101 Firefox/136.0"


def _search_ddg_html(q: str) -> list[dict[str, str]]:
    headers = {
        "User-Agent": _BROWSER_UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    }
    for endpoint in ("https://html.duckduckgo.com/html/", "https://lite.duckduckgo.com/lite/"):
        try:
            url_with_q = f"{endpoint}?q={quote(q)}"
            resp = net_policy.safe_get(
                url_with_q,
                allow_redirects=False,
                max_bytes=500_000,
                timeout=(5.0, 8.0),
                allowed_content_types={"text/html", "application/xhtml+xml"},
                headers=headers,
            )
            body = resp.text or ""
            low = body.lower()
            if resp.status_code != 200 or "anomaly-modal" in low:
                continue
            parser = _DDGParser()
            parser.feed(body)
            if parser.results:
                return parser.results
        except (net_policy.URLPolicyError, net_policy.OfflineError, OSError, ValueError):
            continue
    return []


def _search_fallback_apis(q: str) -> list[dict[str, str]]:
    """Fallback search via public JSON APIs when DDG HTML is blocked."""
    results: list[dict[str, str]] = []
    try:
        resp = net_policy.safe_get(
            f"https://api.duckduckgo.com/?q={quote(q)}&format=json&no_html=1&no_redirect=1",
            allow_redirects=True,
            max_bytes=200_000,
            timeout=(5.0, 8.0),
            allowed_content_types={"application/json"},
            headers={"User-Agent": _BROWSER_UA},
        )
        data = resp.json() if resp.text else {}
        abstract = str(data.get("AbstractText") or "").strip()
        if abstract:
            results.append(
                {
                    "title": str(data.get("Heading") or q),
                    "url": str(data.get("AbstractURL") or ""),
                    "snippet": abstract,
                }
            )
        for topic in (data.get("RelatedTopics") or [])[:5]:
            if isinstance(topic, dict) and topic.get("Text"):
                results.append(
                    {
                        "title": str(topic.get("Text") or "")[:100],
                        "url": str(topic.get("FirstURL") or ""),
                        "snippet": str(topic.get("Text") or "")[:200],
                    }
                )
    except (net_policy.URLPolicyError, net_policy.OfflineError, OSError, ValueError):
        pass
    return results


def web_search(query: str) -> str:
    """Web search via DuckDuckGo HTML with public-API fallback."""
    q = (query or "").strip()
    if not q:
        return "Please provide a search query."
    try:
        net_policy.check_web_comms_allowed("web_search", url=q)
    except (net_policy.OfflineError, net_policy.URLPolicyError):
        return "Web search is disabled (web_comms enabled=false). Enable it in ~/.config/celina/env to search."
    results = _search_ddg_html(q)
    if not results:
        results = _search_fallback_apis(q)
    if not results:
        return f"No results found for '{q}'."
    lines = [f"Search results for '{q}':"]
    for i, r in enumerate(results[:8], 1):
        title = r.get("title", "") or "(no title)"
        url = r.get("url", "")
        snippet = r.get("snippet", "") or ""
        lines.append(f"{i}. {title}")
        if url:
            lines.append(f"   {url}")
        if snippet:
            lines.append(f"   {snippet[:200]}")
        lines.append("")
    return "\n".join(lines)


def fetch_webpage(url: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Fetch a webpage URL and return visible text (plain-text extraction)."""
    resolved = resolver(url) if resolver else url
    try:
        net_policy.check_web_comms_allowed("fetch_webpage", url=resolved)
    except (net_policy.OfflineError, net_policy.URLPolicyError):
        return "Web fetch is disabled (web_comms enabled=false)."
    try:
        resp = net_policy.safe_get(
            resolved,
            allow_redirects=True,
            max_bytes=1_000_000,
            timeout=(5.0, 10.0),
            allowed_content_types={"text/html", "application/xhtml+xml"},
            headers={"User-Agent": _BROWSER_UA},
        )
    except (net_policy.URLPolicyError, net_policy.OfflineError, OSError, ValueError) as exc:
        return f"Error fetching '{url}': {exc}"
    parser = _PlainTextParser()
    parser.feed(resp.text or "")
    text = "\n".join(parser.chunks)
    if not text:
        return f"No readable text extracted from '{url}'."
    return text[:5000] + ("...[truncated]" if len(text) > 5000 else "")


def fetch_url_text(url: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Fetch URL text content (alias for fetch_webpage with text focus)."""
    return fetch_webpage(url, resolver=resolver)


def get_weather(city: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Current weather for a city via public weather API."""
    city = (city or "").strip()
    if not city:
        return "Please provide a city name."
    try:
        net_policy.check_web_comms_allowed("get_weather", url=city)
    except (net_policy.OfflineError, net_policy.URLPolicyError):
        return "Weather lookup is disabled (web_comms enabled=false)."
    try:
        resp = net_policy.safe_get(
            f"https://wttr.in/{quote(city)}?format=%C+%t+%h+%w",
            allow_redirects=True,
            max_bytes=10_000,
            timeout=(5.0, 8.0),
            allowed_content_types={"text/plain"},
            headers={"User-Agent": _BROWSER_UA},
        )
        text = (resp.text or "").strip()
        if text:
            return f"Weather in {city}: {text}"
        return f"No weather data for '{city}'."
    except (net_policy.URLPolicyError, net_policy.OfflineError, OSError, ValueError) as exc:
        return f"Weather lookup failed for '{city}': {exc}"


def get_news_headlines(topic: str = "world", resolver: net_policy.ResolverFn | None = None) -> str:
    """Top news headlines for a topic (best-effort public RSS)."""
    topic = (topic or "world").strip()
    try:
        net_policy.check_web_comms_allowed("get_news_headlines", url=topic)
    except (net_policy.OfflineError, net_policy.URLPolicyError):
        return "News lookup is disabled (web_comms enabled=false)."
    try:
        resp = net_policy.safe_get(
            f"https://news.google.com/rss/search?q={quote(topic)}",
            allow_redirects=True,
            max_bytes=200_000,
            timeout=(5.0, 8.0),
            allowed_content_types={"application/xml", "text/xml"},
            headers={"User-Agent": _BROWSER_UA},
        )
        import xml.etree.ElementTree as stdlib_ET

        root = stdlib_ET.fromstring(resp.text or "")
        items = root.findall(".//item")[:5]
        if not items:
            return f"No headlines found for '{topic}'."
        lines = [f"Top headlines for '{topic}':"]
        for item in items:
            title = item.findtext("title") or ""
            if title:
                lines.append(f"- {title}")
        return "\n".join(lines)
    except (net_policy.URLPolicyError, net_policy.OfflineError, OSError, ValueError) as exc:
        return f"News lookup failed for '{topic}': {exc}"


def get_current_time_zone(city: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Current local time for a city via IANA time zone lookup."""
    city = (city or "").strip()
    if not city:
        return "Please provide a city name."
    # Best-effort city→timezone mapping for common cities
    tz_map: dict[str, str] = {
        "new york": "America/New_York",
        "london": "Europe/London",
        "tokyo": "Asia/Tokyo",
        "sydney": "Australia/Sydney",
        "mumbai": "Asia/Kolkata",
        "delhi": "Asia/Kolkata",
        "bangalore": "Asia/Kolkata",
        "paris": "Europe/Paris",
        "berlin": "Europe/Berlin",
        "utc": "UTC",
    }
    clean_city = city.lower().strip()
    tz_name = tz_map.get(clean_city, clean_city.replace(" ", "_"))
    try:
        now = datetime.datetime.now(ZoneInfo(tz_name))
        return f"Current time in {clean_city} ({tz_name}): {now.strftime('%Y-%m-%d %H:%M:%S %Z (UTC%z)')}"
    except Exception as exc:
        return f"Time zone lookup failed for '{clean_city}': {exc}"

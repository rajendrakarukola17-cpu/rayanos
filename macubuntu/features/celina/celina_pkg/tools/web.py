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
from celina_pkg.tools.metadata import tool
from celina_pkg import cache


class _DDGParser(HTMLParser):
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
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "svg"} and self._skip_depth > 0:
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
            if (
                resp.status_code != 200
                or "anomaly-modal" in low
                or "challenge-form" in low
                or "botnet" in low
            ):
                continue
            parser = _DDGParser()
            parser.feed(body)
            top = [r for r in parser.results if r.get("title")][:5]
            if top:
                return top
        except Exception:  # noqa: S112  # Intentional: catch-and-continue for optional dependency; failure is non-fatal
            continue
    return []


def _search_fallback_apis(q: str) -> list[dict[str, str]]:
    """Zero-key fallbacks (Wikipedia Opensearch + HN Algolia) via centralized SSRF-safe net_policy."""
    headers = {"User-Agent": _BROWSER_UA, "Accept": "application/json"}
    results: list[dict[str, str]] = []
    # 1. Wikipedia Opensearch
    try:
        wiki_url = f"https://en.wikipedia.org/w/api.php?action=opensearch&search={quote(q)}&limit=3&namespace=0&format=json"
        r = net_policy.safe_get(
            wiki_url,
            allow_redirects=False,
            max_bytes=250_000,
            timeout=(4.0, 6.0),
            allowed_content_types={"application/json"},
            headers=headers,
        )
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, list) and len(data) >= 4:
                titles, descs, urls = data[1], data[2], data[3]
                for title, desc, url in zip(titles, descs, urls, strict=False):  # noqa: B905  # zip of JSON array slices may differ in length; intentional non-strict zip
                    results.append(
                        {
                            "title": f"{title} (Wikipedia)",
                            "url": str(url),
                            "snippet": str(desc or ""),
                        }
                    )
    except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
        pass

    # 2. HackerNews Algolia
    try:
        hn_url = f"https://hn.algolia.com/api/v1/search?query={quote(q)}&hitsPerPage=3&tags=story"
        r = net_policy.safe_get(
            hn_url,
            allow_redirects=False,
            max_bytes=250_000,
            timeout=(4.0, 6.0),
            allowed_content_types={"application/json"},
            headers=headers,
        )
        if r.status_code == 200:
            for hit in (r.json().get("hits") or [])[:3]:
                title = (hit.get("title") or "").strip()
                url = (
                    hit.get("url")
                    or f"https://news.ycombinator.com/item?id={hit.get('objectID', '')}"
                ).strip()
                if title:
                    results.append(
                        {
                            "title": title,
                            "url": url,
                            "snippet": f"HN discussion ({hit.get('points', 0)} pts, {hit.get('num_comments', 0)} comments)",
                        },
                    )
    except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
        pass
    return results[:5]


def web_search(query: str) -> str:
    q = query.strip()
    if not q:
        return "Provide a search query."
    net_policy.check_web_comms_allowed("web_search", q)
    sc = cache.get_cache()
    hit = sc.get("web_search", q)
    if hit is not None:
        return hit[0]  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    try:
        top = _search_ddg_html(q)
        if not top:
            top = _search_fallback_apis(q)
        if not top:
            return f"No web results found for '{q}'."
        result = "\n".join(
            f"{idx}. {r['title']}\n   URL: {r['url']}\n   {r['snippet']}"
            for idx, r in enumerate(top, 1)
        )
        sc.set("web_search", q, result)
        return result
    except Exception as exc:
        return f"Web search failed: {exc}"


@tool(name="fetch_webpage", tier=1, domain="web_comms", opt_in=True)
def fetch_webpage(url: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Fetches a public HTTPS webpage strictly via centralized net_policy (opt-in web_comms + anti-SSRF)."""
    net_policy.check_web_comms_allowed("fetch_webpage", url)
    try:
        net_policy.validate_public_url(url, resolver=resolver)
    except net_policy.URLPolicyError as exc:
        return f"Blocked by network policy: {exc}"
    sc = cache.get_cache()
    hit = sc.get("fetch_webpage", url)
    if hit is not None:
        return hit[0]  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    try:
        resp = net_policy.safe_get(
            url,
            allow_redirects=True,
            max_redirects=3,
            max_bytes=512_000,
            timeout=(5.0, 10.0),
            allowed_content_types={
                "text/html",
                "text/plain",
                "application/xhtml+xml",
                "application/json",
                "text/markdown",
            },
            headers={"User-Agent": _BROWSER_UA},
            resolver=resolver,
        )
        if resp.status_code >= 400:
            return f"Failed to fetch webpage: HTTP {resp.status_code}"
        parser = _PlainTextParser()
        parser.feed(resp.text[:150000])
        text = " ".join(parser.chunks)
        result = text[:3500] + ("...[truncated]" if len(text) > 3500 else "")
        sc.set("fetch_webpage", url, result)
        return result
    except net_policy.URLPolicyError as exc:
        return f"Blocked by network policy: {exc}"
    except Exception as exc:
        return f"Failed to fetch webpage: {exc}"


@tool(name="fetch_url_text", tier=1, domain="web_comms", opt_in=True)
def fetch_url_text(url: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Opt-in live-data tool: fetches cleaned plain text from a public HTTPS URL via net_policy."""
    net_policy.check_web_comms_allowed("fetch_url_text", url)
    return fetch_webpage(url, resolver=resolver)  # type: ignore[no-any-return]  # returns Any from external API; cast at call site


@tool(name="get_weather", tier=1, domain="web_comms", opt_in=True)
def get_weather(city: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Opt-in live-data tool: fetches live weather conditions for a city over HTTPS."""
    clean_city = (city or "").strip()
    if not clean_city:
        return "Provide a city name for weather lookup."
    url = f"https://wttr.in/{quote(clean_city)}?format=j1"
    net_policy.check_web_comms_allowed("get_weather", url)
    try:
        resp = net_policy.safe_get(
            url,
            allow_redirects=False,
            max_bytes=256_000,
            timeout=(5.0, 10.0),
            allowed_content_types={"application/json", "text/plain"},
            headers={"User-Agent": _BROWSER_UA},
            resolver=resolver,
        )
        if resp.status_code >= 400:
            return f"Weather lookup failed: HTTP {resp.status_code}"
        data = resp.json()
        cur = (data.get("current_condition") or [{}])[0]
        temp_c = cur.get("temp_C", "?")
        feels_c = cur.get("FeelsLikeC", temp_c)
        hum = cur.get("humidity", "?")
        wind = cur.get("windspeedKmph", "?")
        desc_list = cur.get("weatherDesc") or [{}]
        desc = (
            desc_list[0].get("value", "Unknown")
            if isinstance(desc_list[0], dict)
            else str(desc_list[0])
        )
        return f"Weather in {clean_city}: {desc}, {temp_c}°C (feels like {feels_c}°C), humidity {hum}%, wind {wind} km/h."
    except net_policy.URLPolicyError as exc:
        return f"Blocked by network policy: {exc}"
    except Exception as exc:
        return f"Weather lookup failed: {exc}"


@tool(name="get_news_headlines", tier=1, domain="web_comms", opt_in=True)
def get_news_headlines(topic: str = "world", resolver: net_policy.ResolverFn | None = None) -> str:
    """Opt-in live-data tool: fetches top recent news headlines for a topic over HTTPS RSS."""
    clean_topic = (topic or "world").strip() or "world"
    url = f"https://news.google.com/rss/search?q={quote(clean_topic)}&hl=en-US&gl=US&ceid=US:en"
    net_policy.check_web_comms_allowed("get_news_headlines", url)
    try:
        resp = net_policy.safe_get(
            url,
            allow_redirects=True,
            max_redirects=2,
            max_bytes=512_000,
            timeout=(5.0, 10.0),
            allowed_content_types={
                "application/rss+xml",
                "application/xml",
                "text/xml",
                "text/html",
            },
            headers={"User-Agent": _BROWSER_UA},
            resolver=resolver,
        )
        if resp.status_code >= 400:
            return f"News lookup failed: HTTP {resp.status_code}"
        root = ET.fromstring(resp.text)
        items = root.findall(".//item")[:5]
        if not items:
            return f"No news headlines found for '{clean_topic}'."
        lines = [f"Top headlines for '{clean_topic}':"]
        for idx, item in enumerate(items, 1):
            title = (item.findtext("title") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            lines.append(f"{idx}. {title}" + (f" ({pub})" if pub else ""))
        return "\n".join(lines)
    except net_policy.URLPolicyError as exc:
        return f"Blocked by network policy: {exc}"
    except Exception as exc:
        return f"News lookup failed: {exc}"


_CITY_TIMEZONE_MAP: dict[str, str] = {
    "hyderabad": "Asia/Kolkata",
    "bengaluru": "Asia/Kolkata",
    "bangalore": "Asia/Kolkata",
    "mumbai": "Asia/Kolkata",
    "delhi": "Asia/Kolkata",
    "kolkata": "Asia/Kolkata",
    "chennai": "Asia/Kolkata",
    "london": "Europe/London",
    "new york": "America/New_York",
    "san francisco": "America/Los_Angeles",
    "los angeles": "America/Los_Angeles",
    "tokyo": "Asia/Tokyo",
    "singapore": "Asia/Singapore",
    "sydney": "Australia/Sydney",
    "paris": "Europe/Paris",
    "berlin": "Europe/Berlin",
    "dubai": "Asia/Dubai",
    "utc": "UTC",
}


@tool(name="get_current_time_zone", tier=1, domain="web_comms", opt_in=True)
def get_current_time_zone(city: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Opt-in live-data tool: fetches live current time & time zone details for a city/IANA zone."""
    clean_city = (city or "").strip()
    if not clean_city:
        return "Provide a city or IANA timezone name (e.g. 'Tokyo' or 'Asia/Kolkata')."
    tz_name = _CITY_TIMEZONE_MAP.get(clean_city.lower(), clean_city)
    url = f"https://timeapi.io/api/time/current/zone?timeZone={quote(tz_name)}"
    net_policy.check_web_comms_allowed("get_current_time_zone", url)
    try:
        resp = net_policy.safe_get(
            url,
            allow_redirects=False,
            max_bytes=64_000,
            timeout=(5.0, 10.0),
            allowed_content_types={"application/json", "text/plain"},
            headers={"User-Agent": _BROWSER_UA},
            resolver=resolver,
        )
        if resp.status_code < 400:
            data = resp.json()
            dt_str = (
                data.get("dateTime") or f"{data.get('date', '')} {data.get('time', '')}".strip()
            )
            resolved_tz = data.get("timeZone") or tz_name
            return f"Current time in {clean_city} ({resolved_tz}): {dt_str}"
    except net_policy.URLPolicyError as exc:
        return f"Blocked by network policy: {exc}"
    except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
        pass
    try:
        now = datetime.datetime.now(ZoneInfo(tz_name))
        return f"Current time in {clean_city} ({tz_name}): {now.strftime('%Y-%m-%d %H:%M:%S %Z (UTC%z)')}"
    except Exception as exc:
        return f"Time zone lookup failed for '{clean_city}': {exc}"

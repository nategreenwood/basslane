"""Read a text tab from a web page the user links to (one request, for their own practice).

Ultimate Guitar pages carry the tab in a JSON blob; BigBassTabs in a <pre class="song"> with <br> line
breaks and &mdash; for every dash; other sites usually put text tabs in <pre> blocks.
"""
from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlparse

MAX_BYTES = 4 * 1024 * 1024
USER_AGENT = "BassLane/0.1 (personal bass practice tool; fetches one page on request)"


class TabLinkError(ValueError):
    pass


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read(MAX_BYTES + 1)
            charset = resp.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429):
            raise TabLinkError(f"The site refused the request ({e.code}). Open the page, copy the tab "
                               "and paste it instead.") from e
        raise TabLinkError(f"The page couldn't be loaded ({e.code}).") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise TabLinkError(f"The page couldn't be loaded: {getattr(e, 'reason', e)}") from e
    if len(data) > MAX_BYTES:
        raise TabLinkError("That page is too large to be a tab.")
    return data.decode(charset, "replace")


def _ultimate_guitar(page: str) -> dict:
    m = re.search(r'class="js-store"\s+data-content="([^"]*)"', page)
    if not m:
        raise TabLinkError("Couldn't find the tab on this Ultimate Guitar page.")
    data = json.loads(html.unescape(m.group(1)))["store"]["page"]["data"]
    info = data.get("tab") or {}
    view = data.get("tab_view") or {}
    content = ((view.get("wiki_tab") or {}).get("content")) or ""
    if not content.strip():
        kind = info.get("type") or "This"
        raise TabLinkError(f"{kind} pages don't have a text tab to read (Pro and Official tabs are played "
                           "in Ultimate Guitar's own player). Pick a 'Bass Tabs' version.")
    tuning = (((view.get("meta") or {}).get("tuning") or {}).get("value") or "").split()
    return {
        "text": content,
        "title": info.get("song_name") or "",
        "artist": info.get("artist_name") or "",
        "kind": info.get("type") or "",
        "tuning": tuning or None,
        "site": "Ultimate Guitar",
    }


def _pre_text(block: str) -> str:
    """The text of a <pre> block: <br> as line breaks, other tags dropped, entities decoded."""
    text = re.sub(r"<br\s*/?>\r?\n?", "\n", block, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _bigbasstabs(page: str) -> dict:
    m = re.search(r'<pre[^>]*class="[^"]*\bsong\b[^"]*"[^>]*>(.*?)</pre>', page, flags=re.S | re.I)
    if not m:
        raise TabLinkError("Couldn't find the tab on this BigBassTabs page. Open a song's tab page "
                           "(…/artist_bass_tabs/song.html), not a list or search page.")
    artist = title = ""
    # the page heading reads "Artist — Song bass tabs" (with an icon <span> inside)
    for h in re.findall(r"<h[12][^>]*>(.*?)</h[12]>", page, flags=re.S | re.I):
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", h)).split())
        hm = re.fullmatch(r"(.+?)\s+\u2014\s+(.+?)\s+bass tabs?", text, flags=re.I)
        if hm:
            artist, title = hm.group(1), hm.group(2)
            break
    return {"text": _pre_text(m.group(1)), "title": title, "artist": artist, "kind": "Bass Tabs",
            "tuning": None, "site": "BigBassTabs"}


def _generic(page: str, host: str) -> dict:
    blocks = re.findall(r"<pre[^>]*>(.*?)</pre>", page, flags=re.S | re.I)
    text = "\n\n".join(blocks) if blocks else re.sub(r"<(script|style)[^>]*>.*?</\1>", "", page, flags=re.S | re.I)
    text = _pre_text(text)
    title = re.search(r"<title[^>]*>(.*?)</title>", page, flags=re.S | re.I)
    return {"text": text, "title": html.unescape(title.group(1)).strip() if title else "", "artist": "",
            "kind": "", "tuning": None, "site": host}


def fetch_tab(url: str) -> dict:
    """{text, title, artist, kind, tuning (names low to high, or None), site} for a tab page."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise TabLinkError("The link must start with http:// or https://")
    page = _get(url)
    host = parsed.hostname.lower()
    if host == "ultimate-guitar.com" or host.endswith(".ultimate-guitar.com"):
        return _ultimate_guitar(page)
    if host == "bigbasstabs.com" or host.endswith(".bigbasstabs.com"):
        return _bigbasstabs(page)
    return _generic(page, host.removeprefix("www."))

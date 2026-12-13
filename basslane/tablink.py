"""Read a text tab from a web page the user links to (one request, for their own practice).

Ultimate Guitar pages carry the tab in a JSON blob; BigBassTabs in a <pre class="song"> with <br> line
breaks and &mdash; for every dash; other sites usually put text tabs in <pre> blocks.

guitarprotabs.org serves Guitar Pro files instead: a song page lists its versions (structured data plus a
download count per row) and each version page has a plain ".../download" link to the file.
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
    data, headers = _get_bytes(url, "text/html,*/*")
    return data.decode(headers.get_content_charset() or "utf-8", "replace")


def _get_bytes(url: str, accept: str = "*/*"):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read(MAX_BYTES + 1)
            headers = resp.headers
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429):
            raise TabLinkError(f"The site refused the request ({e.code}). Open the page, copy the tab "
                               "and paste it instead.") from e
        raise TabLinkError(f"The page couldn't be loaded ({e.code}).") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise TabLinkError(f"The page couldn't be loaded: {getattr(e, 'reason', e)}") from e
    if len(data) > MAX_BYTES:
        raise TabLinkError("That page is too large to be a tab.")
    return data, headers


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


# ---------- guitarprotabs.org: Guitar Pro files ----------

GP_SITE = "GuitarProTabs"
GP_EXTS = (".gp3", ".gp4", ".gp5")   # what pyguitarpro reads; .gp / .gpx (Guitar Pro 6-8) aren't
_GPT_TAB = re.compile(r"^/tabs/[^/]+/[^/]+$")
_GPT_SONG = re.compile(r"^/songs/[^/]+/[^/]+$")


def is_guitarprotabs(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "guitarprotabs.org" or host.endswith(".guitarprotabs.org")


def _ld_items(page: str) -> list[dict]:
    items: list[dict] = []
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, flags=re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        items.extend(data.get("@graph", [data]) if isinstance(data, dict) else data)
    return items


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def guitarprotabs_versions(url: str) -> dict:
    """{title, artist, versions: [{name, url, format, downloads, bass, description}]} for a song page
    (every version) or a version page (just that one). `bass` says whether the listing names a bass
    track; `format` is the file extension the site reports (".gp3", ".gp5", ".gp" ...)."""
    path = urlparse(url).path.rstrip("/")
    if path.endswith("/download"):
        path = path[: -len("/download")]
    page_url = f"https://guitarprotabs.org{path}"
    if _GPT_TAB.match(path):
        page = _get(page_url)
        work = next((i for i in _ld_items(page) if i.get("encodingFormat")), None)
        if not work:
            raise TabLinkError("Couldn't read this GuitarProTabs page.")
        fmt = "." + work["encodingFormat"].rsplit("-", 1)[-1].lower()       # application/x-gp4 -> .gp4
        about = [a.get("name", "") for a in work.get("about", []) if isinstance(a, dict)]
        title = re.sub(r"\s+Guitar Pro tab.*$", "", work.get("name", ""))   # "Schism by Tool Guitar Pro tab (GP4)"
        song, _, artist = title.partition(" by ")
        return {"title": song, "artist": artist, "versions": [{
            "name": song, "url": page_url, "format": fmt, "bass": "Bass" in about, "description": "",
            "downloads": int((work.get("interactionStatistic") or {}).get("userInteractionCount") or 0)}]}
    if not _GPT_SONG.match(path):
        raise TabLinkError("Use a GuitarProTabs song page (guitarprotabs.org/songs/artist/song) or one "
                           "of its versions (guitarprotabs.org/tabs/...).")
    page = _get(page_url)
    items = _ld_items(page)
    song = next((i.get("name", "") for i in items if i.get("@type") == "MusicComposition"), "")
    listing = next((i for i in items if i.get("@type") == "CollectionPage"), {})
    entries = ((listing.get("mainEntity") or {}).get("itemListElement")) or []
    versions, artist = [], ""
    for e in entries:
        vurl, desc = e.get("url", ""), e.get("description", "")
        m = re.search(r'<a\b[^>]*href="' + re.escape(vurl) + r'"[^>]*>(.*?)</a>', page, flags=re.S)
        row = _text(m.group(1)) if m else ""
        counts = re.findall(r"\b\d{1,3}(?:,\d{3})+\b|\b\d+\b", row)
        fm = re.match(r"\s*(GPX|GP\d?)\b", desc, flags=re.I)
        if not artist and row:
            parts = row.split(e.get("name", ""), 1)
            artist = parts[1].split()[0] if len(parts) > 1 and parts[1].split() else ""
        versions.append({
            "name": e.get("name", ""), "url": vurl, "description": desc,
            "format": "." + fm.group(1).lower() if fm else "",
            "bass": bool(re.search(r"\bbass\b", desc, flags=re.I)),
            "downloads": int(counts[-1].replace(",", "")) if counts else 0,
        })
    if not versions:
        raise TabLinkError("No Guitar Pro versions are listed on this page.")
    return {"title": song, "artist": artist, "versions": versions}


def download_guitarprotabs(version_url: str) -> tuple[bytes, str]:
    """The Guitar Pro file behind a version page, and its extension."""
    data, headers = _get_bytes(version_url.rstrip("/") + "/download", "application/octet-stream,*/*")
    m = re.search(r'filename="?([^";]+)"?', headers.get("Content-Disposition", ""))
    ext = ("." + m.group(1).rsplit(".", 1)[-1].lower()) if m and "." in m.group(1) else ""
    if ext not in GP_EXTS:
        raise TabLinkError(f"That version is a {ext or 'unknown'} file, which BassLane can't read yet "
                           "(it reads .gp3, .gp4 and .gp5).")
    if data[:1] == b"<":
        raise TabLinkError("The site sent a web page instead of the Guitar Pro file.")
    return data, ext

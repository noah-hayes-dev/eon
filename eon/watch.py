"""The 'watch' tool: fetch a public source and return items. Read-only, network permission.

A fetcher is any function (url, timeout) -> bytes, so tests never touch the network."""
import json
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import core

MAX_BYTES = 1_000_000
TIMEOUT = 15
USER_AGENT = "eon/0.1 (+https://github.com/noah-hayes-dev/eon)"


def default_fetcher(url: str, timeout: float = TIMEOUT) -> bytes:
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise core.InvalidInput(f"not an http(s) url: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise core.EonError("response larger than 1,000,000 bytes; refused")
    return data


def build_url(source_type: str, arg: str) -> str:
    if source_type == "hn":
        q = urllib.parse.urlencode({"query": arg, "tags": "story", "hitsPerPage": 20})
        return "https://hn.algolia.com/api/v1/search_by_date?" + q
    if source_type == "wikipedia":
        q = urllib.parse.urlencode({"action": "query", "prop": "revisions", "titles": arg, "rvlimit": 10,
                                    "rvprop": "ids|timestamp|comment|user", "format": "json"})
        return "https://en.wikipedia.org/w/api.php?" + q
    if source_type == "feed":
        return arg
    raise core.InvalidInput(f"unknown source type: {source_type}")


def parse_items(source_type: str, raw: bytes):
    """Return a list of {id,title,link}. Raises EonError if the format is not understood."""
    if source_type == "hn":
        hits = json.loads(raw)["hits"]
        return [{"id": h["objectID"], "title": h.get("title") or h.get("story_title") or "(no title)",
                 "link": f"https://news.ycombinator.com/item?id={h['objectID']}"} for h in hits]
    if source_type == "wikipedia":
        pages = json.loads(raw)["query"]["pages"]
        items = []
        for p in pages.values():
            for rev in p.get("revisions", []):
                items.append({"id": str(rev["revid"]), "title": f"{rev['timestamp']} {rev['user']}: {rev.get('comment') or '(no summary)'}",
                              "link": f"https://en.wikipedia.org/w/index.php?diff={rev['revid']}"})
        if not items:
            raise core.EonError("no revisions in response (page title not found?)")
        return items
    if source_type == "feed":
        root = ET.fromstring(raw)
        items = []
        for it in root.iter("item"):  # RSS
            guid = (it.findtext("guid") or it.findtext("link") or it.findtext("title") or "").strip()
            items.append({"id": guid, "title": (it.findtext("title") or "").strip(), "link": (it.findtext("link") or "").strip()})
        ns = "{http://www.w3.org/2005/Atom}"
        for it in root.iter(ns + "entry"):  # Atom
            link = it.find(ns + "link")
            items.append({"id": (it.findtext(ns + "id") or "").strip(), "title": (it.findtext(ns + "title") or "").strip(),
                          "link": link.get("href") if link is not None else ""})
        items = [i for i in items if i["id"]]
        if not items:
            raise core.EonError("feed has no items (not RSS or Atom?)")
        return items
    raise core.InvalidInput(f"unknown source type: {source_type}")


def fetch(source_type: str, arg: str, fetcher=default_fetcher):
    """Return (url, raw bytes). Fetching is separate from parsing so the raw bytes can be kept."""
    url = build_url(source_type, arg)
    try:
        raw = fetcher(url, TIMEOUT)
    except (core.EonError, OSError, ValueError) as e:
        raise core.EonError(f"fetch failed: {e}") from e
    return url, raw


def parse(source_type: str, raw: bytes):
    try:
        return parse_items(source_type, raw)
    except (KeyError, ValueError, ET.ParseError, TypeError) as e:
        raise core.EonError(f"could not read the response as {source_type}: {e}") from e


def run(source_type: str, arg: str, fetcher=default_fetcher):
    url, raw = fetch(source_type, arg, fetcher)
    return parse(source_type, raw)

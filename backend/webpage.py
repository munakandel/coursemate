"""
Pasted webpages as course sources: fetch one URL the user chose and extract its readable text.

Nothing is searched on the user's behalf; only the exact page they paste is fetched.
Standard library only. Try it on its own:
    python webpage.py https://en.wikipedia.org/wiki/A*_search_algorithm
"""
import json
import re
import ssl
import sys
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import config

try:                                # Mozilla's CA bundle: Windows Python often can't verify
    import certifi                  # chains browsers accept ("unable to get local issuer")
    _SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _SSL_CONTEXT = ssl.create_default_context()

WEBPAGE_SUFFIX = ".webpage.json"     # how an extracted page is stored in data/uploads

_SKIP = {"script", "style", "noscript", "template", "svg", "nav", "header", "footer",
         "aside", "form", "button", "iframe", "select", "canvas", "figure"}
_BLOCK = {"p", "div", "li", "ul", "ol", "br", "tr", "table", "section", "article", "main",
          "pre", "blockquote", "dd", "dt", "dl", "td", "th", "caption", "figcaption", "hr"}
_HEADINGS = {"h1", "h2", "h3", "h4"}
# Reference lists and link farms: many words, nothing to study.
_BOILERPLATE = re.compile(r"^(references|external links|see also|notes|further reading|"
                          r"bibliography|sources|citations|footnotes|contents|navigation|"
                          r"navigation menu|table of contents|this page|quick search)$", re.I)
# ARIA landmarks for page chrome (Sphinx, many CMSs use <div role="navigation">).
_SKIP_ROLES = {"navigation", "banner", "contentinfo", "search", "complementary", "menu"}
# Wikipedia-style "[edit]", "[32]", "[a]", "[citation needed]" markers.
_MARKERS = re.compile(r"\[(?:edit|\d+|[a-z]|citation needed|clarification needed)\]", re.I)
_VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed",
         "source", "track", "wbr"}


class WebpageError(RuntimeError):
    pass


class _Extractor(HTMLParser):
    """Collect visible text split into sections at headings, skipping page chrome."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.sections = [{"heading": "", "parts": []}]
        self._skip_tag = None           # tag that opened the region being skipped
        self._skip_depth = 0            # nesting of that same tag (unclosed <li> etc. can't
                                        # unbalance it, unlike a count of every tag)
        self._in_title = False
        self._heading = None
        self._main_sections = None      # sections seen inside <main>/<article>
        self._main_depth = 0
        self._main_tags = []            # tags that opened a main region (<main>, role=main)

    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            if tag in _BLOCK:
                self._text("\n")
            return
        if self._skip_tag:
            if tag == self._skip_tag:
                self._skip_depth += 1
            return
        attrs = dict(attrs)
        role = attrs.get("role") or ""
        hidden = "hidden" in attrs or attrs.get("aria-hidden") == "true"
        if tag in _SKIP or hidden or role in _SKIP_ROLES:
            self._skip_tag, self._skip_depth = tag, 1
            return
        if tag == "title":
            self._in_title = True
        elif tag in ("main", "article") or role == "main":
            self._main_tags.append(tag)
            if self._main_depth == 0 and self._main_sections is None:
                self.sections.append({"heading": "", "parts": []})   # intro starts here
                self._main_sections = len(self.sections) - 1
            self._main_depth += 1
        elif tag in _HEADINGS:
            self._heading = []
        elif tag in _BLOCK:
            self._text("\n")

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        if self._skip_tag:
            if tag == self._skip_tag:
                self._skip_depth -= 1
                if self._skip_depth == 0:
                    self._skip_tag = None
            return
        if tag == "title":
            self._in_title = False
        elif self._main_tags and tag == self._main_tags[-1]:
            self._main_tags.pop()
            self._main_depth = max(0, self._main_depth - 1)
        elif tag in _HEADINGS and self._heading is not None:
            heading = " ".join(_MARKERS.sub("", "".join(self._heading)).split()).rstrip("¶# ")
            self._heading = None
            if heading:
                self.sections.append({"heading": heading, "parts": []})
        elif tag in _BLOCK:
            self._text("\n")

    def handle_data(self, data):
        if self._skip_tag:
            return
        if self._in_title:
            self.title += data
        elif self._heading is not None:
            self._heading.append(data)
        else:
            self._text(data)

    def _text(self, data):
        self.sections[-1]["parts"].append(data)


def extract(html):
    """HTML -> (title, [{"heading": ..., "text": ...}]) with navigation and scripts removed."""
    parser = _Extractor()
    parser.feed(html)
    parser.close()
    sections = parser.sections
    # Prefer the <main>/<article> region when it holds the bulk of the content.
    if parser._main_sections is not None:
        main_part = sections[parser._main_sections:]
        if sum(len("".join(s["parts"]).split()) for s in main_part) >= 150:
            sections = main_part
    out = []
    for s in sections:
        text = re.sub(r"[ \t\r\f\v]+", " ", _MARKERS.sub("", "".join(s["parts"])))
        text = "\n".join(line.strip() for line in text.split("\n") if line.strip())
        if text and not _BOILERPLATE.match(s["heading"]):
            out.append({"heading": s["heading"], "text": text})
    title = " ".join(parser.title.split())
    return title, out


def _check_url(url):
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise WebpageError("Paste a full web address starting with http:// or https://")
    return url


def fetch(url):
    """Download one page. Returns (final_url, content_type, body_bytes, charset)."""
    url = _check_url(url)
    request = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; CourseMate/1.0; study assistant)",
        "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,text/plain;q=0.8",
    })
    try:
        with urlopen(request, timeout=config.WEBPAGE_TIMEOUT, context=_SSL_CONTEXT) as response:
            body = response.read(config.WEBPAGE_MAX_BYTES + 1)
            content_type = response.headers.get_content_type()
            charset = response.headers.get_content_charset() or "utf-8"
            final_url = response.geturl()
    except HTTPError as exc:
        raise WebpageError(f"The site answered {exc.code} {exc.reason} for that address") from exc
    except (URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise WebpageError(f"Could not open that address ({reason})") from exc
    if len(body) > config.WEBPAGE_MAX_BYTES:
        raise WebpageError(f"That page is larger than {config.WEBPAGE_MAX_BYTES // 1_000_000} MB")
    return final_url, content_type, body, charset


def to_document(url, html):
    """Build the stored representation of a page: title, url and heading sections."""
    title, sections = extract(html)
    if not title:
        parsed = urlparse(url)
        title = (parsed.netloc + parsed.path).rstrip("/") or url
    return {"url": url, "title": title[:150], "sections": sections}


def load_items(path):
    """Stored page -> (items for ingest.chunks_from_items, url)."""
    doc = json.loads(open(path, encoding="utf-8").read())
    items = []
    for i, section in enumerate(doc["sections"], start=1):
        heading = section["heading"][:80]
        items.append({"text": section["text"], "num": i,
                      "location": f"section \"{heading}\"" if heading else f"part {i}"})
    return items, doc["url"]


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "https://en.wikipedia.org/wiki/A*_search_algorithm"
    final, kind, data, encoding = fetch(target)
    print(final, kind, len(data), "bytes")
    if kind in ("text/html", "application/xhtml+xml"):
        document = to_document(final, data.decode(encoding, errors="replace"))
        print("Title:", document["title"])
        for section in document["sections"][:15]:
            print(f"- {section['heading'] or '(intro)'}: {len(section['text'].split())} words")

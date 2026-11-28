import pytest

from coursemate.rag import webpage

PAGE = """<!doctype html><html><head><title> A* search algorithm - Wiki </title>
<style>body { color: red }</style><script>var tracking = 1;</script></head>
<body>
<nav><ul><li>Home<li>About<li>Contact</ul></nav>
<div role="navigation">Jump to content</div>
<main>
  <header><h1>A* search algorithm</h1></header>
  <p>A* is a graph traversal and pathfinding algorithm.[1] It is complete and optimal.[edit]</p>
  <h2>Admissibility</h2>
  <p>A heuristic is admissible if it never overestimates the cost to the goal.</p>
  <p hidden>Secret hidden text</p>
  <h2>References</h2>
  <ol><li>Hart, Nilsson and Raphael (1968).</li></ol>
</main>
<footer>Copyright footer text</footer>
</body></html>"""


def padded(html):
    # extract() prefers <main> only when it holds >= 150 words; pad the intro.
    return html.replace("It is complete and optimal.", "It is complete and optimal. " + "filler " * 160)


def test_extract_title_and_sections_split_at_headings():
    title, sections = webpage.extract(padded(PAGE))
    assert title == "A* search algorithm - Wiki"
    assert [s["heading"] for s in sections] == ["", "Admissibility"]
    assert sections[0]["text"].startswith("A* is a graph traversal")
    assert "never overestimates" in sections[1]["text"]


def test_extract_drops_chrome_scripts_hidden_text_markers_and_references():
    _, sections = webpage.extract(padded(PAGE))
    text = " ".join(s["text"] for s in sections)
    for junk in ("tracking", "color: red", "Home", "Jump to content", "Secret", "Copyright",
                 "Hart, Nilsson", "[1]", "[edit]"):
        assert junk not in text, junk


def test_unclosed_list_items_inside_nav_do_not_swallow_the_page():
    html = "<nav><ul><li>one<li>two</ul></nav><p>" + "Real content. " * 5 + "</p>"
    _, sections = webpage.extract(html)
    assert "Real content." in sections[0]["text"]


@pytest.mark.parametrize("url", ["notaurl", "ftp://example.com/file", "javascript:alert(1)", ""])
def test_only_http_and_https_urls_are_accepted(url):
    with pytest.raises(webpage.WebpageError):
        webpage._check_url(url)


def test_stored_document_round_trips_into_citable_items(tmp_path):
    document = webpage.to_document("https://x.test/a", padded(PAGE))
    path = tmp_path / ("page" + webpage.WEBPAGE_SUFFIX)
    import json
    path.write_text(json.dumps(document), encoding="utf-8")
    items, url = webpage.load_items(path)
    assert url == "https://x.test/a"
    assert [it["location"] for it in items] == ["part 1", 'section "Admissibility"']

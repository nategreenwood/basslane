"""Quick checks of the plain-text tab parser: `uv run python -m tests.check_text_tab`"""
from basslane.asciitab import TextTabError, parse_text_tab, tuning_from_names
from unittest import mock

from basslane import tablink
from basslane.tablink import _bigbasstabs

# a guitarprotabs.org song page, cut down: structured data for the versions, a row per version
GPT_PAGE = """<script type="application/ld+json">{"@graph": [
 {"@type": "MusicComposition", "name": "Some Song"},
 {"@type": "CollectionPage", "mainEntity": {"itemListElement": [
  {"name": "Some Song", "url": "https://guitarprotabs.org/tabs/band/some-song-1",
   "description": "GP3 file with 2 guitar tracks. Standard"},
  {"name": "Some Song (2)", "url": "https://guitarprotabs.org/tabs/band/some-song-2-2",
   "description": "GP5 file with 1 bass track. Bass: E1 A1 D2 G2."},
  {"name": "Some Song (3)", "url": "https://guitarprotabs.org/tabs/band/some-song-3-3",
   "description": "GPX file with 1 bass track."}]}}]}</script>
<a href="https://guitarprotabs.org/tabs/band/some-song-1"><span>Some Song</span><span>Band</span><span>.GP3</span><span>v3</span><span>12,345</span></a>
<a href="https://guitarprotabs.org/tabs/band/some-song-2-2"><span>Some Song (2)</span><span>Band</span><span>.GP5</span><span>v5</span><span>678</span></a>
<a href="https://guitarprotabs.org/tabs/band/some-song-3-3"><span>Some Song (3)</span><span>Band</span><span>.GPX</span><span>v6</span><span>9</span></a>"""

# BigBassTabs' markup: <br> line breaks and an &mdash; for every dash
BBT_PAGE = """<h1 class="bigtitle"><span class="glyphicon"></span>
  Some Band &mdash; Some Song bass tabs
</h1><pre class="song " ><br>G|&mdash;&mdash;&mdash;&mdash;&mdash;|<br> D|&mdash;&mdash;&mdash;&mdash;&mdash;|<br>
 A|&mdash;3&mdash;5h7&mdash;|x2<br> E|0&mdash;&mdash;&mdash;&mdash;&mdash;|<br></pre>"""

TAB = """Intro, drop D
[0:05]
[tab]G|----------------|
D|----------------|
A|--5--7--5h7-----| x2
D|0-----------12--|[/tab]

      x3
G|--------|---------|
D|--2-----|---------|
A|--------|--0-/3---|
D|--------|---------|
[1:00]
G|-----------------|
D|-----------------|
A|-----------------|
D|--0---0---0---0--|
"""


def main() -> None:
    assert tuning_from_names(["E", "A", "D", "G"])["midi"] == [28, 33, 38, 43]
    assert tuning_from_names(["D", "A", "D", "G"])["midi"] == [26, 33, 38, 43]
    assert tuning_from_names(["B", "E", "A", "D", "G"])["midi"] == [23, 28, 33, 38, 43]

    tab = parse_text_tab(TAB, tempo_hint=100)
    assert tab["tuning"]["midi"] == [26, 33, 38, 43], tab["tuning"]   # read from the labels G D A D
    notes = tab["notes"]
    # block 1: 6 notes x2; block 2: bar 1 (1 note) x3 + bar 2 (2 notes); block 3: 4 notes
    assert len(notes) == 6 * 2 + 1 * 3 + 2 + 4, len(notes)
    first = [(n["string"], n["fret"]) for n in notes[:6]]
    assert first == [(0, 0), (1, 5), (1, 7), (1, 5), (1, 7), (0, 12)], first   # "12" is one fret
    assert [n["midi"] for n in notes[:2]] == [26, 38]
    assert notes[0]["t"] == 5.0                                   # first column, right at its timestamp
    assert [s["stamp"] for s in tab["sections"]] == [5, 60]
    assert 60.0 < min(n["t"] for n in notes if n["sec"] == 1) < 61.0   # two dashes after its timestamp
    try:
        parse_text_tab("just some words\nno tab here")
        raise AssertionError("expected TextTabError")
    except TextTabError:
        pass
    info = _bigbasstabs(BBT_PAGE)
    assert (info["artist"], info["title"]) == ("Some Band", "Some Song"), info
    bbt = parse_text_tab(info["text"])
    assert [(n["string"], n["fret"]) for n in bbt["notes"]] == [(0, 0), (1, 3), (1, 5), (1, 7)] * 2, bbt["notes"]
    assert bbt["tuning"]["midi"] == [28, 33, 38, 43]
    # string names running straight into the dashes, with no bar line after them
    bare = parse_text_tab("G---------|\nD---------|\nA---3-----|\nE-0---5---|")
    assert [(n["string"], n["fret"]) for n in bare["notes"]] == [(0, 0), (1, 3), (0, 5)], bare["notes"]
    with mock.patch.object(tablink, "_get", return_value=GPT_PAGE):
        gpt = tablink.guitarprotabs_versions("https://guitarprotabs.org/songs/band/some-song")
    assert (gpt["title"], gpt["artist"]) == ("Some Song", "Band"), gpt
    assert [(v["format"], v["bass"], v["downloads"]) for v in gpt["versions"]] == [
        (".gp3", False, 12345), (".gp5", True, 678), (".gpx", True, 9)], gpt["versions"]
    print("text tab parser: all checks passed")


if __name__ == "__main__":
    main()

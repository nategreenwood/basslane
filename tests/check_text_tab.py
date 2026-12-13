"""Quick checks of the plain-text tab parser: `uv run python -m tests.check_text_tab`"""
from basslane.asciitab import TextTabError, parse_text_tab, tuning_from_names
from basslane.tablink import _bigbasstabs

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
    print("text tab parser: all checks passed")


if __name__ == "__main__":
    main()

"""#3608, one look in every place: the chosen option of any set is the same keycap (Obsidian by day, porcelain at night), a table is a lifted sheet
on the white page, an inset is never a grey-blue chip, and a closed place sits in the middle of the page.
"""

from pathlib import Path
import re

import pytest

from connectonion.rem import reader as rem_reader

STYLES = Path(rem_reader.__file__).parent / "reader_ui" / "styles"
CSS = "\n".join(path.read_text(encoding="utf-8") for path in sorted(STYLES.glob("*.css")))

# Every set of options the reader draws: a filter, a segment, a tab of chips. A view switch that changes the whole
# page (an ink underline) and a menu row (a tick) are not in this list on purpose.
CHOSEN = [
    '.theme-btn.active',
    '.bau-mode-btn[aria-pressed="true"]',
    '.bau-tagbar .bau-tag.chip.on',
    '.pol-choice button[aria-checked="true"]',
    '.skill-tabs a[aria-current]',
    '.deep-sources .src-kinds .chip[aria-pressed=true]',
    '.search-kinds button[aria-pressed="true"]',
    '.seg button.on',
    '.org-kind-filters button[aria-pressed="true"]',
    '.pd-seg a.on',
    '.session-tabs button[aria-pressed="true"]',
    '.ov-tabs button[aria-pressed="true"]',
    '.agenda-bar .ag-views button[aria-pressed="true"]',
    '.qdraft .mail-channels .channel.active',
    '.mail-channels .channel.active',
    '.activity-filters button.active',
    '.r4-tabs button.on',
    '.open-chips .chip.on',
    '.today-cal .cal-jump.on',
]


def _rule(selector: str) -> str:
    found = re.search(r"(?m)^\s*" + re.escape(selector) + r" \{([^}]*)\}", CSS)
    assert found, f"no rule for {selector}"
    return found.group(1)


@pytest.mark.parametrize("selector", CHOSEN)
def test_the_chosen_option_of_every_set_is_the_obsidian_keycap(selector):
    body = _rule(selector)
    assert "background: var(--green)" in body, f"{selector} is chosen in a colour of its own: {body.strip()}"
    assert "color: var(--on-green)" in body, f"{selector}: {body.strip()}"


def test_a_table_is_a_lifted_sheet_not_two_hairlines_on_the_page():
    body = _rule(".sheet-scroll")
    assert "box-shadow: var(--e1)" in body and "background: var(--raised)" in body, body


def test_an_inset_on_the_white_page_is_not_a_grey_blue_chip():
    sheet = (STYLES / "tokens.css").read_text(encoding="utf-8")
    root = re.search(r":root \{(.*?)\n  \}", sheet, re.S).group(1)
    value = re.search(r"--well:\s*(#[0-9a-fA-F]{6})", root).group(1)
    r, g, b = (int(value[i:i + 2], 16) for i in (1, 3, 5))
    assert min(r, g, b) >= 0xF2, f"--well={value} reads as a tinted chip on a white page"
    assert b >= g >= r, f"--well={value} is warm"
    assert (r, g, b) != (0xFF, 0xFF, 0xFF), "an inset must still be told from the paper"


def test_a_closed_place_sits_in_the_middle_of_the_page():
    body = _rule(".empty.public-gate")
    assert re.search(r"margin:[^;]*\bauto\b", body) and "text-align: center" in body, body


def test_a_hover_and_a_segment_track_are_the_light_inset_never_the_colour_of_a_hairline():
    heavy = [selector.strip() for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS)
             if ":hover" in selector and ":disabled" not in selector and "background: var(--rule)" in body]
    assert not heavy, f"hover fills with the hairline colour: {heavy[:5]}"
    for track in (".session-tabs", ".ov-tabs", ".mail-channels", ".theme-switch", ".pol-choice"):
        assert "background: var(--well)" in _rule(track), track

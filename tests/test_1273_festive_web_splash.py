"""The web page shown before Flutter follows the festive dates (#1273)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "mobile" / "web"

HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const cases = JSON.parse(process.argv[2]);
const results = cases.map(([year, month, day, off]) => {
  let season = null;
  let logo = null;
  const node = () => {
    const attributes = {};
    return {attributes, setAttribute(key, value) { attributes[key] = value; }, appendChild() {}};
  };
  class FakeDate { getFullYear() { return year; } getMonth() { return month - 1; } getDate() { return day; } }
  vm.runInNewContext(source, {
    Date: FakeDate,
    document: {
      getElementById: () => ({
        firstChild: null,
        insertBefore(svg) { season = svg.attributes['data-season']; },
        appendChild(svg) { logo = svg.attributes.id; },
      }),
      createElementNS: node,
    },
    window: {
      innerWidth: 390,
      innerHeight: 844,
      localStorage: {getItem() { if (off === 'throws') throw new Error('blocked'); return off; }},
    },
  });
  return [season, logo];
});
process.stdout.write(JSON.stringify(results));
"""


def test_web_splash_follows_the_dates_and_the_off_switch():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is unavailable; cannot execute festive.js behavior")
    cases = [
        ([2026, 12, 25, None], None),
        ([2026, 12, 26, None], "new-year"),
        ([2026, 12, 31, None], "new-year"),
        ([2027, 1, 1, "0"], "new-year"),
        ([2027, 1, 10, "throws"], "new-year"),
        ([2027, 1, 11, None], None),
        ([2027, 12, 31, None], None),
        ([2027, 1, 1, "1"], None),
    ]
    result = subprocess.run(
        [node, "-e", HARNESS, str(WEB / "festive.js"), json.dumps([case for case, _ in cases])],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [
        [expected, "mayos-festive-logo" if expected else None] for _, expected in cases
    ]


def test_page_loads_the_art_after_the_loading_screen_and_hides_it_on_failure():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert page.index('id="mayos-loading"') < page.index('<script src="festive.js"></script>')
    assert re.search(r"#mayos-loading\.has-error #mayos-festive,\s*#mayos-loading\.has-error #mayos-festive-logo \{\s*display: none;", page)

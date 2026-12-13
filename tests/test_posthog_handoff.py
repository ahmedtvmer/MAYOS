"""#1043: the app side of the install-funnel handoff in mobile/web/posthog_init.js.

The landing page passes its anonymous PostHog id as ?ph= to the iPhone
home-screen app. The script must take it out of the address before the app
reads the URL, and start PostHog as that same person, once.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "mobile" / "web" / "posthog_init.js"

HARNESS = textwrap.dedent("""
    const fs = require('node:fs');
    const scenario = JSON.parse(fs.readFileSync(0, 'utf8'));
    const session = {};
    const replaced = [];
    global.window = {
      location: {href: scenario.href},
      history: {state: null, replaceState: (_s, _t, url) => { replaced.push(url); }},
      sessionStorage: {
        getItem: key => (key in session ? session[key] : null),
        setItem: (key, value) => { session[key] = String(value); },
        removeItem: key => { delete session[key]; },
      },
    };
    global.document = {
      createElement: () => ({}),
      getElementsByTagName: () => [{parentNode: {insertBefore: () => {}}}],
    };
    (0, eval)(fs.readFileSync(process.argv[1], 'utf8'));
    const before = Object.assign({}, session);
    window.mayosInitializePosthog('phc_test', '{}');
    const options = window.posthog._i.length ? window.posthog._i[0][1] : null;
    window.mayosInitializePosthog('phc_test', '{}');
    process.stdout.write(JSON.stringify({
      replaced, before, after: session,
      bootstrap: options && options.bootstrap ? options.bootstrap : null,
      inits: window.posthog._i.length,
    }));
""")


def _run(href):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to run posthog_init.js")
    result = subprocess.run(
        [node, "-e", HARNESS, str(SCRIPT)],
        input=json.dumps({"href": href}), text=True, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


HANDOFF = "0193b9c4-7c1a-7d2e-9f00-1a2b3c4d5e6f"


def test_handoff_id_is_removed_from_the_address_and_starts_posthog_as_that_person():
    result = _run(f"https://mayos.online/app/register?ph={HANDOFF}&invite=abc#top")
    assert result["replaced"] == ["/app/register?invite=abc#top"]
    assert result["before"] == {"mayos.posthog_handoff": HANDOFF}
    assert result["bootstrap"] == {"distinctID": HANDOFF}
    # Used once: nothing is left for a later start.
    assert result["after"] == {}
    assert result["inits"] == 1


def test_invalid_handoff_id_is_removed_but_never_used():
    result = _run("https://mayos.online/app/register?ph=%3Cscript%3E")
    assert result["replaced"] == ["/app/register"]
    assert result["before"] == {}
    assert result["bootstrap"] is None


def test_no_handoff_leaves_the_address_and_posthog_alone():
    result = _run("https://mayos.online/app/login")
    assert result["replaced"] == []
    assert result["bootstrap"] is None

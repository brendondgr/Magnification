"""Pin the workspace UI and the Find Jobs search targets into the served page.

The frontend is one design export with no build step, so these assert on the HTML the app serves:

  * the header switcher is visible on desktop *and* phones, and opens a dialog that obeys the
    shared overlay contract (``data-overlay``, scrim, Esc/Tab handling, animated exit);
  * the dialog lists workspaces, switches through the activate API and creates new workspaces;
  * Options gains a Workspaces tab for rename / daily search / order / remove;
  * Find Jobs saves ``search_locations`` (local radius + Remote) and ``strict_job_type``;
  * job cards show the board's Remote / Part-time signals.

The browser pane does not composite in this environment; the API behaviour is covered by
``tests/backend/test_workspace_api.py``.
"""

import re

import pytest

from app import application


@pytest.fixture
def html():
    application.config["TESTING"] = True
    with application.test_client() as c:
        return c.get("/").get_data(as_text=True)


def _tag(html, marker):
    """The opening tag that contains ``marker``."""
    i = html.index(marker)
    return html[html.rindex("<", 0, i): html.index(">", i) + 1]


def test_header_switcher_is_on_every_screen_size(html):
    tag = _tag(html, 'onclick="{{ openWorkspaces }}"')
    assert "data-desk" not in tag  # not hidden on phones
    assert 'aria-haspopup="dialog"' in tag and 'aria-expanded="{{ wsExpanded }}"' in tag
    assert 'aria-label="{{ wsSwitchLabel }}"' in tag
    assert "{{ wsActiveName }}" in html
    # Phones trade the wordmark for the switcher so the header still fits at 375px.
    assert "[data-wordmark]{display:none !important;}" in html
    assert "data-wordmark=" in html


def test_switcher_dialog_follows_the_overlay_contract(html):
    tag = _tag(html, 'data-overlay="workspace"')
    assert 'role="dialog"' in tag and 'aria-modal="true"' in tag and 'aria-labelledby="ws-title"' in tag
    assert "animation:{{ wsAnim }}" in tag
    assert 'onclick="{{ closeWorkspaces }}"' in html  # scrim + close button
    assert "s.wsOpen ||" in html  # counted by _overlayOpen (focus trap, scroll lock)
    assert "else if(name==='workspace') this.closeWorkspaces();" in html  # Esc closes it
    assert "closeWithExit('workspace'" in html


def test_dialog_lists_switches_and_creates(html):
    assert 'list="{{ wsItems }}"' in html and 'aria-current="{{ w.current }}"' in html
    assert "'/api/workspaces/'+encodeURIComponent(slug)+'/activate'" in html
    assert "window.location.reload()" in html
    assert 'onclick="{{ createWorkspace }}"' in html
    assert "fetch('/api/workspaces',{method:'POST'" in html
    assert "body.clone_from=s.wsFrom; body.copy=s.wsCopy;" in html
    assert 'list="{{ wsCopyList }}"' in html and 'aria-checked="{{ c.checked }}"' in html
    # A new workspace opens straight into Find Jobs after the switch reload.
    assert "this.switchWorkspace(d.workspace.slug,'find')" in html
    assert "if(flag==='find') this.openFind();" in html


def test_options_has_a_workspaces_tab(html):
    assert 'onclick="{{ setOptTabWorkspaces }}"' in html
    assert 'value="{{ optTabWorkspaces }}"' in html
    for binding in ("w.onRename", "w.onToggleDaily", "w.onUp", "w.onDown", "w.onRemove", "w.onSwitch"):
        assert "{{ " + binding + " }}" in html, binding
    assert "method:'PATCH'" in html and "method:'DELETE'" in html
    assert 'role="switch" aria-checked="{{ w.dailyChecked }}"' in html


def test_find_jobs_saves_search_targets_and_strict_type(html):
    assert 'onclick="{{ toggleRemoteTarget }}" aria-pressed="{{ remotePressed }}"' in html
    assert 'list="{{ locChips }}"' in html and 'list="{{ locDistances }}"' in html
    assert 'onclick="{{ addLocTarget }}"' in html
    assert "search_locations:s.searchLocations.map(" in html
    assert "strict_job_type:!!(s.jobType&&s.strictJobType)" in html
    assert 'onclick="{{ toggleStrictJobType }}"' in html
    assert 'onclick="{{ toggleAcceptContract }}"' in html and 'value="{{ contractOptionShown }}"' in html
    assert "accept_contract:!!(s.jobType&&s.jobType!=='contract'&&s.strictJobType&&s.acceptContract)" in html
    # The old single free-text location box is gone.
    assert "{{ onLocation }}" not in html


def test_job_cards_show_remote_and_part_time(html):
    # New Jobs + Saved cards: each signal is its own chip.
    assert html.count("{{ job.tagRemote }}") == 2 and html.count("{{ job.tagPartTime }}") == 2
    assert "jobType:j.job_type||'', isRemote:j.is_remote===true" in html


def test_new_tap_targets_meet_the_44px_floor(html):
    for marker in ('onclick="{{ openWsCreate }}"', 'onclick="{{ createWorkspace }}"',
                   'onclick="{{ wsBackToMenu }}"', 'onclick="{{ manageWorkspaces }}"'):
        assert re.search(r"height:4[4-9]px", _tag(html, marker)), marker


def test_every_top_level_binding_is_provided_by_render_vals(html):
    """A ``{{ name }}`` the view model never returns renders as a dead control (no error)."""
    markup, script = html.split("class Component", 1)
    body = script[script.index("renderVals(){"):]
    loop_vars = set(re.findall(r'as="(\w+)"', html))
    names = set(re.findall(r"\{\{\s*([A-Za-z_]\w*)\s*\}\}", markup)) - loop_vars - {"true", "false"}
    missing = [n for n in sorted(names)
               if not re.search(r"[\s,{]" + n + r"\s*[:,]", body) and not re.search(r"\b" + n + r"\b,", body)]
    assert missing == []

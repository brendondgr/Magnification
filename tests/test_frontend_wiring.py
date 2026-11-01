"""
End-to-end wiring tests for the redesigned Job Finder frontend.

These exercise the contract the dc-runtime Component relies on:
  * the index page is the dc-runtime design shell
  * the runtime is served as a same-origin static asset
  * the job + config + database API endpoints return the shapes the
    Component maps into its view model

The tests are self-contained: they run against the suite's temporary workspace
root (tests/conftest.py), so the job-API test's throwaway job and the config
test's saved config never touch real data.
"""

import json

import pytest

from app import application
from utils.backend.database import operations as db_ops
from utils.backend.workspaces.paths import jobs_config_path


@pytest.fixture
def client():
    application.config["TESTING"] = True
    with application.test_client() as c:
        yield c


def test_index_serves_dc_runtime_page(client):
    """`/` must serve the dc-runtime design shell, not the legacy template."""
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "<x-dc>" in html
    assert "data-dc-script" in html
    assert "/static/js/dc-runtime.js" in html
    assert "class Component extends DCLogic" in html


def test_dc_runtime_asset_served(client):
    """The vendored runtime must be reachable where the page references it."""
    resp = client.get("/static/js/dc-runtime.js")
    assert resp.status_code == 200
    assert b"dc-runtime" in resp.get_data()


def test_brand_mark_wired_as_favicon_and_header_logo(client):
    """The penguin logo is the favicon and the header lockup — no `J` placeholder."""
    html = client.get("/").get_data(as_text=True)
    assert '<link rel="icon" type="image/svg+xml" href="/static/img/magnify.svg">' in html
    assert '/static/img/favicon-32.png' in html
    assert '/static/img/apple-touch-icon.png' in html
    assert '<img src="/static/img/magnify.svg"' in html
    assert 'var(--font-head)">J</div>' not in html

    for asset in ("magnify.svg", "favicon-32.png", "apple-touch-icon.png"):
        resp = client.get(f"/static/img/{asset}")
        assert resp.status_code == 200, asset
    assert b"<svg" in client.get("/static/img/magnify.svg").get_data()


def test_jobs_api_shape_and_status_roundtrip(client):
    """`/api/jobs` returns hydrated jobs; ignore + status PATCH persist."""
    resp = client.get("/api/jobs")
    assert resp.status_code == 200
    assert isinstance(resp.get_json(), list)

    job_id = db_ops.add_job({
        "title": "Wiring Test Engineer",
        "company": "Acme",
        "location": "Remote",
        "link": "https://example.com/job",
        "description": "Test role.",
        "compensation": "$1 - $2",
        "site": "indeed",
    })
    try:
        single = client.get(f"/api/jobs/{job_id}").get_json()
        assert single["title"] == "Wiring Test Engineer"
        # Nine application statuses hydrate the timeline.
        assert len(single["statuses"]) == 9
        assert {s["status"] for s in single["statuses"]} >= {"Applied", "Offer"}

        # Ignore toggle persists.
        assert client.patch(
            f"/api/jobs/{job_id}/ignore", json={"ignore": 1}
        ).get_json()["success"] is True
        assert client.get(f"/api/jobs/{job_id}").get_json()["ignore"] == 1

        # Status toggle persists.
        assert client.patch(
            f"/api/jobs/{job_id}/status",
            json={"status": "Applied", "checked": 1, "date_reached": "2026-06-30"},
        ).get_json()["success"] is True
        applied = next(
            s for s in client.get(f"/api/jobs/{job_id}").get_json()["statuses"]
            if s["status"] == "Applied"
        )
        assert applied["checked"] == 1
    finally:
        db_ops.delete_job(job_id)


def test_index_has_documents_sidebar_wiring(client):
    """The served page wires the simplified Profile sidebar (Candidate | Guidance) + the editable
    Document Guidance handlers."""
    html = client.get("/").get_data(as_text=True)
    # Panel + the two remaining tabs.
    assert "Profile &amp; Documents" in html
    for token in ("setDocsCandidate", "setDocsGuidance", "docsTabCandidate", "docsTabGuidance"):
        assert token in html, f"missing sidebar token: {token}"
    # Guidance load/edit/save/reset handlers.
    for token in ("loadDocuments", "guidanceText", "onGuidanceText", "saveGuidance",
                  "resetGuidance"):
        assert token in html, f"missing handler token: {token}"
    # Visible labels for the new tab.
    assert "Document Guidance" in html
    assert "Reset to default" in html
    # The retired tabs are gone.
    for token in ("setDocsBehavioral", "setDocsWriting", "setDocsTemplates", "ingestDoc"):
        assert token not in html, f"retired token still present: {token}"


def test_index_has_thinking_budget_input(client):
    """The LLM Endpoint options tab wires the thinking-token-budget input (replaced the toggle)."""
    html = client.get("/").get_data(as_text=True)
    for token in ("llmThinkingBudget", "onLlmThinkingBudget", "thinking_token_budget"):
        assert token in html, f"missing thinking-budget token: {token}"
    assert "Thinking token budget" in html
    # The retired on/off toggle is gone.
    assert "toggleLlmThinking" not in html
    assert "Disable model thinking" not in html


def test_index_has_application_mode(client):
    """The served page wires Application Mode (Apply → intake / workspace / refine)."""
    html = client.get("/").get_data(as_text=True)
    for token in ("openApply", "startApply", "appOpen", "appCards", "submitRefine",
                  "approveAppDoc", "markAppliedAndClose", "onMarkApplied", "_pollApp"):
        assert token in html, f"missing Application Mode token: {token}"
    # Two buttons: Apply (opens the flow) + Applied (quick mark). Intake + review copy present.
    assert "Apply to " in html          # intake header
    assert "Tailor my résumé" in html
    assert "Regenerate" in html
    assert "Mark as Applied" in html
    # The old side-panel Documents surface must be gone.
    assert "docGenActive" not in html
    assert "docViewOpen" not in html


def test_index_has_per_page_search_and_saved_sort(client):
    """New Jobs and Saved each own an independent keyword search; Saved has a Newest/Match sort."""
    html = client.get("/").get_data(as_text=True)
    # Independent per-page search handlers + bindings.
    for token in ("searchNew", "onSearchNew", "searchSaved", "onSearchSaved", "keywordMatch"):
        assert token in html, f"missing search token: {token}"
    # Saved Newest/Match sort control.
    for token in ("toggleSavedSort", "savedSortLabel", "savedSortStyle", "savedSortByMatch"):
        assert token in html, f"missing Saved-sort token: {token}"
    # Both in-page inputs render.
    assert "Search jobs…" in html
    assert "Search saved…" in html
    # The retired global sidebar search must be gone (ignore the per-page handlers).
    assert "onSearch" not in (
        html.replace("onSearchNew", "").replace("onSearchSaved", "").replace("onSearchTracker", "")
    )
    assert "Title or company…" not in html
    assert "matchSearch" not in html


def test_index_has_filter_button_left_of_analyze(client):
    """New Jobs exposes a Filter button, opening the bulk-hide popup, before Analyze matches.

    The button used to POST straight to /api/jobs/filter; it now opens the Filter popup, which
    owns every pass (see tests/frontend/test_filter_popup_wiring.py).
    """
    html = client.get("/").get_data(as_text=True)
    for token in ("openFilter", "filterLabel", "filterStyle", "filterBusy",
                  "'/api/jobs/filter'"):
        assert token in html, f"missing filter token: {token}"
    # It sits to the LEFT of Analyze matches in the header action row.
    assert html.index("{{ openFilter }}") < html.index("{{ analyzeJobs }}")


def test_index_has_tracker_search_and_rejected_column(client):
    """The Application Tracker owns a keyword search and a distinct Rejected column."""
    html = client.get("/").get_data(as_text=True)
    # Tracker search input + binding (reuses the shared keywordMatch matcher).
    for token in ("searchTracker", "onSearchTracker"):
        assert token in html, f"missing tracker-search token: {token}"
    assert "Search tracker…" in html
    # Rejected is its own kanban column with its own theme token.
    assert "{key:'rejected',label:'Rejected',c:'--c-reject'}" in html
    assert "'--c-reject'" in html
    # The final lane keeps its internal 'archived' key/token but is labelled "Ghosted".
    assert "{key:'archived',label:'Ghosted',c:'--c-archive'}" in html


def test_index_has_pipeline_history_and_slim_tracker_cards(client):
    """Tracker cards are slimmed to title+company and the detail panel shows durable
    pipeline dates."""
    html = client.get("/").get_data(as_text=True)
    # Durable pipeline-history surface + its view-model binding.
    assert "Pipeline History" in html
    assert "selectedJob.pipeline" in html
    # The pipeline view-model reads the durable, write-once date fields from the job.
    for field in (
        "date_found",
        "date_first_applied",
        "date_first_interview",
        "date_first_offer",
        "date_first_rejected",
        "date_first_ghosted",
    ):
        assert field in html, f"missing pipeline field binding: {field}"
    # Neither the tracker card nor the detail panel renders the initials avatar (logo) any more.
    assert "{{ job.avatar }}" not in html


CARD_OPEN = '<article class="jf-in jf-stagger" style="{{ job.cardStyle }}"'


def _job_cards(html):
    """The New Jobs and Saved card templates (the same markup, rendered from two lists)."""
    cards, pos = [], 0
    while (start := html.find(CARD_OPEN, pos)) >= 0:
        pos = html.index("</article>", start)
        cards.append(html[start:pos])
    return cards


def test_index_has_header_band_job_card(client):
    """The job card is the Header band design picked in the Job Card Lab: industry pill in the
    tinted band, and a 3×2 labeled action grid with Applied as its filled button — no Generate."""
    html = client.get("/").get_data(as_text=True)
    cards = _job_cards(html)
    assert len(cards) == 2 and cards[0] == cards[1]
    card = cards[0]
    # Industry taxonomy -> color map, and the pill bindings the band renders.
    assert "static INDUSTRY_COLORS" in html
    assert "industry:j.industry" in html
    for token in ("job.industryBadge", "job.industryLabel", "job.hasIndustry", "job.bandStyle"):
        assert token in card, f"missing card token: {token}"
    # Generate is off the card (the Apply flow stays reachable from the detail panel).
    assert "Generate" not in card and "job.onApply" not in card
    for handler in ("onOpen", "onSave", "onIgnore", "onBlock", "onLink", "onMarkApplied"):
        assert f"{{{{ job.{handler} }}}}" in card, handler
    assert card.count("<button") == 8  # 6 grid + match "?" + star
    # The two long labels carry their full text as tip + aria-label for when they shorten.
    for label in ("Block this company", "Open original posting"):
        assert f'data-tip="{label}"' in card and f'aria-label="{label}"' in card
    assert "[data-tip]::after" in html and "pointer-events:none" in html
    # The detail panel keeps its Industry line.
    assert "selectedJob.industryBadge" in html


def test_index_job_card_sections_and_no_truncation(client):
    """Band · body · chips · actions, in order, and nothing on the card is cut off: the title is
    never clamped, chips wrap, and the description shows 3 lines or as many as its box holds."""
    html = client.get("/").get_data(as_text=True)
    card = _job_cards(html)[0]
    markers = ["Band — source", "Body — title (never clamped)", "Chips — short location",
               "Actions — 3×2 labeled grid"]
    order = [card.index(m) for m in markers]
    assert order == sorted(order)
    assert "line-clamp" not in card and "text-overflow:ellipsis" not in card
    # Description: 3-line floor, box grows with the row, fitDescs raises the clamp; no toggle.
    assert 'data-descbox="" style="position:relative;flex:1 1 0;min-height:calc(3 * 1.6 * 13px)' in card
    assert "-webkit-line-clamp:3" in html and "position:absolute;inset:0 0 auto 0" in html
    assert "fitDescs(){" in html and "new ResizeObserver" in html and "this.fitDescs();" in html
    assert "Show more" not in html and "descOpen" not in html and "onToggleDesc" not in html
    # Short location and pay, with the listed strings in the tips.
    for token in ("job.locShort", "job.locTip", "job.payShort", "job.payTip", "job.payExtra"):
        assert token in card, token
    assert "window.MagCardFormat" in html
    # The found date reads relative ("3d ago"), with the full date on hover.
    assert "{{ job.ago }}" in card and 'title="{{ job.dateStr }}"' in card


def test_index_shows_not_specified_for_missing_pay(client):
    """Malformed/absent pay renders as "Not Specified", never as a nan string."""
    html = client.get("/").get_data(as_text=True)
    assert "static NO_PAY = 'Not Specified'" in html
    assert "payLabel(raw)" in html
    assert "compensation:this.payLabel(j.compensation)" in html
    # Both the card chip and the detail panel neutralize the color when there is no pay.
    assert "payChip:chip+(j.compensation===Component.NO_PAY?'':" in html
    assert "selectedJob.compensationColor" in html


def test_index_has_llm_industry_toggle(client):
    """Options -> Runtime exposes the industry-detection toggle alongside compensation."""
    html = client.get("/").get_data(as_text=True)
    assert "LLM industry detection" in html
    for token in ("toggleRtLlmIndustry", "rtEnableLlmIndustry", "rtLlmIndustryRow",
                  "rtLlmIndustryChk", "enable_llm_industry:true"):
        assert token in html, f"missing industry-toggle token: {token}"


def test_index_has_two_column_latex_workspace(client):
    """The workspace wires the two-column (process ‖ PDF) layout + LaTeX/PDF preview plumbing."""
    html = client.get("/").get_data(as_text=True)
    for token in ("appWorkspace", "appActive", "appTabButtons", "data-appws",
                  "loadPdf", "pdfRef", "Agent process", "PDF preview"):
        assert token in html, f"missing workspace token: {token}"
    # The raw template must NOT ship a bound resource `src` (it would fetch a literal {{…}} URL
    # pre-hydration); the iframe src is set via a ref instead.
    assert 'src="{{ appActive.pdfUrl }}"' not in html
    assert "Download PDF" in html
    # LaTeX source export (not just the rendered PDF).
    assert "Export .tex" in html
    assert "downloadAppTex" in html


def test_index_has_hash_view_routing(client):
    """The three top-level views are hash-routed (deep-link + Back/Forward)."""
    html = client.get("/").get_data(as_text=True)
    # Route table + the tab<->hash sync plumbing.
    for token in ("static ROUTES", "tabFromHash", "goTab", "hashchange", "_hashHandler"):
        assert token in html, f"missing routing token: {token}"
    # Each view maps to a stable hash path.
    for path in ("/new-jobs", "/saved", "/tracker"):
        assert path in html, f"missing route path: {path}"
    # Nav entry points route through goTab, not a bare setState.
    assert "onClick:()=>this.goTab(k)" in html


def test_index_scrape_stats_are_cumulative(client):
    """Find Jobs' "Jobs Found"/"Jobs Saved" counters accumulate across search iterations.

    The poller must consume the backend's cumulative `jobs_saved` (not just `jobs_found`) and
    clamp every counter monotonically, so a multi-iteration run never shows a stat tick down at
    an iteration boundary or at completion.
    """
    html = client.get("/").get_data(as_text=True)
    # The three stat tiles still exist and read from the scrape state.
    for token in ("'Jobs Found',value:s.found", "'Jobs Saved',value:s.saved",
                  "'Not Hidden',value:s.notHidden"):
        assert token in html, f"missing scrape stat tile: {token}"
    # Monotonic clamp helper + a pre-patch state snapshot to clamp against.
    assert "const rise=(cur,next)=>Math.max(Number(cur)||0, Number(next)||0);" in html
    assert "const s0=this.state;" in html
    # jobs_saved is polled live (it used to be assigned only once, at completion).
    assert "details.jobs_saved!==undefined) patch.saved=rise(s0.saved,details.jobs_saved)" in html
    assert "details.jobs_found!==undefined) patch.found=rise(s0.found,details.jobs_found)" in html
    assert "details.jobs_kept!==undefined) patch.notHidden=rise(s0.notHidden,details.jobs_kept)" in html
    # Completion reads the run totals off the results payload, clamped upward.
    for token in ("r.jobs_found", "r.jobs_saved", "r.jobs_unique"):
        assert token in html, f"completion ignores run total: {token}"
    # The old last-pass-only completion sources are gone.
    assert "const saved=(steps.storage&&steps.storage.stored_count)||0;" not in html
    assert "const found=(steps.processing&&steps.processing.processed_count)||patch.found||0;" not in html


def test_generation_endpoints_registered(client):
    """The generation blueprint is mounted (status of an unknown task 404s, not 405/500)."""
    assert client.get("/api/documents/status/does_not_exist").status_code == 404
    assert client.post("/api/documents/cover-letter/start", json={}).status_code == 400


def test_document_guidance_endpoint_served(client):
    """The guidance blueprint is registered and returns the editable house-style document."""
    body = client.get("/api/document-guidance").get_json()
    assert body["success"] is True
    assert isinstance(body["guidance"], str) and body["guidance"].strip()
    assert "is_default" in body
    # The retired subsystems' routes are gone.
    assert client.get("/api/templates").status_code == 404
    assert client.get("/api/behavioral-profile").status_code == 404


def test_config_save_creates_dir_and_roundtrips(client):
    """Config save must create its dir on first run and load must round-trip.

    Runs against the suite's temporary workspace root (tests/conftest.py), never the real config.
    """
    payload = {
        "search_terms": ["python developer"],
        "job_titles": [],
        "description_keywords": [["react", "typescript"]],
        "sites": ["indeed", "linkedin"],
        "hours_old": 72,
        "results_wanted": 10,
        "location": "Remote",
        "use_llm": False,
    }
    save = client.post("/api/config/save", json=payload)
    assert save.status_code == 200
    assert save.get_json()["success"] is True
    assert jobs_config_path().exists()

    loaded = client.get("/api/config/load").get_json()
    assert loaded["search_terms"] == ["python developer"]
    assert loaded["sites"] == ["indeed", "linkedin"]
    assert loaded["hours_old"] == 72

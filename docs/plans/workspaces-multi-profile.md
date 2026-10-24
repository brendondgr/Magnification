# Workspaces — Separate Search Profiles with Their Own Data

> **Status: implemented** on branch `workspaces` (Steps 1–7; Step 8 is the Part-Time setup).
> Deviations from the draft, decided while building:
> - **Document generation doesn't block a switch.** An interactive generation can sit paused at a
>   checkpoint indefinitely, so it is pinned to its workspace (`spawn_in_workspace(...,
>   blocks_switch=False)`) but only Find Jobs and Analyze Matches return 409.
> - **LinkedIn gets a second pass.** The first build trusted LinkedIn's server-side filters. The
>   first live Part-Time run (2026-10-24: 882 found, 98 kept) showed Indeed's kept listings were all
>   part-time and remote/local after enforcement, but only 31 of 74 LinkedIn listings showed any
>   part-time signal and 45 were neither local nor remote. LinkedIn listings are now re-checked
>   after their descriptions are fetched (`type_filter.enforce_fetched_linkedin`). The first pass
>   runs on the raw results, *before* in-batch dedup, so a dropped listing can't shadow a kept
>   duplicate.
> - **LinkedIn's filters don't work logged out at all** (live check, 2026-10-24: identical results
>   with and without `f_JT` / `f_WT`, on both the guest API and the public search page). So for a
>   part-time search the LinkedIn query itself carries "part time", the posting's own
>   **Employment type** (read during the description fetch) decides the job type, a country-only
>   location counts as remote, and `accept_contract` ("Count Contract as OK") is available.
> - **Search targets live in `scrapers/search_targets.py`** (not `task_generator.py`).
> - **The preview / test root** is the `MAGNIFICATION_WORKSPACE_ROOT` env var plus the autouse
>   `tmp_workspace_root` fixture.
> - **The legacy database gained two nullable columns** (`jobs.job_type`, `jobs.is_remote`) the
>   first time the new code started against it. The migration is additive only; no rows changed.
>   A full copy was taken first-thing afterwards at
>   `data/magnificiation.db.bak-2026-10-24-pre-workspaces`.
> - **Part-Time search terms** gained the user's requested *AI Applications Engineer* /
>   *AI Automation Engineer* family (applied AI, AI solutions/integration, LLM application,
>   generative AI, AI agent and workflow-automation roles).

## 1. Introduction

Magnification runs one job search: one database, one `jobs_config.json`, one candidate profile,
and one daily scrape. The user wants several searches with different purposes, each with its own
data. The current internship search is the first. The second is **part-time work in the same field,
either local to Tallahassee, FL or remote**. The user wants to switch between them in the app, have
the daily search run each one in turn, and have a search with "a specific location and remote" run
as separate searches.

The approach is a **workspace**: a named, self-contained search with its own SQLite database, its
own search config, its own Document Guidance, and its own generated-PDF cache. Machine-level
settings stay shared: the LLM endpoint, the decision model, and the runtime knobs. All database
access already goes through one session factory (`init_db.get_db_context`), so routing that
factory to the active workspace's database isolates jobs, the candidate profile, analyses, the
tracker, saved jobs and documents without adding a `workspace_id` column to any table. Around that
core the plan adds a workspace API, a header switcher, per-workspace daily runs, multi-location
search, and post-scrape enforcement of the job type and remote filters, which Indeed silently drops
today. The last step creates the **Part-Time** workspace itself.

Today's internship data **does not move**. The existing workspace keeps reading
`data/magnificiation.db` and `config/jobs_config.json` where they are. Other worktrees and agents
that still run older code keep seeing the same data, and no migration can lose it.

---

## 2. Gaps & Unanswered Questions

**Decided with assumptions** (say so if any are wrong):

- **What it's called.** The app already has a **Profile** button (the candidate profile: résumé,
  skills, keyword groups). Calling the new concept "Profiles" too would put two different things
  under one name. *Assumption*: the code and UI call it a **Workspace** ("Internships", "Part-Time"),
  and **Profile** keeps meaning the candidate profile *inside* the current workspace. Human input
  welcome if you'd rather see a different word in the UI (e.g. "Search").
- **What is per-workspace and what is shared.**
  - *Per-workspace:* the database (jobs, candidate profile + blocklists/favorites/keyword groups,
    analyses, tracker statuses, saved jobs, documents), `jobs_config.json` (terms, locations, job
    type, sites, keyword filters), `document_guidance.json`, `generated_pdfs/`, and the daily-search
    stamp.
  - *Shared:* `llm_endpoint_config.json`, `decision_config.json`, `runtime_config.json` (fit engine,
    weights, LLM coverage, parallelism), the decision-model server, and the embedding-model cache.
    These describe the machine, not the search. If you later want weights per workspace, it's
    one more file moved into the workspace folder.
- **Where the files live.** The registry is `config/workspaces.json`, holding the list, the active
  slug, and per-workspace `name`, `daily_search` and `order`. The legacy workspace (slug
  `internships`) maps onto today's paths. Every new workspace gets one folder,
  `data/workspaces/<slug>/`, containing `magnificiation.db`, `config/jobs_config.json`,
  `config/document_guidance.json` and `generated_pdfs/`, so a workspace is one folder to back up or
  remove.
- **Starting a new workspace.** The create dialog offers **"Start from: <existing workspace>"**,
  with checkboxes to copy the candidate profile (résumé text, skills, interests, keyword groups,
  blocklists, favorites), the search settings, and the Document Guidance. Jobs, analyses, the
  tracker and documents are never copied. *Assumption*: profile and guidance are checked by
  default; search settings are unchecked, because a new purpose usually means new terms.
- **Switching while something runs.** A scrape, an Analyze Matches run or a document generation
  started in workspace A keeps writing to A even if you switch: every background thread pins its
  workspace when it starts. *Assumption*: switching is still **refused (409)** while any of those
  tasks is running, so the UI never shows A's progress popup over B's feed. You'd wait for it to
  finish.
- **Deleting a workspace.** It never hard-deletes. The folder moves to `data/workspaces/.trash/`
  with a timestamp, and the registry entry goes away. You can't delete the active workspace or the
  legacy `internships` one.
- **Daily search order.** The once-per-day timer runs every workspace whose `daily_search` is on,
  in `order`, one after another. The decision model / LLM gate is checked once. One workspace
  failing doesn't stop the next. Each workspace keeps its own once-per-day stamp, so `--force` or a
  retry re-runs only what's needed.
- **"Local + remote" searches.** `jobs_config.json` gains `search_locations`: a list of targets,
  each either `{location: "Tallahassee, FL", distance: 25}` or `{remote: true}`. Each target is its
  own search: every term × country × target becomes one JobSpy task. The old single `location`
  string is read as one target, so internships behaves exactly as before. *Assumption*: "Remote"
  means remote within the selected countries (USA here), and the default local radius is
  **25 miles**.
- **Part-time on Indeed.** Confirmed in the installed JobSpy
  (`jobspy/indeed/__init__.py::_build_filters`): when `hours_old` is set, Indeed drops `job_type`
  and `is_remote`. Every search here sets `hours_old`, so Indeed results are never part-time-only
  or remote-only today. *Assumption*: keep `hours_old`, which the daily freshness depends on, and
  enforce both filters **after** scraping using the `job_type` and `is_remote` fields JobSpy
  already returns. Those fields are currently thrown away in `normalize_job_data`.
- **What counts as part-time when the board doesn't say.** Many listings have no job type.
  *Assumption*: a job passes when its job type includes `parttime`, or, when the type is unknown,
  when its title or description says "part-time", "part time", "hours per week" or "PRN". Listings
  marked full-time are dropped. This is a per-workspace `strict_job_type` setting: on for
  Part-Time, off for Internships so its current behavior doesn't change.

**Need your input** (the defaults are what I'll use if you don't answer):

- **Part-Time search terms.** Here's a proposed starting set; edit freely. Terms: *part time
  research assistant, part time data scientist, part time machine learning engineer, part time
  data analyst, part time python developer, AI training data specialist, AI model evaluator,
  part time NLP, part time bioinformatics, adjunct computer science, computer science tutor*.
  Keyword filter: one group requiring a field term (python, machine learning, data, AI, NLP, LLM,
  bioinformatics, research, statistics). No internship group. *Human intervention is needed to
  confirm the role types you want: in particular, whether tutoring/adjunct teaching and
  AI-training gig work count as "the same general field" for you.*
- **The candidate profile for Part-Time.** It's copied from Internships by default. Your
  "interests" paragraph and keyword groups probably talk about research internships, which would
  push the matching toward internship-like listings. *Human intervention is needed: should I draft
  a part-time-oriented interests paragraph for you to edit, or will you edit it yourself in the
  Profile panel?*

**Out of scope:** per-workspace LLM endpoints or runtime weights; a mobile-specific Options home;
splitting `index.html` (already 3,834 lines, over the 800-line cap; the planned React rebuild
replaces it, so this adds to it in place and notes it in the checklist); bulk-importing jobs from
one workspace into another.

---

## 3. Hierarchical Step-by-Step Instructions

All work happens on the `workspaces` branch in the worktree `.claude/worktrees/workspaces`, with one
commit per step. Nothing is pushed unless you ask. Every test that touches a database or config runs
against a temporary workspace root (`tmp_path`); no test touches `data/` or `config/`.

#### Step 1: Workspace registry and per-workspace paths

- **Locations**:
  - New package `utils/backend/workspaces/`:
    - `registry.py`: `load_registry`, `save_registry` (atomic write), `list_workspaces`,
      `get_workspace`, `create_workspace`, `update_workspace`, `trash_workspace`, `slugify`.
      Seeds the registry with the legacy `internships` entry on first read.
    - `context.py`: a `ContextVar` holding the current workspace; `current_workspace()` (the
      contextvar, falling back to the registry's active slug); `use_workspace(slug)` context
      manager; `set_active_workspace(slug)`; `spawn_in_workspace(target, *args)` (a
      `threading.Thread` that re-enters the spawning workspace).
    - `paths.py`: `workspace_dir`, `db_path`, `jobs_config_path`, `guidance_path`,
      `pdf_cache_dir`, `daily_state_path`. Legacy-path mapping for `internships`; everything
      resolved under `utils/backend/paths.get_project_root()`.
  - Replace the import-time constants with calls to `workspaces.paths`:
    `scrapers/task_generator.py` (`JOBS_CONFIG_PATH`), `scrapers/job_filter.py` (`CONFIG_DIR`),
    `routes/config_routes.py` (`CONFIG_PATH`), `agents/document_guidance.py` (`CONFIG_PATH`),
    `pdf_compile.py` (`_CACHE_DIR`), `scheduler/daily_runner.py` (`get_state_path`).
- **Rationale**: Every later step needs a workspace to resolve "where is this file". These six
  constants are computed once at import, so they would pin every process to the legacy workspace.
  Doing this first, with no behavior change (only `internships` exists yet), proves the
  indirection before anything depends on it.
- **Validation**: new `tests/workspaces/test_registry.py` (seed, create, slug collisions, atomic
  save, trash) and `tests/workspaces/test_paths.py` (legacy mapping is byte-for-byte today's paths;
  new workspaces resolve under `data/workspaces/<slug>/`; the contextvar overrides the active slug;
  a thread started via `spawn_in_workspace` sees its spawner's workspace). Update the existing
  tests that patch the old module constants to use a shared `tmp_workspace_root` fixture in
  `tests/conftest.py`. Full `uv run pytest` (minus the two known-online tests) plus `import app`.
  > *Action: Undergo the verification/tests/validation process for this phase. Once validated,
  > commit stating: Workspaces (1/8) Complete: Workspace registry and per-workspace path resolution,
  > with the legacy workspace mapped onto today's files.*

#### Step 2: One database per workspace

- **Locations**:
  - `utils/backend/database/init_db.py`: an engine cache keyed by database path;
    `get_engine(slug=None)`; `SessionLocal` becomes a callable that opens a session on the current
    workspace's engine (kept under the same name, so `monkeypatch.setattr(init_db, "SessionLocal",
    ...)` in tests still works); `init_database(slug=None)` runs `create_all` + migrations once per
    engine, lazily on first use; `drop_all_tables` / `reset_database` act on the current workspace
    only.
  - `utils/backend/database/config.py`: `DATABASE_PATH` / `DATABASE_URL` stay as the legacy
    defaults, and a `database_path()` helper delegates to `workspaces.paths.db_path`.
  - Every `utils/backend/database/migrate_*.py`: `migrate(db_path=None)`, defaulting to the
    module's `DATABASE_PATH` so existing migration tests stay valid; `_run_migrations(db_path)`
    passes the workspace's path through.
  - Pin background threads: `routes/scrape_routes.py` (`run_scraping_background`),
    `routes/recommend_routes.py` (analyze thread), `agents/service.py` (generation thread) switch
    from `threading.Thread` to `spawn_in_workspace`.
  - A small running-task registry (`workspaces/context.py::busy_tasks`) that those three threads
    register with, so Step 3 can refuse a switch while one is running.
- **Rationale**: This is the isolation the user asked for. Routing at the session factory gives
  every table its own database without touching a single query, and pinning threads closes the
  one way data could land in the wrong workspace (a long scrape outliving a switch).
- **Validation**: `tests/workspaces/test_db_isolation.py`: create two temporary workspaces, insert
  a job and a profile in each, and assert that neither sees the other's rows, that
  `reset_database` in one leaves the other intact, and that a thread spawned in A keeps writing to A
  after the active workspace becomes B. Re-run every `tests/database/` test.
  > *Action: Undergo the verification/tests/validation process for this phase. Once validated,
  > commit stating: Workspaces (2/8) Complete: Each workspace has its own SQLite database, with
  > background tasks pinned to the workspace that started them.*

#### Step 3: Workspace API

- **Locations**: new `utils/backend/routes/workspace_routes.py` (blueprint registered in `app.py`):
  - `GET /api/workspaces`: list (slug, name, active, daily_search, order, job count, last daily
    run status).
  - `POST /api/workspaces`: create `{name, clone_from?, copy: {profile, search, guidance}}`.
    Copies the active candidate-profile row into the new database through `database/operations.py`
    (`get_active_profile` → `create_profile`) and copies the JSON files.
  - `PATCH /api/workspaces/<slug>`: rename, `daily_search`, `order`.
  - `POST /api/workspaces/<slug>/activate`: sets the active workspace; returns **409** with the
    running task's name while `busy_tasks` is non-empty.
  - `DELETE /api/workspaces/<slug>`: moves the folder to trash; refused for the active and legacy
    workspaces.
  - Every response that returns workspace-scoped data (`/api/profile`, `/api/jobs`,
    `/api/config/load`, …) is unchanged; they simply read the active workspace. `GET /api/help`
    picks the new routes up automatically.
- **Rationale**: The UI and the scheduler CLI need one tested place to create, switch and manage
  workspaces. Switching on the server, rather than per browser tab, keeps the systemd web
  service, any open tab and scripts that call the API all agreeing on which search is current.
- **Validation**: `tests/backend/test_workspace_api.py` (Flask test client on a temporary root):
  create with and without cloning (the profile is copied; jobs are not); activate changes what
  `/api/profile` and `/api/config/load` return; activate while busy → 409; delete refusals; rename
  and toggle round-trip. Update `docs/routes.md` and `docs/api-contract.md`.
  > *Action: Undergo the verification/tests/validation process for this phase. Once validated,
  > commit stating: Workspaces (3/8) Complete: Workspace API for list, create (with cloning),
  > update, activate and delete.*

#### Step 4: Local + remote searches, and enforcing job type / remote after the scrape

- **Locations**:
  - `scrapers/task_generator.py::load_jobs_config`: normalizes `search_locations`, converting a
    legacy `location` string into one target (an empty string means "no location" as today).
  - `scrapers/concurrent_scraper.py::JobSpyScraper`: tasks become title × country × target;
    `scrapers/jobspy_wrapper.py::JobScrapeTask` passes `distance` and `is_remote` to
    `scrape_jobs`. The target's label ("Tallahassee, FL" / "Remote") is stamped on each result.
  - `scrapers/jobspy_wrapper.py::normalize_job_data` and `scrapers/data_processor.py`: keep
    JobSpy's `job_type` and `is_remote`.
  - New `scrapers/type_filter.py`: `enforce_job_type(jobs, job_type, strict)` and
    `enforce_remote(jobs, target)`, applied in `scraping_service.execute_full_scraping_workflow`
    right after in-batch dedup (before the database dedup and the LinkedIn fetch, so dropped jobs
    cost nothing).
  - `database/models.py::Job`: new nullable `job_type` and `is_remote` columns, plus a
    `migrate_job_type_remote.py` migration registered in `init_db._run_migrations`.
  - Progress text in `scraping_service.py` names the target ("… · Tallahassee, FL (25 mi) ·
    parttime").
- **Rationale**: This step delivers "a specific location or remote, as separate searches". It also
  fixes part-time searches, which currently return full-time Indeed listings. Storing the two
  fields lets the job card show a Remote / Part-time pill and lets the Filter popup use them later.
- **Validation**: `tests/scrapers/test_search_locations.py` (legacy string → one target; two
  targets × two terms → four tasks with the right `location`/`distance`/`is_remote`) and
  `tests/scrapers/test_type_filter.py` (part-time kept, full-time dropped, unknown kept only with
  the text cue when strict, nothing dropped when not strict; remote target drops on-site listings).
  The mocked-scraper workflow tests in `tests/` still pass, and the internships config produces
  the same task list as before.
  > *Action: Undergo the verification/tests/validation process for this phase. Once validated,
  > commit stating: Workspaces (4/8) Complete: Multi-location search targets (local radius +
  > remote) and post-scrape job-type/remote enforcement.*

#### Step 5: Daily search runs each workspace in turn

- **Locations**:
  - `scheduler/daily_runner.py::run_daily_search`: checks the pipeline gate once, then for each
    workspace with `daily_search` on, in `order`, runs `execute_full_scraping_workflow` inside
    `use_workspace(slug)` and stamps that workspace's own `daily_search_state.json`. Returns
    non-zero only if a workspace actually errored, and logs a per-workspace summary line.
  - `scheduler/__main__.py`: `--workspace <slug>` (run just one) and `--list`.
  - `deploy/bin/jobsctl`: `jobs search [slug]`.
  - The systemd units are unchanged: still one oneshot per day, which now covers every workspace.
- **Rationale**: This is "on a daily basis it runs through one profile and then the next". Separate
  stamps mean a workspace that failed or was added mid-day still gets its run without re-scraping
  the others.
- **Validation**: extend `tests/scheduler/` (the existing mocked-workflow tests): two enabled + one
  disabled workspace → two runs in order, each inside its own workspace; one failing doesn't block
  the other; already-stamped workspaces are skipped; `--workspace` runs only that one; a gate
  failure stamps every enabled workspace `llm_unavailable`. `docs/workflow.md` systemd section
  updated.
  > *Action: Undergo the verification/tests/validation process for this phase. Once validated,
  > commit stating: Workspaces (5/8) Complete: The daily search runs every enabled workspace in
  > order with its own once-per-day stamp.*

#### Step 6: Switching and managing workspaces in the UI

- **Locations** (`utils/frontend/templates/index.html`, the `Component` class):
  - **Header switcher**, right of the Magnification wordmark: a compact button showing the active
    workspace name and a chevron, visible on desktop **and** mobile (no `data-desk`). It opens a
    menu listing each workspace (name, job count, a dot when its daily search is on, a check on the
    active one), then "New workspace…" and "Manage workspaces…". Choosing one calls
    `POST /api/workspaces/<slug>/activate` and reloads the page's data (feed, tracker, saved,
    profile, find-jobs config). A 409 shows a toast naming the running task.
  - **New workspace dialog**: name, "Start from" select, the three copy checkboxes, Create. It
    switches to the new workspace and opens Find Jobs so the search can be set up straight away.
  - **Options → Workspaces tab**, next to Decision / LLM / Runtime: rename, daily-search toggle,
    up/down order, delete (with a confirm that says the folder is kept in the trash).
  - **Find Jobs → "Where"**: the single "City / Remote" input becomes location chips. Type a city
    and press Add to get a chip with a distance select (10/25/50/100 mi), plus a **Remote** toggle
    chip. A one-line hint explains that each location runs as its own search. Below Job Type, a
    "Only keep listings that match this job type" switch writes `strict_job_type`.
  - **Job card**: a small "Remote" / "Part-time" pill from the new columns, using the existing
    pill style in `docs/design-system.md`.
- **Rationale**: The switcher sits in the header because the workspace changes what every tab
  shows, so it has to be visible from anywhere, including on a phone. Management goes in Options,
  where the other configuration lives.
- **Validation**: wiring tests in `tests/frontend/` (served HTML contains the switcher, menu and
  dialog bindings; `search_locations` round-trips through `/api/config/save`); the
  `docs/skills/accessibility-mobile/SKILL.md` checklist (44px tap targets, keyboard-operable menu
  with `aria-expanded` / `aria-haspopup`, Escape closes, focus returns to the switcher, visible at
  375px). The browser pane doesn't composite here, so verification is via served HTML, the API and
  `read_page`, as recorded in `docs/workflow.md`. A preview runs on a **separate temporary root**
  so it never writes your real registry or configs. Update `docs/component-map.md` and
  `docs/design-system.md`.
  > *Action: Undergo the verification/tests/validation process for this phase. Once validated,
  > commit stating: Workspaces (6/8) Complete: Header workspace switcher, create dialog, Options →
  > Workspaces management, and location chips in Find Jobs.*

#### Step 7: Documentation

- **Locations**: `docs/documentation.md` (status), `docs/structure.md` (new package and route
  file, `data/workspaces/`), `docs/workflow.md` (shared-root section gains the workspace layout;
  scheduler and `jobsctl` changes), `docs/data-flow.md`, `docs/database.md` (one database per
  workspace, new columns), `docs/job_scraping.md` + `docs/find_jobs.md` (search targets, the
  Indeed limitation and enforcement), `docs/profile.md` (the candidate profile is per workspace),
  `docs/checklist.md` (ledger row; open items such as `index.html` size and per-workspace weights
  if wanted). Remove the "first workspace" banner from this plan.
- **Rationale**: The project rule is that docs change with the code, and `tests/docs/test_doc_links.py`
  enforces that the paths they name exist.
- **Validation**: `uv run pytest tests/docs` and a read-through against the shipped behavior.
  > *Action: Undergo the verification/tests/validation process for this phase. Once validated,
  > commit stating: Workspaces (7/8) Complete: Documentation updated for workspaces and search
  > targets.*

#### Step 8: Merge, then create the Part-Time workspace

- **Locations**: merge `workspaces` into `main` (with your OK), restart the systemd web service so
  it runs the new code, then use the app (not a test) to:
  1. Create **Part-Time**, starting from Internships with the candidate profile and Document
     Guidance copied.
  2. Set its search: the agreed terms, job type `parttime`, `strict_job_type` on, sites Indeed +
     LinkedIn, countries USA, locations **Tallahassee, FL (25 mi)** + **Remote**, `hours_old` 72,
     and the agreed keyword group.
  3. Edit the candidate profile's interests / keyword groups for part-time (per your answer above).
  4. Turn its daily search on (order 2, after Internships).
  5. Run one search now (`jobs search part-time`) and an Analyze Matches pass, then report what
     came back: counts per target, how many Indeed listings the part-time filter dropped, and the
     top matches.
  6. Switch back to Internships and confirm its feed, profile and tracker are untouched.
- **Rationale**: This is the concrete thing you asked for. It's done through the shipped feature
  rather than by editing files, so it also serves as the end-to-end check on real data.
- **Validation**: before creating anything, check that `data/magnificiation.db` size and row counts
  and `config/jobs_config.json` are unchanged. After step 6, confirm they still match.
  > *Action: Once validated, commit any doc follow-ups stating: Workspaces (8/8) Complete: Part-Time
  > workspace created (Tallahassee + Remote, part-time) alongside Internships.*

---

## 4. Deliverables Table

| Deliverable | Description | Location (File/Path) |
| --- | --- | --- |
| Workspace registry | List, create, rename, toggle, order and trash workspaces; atomic writes; legacy seed | `utils/backend/workspaces/registry.py` |
| Workspace context | Active workspace, `use_workspace`, thread pinning, busy-task registry | `utils/backend/workspaces/context.py` |
| Workspace paths | Per-workspace DB / config / guidance / PDF / stamp paths; legacy mapping | `utils/backend/workspaces/paths.py` |
| Per-workspace database | Engine cache, routed `SessionLocal`, lazy init + migrations per DB | `utils/backend/database/init_db.py`, `database/config.py`, `database/migrate_*.py` |
| Workspace API | `GET/POST /api/workspaces`, `PATCH/DELETE /api/workspaces/<slug>`, `POST …/activate` | `utils/backend/routes/workspace_routes.py`, `app.py` |
| Search targets | `search_locations` (local radius / remote) → one task per term × country × target | `scrapers/task_generator.py`, `scrapers/concurrent_scraper.py`, `scrapers/jobspy_wrapper.py` |
| Type / remote enforcement | Post-scrape filter for Indeed's dropped `job_type` / `is_remote` | `utils/backend/scrapers/type_filter.py`, `scrapers/scraping_service.py` |
| Job columns | `job_type`, `is_remote` on `Job` + migration | `database/models.py`, `database/migrate_job_type_remote.py` |
| Daily multi-workspace run | Gate once, run each enabled workspace in order, per-workspace stamps, `--workspace` | `scheduler/daily_runner.py`, `scheduler/__main__.py`, `deploy/bin/jobsctl` |
| UI | Header switcher, new-workspace dialog, Options → Workspaces, location chips, job-card pills | `utils/frontend/templates/index.html` |
| Registry + path tests | Small temporary roots with two workspaces | `tests/workspaces/test_registry.py`, `tests/workspaces/test_paths.py` |
| Isolation tests | Two DBs never see each other's rows; pinned threads | `tests/workspaces/test_db_isolation.py` |
| API tests | Create / clone / activate / 409 / delete via the Flask test client | `tests/backend/test_workspace_api.py` |
| Search tests | Target expansion and type / remote enforcement on small fixtures | `tests/scrapers/test_search_locations.py`, `tests/scrapers/test_type_filter.py` |
| Scheduler tests | Ordered multi-workspace runs, stamps, failures, `--workspace` | `tests/scheduler/` |
| UI wiring tests | Served HTML bindings + config round-trip | `tests/frontend/` |
| Docs | Every doc named in Step 7 | `docs/` |
| Part-Time workspace | Created through the app: Tallahassee (25 mi) + Remote, part-time, daily on | `config/workspaces.json`, `data/workspaces/part-time/` |

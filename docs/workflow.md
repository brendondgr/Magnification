# Workflow — Magnification

Operational rules for working in this repository. Read alongside `docs/skills/global-project-rules/SKILL.md`.

## Environment

- **Manager:** `uv` (Python ≥ 3.12). Do not use pip/conda in committed instructions.
- **Virtualenv:** managed by `uv` (`.venv/`, gitignored).
- **Config files:** `jobs_config.json`, `llm_config.json`, `llm_endpoint_config.json`, `runtime_config.json` and `workspaces.json` are runtime config and are **gitignored**. There are no required environment variables (the optional `PORT`, `FLASK_DEBUG` and `MAGNIFICATION_WORKSPACE_ROOT` are documented below), so no `.env.example` is maintained.
- **Shared data root across worktrees:** the SQLite database (`data/magnificiation.db`) and every
  gitignored `config/*.json` file resolve through `utils/backend/paths.get_project_root()`, which
  uses `git rev-parse --git-common-dir` to find the **one** project root shared by the main checkout
  and every git worktree (falling back to a `__file__`-relative computation when `git` is
  unavailable). Do not reintroduce a bare `Path(__file__).resolve().parents[N]` for a gitignored
  runtime path — git worktrees do not share untracked files, so that pattern silently gives each
  worktree its own empty, disconnected database/config. See `docs/plans/shared-data-root.md`.
- **Workspaces:** each workspace (a separate search) has its own database, `jobs_config.json`,
  `document_guidance.json`, PDF cache and daily-search stamp, resolved through
  `utils/backend/workspaces/paths.py` on top of the shared root. The registry is
  `config/workspaces.json` (absent until a second workspace is created). The original
  `internships` workspace keeps the legacy paths (`data/magnificiation.db`,
  `config/jobs_config.json`, ...); every other workspace lives in `data/workspaces/<slug>/`, and a
  removed one is moved to `data/workspaces/.trash/`. The LLM endpoint, decision-model and runtime
  configs stay shared. See `docs/plans/workspaces-multi-profile.md`.
- **`MAGNIFICATION_WORKSPACE_ROOT`** (optional) points every workspace path at another directory —
  use it to run a throwaway preview server that can't touch the real workspaces. Tests do the same
  through the autouse `tmp_workspace_root` fixture in `tests/conftest.py`.

### Recommendation dependencies (fastembed / BM25 / PDF)

The RAG + LLM recommendation features add `fastembed` (ONNX, CPU embeddings for
`BAAI/bge-small-en-v1.5`), `rank-bm25`, `pypdf`, and `requests` to `pyproject.toml`.

The committed `uv.lock` is fragile (it pins `regex` to an sdist with no offline wheel), so
`uv sync` / `uv add` can fail. Install these as **binary wheels** into the existing venv
without touching the lock:

```
uv pip install --only-binary=:all: fastembed rank-bm25 pypdf requests
```

The bge embedding model (~130 MB) is downloaded from the **public** HuggingFace repo
`qdrant/bge-small-en-v1.5-onnx-q` on **first embed** and cached under `~/.cache/fastembed`
(override with `FASTEMBED_CACHE_PATH`); that one call needs network. The load forces
**anonymous** HF access (`utils/backend/recommend/embedder._force_anonymous_hf`) so a
stale/invalid stored HuggingFace token (`~/.cache/huggingface/token`) can't 401 the public
download — the failure mode behind "Could not load model BAAI/bge-small-en-v1.5 from any
source" on Analyze Matches. Tests that depend on the model skip when it is not cached, and all
LLM-dependent tests run against a mocked endpoint (no network/keys needed).

### Reasoning ("thinking") LLM endpoints

If the configured endpoint is a **reasoning model**, it can spend its whole `max_tokens`
budget on hidden chain-of-thought and return `finish_reason: "length"` with empty/truncated
`content`. The client bounds this with a **thinking token budget**:
`config/llm_endpoint_config.json` carries `thinking_token_budget` (default & minimum `1024`),
sent top-level on the request (vLLM/Qwen/Gemma convention) — the model may reason up to that
many tokens, then must answer. The client raises the effective `max_tokens` by the budget so
the answer keeps its full room after thinking. On an endpoint that rejects the parameter (e.g.
hosted OpenAI) the client drops it, restores `max_tokens`, and retries automatically, and an
empty response is retried once. Tune it in **Options → LLM Endpoint → "Thinking token
budget."** See `docs/plans/thinking-token-budget.md` (supersedes the earlier `disable_thinking`
mechanism in `docs/plans/llm-fit-reasoning-exhaustion.md`).

### Decision-model fit engine (llama.cpp)

Job-fit verdicts default to a local **decision model** (vLLM-SR's d3-mini GGUF), which llama.cpp
serves through `POST /v1/systemone`. That endpoint and `vllm-d3` support need **llama.cpp build
b11602 or newer**. Older builds either refuse the model or reject it as "not a decision model".

- The app launches its own `llama-server` on first use (default `127.0.0.1:13375`). It reuses a
  decision server already on that port, stops it after `idle_shutdown_min` (default 15) without
  use, and stops it when the app exits. Server output goes to `logs/decision-server.log`.
- Configure it in **Options → Decision Model** or `config/decision_config.json` (gitignored):
  `model_path` (the GGUF), `server_binary` (blank = `$MAGNIFICATION_LLAMA_SERVER`, then
  `llama-server` on `PATH`), `device` (`gpu`/`cpu`), and `base_url` to use an externally run
  server instead.
- Get a build from the llama.cpp GitHub releases (`llama-<build>-bin-ubuntu-vulkan-x64.tar.gz`,
  or the ROCm/CUDA variant) and the model from `ggml-org/vllm-d3-mini-GGUF`
  (`vllm-d3-mini-Q4_K_M.gguf`, 3.7 GB). Measured on a Strix Halo GPU: about 1.5 s per job, and
  parallel slots do not help (prompt processing is compute-bound). CPU-only is 9-10× slower.
- Switch engines in **Options → Runtime → Fit engine**. **Decision mode makes no LLM calls**: no
  pay/industry enrichment and no LLM skill extraction, and the daily search no longer waits for
  the LLM. In LLM mode, jobs the LLM fails on fall back to the decision model. See
  `docs/recommendation.md`.

## Commands

| Task | Command |
| --- | --- |
| Install / sync deps | `uv sync` |
| Add a dependency | `uv add <package>` |
| Run the app (dev) | `uv run app.py` (Flask dev server, default `http://127.0.0.1:13374`; `PORT` overrides, `FLASK_DEBUG=0` disables the reloader) |
| Run tests | `uv run pytest` |
| Run a single test | `uv run pytest tests/<area>/test_<name>.py` |
| Smoke-check import | `uv run python -c "import app; print('ok')"` |

> Lint/format/type-check tools are not yet configured. Adding `ruff` (lint+format) is a recommended follow-up in `docs/checklist.md`.

## Run on boot (systemd)

Two things can start automatically via **systemd user units** (lingering is
enabled, so user units start at boot). Units + installer live in
`deploy/systemd/`; `deploy/systemd/install.sh` installs + enables both.

- **`magnification-web.service`** — the Flask web app on
  `http://127.0.0.1:13374` (`FLASK_DEBUG=0`, `Restart=on-failure`).
- **`magnification-daily-search.timer` + `.service`** — the LLM-gated daily
  scrape. On boot and once per day it runs the scrape **only if the LLM is
  reachable** (`GET {base_url}/models` from `config/llm_endpoint_config.json`);
  otherwise it re-checks every 10 min up to 6 times (~1 h), then skips the day.
  It searches every workspace whose daily search is on, one after another in run
  order (Options → Workspaces). Each workspace has its own once-per-day stamp
  (`data/daily_search_state.json` for Internships, `data/workspaces/<slug>/daily_search_state.json`
  otherwise), so duplicate runs are skipped per workspace and one failing doesn't stop the next.
  Runner: `utils/backend/scheduler` (`python -m utils.backend.scheduler`). See
  `docs/plans/systemd-daily-search.md` and `docs/plans/workspaces-multi-profile.md`.

| Task | Command |
| --- | --- |
| Install + enable both (from the checkout to run) | `deploy/systemd/install.sh` (`--now` also starts the web app now) |
| Manage the app | `jobs start` · `jobs restart` · `jobs stop` · `jobs status` · `jobs logs [-f]` · `jobs search [workspace]` · `jobs workspaces` (also `jobsctl <cmd>`) |
| Run one workspace's search now | `.venv/bin/python -m utils.backend.scheduler --force --workspace part-time` |
| List workspaces + which run daily | `.venv/bin/python -m utils.backend.scheduler --list` |
| Web app status / logs | `systemctl --user status magnification-web.service` · `journalctl --user -u magnification-web.service -e` |
| Probe the LLM gate (no scrape) | `.venv/bin/python -m utils.backend.scheduler --check-llm` |
| Force a scrape now (bypass daily guard) | `.venv/bin/python -m utils.backend.scheduler --force` |
| Inspect scrape schedule / logs | `systemctl --user list-timers magnification-daily-search.timer --all` · `journalctl --user -u magnification-daily-search.service -e` |
| Uninstall both | `deploy/systemd/uninstall.sh` |

> The units run `.venv/bin/python` directly (not `uv run`) to avoid any
> lock/sync/network attempt at boot; `install.sh` errors if the venv is missing.

## Testing & Verification

- Tests live in top-level `tests/`, grouped by area (`tests/<area>/test_<behavior>.py`). The repo
  root is put on `sys.path` by `[tool.pytest.ini_options] pythonpath = ["."]` in `pyproject.toml`,
  so `uv run pytest` collects them from the root; don't re-add per-file `sys.path` hacks.
- After backend changes: confirm `app.py` imports and the app starts.
- After UI changes: validate the responsive/accessibility checklist in
  `docs/skills/accessibility-mobile/SKILL.md`. The browser pane does not composite frames in this
  environment, so verify via the served HTML, the API, and wiring tests rather than screenshots.
- Doc/skill integrity is checked by `tests/docs/test_skill_pointers.py`; every relative path a
  Markdown doc names is checked by `tests/docs/test_doc_links.py` (`docs/plans/` is exempt — plans
  are a historical record and may name files that no longer exist).
- Two tests are **not** offline and can fail or hang without network/services:
  `tests/test_config_loading.py` calls real job boards, and
  `tests/recommend/test_recommend_service.py::test_analyze_api_and_report` needs the cached
  embedding model and a reachable LLM endpoint. Deselect them when working offline.
- **Every worktree now shares the real `data/magnificiation.db`** (see the shared-root note above).
  Tests that exercise `utils/backend/database/operations.py` must either run against an isolated
  in-memory engine (patch `init_db.SessionLocal`, e.g. `tests/database/test_clear_jobs.py`) or
  snapshot/restore the pre-existing active profile (e.g. `tests/profile/test_profile_api.py`).
  Never mutate real rows without one of these two guards.

## Documentation Maintenance

Update the relevant `docs/` file in the same change as the code:

- Stack/status → `docs/documentation.md`
- Files/dirs → `docs/structure.md`
- Commands/env/deps → `docs/workflow.md`
- Routes/endpoints → `docs/routes.md`, `docs/api-contract.md`
- UI components → `docs/component-map.md`
- Data flow → `docs/data-flow.md`
- Visual decisions → `docs/design-system.md`
- Outstanding work → `docs/checklist.md`
- Plans → `docs/plans/`

## Git Workflow

- Branch for non-trivial work; do not commit directly to `main`.
- Commit per logical phase. **Do not push unless the user explicitly asks.**
- End commit messages with the `Co-Authored-By` trailer when produced with an agent.

## Supported Agent Tools

Pointer files are maintained for: **Claude Code** (`.claude/skills/`), **OpenAI Codex** (`.agents/skills/`), and **Cursor** (`.cursor/rules/`). Each points to `docs/skills/global-project-rules/SKILL.md` and the relevant canonical skill. Gemini CLI and Antigravity are not configured.

## Handoff

When handing work to another agent or contributor: ensure the relevant `docs/` are updated, the active branch is committed, and any open items are listed in `docs/checklist.md`.

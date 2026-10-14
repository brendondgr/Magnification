# Decision Models as a Fit Engine — Plan

## 1. Introduction

Today every job's fit verdict comes from a generative LLM (`service._llm_rerank`): the model reads
the profile plus the job, writes a JSON `{"score", "rationale"}`, and the score becomes the `llm`
signal (weight 0.40) in `rag_score`. The user wants a second engine: a **decision model**, a small
classifier-style model that answers typed questions about an input with *probabilities* instead
of generated text. A switch would choose between the two engines, and the app would run its own
dedicated llama.cpp server for the decision model.

The candidate family is vLLM Semantic Router's **Decision 3.0** (`vllm-sr/d3-*`, Apache-2.0,
fine-tuned from Qwen3.5), served by llama.cpp's `POST /v1/systemone` (TypeSafe-compatible) API. The
`vllm-d3` support was merged on 2026-10-12 (ggml-org/llama.cpp PR 30383). The API supports three
question types:

| Type | Criteria | Answer |
| --- | --- | --- |
| `noul` (yes/no) | optional `{true, false}` descriptions | `noul`: P(true) |
| `choice` | `{option: description\|null}` (≤255) | `choice`, `probabilities`, `confidence` |
| `score` | 2–10 level descriptions, lowest first | `score` = probability-weighted level index, `probabilities`, `legend`, `confidence` |

A single request carries one `state` (text or JSON, plus optional images) and several named
questions. Each question is answered by its own forward pass, and the whole prompt must fit in
`--ubatch-size`. The model generates no text, so there are no parse failures and no rationale.

## 2. What was tested (2026-10-13)

Setup: Strix Halo (Radeon 8060S, 128 GB unified), llama.cpp **b11602** Vulkan build, `-c 16384
-b 8192 -ub 8192 -np 4`. The state is `{"candidate": {summary, skills, target_titles, goals}, "job":
{title, company, description[:4000]}}`, built from the active profile, at about 2,000 tokens per
question. Every test ran read-only against the real DB. Harness: `decision-models-bench/`.

There are **no human labels** yet (0 applied jobs, 2 saved), so accuracy is measured two ways:

- **Factual accuracy** on objective labels taken from job titles: "Summer 2027" vs
  Spring/Fall/Winter 2027 (50 jobs), and internship vs senior/staff/manager (50 jobs).
- **Agreement with the current LLM** ("skynet" via `localhost:4000`): Spearman ρ of rank order
  against stored verdicts (75 jobs stratified by score) and fresh verdicts (100 random jobs).
  AUC separates jobs the LLM rated ≥75 from <40. The "summer-goal AUC" asks whether the overall
  verdict ranks Summer-2027 jobs above other 2027 terms, which is the candidate's stated goal. That
  metric is computed the same way for both engines.

### Results — ranking table

| | d3-lite Q8 | d3-lite BF16 | d3-nano Q8 | d3-mini Q4_K_M | current LLM |
| --- | --- | --- | --- | --- | --- |
| Params / file | 0.85B / 1.1 GB | 0.85B / 2.0 GB | 2.2B / 2.6 GB | 4.5B / 3.7 GB | remote |
| **Latency, 1 decision (GPU)** | **377 ms** | 670 ms | 650 ms | 1,723 ms | 3,714 ms |
| **Rank 100 jobs (GPU)** | **39 s** | 65 s | 62 s | 170 s | 140 s @4 / 122 s @64 |
| Latency, 1 decision (CPU, 16 thr) | 3.5 s | — | 6.3 s | 11.8 s | — |
| Rank 100 jobs (CPU) | 345 s | — | 614 s | 1,156 s | — |
| "Summer 2027?" accuracy | 90% | 92% | 88% | **98%** | — |
| "Internship?" accuracy | 100% | 100% | 100% | 100% | — |
| ρ vs stored LLM (P(apply)) | 0.51 | 0.51 | 0.56 | **0.60** | — |
| ρ vs fresh LLM, 100 jobs | 0.63 | — | 0.66 | **0.79** | — |
| AUC (LLM ≥75 vs <40) | 0.86 | 0.87 | 0.86 | **0.89** | — |
| Summer-goal AUC | 0.73 | 0.73 | 0.79 | **0.98** | 0.94 |
| Pairwise (15 easy pairs, both orders) | 15/15 | 14/15 | 13/15 | 12/15 | — |
| Output failures | 0 | 0 | 0 | 0 | 1 unparseable / 116 |

"Rank 100 jobs" means one `noul` question per job at 4 parallel slots. Parallel slots barely help:
on GPU the run is compute-bound on prompt processing, so 100 × the single latency ≈ the wall
time.

### Follow-up (same day): parallelism, LLM factual accuracy, counterfactuals

**Parallel slots do not help.** I swept `-np` 1 → 100 (unified KV, ubatch up to 64k). Throughput
stays flat, and each request just waits longer:

| 100 jobs | np=1 | 4 | 16 | 32 | 64 | 100 |
| --- | --- | --- | --- | --- | --- | --- |
| lite GPU | 40.5 s | 39.7 s | 42.4 s | 43.9 s | 43.8 s | 49.6 s |
| nano GPU | 65.5 s | — | 64.8 s | — | 67.4 s | — |
| mini GPU | 149.3 s | — | 149.9 s | — | 151.3 s | — |
| lite CPU | — | 345 s | 374 s | — | — | — |

Prompt processing is compute-bound: about 4,800 tok/s (lite), 3,000 (nano) and 1,300 (mini) on
the 8060S. The only speed levers are fewer tokens per job and faster kernels (ROCm vs Vulkan,
untested).

**The current LLM answers the factual questions perfectly** when asked them directly: Summer 2027
50/50 and internship 50/50, with 0 unparseable responses (64 parallel; 27 s and 5 s per 50 jobs).

**Counterfactual pairs:** known-answer tests that need no human labels. The original job must
outscore the edited one. There are 23 real AI/ML Summer-2027 internships, each edited to Winter
2027 (term), rewritten as a senior role needing 8+ years (level), or paired with a real non-AI
Summer-2027 internship (field). Each cell shows the % of pairs ordered correctly, with the average
score drop in brackets:

| | term | level | field | overall | 92 jobs |
| --- | --- | --- | --- | --- | --- |
| d3-lite | 100% (−11) | 100% (−57) | 100% (−56) | 100% | 39 s |
| d3-nano | 83% (−16) | 100% (−56) | 100% (−61) | 94% | 60 s |
| **d3-mini** | **100% (−49)** | 100% (−65) | 100% (−71) | **100%** | 141 s |
| current LLM | 89% (−38) | 100% (−65) | 100% (−64) | 96% | 37 s @64 |

Every engine handles level and field. The term constraint separates them: lite always orders it
correctly but barely moves the score (−11); mini penalises it decisively (−49); the LLM missed
2–3 of 23. "Agreement with the LLM" (above) is retained for reference only; the LLM is not
ground truth.

### Findings

1. **Q8 vs full precision:** BF16 matches Q8 within noise on every metric and is 1.7× slower. Use Q8,
   or Q4_K_M for mini. Full precision buys nothing for a model that only reads a few logits.
2. **Bigger is better, unevenly.** Nano is a small step over lite at 1.6× the cost. Mini is a real
   step: it is the only model that respects the Summer-2027 goal (0.98, beating the LLM's 0.94),
   and it agrees most with the LLM (ρ 0.79). It costs 4.5× lite and is slightly slower than the
   remote LLM at 64 parallel.
3. **The score type is *not* the best primary signal.** For every model, the `noul` "Should the
   candidate apply?" probability beats the 5-level `score` question on ρ and AUC, and it spreads
   wider (sd 24–29 vs 15–22). The score is an expected level index, so it piles up in the middle
   levels. The current LLM has the same clustering problem: 534/1012 stored verdicts are in the
   80s and only 16 distinct values appear in 100 jobs. A probability is naturally continuous, so
   P(apply) × 100 is a drop-in replacement for the 0–100 `llm_score`.
4. **Narrow factual questions are the strength; holistic judgement is the weakness.** Every model
   gets "is this an internship?" 100% right, and mini gets "summer 2027?" 98% right. Lite's
   holistic verdict still under-weights the term constraint (0.73), but the same model answers the
   narrow term question correctly 90% of the time. **Decompose:** ask specific criteria as
   separate `noul` questions and combine them deterministically, instead of asking one question
   for everything.
5. **Pairwise `choice` works with no position bias** (P(first slot) 0.48–0.50), but it costs O(pairs)
   and the test pairs were easy. It is useful for re-ordering a shortlist, not for scoring
   everything.
6. **`choice` needs phrasing care.** In an exploratory run, "what level is this job relative to
   the candidate?" (internship / entry / senior) labelled 73 of 75 nano jobs "entry", although
   most were internships. Validate every new choice question with the harness first.
7. **CPU works but is 9–10× slower.** CPU and GPU give the same answers (max |Δp| ≤ 0.033 on
   shared jobs). CPU-lite (345 s per 100 jobs) is fine for the overnight daily scrape but not for
   interactive use.
8. **What d3 cannot do:** write a rationale. The detail panel's prose explanation needs the
   generative LLM, or a structured rationale built from the criteria answers.

## 3. Recommendation

- **Question design:** the primary signal is `noul` "Should the candidate apply to this job?", and
  `llm_score = P × 100`. Add profile-driven **criteria** as further `noul` questions (for example
  "Is this position for summer 2027?"). A *hard* criterion multiplies the score; a *soft* one
  blends in. `score` is optional and display-only ("fit level"); `choice` is for categorical
  fields (industry, level) after validation.
- **Default model:** d3-mini Q4_K_M for quality. d3-lite Q8 is a "fast" option that ranks 100 jobs
  in 39 s. Nano is not worth its cost over lite.
- **Server:** an **app-owned dedicated llama-server**, with an "external URL" escape hatch.
  - lcpp/AIHub (port 7000 / 7710) cannot host d3 today: its `current` binary is b9692, about
    2,000 builds before d3 support, and its default server params are generation-oriented
    (`jinja`, reasoning flags).
  - Upgrading lcpp's `current` symlink affects every model the user runs through it, so that is
    the user's call. Once it is upgraded, "external" mode can point at an lcpp-launched instance.
- **Engine switch:** `fit_engine = "llm" | "decision" | "hybrid"`. Hybrid uses the decision model
  for every job and the LLM for a prose rationale on demand (or on the top-K only).

## 4. Decisions (user, 2026-10-13)

- **d3-mini is the default fit engine.** The generative LLM stays available behind a switch.
- Scope is the "small build": a managed server, the engine switch, automatic fallback between
  engines, and a minimal Options UI. Profile-driven criteria questions, the hybrid prose
  rationale, choice-based industry enrichment and pairwise re-rank are **deferred** (listed in
  `docs/checklist.md`).
- Rationale: the decision verdict is stored as a short structured line ("Decision model (d3):
  87% worth applying"). No prose.

## 5. Implementation phases (as executed)

### Phase 1 — Decision backend

- `utils/backend/decision/config.py`: `config/decision_config.json` (gitignored, resolved through
  `paths.get_project_root()`). Fields: `model_path`, `server_binary` (falls back to
  `$MAGNIFICATION_LLAMA_SERVER`, then `llama-server` on `PATH`), `base_url` (external server;
  blank = managed), `host`/`port` (127.0.0.1:13375), `device` (`gpu`|`cpu`), `ctx`/`ubatch`
  (16384/8192), `parallel` (1, since more slots do not raise throughput), `threads`, `env`,
  `idle_shutdown_min` (15), `startup_timeout` and `request_timeout`.
- `utils/backend/decision/server.py`: a process-wide manager. `ensure_running()` reuses any
  decision server already on the port (another app process, or the dev reloader's orphan).
  Otherwise it spawns `llama-server` and waits for `/health` plus a `decisions` modality. Idle
  shutdown and an `atexit` stop apply only to a server this process spawned.
- `utils/backend/decision/client.py`: `decide()` and `decide_many()` over `POST /v1/systemone`.
  Per-item failures become `None`, and a progress callback is supported.
- `utils/backend/decision/fit.py`: builds the benchmarked state (candidate summary, skills, target
  titles, goals + job title, company, description[:4000]). One `noul` question ("Should the
  candidate apply to this job?") gives `llm_score = P × 100`.

### Phase 2 — Fit engine switch

- `runtime_config`: `fit_engine` (`"decision"` default | `"llm"`) and `fit_fallback` (default
  true). A runtime dict *without* these keys (legacy callers, tests) behaves exactly as before:
  LLM, no fallback.
- `job_analyses.fit_source` (idempotent migration) records which engine produced the stored
  verdict. Gap-fill treats a verdict as present only when its source matches the active engine
  (legacy NULL = `llm`), so switching engines re-fills verdicts instead of mixing them.
- `service._fit_rerank` dispatches. It picks the coverage set (`_select_llm_indices`, now
  engine-aware), runs the primary engine, then runs the other engine on any job the primary
  failed (when `fit_fallback` is on). The decision path reports per-job progress.
- `rescore_jobs` preserves `fit_source` together with the verdict.

### Phase 3 — Options UI + docs

- Options → **Decision Model** tab: model path, server binary, external URL, GPU/CPU, port,
  idle shutdown, plus Save / Start / Stop / Test and a status line. Runtime tab: a **Fit engine**
  switch (Decision model / LLM) and a fallback toggle. The detail panel's bar reads "Decision fit"
  or "LLM fit" according to `fit_source`.
- New endpoints under `/api/options/decision*`; docs: `recommendation.md`, `workflow.md`,
  `routes.md`, `api-contract.md`, `component-map.md`, `structure.md`, `database.md`,
  `checklist.md`.

### Verification

- Offline tests: a fake `/v1/systemone` HTTP server, the manager with a fake binary script,
  engine dispatch + fallback, `fit_source` gap-fill, config round-trip, endpoint wiring.
- Live: start d3-mini through the manager and score real jobs end-to-end against an in-memory
  copy of the analysis flow (never POSTing config to the running app).

## 6. Local setup done for the test (outside the repo)

- `~/Models/LLMs/runtime/llama.cpp/bin/llama-b11602/` — new Vulkan build. `current` still points
  to b9692.
- `~/Models/LLMs/models/vllm-d3/` — `vllm-d3-lite-Q8_0.gguf`, `vllm-d3-lite-BF16.gguf`,
  `vllm-d3-nano-Q8_0.gguf`, `vllm-d3-mini-Q4_K_M.gguf`. No `mmproj` (text only).

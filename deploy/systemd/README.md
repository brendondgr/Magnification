# Systemd deploy — web app on boot + LLM-gated daily job search

These are **systemd user units** that (1) run the Magnification web app on boot
and (2) run the daily job search automatically. The machine already runs the
local LLM as a user service (`llamacpp-router.service`) and has lingering enabled
(`loginctl enable-linger`), so user units start at boot without a login.

## Web app (`magnification-web.service`)

Runs `app.py` (Flask) on **http://127.0.0.1:13374** with `FLASK_DEBUG=0` (no
auto-reloader) and `Restart=on-failure`. Enabled by `install.sh`; starts at boot.
Change the port via the `PORT=` line in `magnification-web.service`.

## Manage it: the `jobs` command

These are systemd **user** units, so `sudo systemctl ...` can't see them (that
talks to the *system* manager) — use `systemctl --user`, or the wrapper:

```bash
jobs start        # start the web app (http://127.0.0.1:13374)
jobs restart      # restart it
jobs stop         # stop it
jobs status       # status
jobs logs [-f]    # recent logs (-f to follow)
jobs search       # run the daily job search now for every daily workspace (bypasses the daily guard)
jobs search part-time   # ...or for just one workspace
jobs workspaces   # list workspaces and which ones run daily
```

`install.sh` installs this as `~/.local/bin/jobsctl` plus a `jobs` shell function
in `~/.bashrc` (the bare name `jobs` is a bash builtin, so the function overrides
it for these subcommands and falls back to the builtin otherwise). After
installing, open a new shell or run `source ~/.bashrc`. `jobsctl <cmd>` works
without the function.

## Daily search — what it does

On boot (and once per day) the timer starts a oneshot service that runs
`python -m utils.backend.scheduler`. That runner:

1. Picks the workspaces whose daily search is on (Options → Workspaces), in run
   order, and skips any whose search today was already handled (each workspace has
   its own once-per-day stamp: `data/daily_search_state.json` for Internships,
   `data/workspaces/<slug>/daily_search_state.json` for the others).
2. Otherwise probes the LLM (`GET {base_url}/models`, endpoint from
   `config/llm_endpoint_config.json`). It re-checks **every 10 minutes, up to 6
   times (~1 hour)**.
3. The first time the LLM is reachable, it runs the full scrape + analysis once
   per due workspace, one after another, inside that workspace (its own search
   config and database), and stamps each. One workspace failing doesn't stop the
   next.
4. If all 6 checks fail, it logs and **skips the day** (stamps every due workspace
   `llm_unavailable`); nothing retries until the next boot/daily trigger.

The retry loop lives in the Python runner, so the units stay simple.

## Files

| File | Purpose |
| --- | --- |
| `magnification-web.service` | Flask web app on port 13374 (`WantedBy=default.target`). Template (`{{REPO_ROOT}}`, `{{PYTHON}}`). |
| `magnification-daily-search.service` | Oneshot unit; runs the scheduler CLI. Template. |
| `magnification-daily-search.timer` | Boot (`OnBootSec`) + daily (`OnCalendar`) trigger. Template. |
| `install.sh` | Renders + installs + enables the units for this checkout. |
| `uninstall.sh` | Disables + removes the installed units. |

## Install

Run from the checkout the units should point at (normally the **main** checkout):

```bash
deploy/systemd/install.sh          # install + enable both (live at next boot)
deploy/systemd/install.sh --now    # also start the web app in this session
```

`--now` starts only the web app; the daily-search timer is never auto-started
(that would fire the boot trigger immediately and could launch a scrape). Start
the web app manually with `systemctl --user start magnification-web.service`.

`install.sh` requires a working venv at `.venv/bin/python` (it does not use
`uv run`, to avoid any lock/sync/network attempt at boot).

## Inspect / operate

```bash
systemctl --user list-timers magnification-daily-search.timer --all
systemctl --user status magnification-daily-search.service
journalctl --user -u magnification-daily-search.service -e

# Probe the LLM gate without scraping (exit 0 = reachable):
.venv/bin/python -m utils.backend.scheduler --check-llm ; echo exit=$?

# Trigger a run now:
systemctl --user start magnification-daily-search.service   # honors once-per-day guard
.venv/bin/python -m utils.backend.scheduler --force         # bypasses the guard
```

## Change the schedule / retry

- **Daily time:** edit `OnCalendar=` in the timer (e.g. `*-*-* 07:30:00`), then
  re-run `install.sh` (or `systemctl --user daemon-reload`).
- **Retry cadence:** the runner defaults to 6 checks × 10 min. Override per-run
  with `--max-attempts` / `--interval-seconds`, or edit `ExecStart` in the
  service template.

## Uninstall

```bash
deploy/systemd/uninstall.sh
```

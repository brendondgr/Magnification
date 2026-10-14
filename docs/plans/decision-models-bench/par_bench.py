"""Rank the same 100 jobs (1 noul question each) at a given client concurrency.

python par_bench.py <db> <port> <label> <concurrency>   → appends a line to par_results.jsonl
"""
import json
import random
import sqlite3
import statistics
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

DB, PORT, LABEL, CONC = sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4])
URL = f"http://127.0.0.1:{PORT}/v1/systemone"
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
prof = c.execute("select interests_paragraph, skills, job_titles, llm_instructions "
                 "from profiles where is_active=1").fetchone()
CAND = {"summary": prof[0], "skills": json.loads(prof[1] or "[]"),
        "target_titles": json.loads(prof[2] or "[]"), "goals": prof[3] or ""}
rows = sorted(c.execute("select j.id, j.title, j.company, j.description from jobs j "
                        "where length(j.description) > 200").fetchall(), key=lambda r: r[0])
random.Random(11).shuffle(rows)
RANK = rows[:100]
Q = {"a": {"type": "noul", "instructions": "Should the candidate apply to this job?"}}


def one(r):
    body = {"state": {"candidate": CAND, "job": {"title": r[1], "company": r[2],
                                                 "description": (r[3] or "")[:4000]}}, "questions": Q}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    t = time.perf_counter()
    with urllib.request.urlopen(req, timeout=1800) as resp:
        out = json.load(resp)
    return r[0], out["answers"]["a"]["noul"], time.perf_counter() - t, out["usage"]["input_tokens"]


one(RANK[0])  # warm-up
t0 = time.perf_counter()
with ThreadPoolExecutor(CONC) as ex:
    res = list(ex.map(one, RANK))
wall = time.perf_counter() - t0
toks = sum(r[3] for r in res)
line = {"label": LABEL, "conc": CONC, "wall_s": round(wall, 1), "jobs_per_s": round(100 / wall, 2),
        "tok_per_s": round(toks / wall), "median_req_s": round(statistics.median(r[2] for r in res), 2),
        "probs": {r[0]: r[1] for r in res}}
print(f"[{LABEL} np={CONC}] 100 jobs in {wall:.1f}s → {100/wall:.2f} jobs/s, {toks/wall:.0f} prompt tok/s, "
      f"median request {line['median_req_s']}s", flush=True)
with open("par_results.jsonl", "a") as f:
    f.write(json.dumps(line) + "\n")

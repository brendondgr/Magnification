"""Time the app's current generative fit verdict (same prompt + client) on the same 100 ranking jobs.

Run from the repo root: .venv/bin/python <this> <scratch_dir>
"""
import json
import random
import sqlite3
import statistics
import sys
import time

from utils.backend.llm.client import OpenAIClient
from utils.backend.llm.config import load_llm_endpoint_config
from utils.backend.recommend import ranker
from utils.backend.recommend.service import _LLM_VERDICT_PROMPT, _coerce_verdict

out_dir = sys.argv[1]
c = sqlite3.connect("file:data/magnificiation.db?mode=ro", uri=True)
ALL = c.execute("select j.id, j.title, j.company, j.description, a.llm_score from jobs j "
                "left join job_analyses a on a.job_id=j.id where length(j.description) > 200").fetchall()
rows = sorted(ALL, key=lambda r: r[0])
random.Random(11).shuffle(rows)
RANK = rows[:100]

p = c.execute("select interests_paragraph, skills, job_titles, keyword_groups from profiles where is_active=1").fetchone()
profile = {"interests_paragraph": p[0], "skills": json.loads(p[1] or "[]"),
           "job_titles": json.loads(p[2] or "[]"), "keyword_groups": json.loads(p[3] or "[]")}
summary = ranker.build_profile_query(profile)[:2000]
cfg = load_llm_endpoint_config()
client = OpenAIClient.from_config(cfg)


def msgs(r):
    return [{"role": "system", "content": _LLM_VERDICT_PROMPT},
            {"role": "user", "content": f"Candidate profile:\n{summary}\n\nJob: {r[1]}\n{(r[3] or '')[:4000]}"}]


res = {"label": "generative-llm (skynet)"}
lat = []
for r in RANK[:5]:
    t = time.perf_counter()
    client.chat_many([msgs(r)], max_workers=1, as_json=True)
    lat.append(time.perf_counter() - t)
res["latency_1q_ms"] = round(statistics.median(lat) * 1000)

t = time.perf_counter()
v4 = client.chat_many([msgs(r) for r in RANK[:16]], max_workers=4, as_json=True)
w4 = time.perf_counter() - t
res["rank100_s_par4"] = round(w4 * 100 / 16, 1)

t = time.perf_counter()
v64 = client.chat_many([msgs(r) for r in RANK], max_workers=64, as_json=True)
w64 = time.perf_counter() - t
res["rank100_s_par64"] = round(w64, 1)
scores = {r[0]: (_coerce_verdict(v) or (None,))[0] for r, v in zip(RANK, v64)}
res["valid"] = sum(s is not None for s in scores.values())
res["scores"] = scores
print(f"[LLM] 1-job latency {res['latency_1q_ms']} ms | 100 jobs: {res['rank100_s_par4']}s @4 parallel "
      f"(extrapolated from 16), {res['rank100_s_par64']}s @64 parallel | {res['valid']}/100 parseable")
json.dump(res, open(f"{out_dir}/bench_llm.json", "w"), indent=1)

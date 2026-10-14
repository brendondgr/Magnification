"""Ask the current generative LLM the same factual yes/no questions as bench_d3.py, on the same jobs.

Run with PYTHONPATH=<repo>: python llm_factual.py <db>
"""
import json
import random
import re
import sqlite3
import statistics
import sys
import time

from utils.backend.llm.client import OpenAIClient
from utils.backend.llm.config import load_llm_endpoint_config

DB = sys.argv[1]
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
ALL = c.execute("select j.id, j.title, j.company, j.description, a.llm_score from jobs j "
                "left join job_analyses a on a.job_id=j.id where length(j.description) > 200").fetchall()
scored = [r for r in ALL if r[4] is not None]


def pick(rows, n):  # identical to bench_d3.py
    rows = sorted(rows, key=lambda r: r[0])
    random.Random(11).shuffle(rows)
    return rows[:n]


summer = pick([r for r in scored if re.search(r"summer\s*2027", r[1], re.I)], 25)
other_term = pick([r for r in scored if re.search(r"(spring|fall|autumn|winter)\s*2027", r[1], re.I)
                   and not re.search(r"summer", r[1], re.I)], 25)
interns = pick([r for r in ALL if re.search(r"\bintern", r[1], re.I)], 25)
seniors = pick([r for r in ALL if re.search(r"\b(senior|sr\.?|staff|principal|director|manager|lead)\b", r[1], re.I)
                and not re.search(r"intern", r[1], re.I)], 25)

SYS = ('You answer a yes/no question about a job posting. Return ONLY a JSON object '
       '{"answer": true} or {"answer": false}. No prose, no code fences.')
client = OpenAIClient.from_config(load_llm_endpoint_config())


def ask(question, rows):
    msgs = [[{"role": "system", "content": SYS},
             {"role": "user", "content": f"Question: {question}\n\nJob title: {r[1]}\nCompany: {r[2]}\n"
                                         f"Description:\n{(r[3] or '')[:3000]}"}] for r in rows]
    raw = client.chat_many(msgs, max_workers=64, as_json=True)
    out = []
    for v in raw:
        a = v.get("answer") if isinstance(v, dict) else None
        if isinstance(a, str):
            a = {"true": True, "yes": True, "false": False, "no": False}.get(a.strip().lower())
        out.append(a if isinstance(a, bool) else None)
    return out


res = {"label": "current-LLM"}
lat = []
for r in summer[:5]:
    t = time.perf_counter()
    ask("Is this position for summer 2027?", [r])
    lat.append(time.perf_counter() - t)
res["latency_1q_ms"] = round(statistics.median(lat) * 1000)

for key, q, pos, neg in (("term", "Is this position for summer 2027?", summer, other_term),
                         ("intern", "Is this position an internship?", interns, seniors)):
    t = time.perf_counter()
    ans = ask(q, pos + neg)
    wall = time.perf_counter() - t
    truth = [True] * len(pos) + [False] * len(neg)
    ok = sum(a == y for a, y in zip(ans, truth))
    failed = sum(a is None for a in ans)
    res[f"{key}_acc"] = round(ok / len(truth), 3)
    res[f"{key}_failed"] = failed
    res[f"{key}_wall_s"] = round(wall, 1)
    wrong = [(r[1][:70], y, a) for r, a, y in zip(pos + neg, ans, truth) if a != y]
    res[f"{key}_wrong"] = wrong
    print(f"[current-LLM] {key}: {ok}/{len(truth)} correct ({res[f'{key}_acc']:.0%}), {failed} unparseable, "
          f"{wall:.1f}s for {len(truth)} @64 parallel", flush=True)
    for w in wrong:
        print(f"    wrong: {w[0]!r} truth={w[1]} llm={w[2]}", flush=True)
print(f"[current-LLM] 1-question latency {res['latency_1q_ms']} ms", flush=True)
json.dump(res, open("llm_factual.json", "w"), indent=1)

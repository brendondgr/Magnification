"""Counterfactual accuracy: known-answer pairs built from real jobs, no human labels needed.

  python -I cf_bench.py <db> d3 <port> <label>          (decision model, P(apply))
  PYTHONPATH=<repo> python cf_bench.py <db> llm - llm   (current generative LLM, run from repo root)

Pairs (the first item must score higher):
  term  : AI/ML Summer-2027 internship  vs  the same posting rewritten to Winter 2027
  level : same internship               vs  rewritten as a senior role needing 8+ years
  field : AI/ML Summer-2027 internship  vs  a real non-AI Summer-2027 internship
"""
import json
import random
import re
import sqlite3
import statistics
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

DB, MODE, PORT, LABEL = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
ALL = sorted(c.execute("select id, title, company, description from jobs where length(description) > 400")
             .fetchall(), key=lambda r: r[0])
AI = r"\b(ai|a\.i\.|ml|llm|nlp|agents?|agentic)\b|machine learning|artificial intelligence|data scien|deep learning|computer vision"
NON_AI = r"\b(civil|structural|mechanical|accounting|audit|tax|finance|marketing|electrical|human resources|hr|sales|supply chain|construction|legal)\b"
base = [r for r in ALL if re.search(r"\bintern", r[1], re.I) and re.search(r"summer\s*'?(20)?27", r[1], re.I)
        and re.search(AI, r[1], re.I)]
nonai = [r for r in ALL if re.search(r"\bintern", r[1], re.I) and re.search(r"summer\s*'?(20)?27", r[1], re.I)
         and re.search(NON_AI, r[1], re.I) and not re.search(AI, r[1] + " " + (r[3] or "")[:1500], re.I)]
rng = random.Random(5)
rng.shuffle(base)
rng.shuffle(nonai)
N = min(25, len(base), len(nonai))
base, nonai = base[:N], nonai[:N]


def job(r):
    return {"title": r[1], "company": r[2], "description": (r[3] or "")[:4000]}


def to_winter(j):
    sub = lambda s: re.sub(r"(?i)summer", "Winter", s)
    return {**j, "title": sub(j["title"]), "description": sub(j["description"])}


def to_senior(j):
    t = re.sub(r"(?i)\s*[-–(]?\s*summer\s*'?(20)?27\s*\)?", "", j["title"])
    t = "Senior " + re.sub(r"(?i)\b(internship|intern|co-op)\b", "Engineer", t).strip(" -–")
    d = re.sub(r"(?i)\b(internship|intern)\b", "role", j["description"])
    req = ("This is a full-time senior position, not an internship. Requirements: 8+ years of "
           "professional industry experience and a track record of leading teams. ")
    return {**j, "title": t, "description": req + d}


items = []  # (kind, pair_index, slot, job_dict)
for i, r in enumerate(base):
    j = job(r)
    items += [("base", i, 0, j), ("term", i, 1, to_winter(j)), ("level", i, 1, to_senior(j)),
              ("field", i, 1, job(nonai[i]))]

p = c.execute("select interests_paragraph, skills, job_titles, llm_instructions, keyword_groups "
              "from profiles where is_active=1").fetchone()

if MODE == "d3":
    CAND = {"summary": p[0], "skills": json.loads(p[1] or "[]"),
            "target_titles": json.loads(p[2] or "[]"), "goals": p[3] or ""}
    URL = f"http://127.0.0.1:{PORT}/v1/systemone"

    def score(j):
        body = {"state": {"candidate": CAND, "job": j},
                "questions": {"a": {"type": "noul", "instructions": "Should the candidate apply to this job?"}}}
        req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=1800) as resp:
            return json.load(resp)["answers"]["a"]["noul"] * 100

    t = time.perf_counter()
    with ThreadPoolExecutor(4) as ex:
        scores = list(ex.map(lambda it: score(it[3]), items))
    wall = time.perf_counter() - t
else:
    from utils.backend.llm.client import OpenAIClient
    from utils.backend.llm.config import load_llm_endpoint_config
    from utils.backend.recommend import ranker
    from utils.backend.recommend.service import _LLM_VERDICT_PROMPT, _coerce_verdict
    summary = ranker.build_profile_query({"interests_paragraph": p[0], "skills": json.loads(p[1] or "[]"),
                                          "job_titles": json.loads(p[2] or "[]"),
                                          "keyword_groups": json.loads(p[4] or "[]")})[:2000]
    client = OpenAIClient.from_config(load_llm_endpoint_config())
    msgs = [[{"role": "system", "content": _LLM_VERDICT_PROMPT},
             {"role": "user", "content": f"Candidate profile:\n{summary}\n\nJob: {it[3]['title']}\n{it[3]['description']}"}]
            for it in items]
    t = time.perf_counter()
    raw = client.chat_many(msgs, max_workers=64, as_json=True)
    wall = time.perf_counter() - t
    scores = [(_coerce_verdict(v) or (None,))[0] for v in raw]

base_s = {it[1]: s for it, s in zip(items, scores) if it[0] == "base"}
out = {"label": LABEL, "n_pairs": N, "wall_s": round(wall, 1),
       "failed": sum(s is None for s in scores)}
line = []
for kind in ("term", "level", "field"):
    wins, drops = [], []
    for it, s in zip(items, scores):
        if it[0] != kind or s is None or base_s.get(it[1]) is None:
            continue
        b = base_s[it[1]]
        wins.append(1.0 if b > s else 0.5 if b == s else 0.0)
        drops.append(b - s)
    if not wins:
        out[f"{kind}_acc"] = None
        line.append(f"{kind} n/a")
        continue
    out[f"{kind}_acc"] = round(statistics.mean(wins), 3)
    out[f"{kind}_drop"] = round(statistics.mean(drops), 1)
    line.append(f"{kind} {out[f'{kind}_acc']:.0%} (avg drop {out[f'{kind}_drop']:+.0f}, n={len(wins)})")
accs = [out[k] for k in ("term_acc", "level_acc", "field_acc") if out[k] is not None]
out["overall_acc"] = round(statistics.mean(accs), 3) if accs else 0.0
print(f"[{LABEL}] {N} pairs/kind — " + " | ".join(line) +
      f" | overall {out['overall_acc']:.0%} | {wall:.0f}s for {len(items)} jobs, {out['failed']} failed", flush=True)
with open("cf_results.jsonl", "a") as f:
    f.write(json.dumps(out) + "\n")

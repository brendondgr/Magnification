"""Consolidated vllm-d3 benchmark: accuracy + latency + ranking time. Read-only on the app DB.

python bench_d3.py <db> <port> <label> [--timing-only]
Writes bench_<label>.json.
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

DB, PORT, LABEL = sys.argv[1], int(sys.argv[2]), sys.argv[3]
TIMING_ONLY = "--timing-only" in sys.argv
URL = f"http://127.0.0.1:{PORT}/v1/systemone"
PAR = 4

c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
prof = c.execute("select interests_paragraph, skills, job_titles, llm_instructions "
                 "from profiles where is_active=1").fetchone()
CANDIDATE = {"summary": prof[0], "skills": json.loads(prof[1] or "[]"),
             "target_titles": json.loads(prof[2] or "[]"), "goals": prof[3] or ""}
ALL = c.execute("select j.id, j.title, j.company, j.description, a.llm_score from jobs j "
                "left join job_analyses a on a.job_id=j.id where length(j.description) > 200").fetchall()

# ---- datasets (deterministic) ----
rng = random.Random(7)
scored = [r for r in ALL if r[4] is not None]
buckets = {}
for r in scored:
    buckets.setdefault(min(int(r[4] // 20), 4), []).append(r)
FIT = []
for b in sorted(buckets):
    rng.shuffle(buckets[b])
    FIT += buckets[b][:15]

def pick(rows, n):
    rows = sorted(rows, key=lambda r: r[0])
    random.Random(11).shuffle(rows)
    return rows[:n]

summer = pick([r for r in scored if re.search(r"summer\s*2027", r[1], re.I)], 25)
other_term = pick([r for r in scored if re.search(r"(spring|fall|autumn|winter)\s*2027", r[1], re.I)
                   and not re.search(r"summer", r[1], re.I)], 25)
interns = pick([r for r in ALL if re.search(r"\bintern", r[1], re.I)], 25)
seniors = pick([r for r in ALL if re.search(r"\b(senior|sr\.?|staff|principal|director|manager|lead)\b", r[1], re.I)
                and not re.search(r"intern", r[1], re.I)], 25)
RANK = pick(ALL, 100)

FIT_LEVELS = [
    "poor fit: wrong field or the candidate clearly would not want or qualify for it",
    "weak fit: some overlap but mostly outside the candidate's goals or skills",
    "moderate fit: related field, partial overlap with skills and goals",
    "good fit: matches the candidate's skills and goals with minor gaps",
    "excellent fit: squarely what the candidate is looking for and qualified for",
]
Q_APPLY = {"type": "noul", "instructions": "Should the candidate apply to this job?"}
Q_FIT = {"type": "score", "instructions": "How well does this job fit the candidate, considering "
         "their skills, goals, target roles and seniority?", "criteria": FIT_LEVELS}


def post(payload):
    req = urllib.request.Request(URL, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    t = time.perf_counter()
    with urllib.request.urlopen(req, timeout=600) as r:
        out = json.load(r)
    return out, time.perf_counter() - t


def job(r, n=4000):
    return {"title": r[1], "company": r[2], "description": (r[3] or "")[:n]}


def pmap(fn, items):
    t = time.perf_counter()
    with ThreadPoolExecutor(PAR) as ex:
        res = list(ex.map(fn, items))
    return res, time.perf_counter() - t


def ranks(x):
    order = sorted(range(len(x)), key=lambda i: x[i])
    rk = [0.0] * len(x)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and x[order[j + 1]] == x[order[i]]:
            j += 1
        for k in range(i, j + 1):
            rk[order[k]] = (i + j) / 2
        i = j + 1
    return rk


def spearman(a, b):
    return statistics.correlation(ranks(a), ranks(b))


def auc(pos, neg):
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))


out = {"label": LABEL}
post({"state": {"candidate": CANDIDATE, "job": job(RANK[0])}, "questions": {"a": Q_APPLY}})  # warm-up

# ---- timing ----
lat = [post({"state": {"candidate": CANDIDATE, "job": job(r)}, "questions": {"a": Q_APPLY}})[1]
       for r in RANK[:10]]
out["latency_1q_ms"] = round(statistics.median(lat) * 1000)
n_rank = 20 if TIMING_ONLY else 100
rank_res, rank_wall = pmap(
    lambda r: post({"state": {"candidate": CANDIDATE, "job": job(r)}, "questions": {"a": Q_APPLY}})[0],
    RANK[:n_rank])
out["rank_n"] = n_rank
out["rank_wall_s"] = round(rank_wall, 1)
out["rank100_s"] = round(rank_wall * 100 / n_rank, 1)
out["rank_probs"] = {r[0]: a["answers"]["a"]["noul"] for r, a in zip(RANK, rank_res)}
out["median_tok"] = statistics.median(a["usage"]["input_tokens"] for a in rank_res)
print(f"[{LABEL}] 1-question latency {out['latency_1q_ms']} ms; ranked {n_rank} jobs in "
      f"{rank_wall:.1f}s → {out['rank100_s']}s per 100 jobs ({PAR} parallel)", flush=True)

if not TIMING_ONLY:
    # ---- A. factual accuracy (labels from titles) ----
    def factual(q, pos, neg):
        res, _ = pmap(lambda r: post({"state": job(r, 3000),
                                      "questions": {"q": {"type": "noul", "instructions": q}}})[0]
                      ["answers"]["q"]["noul"], pos + neg)
        p, n = res[:len(pos)], res[len(pos):]
        acc = (sum(x > 0.5 for x in p) + sum(x <= 0.5 for x in n)) / len(res)
        return round(acc, 3), round(auc(p, n), 3)
    out["term_acc"], out["term_auc"] = factual("Is this position for summer 2027?", summer, other_term)
    out["intern_acc"], out["intern_auc"] = factual("Is this position an internship?", interns, seniors)
    print(f"[{LABEL}] factual: summer-2027 acc {out['term_acc']} (AUC {out['term_auc']}); "
          f"internship acc {out['intern_acc']} (AUC {out['intern_auc']})", flush=True)

    # ---- B. fit agreement with the stored generative-LLM verdict ----
    def fit_one(r):
        a = post({"state": {"candidate": CANDIDATE, "job": job(r)},
                  "questions": {"apply": Q_APPLY, "fit": Q_FIT}})[0]["answers"]
        return a["apply"]["noul"] * 100, a["fit"]["score"] / 4 * 100
    fit_set = FIT + [r for r in summer + other_term if r not in FIT]
    res, wall = pmap(fit_one, fit_set)
    by_id = {r[0]: v for r, v in zip(fit_set, res)}
    llm = [r[4] for r in FIT]
    ap = [by_id[r[0]][0] for r in FIT]
    ft = [by_id[r[0]][1] for r in FIT]
    hi = lambda k: [by_id[r[0]][k] for r in FIT if r[4] >= 75]
    lo = lambda k: [by_id[r[0]][k] for r in FIT if r[4] < 40]
    out.update(apply_rho=round(spearman(ap, llm), 3), fit_rho=round(spearman(ft, llm), 3),
               apply_auc=round(auc(hi(0), lo(0)), 3), fit_auc=round(auc(hi(1), lo(1)), 3),
               fit_sd=round(statistics.pstdev(ft), 1), apply_sd=round(statistics.pstdev(ap), 1),
               jobs_per_s_2q=round(len(fit_set) / wall, 2))
    # C. does the overall verdict respect the candidate's Summer-2027 goal? (same metric for the LLM)
    out["constraint_auc_d3"] = round(auc([by_id[r[0]][0] for r in summer],
                                         [by_id[r[0]][0] for r in other_term]), 3)
    out["constraint_auc_llm"] = round(auc([r[4] for r in summer], [r[4] for r in other_term]), 3)
    print(f"[{LABEL}] vs LLM: apply ρ {out['apply_rho']} AUC {out['apply_auc']} | fit-score ρ "
          f"{out['fit_rho']} AUC {out['fit_auc']} | spread sd apply {out['apply_sd']} fit {out['fit_sd']} | "
          f"summer-goal AUC d3 {out['constraint_auc_d3']} vs LLM {out['constraint_auc_llm']}", flush=True)

    # ---- D. pairwise choice (both orders) ----
    hi_r = [r for r in FIT if r[4] >= 80][:15]
    lo_r = [r for r in FIT if r[4] < 40][:15]
    def pair(ab):
        a, b = ab
        return post({"state": {"candidate": CANDIDATE, "job_A": job(a, 1800), "job_B": job(b, 1800)},
                     "questions": {"q": {"type": "choice",
                                         "instructions": "Which job is a better fit for the candidate?",
                                         "criteria": {"A": "job_A", "B": "job_B"}}}})[0]["answers"]["q"]["probabilities"]["A"]
    jobs_pairs = list(zip(hi_r, lo_r))
    res, pwall = pmap(pair, jobs_pairs + [(b, a) for a, b in jobs_pairs])
    n = len(jobs_pairs)
    agree = sum(((res[i] + 1 - res[n + i]) / 2) > 0.5 for i in range(n))
    out["pair_agree"] = f"{agree}/{n}"
    out["pair_first_bias"] = round(statistics.mean(res), 3)
    out["pair_ms"] = round(pwall / len(res) * PAR * 1000)
    print(f"[{LABEL}] pairwise: agrees with LLM ordering {agree}/{n}; P(first slot) "
          f"{out['pair_first_bias']} (0.5 = unbiased)", flush=True)

json.dump(out, open(f"bench_{LABEL}.json", "w"), indent=1)

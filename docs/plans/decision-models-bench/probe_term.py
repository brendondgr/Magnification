import json, sqlite3, sys, urllib.request
DB, PORT = sys.argv[1], int(sys.argv[2])
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
rows = c.execute("select j.title, j.description, a.llm_score from jobs j join job_analyses a on a.job_id=j.id "
                 "where a.llm_score is not null and (j.title like '%Winter 2027%' or j.title like '%Fall 2027%' "
                 "or j.title like '%Summer 2027%' or j.title like '%Spring 2027%') limit 24").fetchall()
Q = {"summer": {"type": "noul", "instructions": "Is this position for summer 2027?"},
     "intern": {"type": "noul", "instructions": "Is this position an internship?"}}
for t, d, s in rows:
    body = {"state": {"title": t, "description": (d or "")[:3000]}, "questions": Q}
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/systemone", json.dumps(body).encode(), {"Content-Type": "application/json"})
    a = json.load(urllib.request.urlopen(req))["answers"]
    print(f"{t[:60]:60s} LLM {s:5.0f}  P(summer27) {a['summer']['noul']:.2f}  P(intern) {a['intern']['noul']:.2f}")

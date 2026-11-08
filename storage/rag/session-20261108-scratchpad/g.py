"""usage: g.py 'DOC-021,DOC-022' 'regex' [width]  -> page-located context of each match in parsed PDF text (read-only)."""
import json, re, sys
from pathlib import Path
S = Path(__file__).parent
P = json.load(open(S / "x7-pages.json", encoding="utf-8"))
docs = sys.argv[1].split(",") if sys.argv[1] != "ALL" else sorted(P)
pat = re.compile(sys.argv[2])
w = int(sys.argv[3]) if len(sys.argv) > 3 else 160
for d in docs:
    seen = 0
    for p in P[d]:
        t = re.sub(r"\s+", " ", p["text"])
        for m in pat.finditer(t):
            if seen >= 4:
                break
            print(f"{d} p{p['page']}: …{t[max(0, m.start()-w):m.end()+w]}…")
            seen += 1
    if not seen and sys.argv[1] != "ALL":
        print(f"{d}: NO MATCH")

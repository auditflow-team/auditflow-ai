"""Search HTTP E2E against a running backend (real FastAPI app, PostgreSQL, search runtime). See README.md.

Everything goes through HTTP with real actors (common get_actor -> people). The database is only READ to verify
results (document metadata, audit events), through a read-only connection. Nothing in the search path is mocked.

    PYTHONPATH=ai;backend python infra/e2e/search_http_e2e.py --base-url http://127.0.0.1:8001 \
        --db-url-env E2E_DATABASE_URL --gold backend/dummy_data/<xlsx> [--offline-expected e1-structure.json]
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

from sqlalchemy import create_engine, text

DEMO_SESSION = "00000000-0000-4000-8000-000000000001"  # scripts.seed_demo_session
DEMO_AUDITOR_A = "00000000-0000-4000-8000-0000000000c1"  # scripts.seed_demo_session 감사관 A (감사 요청 필수, contracts §3.1)
CREATOR = ("scribe-1", "SCRIBE")      # creates and confirms Action Items
SEARCHER = ("val-1", "ASSIGNEE")      # default assignee for VALIDATION (seed_people), all search classes
LIMITED = ("demo-limited", "ASSIGNEE")  # E2E-only person. 2026-11-12: per-person ACL removed — every staff member sees every class
SCOPE = {"product_code": "P-02", "lot_code": "L-2508"}  # narrow product/Lot scope present in the dummy corpus


class Http:
    def __init__(self, base: str):
        self.base = base.rstrip("/") + "/api/v1"

    def call(self, method: str, path: str, actor=None, body=None):
        headers = {"Content-Type": "application/json"}
        if actor:
            headers |= {"X-Actor-Id": actor[0], "X-Actor-Role": actor[1]}
        req = urllib.request.Request(self.base + path, method=method, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                status, payload = r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            status, payload = e.code, json.loads(e.read() or b"null")
        return status, payload, (time.perf_counter() - started) * 1000


class Checks:
    def __init__(self):
        self.results = []

    def __call__(self, name: str, ok: bool, detail=""):
        self.results.append({"check": name, "ok": bool(ok), "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))
        return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--db-url-env", required=True)
    ap.add_argument("--expect-db", default="auditflow_e2e")
    ap.add_argument("--gold", type=Path, required=True)
    ap.add_argument("--offline-expected", type=Path, help="STEP 2 e1-structure.json (hybrid_doc N=50 scope off)")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)

    from rag_step1.gold import load_dev_gold
    engine = create_engine(os.environ[args.db_url_env], hide_parameters=True,
                           connect_args={"options": "-c default_transaction_read_only=on"})
    with engine.connect() as c:
        if c.execute(text("SELECT current_database()")).scalar_one() != args.expect_db:
            print("REFUSED: not the E2E database", file=sys.stderr)
            return 2
        docs = {str(r[0]): dict(r._mapping) for r in c.execute(text(
            "SELECT id, doc_key, version, sha256, product_code, lot_code, change_number, disclosure_class FROM documents"))}

    def search_events():
        with engine.connect() as c:
            return c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='SEARCH_EXECUTED'")).scalar_one()

    http, check, samples = Http(args.base_url), Checks(), {}

    # ---- Action Items through the real API: audit request -> manual items -> scope -> confirm (ASSIGNED) ----
    st, req, _ = http.call("POST", "/audit-requests", CREATOR,
                           {"audit_session_id": DEMO_SESSION, "auditor_id": DEMO_AUDITOR_A, "raw_text": "E2E: 밸리데이션 보고서와 공급업체 변경 근거를 보여 주세요."})
    check("POST /audit-requests 201", st == 201, f"extraction={req.get('extraction', {}).get('status') if st == 201 else req}")
    request_id = req["audit_request_id"]
    items = {}
    for name, patch, unrestricted in (("unscoped", {}, ["product_code", "lot_code", "change_number"]),
                                      ("scoped", SCOPE, ["change_number"])):
        st, item, _ = http.call("POST", "/action-items", CREATOR,
                                {"audit_request_id": request_id, "title": f"E2E {name}", "evidence_type_codes": ["VALIDATION"]})
        check(f"create {name} Action Item 201 DRAFT", st == 201 and item.get("status") == "DRAFT", item.get("status"))
        if patch:
            st, item, _ = http.call("PATCH", f"/action-items/{item['id']}", CREATOR, patch)
            check(f"PATCH {name} scope", st == 200 and all(item.get(k) == v for k, v in patch.items()), patch)
        st, item, _ = http.call("POST", f"/action-items/{item['id']}/confirm", CREATOR, {"unrestricted_scope_fields": unrestricted})
        check(f"confirm {name} -> ASSIGNED with assignee + reviewer",
              st == 200 and item.get("status") == "ASSIGNED" and item.get("assignee_id") and item.get("reviewer_id"),
              {k: item.get(k) for k in ("status", "assignee_id", "reviewer_id", "needs_reassignment")})
        items[name] = item
    samples["confirmed_item"] = items["scoped"]

    def search(actor, item, query, top_k=5):
        return http.call("POST", "/search", actor, {"audit_session_id": DEMO_SESSION, "action_item_id": item["id"],
                                                    "query_text": query, "top_k": top_k})

    def hits_valid(hits):
        return all(h["document"]["document_id"] in docs
                   and h["document"]["version"] == docs[h["document"]["document_id"]]["version"]
                   and h["document"]["sha256"] == docs[h["document"]["document_id"]]["sha256"]
                   and h["page"] >= 1 and h["snippet"].strip() for h in hits) \
            and [h["rank"] for h in hits] == list(range(1, len(hits) + 1))

    gold = load_dev_gold(args.gold)
    expected = None
    if args.offline_expected:
        expected = {c["query_id"]: c["returned"] for cond in json.loads(args.offline_expected.read_text(encoding="utf-8"))["conditions"]
                    if (cond["mode"], cond["depth"], cond["scope"]) == ("hybrid_doc", 50, "off") for c in cond["queries"]}

    # ---- registered person, unscoped item: all Gold dev queries ----
    before = search_events()
    same, valid, latencies, statuses = 0, True, [], []
    for i, q in enumerate(gold.queries):
        st, body, ms = search(SEARCHER, items["unscoped"], q.query)
        statuses.append(st)
        latencies.append(ms)
        if st != 200:
            continue
        valid &= len(body["hits"]) == 5 and hits_valid(body["hits"])
        if expected:
            same += [docs[h["document"]["document_id"]]["doc_key"] for h in body["hits"]] == expected[q.query_id]
        if i == 0:
            samples["search_request"] = {"actor": SEARCHER, "action_item_id": items["unscoped"]["id"], "query_text": q.query}
            samples["search_response"] = body
    check("registered person: every Gold dev search 200", set(statuses) == {200}, f"{len(statuses)} queries")
    check("Top 5 with DocRef (id/version/sha256 = documents), page, snippet, ranks", valid)
    if expected:
        check("Top 5 identical to STEP 2 offline (hybrid_doc N=50, scope off)", same == len(gold.queries), f"{same}/{len(gold.queries)}")
    rest = sorted(latencies[1:])
    lat = {"first_ms": round(latencies[0]), "p50_ms": round(rest[len(rest) // 2]), "p95_ms": round(rest[int(len(rest) * .95)])}
    check("SEARCH_EXECUTED recorded for each search", search_events() - before == statuses.count(200),
          f"+{search_events() - before}")

    # ---- reproducibility ----
    runs = [search(SEARCHER, items["unscoped"], gold.queries[0].query)[1]["hits"] for _ in range(3)]
    check("same request -> identical hits (ids, ranks, scores, pages, snippets)", runs[0] == runs[1] == runs[2])

    # ---- product / Lot scope ----
    scoped_ok, scoped_hits = True, 0
    for q in gold.queries:
        st, body, _ = search(SEARCHER, items["scoped"], q.query)
        scoped_ok &= st == 200 and hits_valid(body["hits"])
        for h in body["hits"]:
            d = docs[h["document"]["document_id"]]
            scoped_hits += 1
            scoped_ok &= all(d[k] in (v, None) for k, v in SCOPE.items())
    check("scoped item: every hit within product P-02 / Lot L-2508 (or unset)", scoped_ok and scoped_hits > 0,
          f"{scoped_hits} hits over {len(gold.queries)} queries")

    # ---- former ACL-limited person (2026-11-12: internal viewing open to all staff; external disclosure = Release Gate) ----
    classes, limited_ok = set(), True
    for q in gold.queries:
        st, body, _ = search(LIMITED, items["unscoped"], q.query)
        limited_ok &= st == 200
        classes |= {docs[h["document"]["document_id"]]["disclosure_class"] for h in body.get("hits", [])}
    check("former limited person: searches succeed (no per-person ACL)", limited_ok, f"classes seen={sorted(classes)}")

    # ---- rejected actors (403 before any search) ----
    before = search_events()
    for actor, reason in ((("nobody", "ASSIGNEE"), "NOT_REGISTERED"), (("val-1", "QA"), "ROLE_NOT_REGISTERED")):
        st, body, _ = search(actor, items["unscoped"], "밸리데이션")
        check(f"{actor[0]}/{actor[1]} -> 403 {reason}", st == 403 and body["error"]["details"] == {"reason": reason})
        samples.setdefault("rejected_response", body)
    st, body, _ = search(None, items["unscoped"], "밸리데이션")
    check("no actor headers -> 403 NO_ACTOR", st == 403 and body["error"]["details"] == {"reason": "NO_ACTOR"})
    check("rejected requests record no SEARCH_EXECUTED", search_events() == before)

    summary = {"checks": check.results, "passed": sum(r["ok"] for r in check.results), "total": len(check.results),
               "latency_unscoped": lat, "samples": samples}
    if args.out:
        args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("passed", "total", "latency_unscoped")}))
    engine.dispose()
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    sys.exit(main())

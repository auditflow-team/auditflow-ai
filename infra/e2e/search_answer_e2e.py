"""Search + routing + grounded answer E2E over HTTP (담당: 최윤지). SIMULATION / NOT FOR REGULATORY USE.

Real FastAPI app, real PostgreSQL E2E DB (copied B0 corpus), real CPU BGE-M3, real Jev / GPT-4o-mini (main phase only).
Run against an ISOLATED compose project (never the dev volume). Prints only verdicts, ids and numbers — no document
text, no question text of documents, no keys.

  PYTHONPATH="ai;backend" python infra/e2e/search_answer_e2e.py --phase main     --base-url http://127.0.0.1:8003 \
      --db-url-env E2E_DATABASE_URL --expect-db auditflow_rqr_e2e --state <state.json> --container <backend container>
  ... --phase scope      # in-scope citation (P-02/L-2508 -> DOC-047) + governance tables unchanged
  ... --phase fallback   # backend restarted with an INVALID TYPESAFE_API_KEY: Jev fails -> DOCUMENT_SEARCH
  ... --phase disabled   # backend restarted with EVIDENCE_ANSWER_ENABLED unset: plain search behaviour

Phase main uses 3 Jev calls + up to 3 GPT-4o-mini calls (DS query, EA query, no-evidence query, scoped EA query: the
DS query needs no GPT call). Phase fallback makes failed Jev calls only (invalid key). Phase disabled makes none.

2026-11-13: the external answer generator was removed (document excerpts never leave; contracts §0-3 PROPOSED).
2026-11-13: the local generator (Ollama qwen3:8b, ai/rag_service/local_backend.py) is wired via
EVIDENCE_ANSWER_LOCAL_URL; without it EA returns UNAVAILABLE. This script has NOT been re-run against the local model
yet, and its GPT-4o-mini wording above is outdated until it is (infra/e2e/README.md).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from sqlalchemy import create_engine, text

DEMO_SESSION = "00000000-0000-4000-8000-000000000001"
DEMO_AUDITOR_A = "00000000-0000-4000-8000-0000000000c1"
CREATOR, SEARCHER = ("scribe-1", "SCRIBE"), ("val-1", "ASSIGNEE")
UNKNOWN = ("nobody-e2e", "ASSIGNEE")
SCOPE = {"product_code": "P-02", "lot_code": "L-2508"}
Q_DS = "CHG-2507 변경 승인 기록 보여줘"
Q_EA = "CHG-2507 변경 승인일과 현장 적용 가능일 알려줘"
Q_SCOPED = "RM-17 Stability 시험에서 장기 4주차 함량은 얼마였나요?"  # answer only in P-01 docs -> out of scope
Q_SCOPED_CITED = "P-02 L-2508 시험 장비 적합성 확인 기록의 효력 시작일은 언제인가요?"  # in-scope DOC-047 (P-02/L-2508)
NO_EVIDENCE_PROBE = Path(__file__).resolve().parents[2] / "ai" / "rag_routing" / "labels" / "no_evidence_probes_v0.json"
FALLBACK_LOG = "-> DOCUMENT_SEARCH ("


class Http:
    def __init__(self, base):
        self.base = base.rstrip("/") + "/api/v1"

    def call(self, method, path, actor=None, body=None, raw=False):
        headers = {"Content-Type": "application/json"}
        if actor:
            headers |= {"X-Actor-Id": actor[0], "X-Actor-Role": actor[1]}
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, method=method, headers=headers, data=data)
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                status, payload, ctype = r.status, r.read(), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            status, payload, ctype = e.code, e.read(), e.headers.get("Content-Type", "")
        ms = round((time.perf_counter() - t0) * 1000, 1)
        if raw:
            return status, payload, ctype, ms
        return status, json.loads(payload or b"null"), ms


class Checks:
    def __init__(self):
        self.rows = []

    def __call__(self, name, ok, detail=""):
        self.rows.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail != "" else ""))


def norm(s):
    return re.sub(r"\s+", " ", s).strip()


def fallback_warnings(container):
    out = subprocess.run(["docker", "logs", container], capture_output=True, text=True, encoding="utf-8",
                         errors="replace")
    return (out.stdout + out.stderr).count(FALLBACK_LOG)


def body(item, q):
    return {"audit_session_id": DEMO_SESSION, "action_item_id": item["id"], "query_text": q, "top_k": 5}


def make_items(http, check):
    st, req, _ = http.call("POST", "/audit-requests", CREATOR, {"audit_session_id": DEMO_SESSION,
                                                                "auditor_id": DEMO_AUDITOR_A,
                                                                "raw_text": "E2E: 변경 승인 근거를 보여 주세요."})
    check("POST /audit-requests 201", st == 201)
    items = {}
    for name, patch, unrestricted, confirm in (("unscoped", {}, ["product_code", "lot_code", "change_number"], True),
                                               ("scoped", SCOPE, ["change_number"], True),
                                               ("draft", {}, [], False)):
        st, item, _ = http.call("POST", "/action-items", CREATOR, {"audit_request_id": req["audit_request_id"],
                                                                   "title": f"E2E answer {name}",
                                                                   "evidence_type_codes": ["CHANGE_CONTROL"]})
        if patch:
            st, item, _ = http.call("PATCH", f"/action-items/{item['id']}", CREATOR, patch)
        if confirm:
            st, item, _ = http.call("POST", f"/action-items/{item['id']}/confirm", CREATOR,
                                    {"unrestricted_scope_fields": unrestricted})
        check(f"Action Item {name} -> {item.get('status')}",
              item.get("status") == ("ASSIGNED" if confirm else "DRAFT"))
        items[name] = item
    return items


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=("main", "scope", "fallback", "disabled"), required=True)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--db-url-env", required=True)
    ap.add_argument("--expect-db", required=True)
    ap.add_argument("--state", type=Path, required=True)
    ap.add_argument("--container", required=True)
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    engine = create_engine(os.environ[args.db_url_env], hide_parameters=True,
                           connect_args={"options": "-c default_transaction_read_only=on"})
    with engine.connect() as c:
        if c.execute(text("SELECT current_database()")).scalar_one() != args.expect_db:
            print("REFUSED: not the expected E2E database")
            return 2
        docs = {str(r[0]): dict(r._mapping) for r in c.execute(text(
            "SELECT id, doc_key, version, sha256, product_code, lot_code FROM documents"))}

    def events():
        with engine.connect() as c:
            return c.execute(text("SELECT count(*) FROM audit_events WHERE event_type='SEARCH_EXECUTED'")).scalar_one()

    http, check = Http(args.base_url), Checks()
    state = json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else {}
    timings = {}

    if args.phase == "main":
        items = make_items(http, check)
        state["items"] = items
        ev0 = events()
        # 1. DOCUMENT_SEARCH
        st, plain, ms_plain = http.call("POST", "/search", SEARCHER, body(items["unscoped"], Q_DS))
        st2, ds, ms_ds = http.call("POST", "/search/answer", SEARCHER, body(items["unscoped"], Q_DS))
        timings |= {"search_ds_ms": ms_plain, "answer_ds_ms": ms_ds}
        check("DS: /search 200 and /search/answer 200", st == 200 and st2 == 200)
        check("DS: route DOCUMENT_SEARCH from jev, no answer", (ds["route"], ds["route_source"], ds["answer_status"]) ==
              ("DOCUMENT_SEARCH", "jev", "NOT_REQUESTED"), (ds["route"], ds["route_source"], ds["answer_status"]))
        check("DS: Top5 identical to /search", ds["hits"] == plain["hits"], f"{len(plain['hits'])} hits")
        state["ds_hits"] = plain["hits"]
        # 2./3./4. EVIDENCE_ANSWER with citations, DocRef, page and the viewer's PDF API
        st, ea, ms_ea = http.call("POST", "/search/answer", SEARCHER, body(items["unscoped"], Q_EA))
        timings["answer_ea_ms"] = ms_ea
        check("EA: route EVIDENCE_ANSWER from jev", (ea["route"], ea["route_source"]) == ("EVIDENCE_ANSWER", "jev"),
              (ea["route"], ea["route_source"]))
        check("EA: answer_status ANSWERED", ea["answer_status"] == "ANSWERED", (ea["answer_status"], ea["answer_reason"]))
        hit_refs = [h["document"] for h in ea["hits"]]
        cites = ea["citations"]
        check("EA: every citation is a Top5 DocRef", cites and all(c["document"] in hit_refs for c in cites),
              f"{len(cites)} citations")
        db_ok, page_ok, quote_ok, pdf_ok = True, True, True, True
        from pdf_parser.extract import extract_page_texts
        for c in cites:
            d = docs.get(c["document"]["document_id"])
            db_ok &= bool(d) and d["version"] == c["document"]["version"] and d["sha256"] == c["document"]["sha256"]
            q = urllib.parse.urlencode({"action_item_id": items["unscoped"]["id"], "version": c["document"]["version"],
                                        "sha256": c["document"]["sha256"]})
            st, pdf, ctype, _ = http.call("GET", f"/documents/{c['document']['document_id']}/file?{q}", SEARCHER, raw=True)
            pdf_ok &= st == 200 and ctype.startswith("application/pdf") and \
                hashlib.sha256(pdf).hexdigest() == c["document"]["sha256"]
            pages = extract_page_texts(pdf) if st == 200 else []
            page_ok &= 1 <= c["page"] <= len(pages)
            quote_ok &= page_ok and norm(c["quote"]) in norm(pages[c["page"] - 1])
        check("EA: citation DocRef = documents row (id, version, sha256)", db_ok)
        check("EA: PDF viewer API returns the cited file (200 PDF, sha256 matches)", pdf_ok)
        check("EA: cited page exists in that PDF", page_ok, [(docs[c["document"]["document_id"]]["doc_key"], c["page"])
                                                           for c in cites])
        check("EA: every quote is verbatim on the cited page", quote_ok)
        check("EA: every claim points to a citation", ea["claims"] and all(
            cl["citation_id"] in {c["citation_id"] for c in cites} for cl in ea["claims"]), f"{len(ea['claims'])} claims")
        # 5. NO_EVIDENCE probe (X14)
        x14 = json.loads(NO_EVIDENCE_PROBE.read_text(encoding="utf-8"))["items"][0]["query"]
        st, ne, ms_ne = http.call("POST", "/search/answer", SEARCHER, body(items["unscoped"], x14))
        timings["answer_noevidence_ms"] = ms_ne
        check("X14: route", True, (ne["route"], ne["route_source"]))
        check("X14: no grounded answer (NO_EVIDENCE, or DOCUMENT_SEARCH routing)",
              ne["answer_status"] in ("NO_EVIDENCE", "NOT_REQUESTED") and not ne["citations"],
              (ne["answer_status"], ne["answer_reason"]))
        # 7b. Scope kept on the scoped Action Item (P-02 / L-2508)
        st, sc, ms_sc = http.call("POST", "/search/answer", SEARCHER, body(items["scoped"], Q_SCOPED))
        timings["answer_scoped_ms"] = ms_sc

        def in_scope(ref):
            d = docs[ref["document_id"]]
            return all(d[k] in (None, v) for k, v in SCOPE.items())
        check("Scope: every hit within P-02 / L-2508 (or NULL)", all(in_scope(h["document"]) for h in sc["hits"]),
              f"{len(sc['hits'])} hits")
        check("Scope: every citation within scope", all(in_scope(c["document"]) for c in sc["citations"]),
              (sc["route"], sc["answer_status"], sc["answer_reason"], len(sc["citations"])))
        check("SEARCH_EXECUTED recorded once per successful search (5)", events() - ev0 == 5, events() - ev0)
        state["main"] = {"ea": {k: ea[k] for k in ("route", "answer_status")}, "claims": len(ea["claims"]),
                         "cited": [(docs[c["document"]["document_id"]]["doc_key"], c["page"]) for c in cites],
                         "x14": (ne["route"], ne["answer_status"], ne["answer_reason"]),
                         "scoped": (sc["route"], sc["answer_status"], sc["answer_reason"])}

    elif args.phase == "fallback":
        items = state["items"]
        w0 = fallback_warnings(args.container)
        st, fb, ms = http.call("POST", "/search/answer", SEARCHER, body(items["unscoped"], Q_EA))
        timings["answer_fallback_ms"] = ms
        w1 = fallback_warnings(args.container)
        check("Jev failure -> 200, DOCUMENT_SEARCH fallback, no answer",
              st == 200 and (fb["route"], fb["route_source"], fb["answer_status"]) ==
              ("DOCUMENT_SEARCH", "fallback", "NOT_REQUESTED"), (st, fb.get("route"), fb.get("route_source")))
        check("Jev failure: Top5 still returned", bool(fb["hits"]), len(fb["hits"]))
        check("router failure logged once", w1 - w0 == 1, w1 - w0)
        ev0 = events()
        st_unk, _, _ = http.call("POST", "/search/answer", UNKNOWN, body(items["unscoped"], Q_EA))
        st_draft, _, _ = http.call("POST", "/search/answer", SEARCHER, body(items["draft"], Q_EA))
        st_sess, _, _ = http.call("POST", "/search/answer", SEARCHER,
                                  body(items["unscoped"], Q_EA) | {"audit_session_id": "00000000-0000-4000-8000-0000000000ff"})
        w2 = fallback_warnings(args.container)
        check("denied: unregistered actor 403, DRAFT 409, other session 422", (st_unk, st_draft, st_sess) == (403, 409, 422),
              (st_unk, st_draft, st_sess))
        check("denied requests: router (Jev) called 0 times -> answer model 0 times", w2 - w1 == 0, w2 - w1)
        check("denied requests: no SEARCH_EXECUTED", events() - ev0 == 0, events() - ev0)

    elif args.phase == "scope":
        items = state["items"]
        gov_tables = ("evidence_selections", "error_tickets", "release_approvals", "front_room_results",
                      "action_items")

        def governance():
            with engine.connect() as c:
                counts = {t: c.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in gov_tables}
                counts["action_item_status"] = sorted(c.execute(text("SELECT id::text, status FROM action_items")).all())
                counts["events_except_search"] = c.execute(text(
                    "SELECT count(*) FROM audit_events WHERE event_type <> 'SEARCH_EXECUTED'")).scalar_one()
            return counts
        g0, ev0 = governance(), events()
        st, sc, ms = http.call("POST", "/search/answer", SEARCHER, body(items["scoped"], Q_SCOPED_CITED))
        timings["answer_scoped_cited_ms"] = ms

        def in_scope(ref):
            d = docs[ref["document_id"]]
            return all(d[k] in (None, v) for k, v in SCOPE.items())
        cited = [docs[c["document"]["document_id"]]["doc_key"] for c in sc.get("citations", [])]
        check("Scope: in-scope question is answered", st == 200 and sc["answer_status"] == "ANSWERED",
              (sc.get("route"), sc.get("answer_status"), sc.get("answer_reason")))
        check("Scope: at least one citation, every citation within P-02 / L-2508 and in Top5",
              bool(cited) and all(in_scope(c["document"]) and c["document"] in [h["document"] for h in sc["hits"]]
                                  for c in sc["citations"]), cited)
        check("Scope: the in-scope record DOC-047 is cited", "DOC-047" in cited, cited)
        judgment = re.compile(r"제출\s*(해도|가능)|적격|승인\s*(해도|가능)|공개\s*(해도|가능)|문제\s*없")
        check("no judgment expression in the grounded answer", not judgment.search(sc.get("grounded_answer") or ""))
        g1 = governance()
        check("governance state unchanged (evidence, tickets, release approvals, Front Room, Action Items)",
              g1 == g0, {k: (g0[k], g1[k]) for k in g0 if k != "action_item_status" and g0[k] != g1[k]})
        check("only SEARCH_EXECUTED was added to the audit trail", events() - ev0 == 1, events() - ev0)
        state["scope"] = {"cited": cited, "status": sc.get("answer_status")}

    else:  # disabled
        items = state["items"]
        st, plain, _ = http.call("POST", "/search", SEARCHER, body(items["unscoped"], Q_DS))
        st2, off, ms = http.call("POST", "/search/answer", SEARCHER, body(items["unscoped"], Q_EA))
        timings["answer_disabled_ms"] = ms
        check("flag off: /search 200, same Top5 as the main phase", st == 200 and plain["hits"] == state["ds_hits"])
        check("flag off: /search/answer -> DOCUMENT_SEARCH disabled, no answer",
              st2 == 200 and (off["route"], off["route_source"], off["answer_status"]) ==
              ("DOCUMENT_SEARCH", "disabled", "NOT_REQUESTED"), (off["route"], off["route_source"]))
        check("flag off: /search response keys unchanged", set(plain) == {"action_item_id", "hits"})

    state.setdefault("timings", {}).update(timings)
    state.setdefault("checks", {})[args.phase] = check.rows
    args.state.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    passed = sum(r["ok"] for r in check.rows)
    print(f"phase {args.phase}: {passed}/{len(check.rows)} passed · timings {timings}")
    return 0 if passed == len(check.rows) else 1


if __name__ == "__main__":
    sys.exit(main())

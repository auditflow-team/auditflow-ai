"""X6 STEP 1 evidence verification (Python, deterministic).

What it checks: page range, exact quote presence on that page (whitespace/newline normalisation only — no
similarity matching), evidence type vs section, SUPPORTED claims having valid evidence, UNKNOWN misuse.
What it does NOT check: whether a quote actually supports the statement in GMP meaning, or whether the
DIRECT/REFERENCE classification is semantically right beyond obvious mismatches. Those need expert review.
A claim whose required evidence fails is marked INVALID and must not be trusted.
"""

import re

SECTION_EXPECTED_TYPE = {"directly_supported_facts": "DIRECT", "referenced_topics": "REFERENCE",
                         "explicit_limitations": "LIMITATION"}
MIN_QUOTE_NON_WS = 6  # shorter quotes are flagged WEAK (they match too easily); not a similarity test


def normalise(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def check_evidence(ev: dict, pages: dict[int, str]) -> dict:
    page_ok = ev["page_number"] in pages
    quote = normalise(ev["exact_quote"])
    found = page_ok and bool(quote) and quote in normalise(pages[ev["page_number"]])
    found_elsewhere = sorted(n for n, t in pages.items() if quote and quote in normalise(t)) if not found else []
    weak = len(re.sub(r"\s", "", quote)) < MIN_QUOTE_NON_WS
    return {"page_valid": page_ok, "quote_found_on_page": found, "quote_found_on_other_pages": found_elsewhere,
            "weak_short_quote": weak}


def check_claim(section: str, claim: dict, pages: dict[int, str]) -> dict:
    evs = [check_evidence(e, pages) | {"evidence_type": e["evidence_type"]} for e in claim["evidence"]]
    valid_evs = [e for e in evs if e["quote_found_on_page"]]
    issues = []
    expected = SECTION_EXPECTED_TYPE.get(section)
    if claim["status"] == "SUPPORTED":
        if not valid_evs:
            issues.append("SUPPORTED claim without a verified quote")
        if expected and not any(e["evidence_type"] == expected for e in valid_evs):
            issues.append(f"no verified {expected} evidence in {section}")
    if expected and any(e["evidence_type"] != expected for e in evs):
        issues.append(f"evidence type differs from section ({section} expects {expected})")
    if section == "directly_supported_facts" and claim["status"] == "UNKNOWN":
        issues.append("UNKNOWN item listed as a directly supported fact")
    if any(not e["quote_found_on_page"] for e in evs):
        issues.append("one or more quotes not found on the cited page")
    invalid = (claim["status"] == "SUPPORTED" and not valid_evs) or \
              (section == "directly_supported_facts" and claim["status"] == "SUPPORTED"
               and not any(e["evidence_type"] == "DIRECT" for e in valid_evs)) or \
              (section == "explicit_limitations" and claim["status"] == "SUPPORTED"
               and not any(e["evidence_type"] == "LIMITATION" for e in valid_evs)) or \
              (section == "directly_supported_facts" and claim["status"] == "UNKNOWN")
    verdict = "INVALID" if invalid else ("UNKNOWN" if claim["status"] == "UNKNOWN" else
                                        ("CHECK" if issues else "VERIFIED_QUOTE"))
    return {"section": section, "statement": claim["statement"], "status": claim["status"], "verdict": verdict,
            "issues": issues, "evidence": evs}


def verify_profile(profile: dict, pages: dict[int, str]) -> dict:
    rows = [check_claim("primary_purpose", profile["primary_purpose"], pages),
            check_claim("primary_evidence_role", profile["primary_evidence_role"], pages)]
    for section in SECTION_EXPECTED_TYPE:
        rows += [check_claim(section, c, pages) for c in profile[section]]
    evs = [e for r in rows for e in r["evidence"]]
    return {
        "note": "Quote-existence check only; GMP meaning and DIRECT/REFERENCE correctness need expert review.",
        "claims": len(rows), "evidence_items": len(evs),
        "page_valid_rate": round(sum(e["page_valid"] for e in evs) / len(evs), 4) if evs else None,
        "exact_quote_match_rate": round(sum(e["quote_found_on_page"] for e in evs) / len(evs), 4) if evs else None,
        "weak_short_quotes": sum(e["weak_short_quote"] for e in evs),
        "verdicts": {v: sum(r["verdict"] == v for r in rows) for v in ("VERIFIED_QUOTE", "CHECK", "UNKNOWN", "INVALID")},
        "unsupported_claims": sum(r["status"] == "SUPPORTED" and not any(e["quote_found_on_page"] for e in r["evidence"])
                                  for r in rows),
        "evidence_type_counts": {t: sum(e["evidence_type"] == t for e in evs) for t in ("DIRECT", "REFERENCE", "LIMITATION")},
        "unknowns_listed": len(profile["unknowns"]),
        "rows": rows,
    }

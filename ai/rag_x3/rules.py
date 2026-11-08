"""X3 frozen rules: identifier normalisation and the CODE_HINTS-based evidence-type dictionary.

Pre-registered (written before any X3 evaluation; not changed after seeing Gold results):
- Identifier: query identifiers = rag_step2.tokenizer.IDENTIFIER matches. normalise(s) = uppercase, runs of
  whitespace/underscore/dot/hyphen-like characters -> "-", strip "-". A document matches only when
  normalise(query identifier) == normalise(document_number) (full-string equality, never prefix).
- Type dictionary: for every code in CODE_HINTS (OTHER is not in CODE_HINTS), sources are the EVIDENCE_TYPES
  display name and the CODE_HINTS text. Parenthesised parts become separate terms; the remainder is split on
  , · /. Term key = casefold, whitespace removed. Terms shorter than 2 characters are dropped. Terms that map
  to more than one code are dropped (ambiguous). No term is added by hand.
- Query match: term key is a substring of the casefolded, whitespace-free query.
"""

import re

SEPARATORS = re.compile(r"[\s_.\-‐-―]+")
RULE_VERSION = "x3-rules-v1"


def normalise_identifier(value: str) -> str:
    return SEPARATORS.sub("-", value.upper()).strip("-")


def term_key(value: str) -> str:
    return re.sub(r"\s+", "", value).casefold()


def split_terms(text: str) -> list[str]:
    inner = re.findall(r"\(([^)]*)\)", text)
    outer = re.sub(r"\([^)]*\)", " ", text)
    parts = [p.strip() for chunk in [outer, *inner] for p in re.split(r"[,·/]", chunk)]
    return [p for p in parts if p]


def build_dictionary(code_hints: dict, display_names: dict) -> dict:
    raw: dict[str, set] = {}
    sources: dict[str, list] = {}
    for code, hint in code_hints.items():
        for source in (display_names[code], hint):
            for term in split_terms(source):
                key = term_key(term)
                if len(key) < 2:
                    continue
                raw.setdefault(key, set()).add(code)
                sources.setdefault(key, []).append(term)
    kept = {k: sorted(v)[0] for k, v in raw.items() if len(v) == 1}
    dropped = {k: sorted(v) for k, v in raw.items() if len(v) > 1}
    return {"terms": dict(sorted(kept.items())), "dropped_ambiguous": dict(sorted(dropped.items())),
            "term_sources": {k: sorted(set(v)) for k, v in sorted(sources.items())}}


def query_codes(query: str, terms: dict) -> list[str]:
    q = term_key(query)
    return sorted({code for key, code in terms.items() if key in q})


def query_identifiers(query: str) -> list[str]:
    from rag_step2.tokenizer import IDENTIFIER
    return sorted({normalise_identifier(m) for m in IDENTIFIER.findall(query)})

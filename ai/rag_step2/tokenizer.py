"""Baseline BM25 tokenizer: whole identifiers + Hangul character bigrams. No external analyzer.

1. Identifiers (document / product / Lot / change numbers, record IDs, versions) are kept whole and
   lower-cased: ``CHG-2507``, ``P-01``, ``L-2507``, ``DEV-2507-03-CAPA``, ``SOP-QA-021``, ``v3.1``.
   ``/`` separates identifiers (``CHG-2507/P-01/L-2507`` -> three tokens). Hyphenated identifiers with
   three or more parts also emit their prefixes (``DEV-2507-03-CAPA`` -> ``dev-2507``, ``dev-2507-03``)
   so a parent record number matches its child records.
2. Remaining Hangul runs become character bigrams (a single syllable stays a unigram). Particles
   attached to identifiers (``VP-0412에서``) fall into this step and never alter the identifier.
3. Remaining Latin letters / digits become lower-cased word tokens.
"""

import re

VERSION = "id-prefix+hangul-bigram-v1"

IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-_.][A-Za-z0-9]+)+")
PIECE = re.compile(r"[가-힣]+|[A-Za-z0-9]+")


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []

    def take_identifier(match: re.Match) -> str:
        identifier = match.group().lower()
        parts = identifier.split("-")
        tokens.extend("-".join(parts[:i]) for i in range(2, len(parts)))
        tokens.append(identifier)
        return " "

    rest = IDENTIFIER.sub(take_identifier, text)
    for match in PIECE.finditer(rest):
        piece = match.group()
        if "가" <= piece[0] <= "힣":
            tokens.extend([piece] if len(piece) == 1 else [piece[i:i + 2] for i in range(len(piece) - 1)])
        else:
            tokens.append(piece.lower())
    return tokens

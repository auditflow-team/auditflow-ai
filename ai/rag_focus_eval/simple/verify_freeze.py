"""동결 확인 (실험 전용, 호출 없음). SIMULATION / NOT FOR REGULATORY USE.

    python ai/rag_focus_eval/simple/verify_freeze.py [--data <이전 패키지 폴더>]

1. ``FREEZE_SHA256SUMS``: 코드·라벨·입력의 **줄바꿈을 LF로 맞춘 내용**의 SHA-256 (Windows CRLF·Linux LF 어느 쪽으로 받아도 같음).
2. ``compare``가 대조하는 값(GPT 결과 ``meta``)은 **파일 바이트** 해시이므로 따로 확인: 입력·라벨 파일 바이트, 계약 지문,
   동결 입력·GPT 결과·스냅샷 파일 바이트. 입력·라벨이 다르면 Git을 ``core.autocrlf=true``로 다시 받아야 함(이 PC 기준 CRLF).
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).parent
REPO = HERE.parent.parent.parent
GPT_META = {  # gpt_simple_full_20261115.json meta (compare가 대조하는 값)
    "contract": "b86ace6574de1d8c",
    "input_sha256": "f8adf0d030ed8f1f89a59c86a22a4d131c3b156b7f0ee35ebb791d6f79703ff1",
    "labels_sha256": "cc06c6fa9b22a86be3eb4cd016813c76344cfa29e754f19afda51d297231b26c",
    "frozen_prompts_sha256": "1ed65351de58fe0e75162761b093a552d2eca612c135c9b8602cf1ed8b620817",
    "corpus_fingerprint": "3757c0d7c4ec6ae44f2c224739ea54f8",
}
DATA_FILES = {  # 이전 패키지 (Git 밖)
    "simple_frozen_prompts_20261115.jsonl": "1ed65351de58fe0e75162761b093a552d2eca612c135c9b8602cf1ed8b620817",
    "gpt_simple_full_20261115.json": "93c9b28971d5ff5139f549f12a79253ed310749571109d50f6d8e6b8f6b88873",
    "focus_corpus_snapshot_20261115.json": "8666817759aeaeb270e69b4746fcd019171319e485efdc23d9a7d76ca5980bab",
}


def lf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def raw_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", help="이전 패키지 폴더 (동결 입력·GPT 결과·스냅샷)")
    a = ap.parse_args(argv)
    ok = True
    for line in (HERE / "FREEZE_SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        want, rel = line.split(None, 1)
        p = REPO / rel.strip()
        got = lf_sha256(p) if p.exists() else "MISSING"
        print(("OK  " if got == want else "FAIL") + f" {rel.strip()}")
        ok &= got == want
    raw = {"input_sha256": REPO / "ai/rag_focus_eval/data/focus_eval_input_v1.json",
           "labels_sha256": REPO / "ai/rag_focus_eval/v4/data/role_labels_claude_v1.json"}
    for k, p in raw.items():
        got = raw_sha256(p)
        print(("OK  " if got == GPT_META[k] else "FAIL") + f" {k} (파일 바이트) {p.name}")
        if got != GPT_META[k]:
            print("     → Git 줄바꿈 설정 확인: git config core.autocrlf true 후 다시 checkout (GPT 실행 PC와 같은 CRLF)")
        ok &= got == GPT_META[k]
    sys.path.insert(0, str(REPO / "ai"))
    from rag_focus_eval.simple.focus_simple import contract_fingerprint
    c = contract_fingerprint()
    print(("OK  " if c == GPT_META["contract"] else "FAIL") + f" contract {c}")
    ok &= c == GPT_META["contract"]
    if a.data:
        for name, want in DATA_FILES.items():
            p = Path(a.data) / name
            got = raw_sha256(p) if p.exists() else "MISSING"
            print(("OK  " if got == want else "FAIL") + f" data {name}")
            ok &= got == want
        snap = Path(a.data) / "focus_corpus_snapshot_20261115.json"
        if snap.exists():
            fp = json.loads(snap.read_text(encoding="utf-8"))["corpus_fingerprint"]
            print(("OK  " if fp == GPT_META["corpus_fingerprint"] else "FAIL") + f" snapshot corpus_fingerprint {fp}")
            ok &= fp == GPT_META["corpus_fingerprint"]
    print("ALL OK" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

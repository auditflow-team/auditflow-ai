"""Explicit reproducibility check for the final-v1 RAG experiments (not part of regular CI).

SIMULATION / NOT FOR REGULATORY USE

Regular CI checks the *current* code contract. This script checks *historical* facts that must stay true
forever, using immutable commits, so later operational code changes on main never make it fail:

1. The operational/ranking sources at each experiment runtime commit equal code_commit 7542894
   (LF-normalized), i.e. the runs used the frozen code.
2. E16 pinned experiment files (ce5.PINNED_CODE) match at the E16 source commit and at every runtime
   commit, independent of checkout line endings.
3. Preserved result/input files and both addendum originals keep their recorded hashes/blobs.

Requires full git history (`git fetch --unshallow` in a shallow clone). Missing history is an error,
never a pass. Usage (repo root): PYTHONPATH=ai python scripts/rag_final_repro_check.py
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))
from rag_gold_v2 import final_candidates as fc  # noqa: E402  (import does not touch DB/model/network)

RUNTIME_COMMITS = {"primary (STEP 2)": "d3b0bac05d5f4cebec0cf4d59dc2ce79423b0baf",
                   "extract (STEP 3)": "f9098a6ad3fb69053ecde30b795d365d10162d60",
                   "extract recovery (STEP 3-C)": "951d73037ea855ecfbf16be044ac9b87365769b1",
                   "secondary candidates (STEP 4)": "a284eda2de8cf27e63d62634a505d11d9c05ab61"}
E16_SOURCE_COMMIT = "5938dc34bbae877abd068296a6ae76908d82d100"
PINNED_CODE = {  # copy of ce5.PINNED_CODE (Windows-checkout hashes; __main__.py was CRLF there)
    "ai/rag_gold_v2/cerrf.py": "fed0448c4101a3024ccb30ceca06be63ae807efed41002ece847759053778af8",
    "ai/rag_gold_v2/fusion.py": "be944f4010c6009f1afbbe27287458da641f6edfb7956f93678e02546bc6f986",
    "ai/rag_gold_v2/exp_c.py": "c7361597a9ba9d2700ca5969a6dd3fbabad1a32b375307178f4efc51861982ff",
    "ai/rag_gold_v2/challenge_eval.py": "d45f53f8db08cd8ff69a7774ca403ccd8566b731d1874f4eb46ab99bacb00535",
    "ai/rag_gold_v2/__main__.py": "b3df582a79013b6a9a60a8fef70c7afe456c48b0caede183731f5172961febbc"}
PRESERVED = {
    "backend/dummy_data/gold_final_v1/AuditFlow_AI_GoldSet_final_G061_G110.xlsx": "c9328cf3ab1c0cbc3681dee0bd9c715c7f766fffb3765a9692afab1bc92d85d2",
    "reports/rag/final-candidates/primary/primary-candidates.json": "05d50c882b69ab32e59197c064897bedb269ec04f48cdc8e7c8b867b90fb7f58",
    "reports/rag/final-candidates/secondary/raw-requests.json": "8d10f0a9e41fefa2c2718833f920aa535fafe7efaae34ed19408c47668b00926",
    "reports/rag/final-candidates/secondary/action-item-inputs.json": "3c101f27100a4331eb8d868465858e30be9fd0fe2bf94b7e846fff73fd12c819",
    "reports/rag/final-candidates/secondary/action-item-inputs-recovery.json": "314cdb9cb3436d6b2547036d19067a4ae5dc038b164046a042d85bd6eb177f3a",
    "reports/rag/final-candidates/secondary/secondary-candidates.json": "4d1f9242bfdb698f2c78c7af9e6f3e339776299bda3d4b74833daa2f49193559",
    "reports/rag/final-candidates/validation/step3-frozen-config.json": "12340d904f55cebee09f4d889e4d9fd274b63fbc169bd5a728e284e4e080fd97",
    "reports/rag/prereg/final-v1-prereg-addendum-execution.md": "1b5a4534bcb1dbd23b08696f60a4b12e7431025d321a3a643e829a03781389b4",
    "reports/rag/prereg/final-v1-prereg-addendum.md": "6edaa6c71c1996bec5cd7359ca97428a652a1dade991a902681b8cb59b153569"}
BLOBS = {  # addendum originals: Yerim f6dafb9 / Yunji execution log (last changed f9098a6)
    "reports/rag/prereg/final-v1-prereg-addendum.md": ("f6dafb9f30656bef077534f2a939cbf10da4cb9c", "abb83cffd87c316a179286e9049a80f524a53eca"),
    "reports/rag/prereg/final-v1-prereg-addendum-execution.md": ("f9098a6ad3fb69053ecde30b795d365d10162d60", "940ebaa238388512d6bd6637f7a43c7c00f05d8b")}


def git(*args) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def show(commit, path) -> bytes:
    return git("show", f"{commit}:{path}")


def lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    problems, passed = [], 0
    # Yerim's f6dafb9 lives on her branch until it is merged; the addendum is verified by blob id (a content
    # hash) either way, and additionally against f6dafb9 when that commit is present.
    needed = [fc.CODE_COMMIT, E16_SOURCE_COMMIT, *RUNTIME_COMMITS.values()]
    missing = [c for c in needed if subprocess.run(["git", "cat-file", "-e", c + "^{commit}"], cwd=ROOT,
                                                   capture_output=True).returncode]
    if missing:
        print("ERROR: git history missing (shallow clone?):", ", ".join(m[:7] for m in missing))
        print("Run `git fetch --unshallow` (or a full clone) and retry. This is not a pass.")
        return 2
    for label, commit in RUNTIME_COMMITS.items():
        for f in fc.BASE_FILES:
            if lf(show(commit, f)) != lf(show(fc.CODE_COMMIT, f)):
                problems.append(f"{label} {commit[:7]}: {f} differs from code_commit {fc.CODE_COMMIT[:7]}")
            else:
                passed += 1
    for commit in (E16_SOURCE_COMMIT, *RUNTIME_COMMITS.values()):
        for f, pinned in PINNED_CODE.items():
            content = lf(show(commit, f))
            if pinned not in (sha(content), sha(content.replace(b"\n", b"\r\n"))):
                problems.append(f"{commit[:7]}: pinned E16 file {f} differs")
            else:
                passed += 1
    for f, expected in PRESERVED.items():
        if sha((ROOT / f).read_bytes()) != expected:
            problems.append(f"preserved file hash changed: {f}")
        else:
            passed += 1
    for f, (commit, blob) in BLOBS.items():
        if git("hash-object", f).decode().strip() != blob:
            problems.append(f"{f} is not byte-identical to original blob {blob[:7]}")
            continue
        passed += 1
        present = subprocess.run(["git", "cat-file", "-e", commit + "^{commit}"], cwd=ROOT, capture_output=True).returncode == 0
        if not present:
            print(f"NOTE {f}: blob {blob[:7]} verified; origin commit {commit[:7]} not in this clone (not cross-checked)")
        elif git("rev-parse", f"{commit}:reports/rag/prereg/final-v1-prereg-addendum.md").decode().strip() != blob:
            problems.append(f"original blob at {commit[:7]} is not {blob[:7]}")
        else:
            passed += 1
    for p in problems:
        print("FAIL", p)
    print(f"{passed} checks passed, {len(problems)} failed")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())

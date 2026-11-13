"""Create a preparation manifest and checksums once, without pretending results exist."""
import argparse
import json
from pathlib import Path

from rag_gold_v2 import final_candidates as fc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=fc.ROOT / "reports/rag/final-candidates")
    args = parser.parse_args()
    out = args.out.resolve()
    if (out / "manifest.json").exists() or (out / "sha256.txt").exists():
        raise SystemExit("Refusing to replace an existing manifest/hash list")
    files = sorted(p for p in out.rglob("*") if p.is_file())
    hashes = {p.relative_to(out).as_posix(): fc.sha(p.read_bytes()) for p in files}
    primary = "primary/primary-candidates.json"
    inputs = "secondary/action-item-inputs.json"
    secondary = "secondary/secondary-candidates.json"
    if any((out / p).exists() for p in (primary, inputs, secondary)):
        raise SystemExit("This command packages preparation only; finalize real results separately")
    manifest = {
        "schema_version": "final-candidates-preparation-v1", "generated_at": fc.utc(),
        "status": "PREPARED_EXECUTION_BLOCKED", "simulation": True,
        "code_commit": fc.CODE_COMMIT, "data_commit": fc.DATA_COMMIT,
        "runtime_commit": None, "final_execution_count": 0,
        "data": {"path": fc.DATA_PATH, "bytes": 19814, "sha256": fc.DATA_SHA256,
                 "previous_seal_sha256": fc.OLD_SEAL, "same_bytes_as_previous_seal": False,
                 "decision": "User STEP 1 explicitly authorized PR #163 dataset; prereg A6 records change",
                 "ids": ["G061", "G110"], "count": 50, "split": "final", "source_dataset": "final_v1"},
        "e16_source_commit": "5938dc34bbae877abd068296a6ae76908d82d100",
        "expected_corpus": fc.EXPECTED_CORPUS, "observed_corpus": None,
        "observed_db_status": "READ_ONLY_CONNECTION_FAILED",
        "artifacts": {p: {"status": "NOT_GENERATED", "sha256": None} for p in (primary, inputs, secondary)},
        "validation": {"passed": 95, "failed": 0, "final_gold_used_in_tests": False,
                       "external_model_calls": 0, "db_writes": 0, "holdout22_accessed": False},
        "blockers": ["RAG DB connection failed; corpus/version metadata unverified",
                     "GPU session isolation unverified",
                     "A4 raw request equivalence/provenance unverified; no automatic query substitution",
                     "Question-level multi-Action-Item aggregation and failure metrics unresolved",
                     "A5 input hash and secondary judge/primary regression handoff incomplete"],
        "implementation_sha256": fc.implementation_hashes(),
        "support_files_sha256": {p: fc.sha((fc.ROOT / p).read_bytes()) for p in (
            "scripts/package_final_candidates.py", "ai/tests/test_final_candidates.py",
            "ai/tests/test_rag_gold_v2_ce5.py")},
        "preparation_files_sha256": hashes,
    }
    fc.write_once(out / "manifest.json", manifest)
    hashes["manifest.json"] = fc.sha((out / "manifest.json").read_bytes())
    with (out / "sha256.txt").open("x", encoding="utf-8", newline="\n") as stream:
        stream.write("".join(f"{digest}  {name}\n" for name, digest in sorted(hashes.items())))
    print(json.dumps({"status": manifest["status"], "manifest_sha256": hashes["manifest.json"],
                      "sha256_txt_sha256": fc.sha((out / "sha256.txt").read_bytes())}))


if __name__ == "__main__":
    main()

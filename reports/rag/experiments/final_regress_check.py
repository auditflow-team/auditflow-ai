"""회귀 확인 (final-v1-prereg §6): 입력 옵션을 추가한 뒤에도 기존 결과가 똑같이 나오는지 비교.

사용 (저장소 루트, PC):
  python reports/rag/experiments/hn_llm_rerank.py --local --local-model qwen3.5:9b --repeat-index 1 --only L2-LIST-PLAIN --out reports/rag/results/regress-l2-rep1.json
  python reports/rag/experiments/final_regress_check.py reports/rag/results/regress-l2-rep1.json reports/rag/results/hn-llm-local-qwen3.5-9b-rep1.json B2 L2-LIST-PLAIN
결과가 PASS여야 최종 시험셋을 실행합니다.
"""
import json
import sys

new, old = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:3])
variants = sys.argv[3:] or ["B2", "L2-LIST-PLAIN"]
bad = [v for v in variants if new["summary"].get(v) != old["summary"].get(v) or new["per_query"].get(v) != old["per_query"].get(v)]
if new["source"]["sha256"] != old["source"]["sha256"]:
    bad.append("입력 해시")
print("새 실행:", {k: new["run"].get(k) for k in ("calls", "cache_hits", "format_failures")})
print("REGRESSION", "PASS (요약·문항별 결과 모두 같음: " + ", ".join(variants) + ")" if not bad else f"FAIL {bad}")
sys.exit(1 if bad else 0)

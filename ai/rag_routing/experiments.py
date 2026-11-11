"""R1 J0(Zero-shot) / J1(Few-shot) 실험 설정. 프롬프트 초안 1개에서 결정적으로 만들어 고정합니다.

SIMULATION / NOT FOR REGULATORY USE.

- J1 = ``router_prompt_v1_draft.json``의 instructions 그대로 (판단 방법 1~5항 + 가상 예시 6개).
- J0 = 같은 instructions에서 가상 예시 블록만 뺀 것. ``J1.instructions == J0.instructions + EXAMPLES_BLOCK``을 확인합니다.
- 두 실험군의 나머지(criteria·라벨·모델·SDK·타임아웃·재시도·질문 이름·데이터·지표)는 공통 블록 하나로 공유합니다.
- 설정은 코드에서 결정적으로 생성되므로 같은 코드·같은 입력이면 같은 sha256이 나옵니다.
"""

from __future__ import annotations

import json
from pathlib import Path

from rag_routing import route_one as R
from rag_routing.dataset import LABELS_PATH, ROOT, sha256_bytes, sha256_lf

PROMPT_DRAFT = ROOT / "ai" / "rag_routing" / "prompts" / "router_prompt_v1_draft.json"
CONFIG_PATH = ROOT / "ai" / "rag_routing" / "experiments" / "r1_dev38_j0_j1_v1.json"
CONFIG_VERSION = "r1-dev38-j0-j1-v1"
EXAMPLES_MARKER = "\n\n가상 예시(실제 문서와 무관):"
EXPERIMENT_IDS = ("J0", "J1")
OUTCOMES = ("CORRECT", "FALSE_EVIDENCE", "MISSED_EVIDENCE", "TIMEOUT", "CONNECTION_ERROR", "API_ERROR",
            "PARSE_ERROR")


def canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def prompt_sha256(instructions: str, criteria: dict) -> str:
    """Jev에 보내는 프롬프트 내용(instructions + criteria)의 해시."""
    return sha256_bytes(canonical({"instructions": instructions, "criteria": criteria}).encode("utf-8"))


def split_examples(instructions: str) -> tuple[str, str]:
    """(예시 없는 instructions, 예시 블록). 예시 블록이 정확히 1개여야 합니다."""
    if instructions.count(EXAMPLES_MARKER) != 1:
        raise ValueError("draft instructions must contain exactly one examples block")
    head, tail = instructions.split(EXAMPLES_MARKER)
    block = EXAMPLES_MARKER + tail
    if not head.strip() or head + block != instructions:
        raise ValueError("examples block split is not exact")
    return head, block


def build_config(draft_path: Path = PROMPT_DRAFT, labels_path: Path = LABELS_PATH) -> dict:
    draft = json.loads(Path(draft_path).read_text(encoding="utf-8"))
    if tuple(draft["labels"]) != R.LABELS or set(draft["criteria"]) != set(R.LABELS):
        raise ValueError("draft labels/criteria do not match route_one.LABELS")
    criteria = {k: draft["criteria"][k] for k in R.LABELS}
    j0_instructions, examples = split_examples(draft["instructions"])
    j1_instructions = j0_instructions + examples
    experiments = {
        "J0": {"name": "Zero-shot", "instructions": j0_instructions, "examples": None,
               "prompt_sha256": prompt_sha256(j0_instructions, criteria)},
        "J1": {"name": "Few-shot (가상 예시 6개)", "instructions": j1_instructions, "examples": examples,
               "examples_count": sum(1 for ln in examples.splitlines() if ln.startswith("- ")),
               "prompt_sha256": prompt_sha256(j1_instructions, criteria)},
    }
    return {
        "marker": R.MARKER,
        "version": CONFIG_VERSION,
        "purpose": "Dev38 질문 라우팅(DOCUMENT_SEARCH / EVIDENCE_ANSWER) 분류 정확도: Zero-shot 대 Few-shot",
        "experiments": experiments,
        "difference": "J1.instructions == J0.instructions + J1.examples. 그 밖의 설정은 common을 공유",
        "common": {
            "criteria": criteria,
            "labels": list(R.LABELS),
            "question_name": R.QUESTION_NAME,
            "question_type": "typesafe_sdk.Choice(instructions, criteria)",
            "state": "질문 원문 그대로 (전처리 없음)",
            "sdk": "typesafe-sdk", "sdk_version": R.sdk_version(),
            "base_url": R.BASE_URL,
            "model_requested": R.MODEL,
            "model_note": "별칭 jev-latest. 2026-11-11 단일 호출에서 jev-1.14.0으로 해석됨. 실행마다 응답 model을 기록하고 "
                          "한 실행 안에서 값이 둘 이상이면 model_consistent=false로 표시(버전 고정 가능 여부는 미확인)",
            "timeout_s": R.TIMEOUT_S,
            "retry": "disabled (RetryPolicy max_retries=0, connection/timeout retry off)",
            "order": "문항 순서는 라벨 파일 순서. 짝수 번째 문항은 J0→J1, 홀수 번째는 J1→J0 (호출 순서 효과 상쇄)",
            "calls_per_run": "문항 수 × 실험군 수 (Dev38 × 2 = 76), 반복 1회",
        },
        "data": {
            "labels_file": str(Path(labels_path).relative_to(ROOT)).replace("\\", "/"),
            "labels_sha256_lf": sha256_lf(labels_path),
            "items": "Dev38 (Gold v2 dev 30 + Content v1 dev 8), DOCUMENT_SEARCH 30 / EVIDENCE_ANSWER 8",
            "excluded": ["Holdout22 (Gold v2 holdout 18, Content v1 holdout 4): 사용하지 않음",
                         "승인·적격성 판단 질문: 이번 평가 범위에서 제외 (Dev38에 해당 문항 없음). 운영에서는 별도 안전 처리 "
                         "대상이며 EVIDENCE_ANSWER로 보내는 것을 기본값으로 삼지 않음 (TBD)"],
        },
        "prompt_source": {"file": str(Path(draft_path).relative_to(ROOT)).replace("\\", "/"),
                          "sha256_lf": sha256_lf(draft_path), "version": draft.get("version")},
        "metrics": {
            "primary": ["accuracy", "macro_f1"],
            "per_class": ["precision", "recall", "f1", "support"],
            "strict": "38문항 전체. 호출 실패·파싱 오류는 오답(예측 없음)으로 계산. precision 분모는 그 클래스로 예측한 수",
            "answered": "정상 응답만으로 같은 지표 (참고)",
            "confusion_matrix": "행 = 정답, 열 = DOCUMENT_SEARCH / EVIDENCE_ANSWER / FAILED",
            "separate": ["G018 (모호 문항) 결과 별도 표시", "J0·J1 문항별 일치/불일치 (둘 다 정답 · J0만 · J1만 · 둘 다 오답)"],
            "latency": "호출당 ms (클라이언트 system_one 호출 전후, 실험 측정값). p50·p95는 선형 보간, 전체 호출과 정상 응답 각각",
            "tokens": "API가 보고한 input/output 토큰 합계와 보고된 호출 수",
            "cost": "null — SDK 응답에 비용 필드가 없고 단가를 확인하지 않음",
        },
        "outcomes": {
            "CORRECT": "예측 = 정답",
            "FALSE_EVIDENCE": "정답 DOCUMENT_SEARCH → 예측 EVIDENCE_ANSWER",
            "MISSED_EVIDENCE": "정답 EVIDENCE_ANSWER → 예측 DOCUMENT_SEARCH",
            "TIMEOUT": "TypeSafeAPITimeoutError",
            "CONNECTION_ERROR": "TypeSafeAPIConnectionError (타임아웃 제외)",
            "API_ERROR": "TypeSafeAPIError (HTTP 상태 코드 기록, 응답 검증 오류 제외)",
            "PARSE_ERROR": "응답 검증 오류(TypeSafeAPIResponseValidationError), route 답 없음, 라벨 밖 값",
        },
        "output_schema": {
            "call": {"experiment": "J0|J1", "query_id": "str", "source_dataset": "gold_v2|content_v1",
                     "expected": "label", "predicted": "label|null", "outcome": "|".join(OUTCOMES),
                     "confidence": "float|null", "probabilities": "{label: float}|null", "latency_ms": "float|null",
                     "model_response": "str|null", "input_tokens": "int|null", "output_tokens": "int|null",
                     "call_order": "int (실행 전체에서 몇 번째 호출)",
                     "error": "{type, status, message}|null"},
            "summary": "실험군별 strict·answered 지표, 혼동행렬, 결과 유형 건수, 지연, 토큰, 모델 목록, G018, 그리고 J0·J1 비교",
        },
    }


def write_config(out: Path = CONFIG_PATH, overwrite: bool = False) -> str:
    out = Path(out)
    if out.exists() and not overwrite:
        raise FileExistsError(f"{out} exists; a frozen config is never rewritten")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build_config(), ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return sha256_lf(out)


def load_config(path: Path = CONFIG_PATH) -> dict:
    """고정된 설정을 읽고, 지금 코드·입력으로 다시 만든 설정과 같은지 확인합니다(다르면 ValueError)."""
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    if canonical(config) != canonical(build_config()):
        raise ValueError("frozen config differs from the one built from the current prompt/labels/code")
    return config

"""Rule Engine 메타데이터 규칙을 더미 데이터 정답 라벨과 비교합니다. (담당: 신예림)

사용법 (backend/ 폴더에서, DB 필요 없음):
    python -m scripts.evaluate_rules --metadata "dummy_data/AuditFlow_AI_문서더미_100건_핵심20음영.xlsx"

- 문서 1건을 증빙 1건으로 제출했다고 보고, 메타데이터 규칙(METADATA_RULES)만 돌립니다.
  파일 해시 검사는 빼는데, 100건 중 파일이 있는 문서가 일부뿐이라 해시 검사를 넣으면
  '파일 미등록'이 섞여 규칙 자체의 성능을 볼 수 없기 때문입니다.
- 정답 라벨(규칙 검증 기대값, 의도된 오류 유형)은 여기서만 읽습니다. Rule Engine에는 전달하지 않습니다.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.db.enums import RuleErrorCode, Severity
from app.governance.rule_engine import (
    METADATA_RULES,
    DocRef,
    DocumentFacts,
    ValidationScope,
    run_document_rules,
)
from scripts.seed_documents import build_records, read_metadata

# 평가 시나리오: 메타데이터 엑셀 머리말 "기준 범위: 제품 P-01 · Lot L-2507 · 변경 CHG-2507 | 감사일 2026-11-05"
SCENARIO_SCOPE = ValidationScope(
    reference_date=date(2026, 11, 5),
    product_code="P-01",
    lot_code="L-2507",
    change_number="CHG-2507",
)

# '의도된 오류 유형' → 기대 오류 코드. None = 문서 본문을 봐야 알 수 있어 메타데이터 규칙 범위 밖
INTENDED_ERROR_TO_CODE: dict[str, RuleErrorCode | None] = {
    "구버전": RuleErrorCode.WRONG_VERSION,
    "미승인": RuleErrorCode.UNAPPROVED,
    "Lot 불일치": RuleErrorCode.SCOPE_MISMATCH,
    "제품 범위 불일치": RuleErrorCode.SCOPE_MISMATCH,
    "제품 및 Lot 불일치": RuleErrorCode.SCOPE_MISMATCH,
    "변경번호 불일치": RuleErrorCode.SCOPE_MISMATCH,
    "공개 제한": RuleErrorCode.RESTRICTED,
    "감사 공개 불가": RuleErrorCode.RESTRICTED,
    "필수 첨부 누락": None,
    "원자료 일부 누락": None,
}


@dataclass
class DocOutcome:
    doc_key: str
    expected_fail: bool
    intended_error: str
    expected_code: RuleErrorCode | None
    predicted_codes: set[RuleErrorCode]

    @property
    def predicted_fail(self) -> bool:
        return bool(self.predicted_codes)


@dataclass
class Report:
    outcomes: list[DocOutcome]

    def _count(self, expected: bool, predicted: bool) -> int:
        return sum(1 for o in self.outcomes if o.expected_fail == expected and o.predicted_fail == predicted)

    @property
    def tp(self) -> int:
        return self._count(True, True)

    @property
    def fp(self) -> int:
        return self._count(False, True)

    @property
    def fn(self) -> int:
        return self._count(True, False)

    @property
    def tn(self) -> int:
        return self._count(False, False)

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 0.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0

    def in_scope(self) -> list[DocOutcome]:
        """메타데이터로 판정 가능한 FAIL 문서."""
        return [o for o in self.outcomes if o.expected_fail and o.expected_code is not None]

    def code_matches(self) -> int:
        return sum(1 for o in self.in_scope() if o.expected_code in o.predicted_codes)


def evaluate(metadata: Path) -> Report:
    rows = read_metadata(metadata)
    records = build_records(metadata, None)
    registry = {
        r["id"]: DocumentFacts(
            document_id=r["id"], document_number=r["document_number"], version=r["version"],
            sha256=r["sha256"], document_type=r["document_type"], approval_status=r["approval_status"],
            disclosure_class=r["disclosure_class"], effective_from=r["effective_from"],
            effective_to=r["effective_to"], product_code=r["product_code"], lot_code=r["lot_code"],
            change_number=r["change_number"],
        )  # fmt: skip
        for r in records
    }
    outcomes = []
    for row, record in zip(rows, records, strict=True):
        expected = str(row.values["규칙 검증 기대값"]).strip()
        if expected not in {"PASS", "FAIL"}:
            raise ValueError(f"{row.excel_row}행 규칙 검증 기대값이 PASS/FAIL이 아닙니다: {expected!r}")
        intended = str(row.values["의도된 오류 유형"]).strip()
        if expected == "FAIL" and intended not in INTENDED_ERROR_TO_CODE:
            raise ValueError(f"{row.excel_row}행 의도된 오류 유형 '{intended}'의 매핑이 없습니다")
        doc = registry[record["id"]]
        ref = DocRef(doc.document_id, doc.version, doc.sha256)
        findings = run_document_rules(ref, doc, SCENARIO_SCOPE, registry, rules=METADATA_RULES)
        outcomes.append(
            DocOutcome(
                doc_key=record["doc_key"],
                expected_fail=expected == "FAIL",
                intended_error=intended,
                expected_code=INTENDED_ERROR_TO_CODE.get(intended),
                predicted_codes={f.error_code for f in findings if f.severity == Severity.BLOCKING},
            )
        )
    return Report(outcomes)


def format_report(report: Report) -> str:
    in_scope = report.in_scope()
    out_of_scope = [o for o in report.outcomes if o.expected_fail and o.expected_code is None]
    lines = [
        f"평가 문서 {len(report.outcomes)}건 (기대 FAIL {report.tp + report.fn}건, PASS {report.tn + report.fp}건)",
        f"혼동행렬: TP {report.tp} · FP {report.fp} · FN {report.fn} · TN {report.tn}",
        f"정밀도(Precision) {report.precision:.3f} · 재현율(Recall) {report.recall:.3f}",
        f"메타데이터로 판정 가능한 FAIL {len(in_scope)}건 중 기대 오류 코드까지 일치 {report.code_matches()}건",
        "메타데이터 범위 밖 FAIL (본문 확인 필요): "
        + (", ".join(f"{o.doc_key}({o.intended_error})" for o in out_of_scope) or "없음"),
    ]
    by_type = Counter(o.intended_error for o in in_scope if o.expected_code in o.predicted_codes)
    total_by_type = Counter(o.intended_error for o in in_scope)
    lines.append("오류 유형별 탐지: " + ", ".join(f"{t} {by_type[t]}/{n}" for t, n in sorted(total_by_type.items())))
    misses = [o for o in report.outcomes if o.expected_fail != o.predicted_fail]
    for o in misses:
        lines.append(
            f"  불일치 {o.doc_key}: 기대 {'FAIL' if o.expected_fail else 'PASS'}({o.intended_error}), "
            f"예측 {sorted(c.value for c in o.predicted_codes) or 'PASS'}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--metadata", type=Path, required=True)
    args = parser.parse_args(argv)
    print(format_report(evaluate(args.metadata)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

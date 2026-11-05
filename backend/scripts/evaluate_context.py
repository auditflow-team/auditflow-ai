"""Context Checker를 더미 데이터 정답 라벨과 비교합니다. (담당: 신예림)

사용법 (backend/ 폴더에서, DB 필요 없음):
    python -m scripts.evaluate_context \\
        --metadata "dummy_data/AuditFlow_AI_문서더미_109건.xlsx" --texts <텍스트 폴더>

- 텍스트 폴더에는 문서마다 'DOC-001.txt'처럼 doc_key 이름의 본문 텍스트 파일을 둡니다.
  어떤 추출기로 만들었는지는 상관없습니다. 2026-11-05 측정에는 `pdftotext -layout`(poppler)를 썼습니다.
- 정답: '의도된 오류 유형'이 본문 판정 대상(NOT_DETECTABLE_BY_METADATA)이면 양성(DOC_MISSING 기대)입니다.
- 정답 라벨은 여기서만 읽습니다. Context Checker에는 전달하지 않습니다.
"""

from __future__ import annotations

import argparse
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.db.enums import RuleErrorCode, Severity
from app.governance.context_checker import check_document_text
from app.governance.rule_engine import DocRef
from scripts.evaluate_rules import NOT_DETECTABLE_BY_METADATA
from scripts.seed_documents import read_metadata


@dataclass
class ContextReport:
    tp: list[str] = field(default_factory=list)
    fp: list[str] = field(default_factory=list)
    fn: list[str] = field(default_factory=list)
    tn: int = 0
    missing_text: list[str] = field(default_factory=list)
    hits: dict[str, list[str]] = field(default_factory=dict)  # doc_key → 걸린 규칙

    @property
    def precision(self) -> float:
        return len(self.tp) / (len(self.tp) + len(self.fp)) if self.tp or self.fp else 0.0

    @property
    def recall(self) -> float:
        return len(self.tp) / (len(self.tp) + len(self.fn)) if self.tp or self.fn else 0.0


def evaluate(labels: dict[str, str], texts_dir: Path) -> ContextReport:
    """labels: doc_key → '의도된 오류 유형'."""
    report = ContextReport()
    for key, intended in sorted(labels.items()):
        path = texts_dir / f"{key}.txt"
        if not path.is_file():
            report.missing_text.append(key)
            continue
        findings = check_document_text(DocRef(uuid.uuid4(), "", None), path.read_text(encoding="utf-8"))
        predicted = [f.rule_id for f in findings if f.error_code == RuleErrorCode.DOC_MISSING and f.severity == Severity.BLOCKING]
        if predicted:
            report.hits[key] = predicted
        expected = intended in NOT_DETECTABLE_BY_METADATA
        if expected and predicted:
            report.tp.append(key)
        elif expected:
            report.fn.append(key)
        elif predicted:
            report.fp.append(key)
        else:
            report.tn += 1
    return report


def labels_from_metadata(metadata: Path) -> dict[str, str]:
    return {
        str(r.values["문서ID"]).strip(): str(r.values["의도된 오류 유형"]).strip()
        for r in read_metadata(metadata)
    }


def format_report(r: ContextReport) -> str:
    return "\n".join([
        f"평가 문서 {len(r.tp) + len(r.fp) + len(r.fn) + r.tn}건 (텍스트 없음 {len(r.missing_text)}건: {r.missing_text or '없음'})",
        f"혼동행렬: TP {len(r.tp)} · FP {len(r.fp)} · FN {len(r.fn)} · TN {r.tn}",
        f"정밀도 {r.precision:.3f} · 재현율 {r.recall:.3f}",
        "탐지: " + (", ".join(f"{k}({'·'.join(r.hits[k])})" for k in r.tp) or "없음"),
        "오탐(FP): " + (", ".join(f"{k}({'·'.join(r.hits[k])})" for k in r.fp) or "없음"),
        "놓침(FN): " + (", ".join(r.fn) or "없음"),
    ])  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--texts", type=Path, required=True, help="doc_key.txt 본문 텍스트 폴더")
    args = parser.parse_args(argv)
    report = evaluate(labels_from_metadata(args.metadata), args.texts)
    print(format_report(report))
    return 1 if report.missing_text else 0


if __name__ == "__main__":
    raise SystemExit(main())

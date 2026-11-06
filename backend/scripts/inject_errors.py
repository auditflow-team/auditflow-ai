"""오류 주입 평가 — 정상 문서에 오류를 하나씩 심고 Rule Engine·Context Checker가 잡는지 잽니다. (담당: 신예림, WBS 8.2)

사용법 (backend/ 폴더에서, DB 필요 없음):
    python -m scripts.inject_errors --metadata "dummy_data/AuditFlow_AI_문서더미_109건.xlsx" --files dummy_data \\
        [--texts <DOC-xxx.txt 폴더>]

- 대상: 정답 라벨이 PASS인 문서. 먼저 그대로 검증해서 막히지 않는지(기준선) 확인하고, 막히면 대상에서 뺍니다.
- 주입: 문서마다 아래 INJECTIONS를 하나씩 적용 → 기대 오류 코드가 BLOCKING으로 나오면 탐지.
- 대조군(expected=None): 바꿔도 통과해야 하는 경우. 막히면 오탐.
- 본문 주입(--texts가 있을 때): 규칙이 노리는 표현과, 같은 뜻을 다르게 쓴 표현(paraphrase)을 함께 넣어
  규칙의 한계를 숨기지 않고 잽니다.
- 정답 라벨은 대상을 고를 때만 읽습니다. Rule Engine에는 전달하지 않습니다.
"""

from __future__ import annotations

import argparse
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path

from app.db.enums import RuleErrorCode, Severity
from app.governance.context_checker import check_document_text
from app.governance.rule_engine import DocRef, DocumentFacts, validate
from app.master_data import required_codes_for
from scripts.evaluate_rules import SCENARIO_SCOPE
from scripts.seed_documents import build_records, read_metadata

ITEM = uuid.UUID(int=0)
REF_DATE = SCENARIO_SCOPE.reference_date


@dataclass(frozen=True)
class Case:
    doc: DocumentFacts
    ref: DocRef
    extra: tuple[DocumentFacts, ...] = ()  # 레지스트리에 함께 넣을 문서 (예: 더 최신 버전)
    requested_codes: tuple[str, ...] | None = None  # None이면 문서 자신의 코드를 요청한 것으로 봄


Mutation = Callable[[DocumentFacts, DocRef], "Case | None"]  # None = 이 문서에는 만들 수 없는 주입 (적용 불가)


@dataclass(frozen=True)
class Injection:
    name: str
    description: str
    expected: RuleErrorCode | None  # None = 대조군 (통과해야 함)
    mutate: Mutation


def _newer_version(doc: DocumentFacts, ref: DocRef) -> Case | None:
    # 원래 문서보다 늦고 기준일 이전에 시작하는 새 버전이 있어야 함. 효력 시작이 기준일 당일이면 만들 수 없음
    if doc.effective_from is None or doc.effective_from >= REF_DATE:
        return None
    newer = replace(
        doc, document_id=uuid.uuid4(), version=f"{doc.version}-NEW", sha256="0" * 64,
        effective_from=doc.effective_from + timedelta(days=1),
        effective_to=None,
    )  # fmt: skip
    return Case(doc, ref, extra=(newer,))


def _other_code(doc: DocumentFacts, ref: DocRef) -> Case:
    asked = "CAPA" if doc.evidence_type_code != "CAPA" else "SOP"
    return Case(doc, ref, requested_codes=(asked,))


INJECTIONS: tuple[Injection, ...] = (
    Injection("LOT_ONLY", "Lot만 다름 (제품·변경은 그대로)", RuleErrorCode.SCOPE_MISMATCH,
              lambda d, r: Case(replace(d, lot_code="L-9999"), r)),
    Injection("PRODUCT", "제품이 다름", RuleErrorCode.SCOPE_MISMATCH,
              lambda d, r: Case(replace(d, product_code="P-99"), r)),
    Injection("CHANGE", "변경번호가 다름", RuleErrorCode.SCOPE_MISMATCH,
              lambda d, r: Case(replace(d, change_number="CHG-9999"), r)),
    Injection("DRAFT", "사내 승인상태가 초안", RuleErrorCode.UNAPPROVED,
              lambda d, r: Case(replace(d, approval_status="DRAFT"), r)),
    Injection("IN_REVIEW", "사내 승인상태가 검토중", RuleErrorCode.UNAPPROVED,
              lambda d, r: Case(replace(d, approval_status="IN_REVIEW"), r)),
    Injection("RESTRICTED", "공개 구분이 제한 공개", RuleErrorCode.RESTRICTED,
              lambda d, r: Case(replace(d, disclosure_class="RESTRICTED"), r)),
    Injection("INTERNAL_ONLY", "공개 구분이 내부 참고 전용", RuleErrorCode.RESTRICTED,
              lambda d, r: Case(replace(d, disclosure_class="INTERNAL_ONLY"), r)),
    Injection("EXPIRED", "기준일 전에 효력 종료", RuleErrorCode.WRONG_VERSION,
              lambda d, r: Case(replace(d, effective_to=REF_DATE - timedelta(days=1)), r)),
    Injection("NOT_YET", "기준일 뒤에 효력 시작", RuleErrorCode.WRONG_VERSION,
              lambda d, r: Case(replace(d, effective_from=REF_DATE + timedelta(days=30), effective_to=None), r)),
    Injection("SUPERSEDED", "기준일에 유효한 더 최신 버전이 있음", RuleErrorCode.WRONG_VERSION, _newer_version),
    Injection("HASH_TAMPERED", "제출 파일 해시가 등록값과 다름", RuleErrorCode.WRONG_VERSION,
              lambda d, r: Case(d, replace(r, sha256="f" * 64))),
    Injection("VERSION_LABEL", "제출 버전 표기가 등록값과 다름", RuleErrorCode.WRONG_VERSION,
              lambda d, r: Case(d, replace(r, version="v0.0"))),
    Injection("WRONG_EVIDENCE_TYPE", "요청과 다른 증빙 유형만 제출", RuleErrorCode.DOC_MISSING, _other_code),
    # 대조군: 통과해야 함
    Injection("CTRL_LOT_COMMON", "Lot을 '공통'(NULL)으로", None, lambda d, r: Case(replace(d, lot_code=None), r)),
    Injection("CTRL_NO_END", "효력 종료일 없음", None, lambda d, r: Case(replace(d, effective_to=None), r)),
)

# 본문 주입: (이름, 넣을 문장, 기대 코드). 규칙이 노리는 표현 + 같은 뜻의 다른 표현 + 대조군
TEXT_INJECTIONS: tuple[tuple[str, str, RuleErrorCode | None], ...] = (
    ("TEXT_COUNT", "현재 판정은 누락 2건으로 보완이 필요하다.", RuleErrorCode.DOC_MISSING),
    ("TEXT_COMPLETENESS", "첨부 완전성 검토는 부적합이다.", RuleErrorCode.DOC_MISSING),
    ("TEXT_STATE", "필수 첨부 일부가 누락된 상태다.", RuleErrorCode.DOC_MISSING),
    ("TEXT_PARAPHRASE_1", "필수 첨부 3건 중 1건이 아직 제출되지 않았다.", RuleErrorCode.DOC_MISSING),
    ("TEXT_PARAPHRASE_2", "원자료 파일이 빠져 있어 결과를 재계산할 수 없다.", RuleErrorCode.DOC_MISSING),
    ("CTRL_TEXT_CONDITION", "필수 정보가 누락된 경우에는 문서 소유자에게 보완을 요청한다.", None),
    ("CTRL_TEXT_ZERO", "대조 결과 누락 0건, 불일치 0건이다.", None),
)


@dataclass
class TypeResult:
    name: str
    description: str
    expected: str | None
    total: int = 0
    detected: int = 0  # 기대 코드가 BLOCKING으로 나옴 (대조군은 '막힘' 수)
    missed: list[str] = field(default_factory=list)
    not_applicable: list[str] = field(default_factory=list)  # 주입을 만들 수 없는 문서 (분모에서 뺌)

    @property
    def rate(self) -> float:
        return self.detected / self.total if self.total else 0.0


@dataclass
class InjectionReport:
    targets: int
    excluded: list[str]  # 기준선에서 이미 막혀 대상에서 뺀 문서
    results: list[TypeResult]
    text_checked: bool


def _blocking_codes(case: Case, registry: dict) -> set[RuleErrorCode]:
    reg = dict(registry)
    reg[case.doc.document_id] = case.doc
    for extra in case.extra:
        reg[extra.document_id] = extra
    requested = case.requested_codes if case.requested_codes is not None else (case.doc.evidence_type_code,)
    scope = replace(SCENARIO_SCOPE, required_evidence_codes=required_codes_for([c for c in requested if c]))
    result = validate(ITEM, [case.ref], scope, reg)
    return {f.error_code for f in result.findings if f.severity == Severity.BLOCKING}


def _text_blocking(ref: DocRef, text: str) -> set[RuleErrorCode]:
    return {f.error_code for f in check_document_text(ref, text) if f.severity == Severity.BLOCKING}


def run(metadata: Path, files_dir: Path, texts: dict[str, str] | None = None) -> InjectionReport:
    rows = read_metadata(metadata)
    records = build_records(metadata, files_dir)
    registry = {
        r["id"]: DocumentFacts(
            document_id=r["id"], document_number=r["document_number"], version=r["version"], sha256=r["sha256"],
            document_type=r["document_type"], approval_status=r["approval_status"],
            disclosure_class=r["disclosure_class"], effective_from=r["effective_from"],
            effective_to=r["effective_to"], product_code=r["product_code"], lot_code=r["lot_code"],
            change_number=r["change_number"], evidence_type_code=r["evidence_type_code"],
        )  # fmt: skip
        for r in records
    }
    pass_keys = [
        rec["doc_key"] for row, rec in zip(rows, records, strict=True)
        if str(row.values["규칙 검증 기대값"]).strip() == "PASS"
    ]  # fmt: skip
    by_key = {r["doc_key"]: registry[r["id"]] for r in records}

    targets, excluded = [], []
    for key in pass_keys:
        doc = by_key[key]
        base = Case(doc, DocRef(doc.document_id, doc.version, doc.sha256))
        blocked = _blocking_codes(base, registry)
        if texts is not None:
            blocked |= _text_blocking(base.ref, texts.get(key, ""))
        (excluded if blocked else targets).append(key)

    results = []
    for inj in INJECTIONS:
        tr = TypeResult(inj.name, inj.description, inj.expected.value if inj.expected else None)
        for key in targets:
            doc = by_key[key]
            case = inj.mutate(doc, DocRef(doc.document_id, doc.version, doc.sha256))
            if case is None:
                tr.not_applicable.append(key)
                continue
            codes = _blocking_codes(case, registry)
            hit = (inj.expected in codes) if inj.expected else bool(codes)
            tr.total += 1
            tr.detected += hit
            if inj.expected and not hit:
                tr.missed.append(key)
        results.append(tr)

    if texts is not None:
        for name, sentence, expected in TEXT_INJECTIONS:
            tr = TypeResult(name, f"본문에 추가: {sentence}", expected.value if expected else None)
            for key in targets:
                doc = by_key[key]
                ref = DocRef(doc.document_id, doc.version, doc.sha256)
                codes = _text_blocking(ref, texts.get(key, "") + "\n" + sentence)
                hit = (expected in codes) if expected else bool(codes)
                tr.total += 1
                tr.detected += hit
                if expected and not hit:
                    tr.missed.append(key)
            results.append(tr)
    return InjectionReport(len(targets), excluded, results, texts is not None)


def format_report(rep: InjectionReport) -> str:
    lines = [
        f"대상 PASS 문서 {rep.targets}건 (기준선에서 이미 막혀 제외: {rep.excluded or '없음'})",
        "본문 주입: " + ("실행" if rep.text_checked else "안 함 (--texts 없음)"),
        "",
        "| 주입 | 기대 | 탐지/대상 | 비율 |",
        "|---|---|---|---|",
    ]
    for r in rep.results:
        na = f" (적용 불가 {len(r.not_applicable)}건 제외)" if r.not_applicable else ""
        if r.expected:
            lines.append(f"| {r.name} ({r.description}) | {r.expected} | {r.detected}/{r.total}{na} | {r.rate:.3f} |")
        else:
            lines.append(f"| {r.name} ({r.description}) | 통과(대조군) | 막힘 {r.detected}/{r.total} | 오탐 {r.rate:.3f} |")
    injected = [r for r in rep.results if r.expected]
    controls = [r for r in rep.results if not r.expected]
    tp = sum(r.detected for r in injected)
    fn = sum(r.total - r.detected for r in injected)
    fp = sum(r.detected for r in controls)
    lines += [
        "",
        f"합계: 주입 {tp + fn}건 중 탐지 {tp} (재현율 {tp / (tp + fn) if tp + fn else 0:.3f}), "
        f"대조군 {sum(r.total for r in controls)}건 중 오탐 {fp}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--files", type=Path, required=True, help="문서 파일 폴더 (해시 계산용)")
    parser.add_argument("--texts", type=Path, help="DOC-xxx.txt 본문 텍스트 폴더 (있으면 본문 주입도 실행)")
    args = parser.parse_args(argv)
    texts = None
    if args.texts:
        texts = {p.stem: p.read_text(encoding="utf-8") for p in args.texts.glob("DOC-*.txt")}
    print(format_report(run(args.metadata, args.files, texts)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

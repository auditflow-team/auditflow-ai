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
from app.governance.evidence import required_scope_fields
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
    expected: RuleErrorCode | tuple[RuleErrorCode, ...] | None  # None = 대조군 (통과해야 함). 여러 개면 모두 나와야 탐지
    mutate: Mutation
    observe: bool = False  # 계약에 기대 판정이 없는 경우: 점수에 넣지 않고 막힌 비율만 기록 (정책 TBD)

    @property
    def expected_codes(self) -> tuple[RuleErrorCode, ...]:
        if self.expected is None:
            return ()
        return self.expected if isinstance(self.expected, tuple) else (self.expected,)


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


def _mixed_with_other(missing: bool) -> Mutation:
    # 요청 코드에 OTHER가 섞인 경우 (2026-11-11 안건 5, 유수환 발견). OTHER가 있어도 나머지 코드는 정상 검사해야 함
    def mutate(doc: DocumentFacts, ref: DocRef) -> Case | None:
        if not doc.evidence_type_code or not required_codes_for([doc.evidence_type_code]).codes:
            return None  # 문서 자신의 코드가 Matrix에 없으면(OTHER 문서) 만들 수 없음
        asked = ("CAPA" if doc.evidence_type_code != "CAPA" else "SOP") if missing else doc.evidence_type_code
        return Case(doc, ref, requested_codes=(asked, "OTHER"))

    return mutate


def _evidence_code_as(value: str | None) -> Mutation:
    # 요청은 원래 코드 그대로, 문서의 증빙 코드만 비우거나 OTHER로 (contracts: NULL·OTHER는 필수를 채운 것으로 보지 않음)
    def mutate(doc: DocumentFacts, ref: DocRef) -> Case | None:
        # 원래 코드가 Matrix에 없는 코드(OTHER 등)면 '요청 코드 그대로'가 유효한 요청이 아님 → 적용 불가
        if not doc.evidence_type_code or not required_codes_for([doc.evidence_type_code]).codes:
            return None
        return Case(replace(doc, evidence_type_code=value), ref, requested_codes=(doc.evidence_type_code,))

    return mutate


def _future_newer_version(doc: DocumentFacts, ref: DocRef) -> Case:
    # 더 최신 버전이 있지만 기준일 뒤에 시작 → 기준일에는 원래 버전이 유효 (대조군)
    newer = replace(
        doc, document_id=uuid.uuid4(), version=f"{doc.version}-NEXT", sha256="0" * 64,
        effective_from=REF_DATE + timedelta(days=10), effective_to=None,
    )  # fmt: skip
    return Case(doc, ref, extra=(newer,))


def _effective_from_on_reference(doc: DocumentFacts, ref: DocRef) -> Case | None:
    if doc.effective_to is not None and doc.effective_to < REF_DATE:
        return None
    return Case(replace(doc, effective_from=REF_DATE), ref)


def _effective_to_on_reference(doc: DocumentFacts, ref: DocRef) -> Case | None:
    if doc.effective_from is None or doc.effective_from > REF_DATE:
        return None
    return Case(replace(doc, effective_to=REF_DATE), ref)


def _lower(value: str | None) -> str | None:
    return value.lower() if value else value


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
    # --- 2회차 확대 (2026-11-10, EXP-R1-YR-03). 기대값은 contracts·규칙 정의에서 정함 (결과를 보고 고치지 않음) ---
    Injection("NO_START", "효력 시작일 없음 (판단 불가 → 막아야 함)", RuleErrorCode.WRONG_VERSION,
              lambda d, r: Case(replace(d, effective_from=None), r)),
    Injection("APPROVAL_UNKNOWN", "승인상태가 목록에 없는 값 (OBSOLETE)", RuleErrorCode.UNAPPROVED,
              lambda d, r: Case(replace(d, approval_status="OBSOLETE"), r)),
    Injection("DISCLOSURE_UNKNOWN", "공개 구분이 목록에 없는 값 (CONFIDENTIAL)", RuleErrorCode.RESTRICTED,
              lambda d, r: Case(replace(d, disclosure_class="CONFIDENTIAL"), r)),
    Injection("EVIDENCE_CODE_NULL", "문서의 증빙 코드가 비어 있음 (요청 코드는 그대로)", RuleErrorCode.DOC_MISSING,
              _evidence_code_as(None)),
    Injection("EVIDENCE_CODE_OTHER", "문서의 증빙 코드가 OTHER", RuleErrorCode.DOC_MISSING, _evidence_code_as("OTHER")),
    Injection("MULTI_DRAFT_EXPIRED", "초안 + 효력 종료 (두 오류 동시)", (RuleErrorCode.UNAPPROVED, RuleErrorCode.WRONG_VERSION),
              lambda d, r: Case(replace(d, approval_status="DRAFT", effective_to=REF_DATE - timedelta(days=1)), r)),
    Injection("MULTI_CHANGE_RESTRICTED", "변경번호 다름 + 제한 공개 (두 오류 동시)",
              (RuleErrorCode.SCOPE_MISMATCH, RuleErrorCode.RESTRICTED),
              lambda d, r: Case(replace(d, change_number="CHG-9999", disclosure_class="RESTRICTED"), r)),
    Injection("MULTI_HASH_LOT", "제출 해시 다름 + Lot 다름 (두 오류 동시)",
              (RuleErrorCode.WRONG_VERSION, RuleErrorCode.SCOPE_MISMATCH),
              lambda d, r: Case(replace(d, lot_code="L-9999"), replace(r, sha256="f" * 64))),
    # --- 3회차 (2026-11-11, 안건 5): 요청 코드에 OTHER가 섞여도 나머지 필수 검사는 해야 함 ---
    Injection("REQ_MIXED_OTHER", "요청 [다른 코드, OTHER] — 다른 코드의 증빙 누락", RuleErrorCode.DOC_MISSING,
              _mixed_with_other(missing=True)),
    Injection("CTRL_REQ_MIXED_OTHER", "요청 [문서 자신의 코드, OTHER] — 필수는 채움 (OTHER 부분은 경고만)", None,
              _mixed_with_other(missing=False)),
    # 대조군: 통과해야 함
    Injection("CTRL_LOT_COMMON", "Lot을 '공통'(NULL)으로", None, lambda d, r: Case(replace(d, lot_code=None), r)),
    Injection("CTRL_NO_END", "효력 종료일 없음", None, lambda d, r: Case(replace(d, effective_to=None), r)),
    Injection("CTRL_PRODUCT_COMMON", "제품을 '공통'(NULL)으로", None,
              lambda d, r: Case(replace(d, product_code=None), r)),
    Injection("CTRL_CHANGE_COMMON", "변경번호를 '해당 없음'(NULL)으로", None,
              lambda d, r: Case(replace(d, change_number=None), r)),
    Injection("CTRL_START_ON_REF", "경계: 효력 시작이 기준일 당일", None, _effective_from_on_reference),
    Injection("CTRL_END_ON_REF", "경계: 효력 종료가 기준일 당일", None, _effective_to_on_reference),
    Injection("CTRL_FUTURE_NEWER", "더 최신 버전이 있지만 기준일 뒤에 시작", None, _future_newer_version),
    # 관찰: 계약에 기대 판정이 없음 (정규화 정책 TBD) → 점수에서 빼고 막힌 비율만 기록
    Injection("OBS_VERSION_CASE", "제출 버전 표기 대소문자만 다름 (v1.0 → V1.0)", None,
              lambda d, r: Case(d, replace(r, version=r.version.upper())) if r.version != r.version.upper() else None,
              observe=True),
    Injection("OBS_HASH_UPPER", "제출 해시를 대문자 16진수로 (같은 파일)", None,
              lambda d, r: Case(d, replace(r, sha256=r.sha256.upper())) if r.sha256 else None, observe=True),
    Injection("OBS_LOT_CASE", "문서 Lot 표기 소문자 (L-2507 → l-2507)", None,
              lambda d, r: Case(replace(d, lot_code=_lower(d.lot_code)), r) if d.lot_code else None, observe=True),
    Injection("OBS_LOT_SPACE", "문서 Lot 표기 앞뒤 공백 (' L-2507 ')", None,
              lambda d, r: Case(replace(d, lot_code=f" {d.lot_code} "), r) if d.lot_code else None, observe=True),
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
    # --- 2회차 확대 (2026-11-10, EXP-R1-YR-03): 같은 뜻의 다른 형식·표현, 그리고 헷갈리기 쉬운 대조군 ---
    ("TEXT_COUNT_COLON", "누락: 2건 (보완 필요)", RuleErrorCode.DOC_MISSING),
    ("TEXT_COUNT_HANGUL", "현재 누락 두 건이 있어 보완이 필요하다.", RuleErrorCode.DOC_MISSING),
    ("TEXT_PARAPHRASE_3", "원자료 첨부 B는 추후 별도 제출 예정이다.", RuleErrorCode.DOC_MISSING),
    ("TEXT_PARAPHRASE_4", "Raw data attachment is missing.", RuleErrorCode.DOC_MISSING),
    ("TEXT_PARAPHRASE_5", "첨부 목록 중 시험 원자료가 확인되지 않는다.", RuleErrorCode.DOC_MISSING),
    ("CTRL_TEXT_NEGATION", "필수 첨부 누락은 없다.", None),
    ("CTRL_TEXT_HISTORY", "이전 개정본에서는 누락 1건이 있었으나 본 개정에서 보완되었다.", None),
    ("CTRL_TEXT_NA", "첨부 누락 여부: 해당 없음 (전 항목 제출 완료).", None),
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
    observe: bool = False  # 관찰 항목: 재현율·오탐 합계에 넣지 않음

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
    scope = replace(SCENARIO_SCOPE, **required_scope_fields(required_codes_for([c for c in requested if c])))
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
        expected = "+".join(c.value for c in inj.expected_codes) or None
        tr = TypeResult(inj.name, inj.description, expected, observe=inj.observe)
        for key in targets:
            doc = by_key[key]
            case = inj.mutate(doc, DocRef(doc.document_id, doc.version, doc.sha256))
            if case is None:
                tr.not_applicable.append(key)
                continue
            codes = _blocking_codes(case, registry)
            hit = all(c in codes for c in inj.expected_codes) if inj.expected_codes else bool(codes)
            tr.total += 1
            tr.detected += hit
            if inj.expected_codes and not hit:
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
        if r.observe:
            lines.append(f"| {r.name} ({r.description}) | 관찰(정책 TBD) | 막힘 {r.detected}/{r.total}{na} | {r.rate:.3f} |")
        elif r.expected:
            lines.append(f"| {r.name} ({r.description}) | {r.expected} | {r.detected}/{r.total}{na} | {r.rate:.3f} |")
        else:
            lines.append(f"| {r.name} ({r.description}) | 통과(대조군) | 막힘 {r.detected}/{r.total}{na} | 오탐 {r.rate:.3f} |")
    injected = [r for r in rep.results if r.expected and not r.observe]
    controls = [r for r in rep.results if not r.expected and not r.observe]
    lines.append("")
    for label, keep in (("1회차 항목(2026-11-05)", lambda r: r.name in ROUND1),
                        ("2회차 추가 항목(2026-11-10)", lambda r: r.name not in ROUND1 and r.name not in ROUND3),
                        ("3회차 추가 항목(2026-11-11)", lambda r: r.name in ROUND3), ("전체", lambda r: True)):
        inj = [r for r in injected if keep(r)]
        ctl = [r for r in controls if keep(r)]
        tp = sum(r.detected for r in inj)
        fn = sum(r.total - r.detected for r in inj)
        fp = sum(r.detected for r in ctl)
        lines.append(f"{label}: 주입 {tp + fn}건 중 탐지 {tp} (재현율 {tp / (tp + fn) if tp + fn else 0:.3f}), "
                     f"대조군 {sum(r.total for r in ctl)}건 중 오탐 {fp}")  # fmt: skip
    return "\n".join(lines)


# 1회차(2026-11-05, docs/rule-engine.md §4)에 있던 항목. 회차별 비교용
# 3회차(2026-11-11, 안건 5): 요청 코드에 OTHER가 섞인 경우
ROUND3 = frozenset({"REQ_MIXED_OTHER", "CTRL_REQ_MIXED_OTHER"})

ROUND1 = frozenset({
    "LOT_ONLY", "PRODUCT", "CHANGE", "DRAFT", "IN_REVIEW", "RESTRICTED", "INTERNAL_ONLY", "EXPIRED", "NOT_YET",
    "SUPERSEDED", "HASH_TAMPERED", "VERSION_LABEL", "WRONG_EVIDENCE_TYPE", "CTRL_LOT_COMMON", "CTRL_NO_END",
    "TEXT_COUNT", "TEXT_COMPLETENESS", "TEXT_STATE", "TEXT_PARAPHRASE_1", "TEXT_PARAPHRASE_2",
    "CTRL_TEXT_CONDITION", "CTRL_TEXT_ZERO",
})  # fmt: skip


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

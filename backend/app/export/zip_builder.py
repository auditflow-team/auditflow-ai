"""ZIP 파일 만들기 — 순수 함수 (담당: 유수환). DB·웹 의존 없음.

무엇을 넣을지는 호출자(service.py)가 Release Gate 판정으로 정해서 넘깁니다. 여기서는 공개 여부를 판단하지 않습니다.
ZIP 구성 (contracts §7-10, 2026-11-10 유수환·신예림 합의):

    README.txt          SIMULATION / NOT FOR REGULATORY USE · 세션 · 생성 시각 · 생성자
    manifest.csv        넣은 파일마다 한 행 (번호·Action Item·문서·버전·해시·경로)
    A-01_<제목>/<파일>   제출된 AUDIT_READY Action Item별 폴더. 한 문서가 여러 건에 제출됐으면 각 폴더에 모두
    기타/<파일>          승인됐지만 AUDIT_READY인 어느 Action Item에도 (같은 DocRef로) 제출되지 않은 문서 — 조용히 빼지 않음

Release Gate에서 빠진 문서는 이름도 넣지 않습니다 (§7-4). 빠진 목록은 Audit Trail에만 있습니다.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

SIMULATION_MARK = "SIMULATION / NOT FOR REGULATORY USE"
UNLINKED_FOLDER = "기타"
TITLE_MAX = 40
FILE_MAX = 80
KST = timezone(timedelta(hours=9))

MANIFEST_COLUMNS = (
    "path", "display_no", "action_item_id", "action_item_title",
    "doc_key", "document_number", "document_title", "document_id", "version", "sha256", "source",
)  # fmt: skip
UPLOAD_KEY_PREFIX = "UPL-"  # 담당자 업로드 문서 (governance.evidence.upload_evidence)

# 경로 조작·Windows에서 못 쓰는 글자. 제어문자는 따로 지움
_BAD_CHARS = re.compile(r'[\\/:*?"<>|]')
_SPACES = re.compile(r"\s+")


def safe_component(text: str | None, max_len: int, fallback: str) -> str:
    """ZIP 경로 한 칸으로 쓸 수 있게 정리합니다: / \\ .. 제어문자 제거, 공백 정리, 길이 자르기."""
    s = unicodedata.normalize("NFC", text or "")
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] != "C")  # 제어·서식 문자
    s = _BAD_CHARS.sub(" ", s).replace("..", " ")
    s = _SPACES.sub(" ", s).strip(" .")
    s = s[:max_len].strip(" .")
    return s or fallback


@dataclass(frozen=True)
class ItemFolder:
    action_item_id: str
    display_no: str | None
    title: str


def folder_name(item: ItemFolder | None) -> str:
    """A-01_제목. 번호가 없는 예전 행은 ITEM-<id 앞 8자리>. 연결된 건이 없으면 기타."""
    if item is None:
        return UNLINKED_FOLDER
    no = safe_component(item.display_no, 16, "") or f"ITEM-{item.action_item_id.replace('-', '')[:8]}"
    return f"{no}_{safe_component(item.title, TITLE_MAX, 'untitled')}"


@dataclass(frozen=True)
class ExportDocument:
    document_id: str
    version: str
    sha256: str
    doc_key: str
    document_number: str
    title: str
    file_name: str | None
    content: bytes  # Release Gate·해시 확인을 통과한 바로 그 바이트
    items: tuple[ItemFolder, ...]  # 같은 DocRef로 제출된 Action Item (없으면 기타/)


@dataclass(frozen=True)
class ExportMeta:
    session_code: str
    session_title: str
    generated_at: datetime  # UTC aware
    generated_by: str
    generated_role: str
    gate_evaluated_at: datetime


@dataclass(frozen=True)
class Placement:
    path: str
    document: ExportDocument
    item: ItemFolder | None


def plan_placements(docs: list[ExportDocument]) -> list[Placement]:
    """문서 → ZIP 안 경로. 같은 폴더에서 파일 이름이 겹치면 doc_key를 앞에 붙임. 폴더·번호순."""
    out: list[Placement] = []
    used: set[str] = set()
    pairs = [(item, d) for d in docs for item in (d.items or (None,))]
    pairs.sort(key=lambda p: (folder_name(p[0]) == UNLINKED_FOLDER, folder_name(p[0]), p[1].doc_key))
    for item, d in pairs:
        folder = folder_name(item)
        base = safe_component(d.file_name, FILE_MAX, f"{safe_component(d.doc_key, 32, 'document')}.pdf")
        path = f"{folder}/{base}"
        if path in used:
            path = f"{folder}/{safe_component(d.doc_key, 32, 'document')}_{base}"
        used.add(path)
        out.append(Placement(path, d, item))
    return out


def manifest_csv(placements: list[Placement]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(MANIFEST_COLUMNS)
    for p in placements:
        d, i = p.document, p.item
        w.writerow([p.path, (i.display_no or "") if i else "", i.action_item_id if i else "", i.title if i else "",
                    d.doc_key, d.document_number, d.title, d.document_id, d.version, d.sha256,
                    "업로드 문서" if d.doc_key.startswith(UPLOAD_KEY_PREFIX) else "문서관리"])  # fmt: skip
    return "﻿".encode() + buf.getvalue().encode("utf-8")  # BOM: 엑셀에서 한글이 깨지지 않게


def readme_text(meta: ExportMeta, placements: list[Placement]) -> bytes:
    kst = meta.generated_at.astimezone(KST)
    docs = {p.document.document_id for p in placements}
    lines = [
        f"*** {SIMULATION_MARK} ***",
        "합성 데이터 기반 시뮬레이션 결과물입니다. 실제 규제 제출에 쓰지 마세요.",
        "",
        "AuditFlow AI — ZIP Export",
        f"감사 세션: {meta.session_code} {meta.session_title}",
        f"생성 시각: {kst:%Y-%m-%d %H:%M:%S} KST ({meta.generated_at.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ})",
        f"생성자: {meta.generated_by} ({meta.generated_role})",
        f"Release Gate 판정 시각: {meta.gate_evaluated_at.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}",
        f"포함 문서: {len(docs)}건 (파일 {len(placements)}개)",
        "",
        "- 이 ZIP에는 내려받기 직전 Release Gate를 통과한 공개 승인 문서만 들어 있습니다.",
        "- Release Gate에서 빠진 문서는 이름도 넣지 않았습니다. 빠진 목록과 사유는 Audit Trail(RELEASE_GATE_EVALUATED)에 있습니다.",
        "- 폴더는 문서가 제출된 Action Item별이며, 감사 대응 준비가 끝난(AUDIT_READY) 건만 폴더가 됩니다. 여러 건에 제출된 문서는 각 폴더에 모두 있습니다.",
        f"- {UNLINKED_FOLDER}/ : 공개 승인됐지만 같은 버전으로 제출된 AUDIT_READY Action Item이 없는 문서 (아직 보완·검토 중인 건에 제출된 문서 포함)",
        "- manifest.csv : 파일마다 Action Item·문서 ID·버전·SHA-256·출처(source: 문서관리 / 업로드 문서)",
        "- 감사 종료와 공개 승인은 별개입니다. 이 ZIP은 공개 승인 기준입니다.",
        "",
    ]
    return "\r\n".join(lines).encode("utf-8")


def build_zip(meta: ExportMeta, docs: list[ExportDocument]) -> tuple[bytes, list[Placement]]:
    """ZIP 바이트와 배치 목록. 같은 입력이면 같은 바이트 (시각은 생성 시각으로 고정)."""
    placements = plan_placements(docs)
    stamp = meta.generated_at.astimezone(KST).timetuple()[:6]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        def put(name: str, data: bytes) -> None:
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)

        put("README.txt", readme_text(meta, placements))
        put("manifest.csv", manifest_csv(placements))
        for p in placements:
            put(p.path, p.document.content)
    return buf.getvalue(), placements


def zip_file_name(session_code: str, generated_at: datetime) -> str:
    """다운로드 파일 이름 (영문·숫자만): AuditFlow_AUD-2026-01_20261110-1530KST.zip"""
    code = re.sub(r"[^A-Za-z0-9-]", "", session_code) or "session"
    return f"AuditFlow_{code}_{generated_at.astimezone(KST):%Y%m%d-%H%M}KST.zip"

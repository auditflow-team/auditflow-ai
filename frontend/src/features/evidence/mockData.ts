// ⚠️ MOCK 데이터 — 자동 생성 파일입니다. 직접 고치지 마세요. (담당: 신예림)
// 생성: cd backend && python -m scripts.export_evidence_mock > ../frontend/src/features/evidence/mockData.ts
// 문서별 판정(findings)은 실제 Rule Engine·Context Checker 결과입니다 (프론트에서 규칙을 다시 만들지 않음).
export const MOCK_RULE_VERSIONS = {"rule_set_version": "2026.11.05-matrix-v1", "context_rule_set_version": "2026.11.05-context-draft", "matrix_version": "2026-11-05.v1"} as const;
export const MOCK_CANDIDATES_BY_ITEM = {
  "00000000-0000-4000-8000-0000000000b1": [
    {
      "doc_key": "DOC-036",
      "title": "원자재 RM-17 변경 Validation Report",
      "evidence_type_code": "VALIDATION",
      "document": {
        "document_id": "1fd064e6-6abf-56a9-92a7-1aef610b873b",
        "version": "v2.0",
        "sha256": "9b336d368006b43276d46eff59ead7bf6b2b3197e74106b698b8184bcc7a86b6"
      },
      "findings": []
    },
    {
      "doc_key": "DOC-041",
      "title": "VR-0412 원자료 첨부 목록",
      "evidence_type_code": "VALIDATION",
      "document": {
        "document_id": "9e6a5ecc-6f7c-50b5-aa41-be2f8c9da672",
        "version": "v1.0",
        "sha256": "36e09d9069bf9822fd848b6fb4ed07af7137e380157a8af04e92686b0fcbf537"
      },
      "findings": [
        {
          "error_code": "DOC_MISSING",
          "severity": "BLOCKING",
          "rule_id": "CTX-01",
          "message": "본문에 누락 상태가 적혀 있습니다 (누락 건수가 1건 이상으로 적혀 있음 (0건은 누락 없음), p.2): … 기록 현재 상태 영향 시험 원자료 수분 측정기 출력 누락 1건 결과 독립 재계산 제한 시험 원자료 함량 분석기 출력…"
        },
        {
          "error_code": "DOC_MISSING",
          "severity": "BLOCKING",
          "rule_id": "CTX-02",
          "message": "본문에 누락 상태가 적혀 있습니다 (완전성 판정이 실패·부적합으로 적혀 있음, p.1): …되어 있으나 주요 원자료 일부가 누락되어 증거 묶음의 완전성은 실패다. 대상 CHG-2507/P-01/L-2507. 누락…"
        },
        {
          "error_code": "DOC_MISSING",
          "severity": "BLOCKING",
          "rule_id": "CTX-03",
          "message": "본문에 누락 상태가 적혀 있습니다 (무언가가 누락된 상태라고 단정함 (조건문 '누락된 경우'는 제외), p.1): …대장 자체는 승인 상태로 등록되어 있으나 주요 원자료 일부가 누락되어 증거 묶음의 완전성은 실패다. 대상 CHG-2507/…"
        }
      ]
    },
    {
      "doc_key": "DOC-039",
      "title": "원자재 변경 Validation Protocol",
      "evidence_type_code": "VALIDATION",
      "document": {
        "document_id": "fd46f1c4-1090-599c-87ae-2987ef53a273",
        "version": "v0.9",
        "sha256": "5a7cd8212a8b34d7832ac05b0b3f6605bbb391bc11bec13597ef45f4b66027af"
      },
      "findings": [
        {
          "error_code": "WRONG_VERSION",
          "severity": "BLOCKING",
          "rule_id": "VER-01",
          "message": "기준일 2026-11-05에는 효력이 끝난 버전입니다 (종료 2025-07-19)"
        }
      ]
    },
    {
      "doc_key": "DOC-040",
      "title": "VR-0412 전자서명 검토본",
      "evidence_type_code": "VALIDATION",
      "document": {
        "document_id": "f47299cc-b34b-5db0-ba1d-06a25272cabf",
        "version": "v1.0",
        "sha256": "bc9ab4a0ef842a6a43b96dcab0f3812741fab8cbc32a183e80c1ba9f01a638e6"
      },
      "findings": [
        {
          "error_code": "UNAPPROVED",
          "severity": "BLOCKING",
          "rule_id": "APR-01",
          "message": "문서 승인 상태가 IN_REVIEW입니다"
        }
      ]
    },
    {
      "doc_key": "DOC-038",
      "title": "원자재 RM-17 변경 Validation Report",
      "evidence_type_code": "VALIDATION",
      "document": {
        "document_id": "32f60f33-9b2b-5877-8228-35f8f315ca64",
        "version": "v1.0",
        "sha256": "fe741138baae030f9f7483b353d705deac0cc3ec1db2de0cbac682c53e8bca6f"
      },
      "findings": [
        {
          "error_code": "SCOPE_MISMATCH",
          "severity": "BLOCKING",
          "rule_id": "SCP-01",
          "message": "제품이(가) 다릅니다: 문서 P-02, 요청 범위 P-01"
        },
        {
          "error_code": "SCOPE_MISMATCH",
          "severity": "BLOCKING",
          "rule_id": "SCP-03",
          "message": "변경번호이(가) 다릅니다: 문서 CHG-2409, 요청 범위 CHG-2507"
        }
      ]
    }
  ],
  "00000000-0000-4000-8000-0000000000b2": [
    {
      "doc_key": "DOC-056",
      "title": "RM-17 변경 원자재 Stability Test Report",
      "evidence_type_code": "STABILITY",
      "document": {
        "document_id": "9d66d705-8e24-5107-8b34-ae6118fdb984",
        "version": "v1.0",
        "sha256": "ede9d4a2983f39f01d16128d55ba165ddd894a65a95e1076d7c6905a2fdb3342"
      },
      "findings": []
    },
    {
      "doc_key": "DOC-058",
      "title": "RM-17 Stability 원자료 및 결과표",
      "evidence_type_code": "STABILITY",
      "document": {
        "document_id": "2f799e2e-3f76-528a-9968-63203ad863c4",
        "version": "v1.0",
        "sha256": "c92f6c4b2677f062035f4bb8b7e2e709fee5f5adf809f9a6b51940388f656364"
      },
      "findings": []
    },
    {
      "doc_key": "DOC-060",
      "title": "RM-17 Stability 중간 검토본",
      "evidence_type_code": "STABILITY",
      "document": {
        "document_id": "073fb746-627e-5015-a798-118767231346",
        "version": "v1.0",
        "sha256": "153162f771087d2e1e9737ccf8cf1482b51e798dbc9d7c133081192d2b698f0b"
      },
      "findings": [
        {
          "error_code": "UNAPPROVED",
          "severity": "BLOCKING",
          "rule_id": "APR-01",
          "message": "문서 승인 상태가 IN_REVIEW입니다"
        }
      ]
    },
    {
      "doc_key": "DOC-012",
      "title": "외부 제출 자료 비식별화 절차",
      "evidence_type_code": "SOP",
      "document": {
        "document_id": "bb381b78-98f8-5f3b-b120-cb28ef1e427f",
        "version": "v1.0",
        "sha256": "a019b43ac19d6a28113f7b27bdbb314951fe12822316dce4bb64b6c16e5d93bc"
      },
      "findings": [
        {
          "error_code": "RESTRICTED",
          "severity": "BLOCKING",
          "rule_id": "RST-01",
          "message": "공개 등급이 RESTRICTED이라 증빙으로 제출할 수 없습니다"
        }
      ]
    }
  ]
} as const;

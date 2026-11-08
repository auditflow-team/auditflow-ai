# RAG 실패 원인 분석 패키지 (Dev 5문항)

> SIMULATION / NOT FOR REGULATORY USE — 합성 데이터. Dev Gold만 포함하며 Holdout은 포함하지 않습니다. 기존 기록만 사용했습니다(새 검색·API 호출 없음).

## 기준
- 검색 조건 X4-a: BM25 Top100 + BGE-M3 Dense Top100 청크 → 문서 단위 RRF k=60, Scope ON(Gold metadata_filters), ACL 미적용(오프라인 실험)
- 데이터: git `feb33fa`, PDF 109건 중 아래 문서 사본(SHA-256은 `pdf_manifest.csv`), Structure 청크 1,393개
- 순위는 **문서 단위**입니다. 청크 순위는 별도 칸에만 적었습니다.
- 기존 결과에 없는 점수·순위는 '기록 없음'으로 두었습니다. 대표 청크 원문은 Baseline(N=50) 기록입니다.
- X7 LLM 등급은 비권위 참고 자료이며 Gold가 아닙니다. 문서 적격성·승인 판단도 아닙니다.
- `documents_metadata.csv`에는 xlsx의 평가 전용 컬럼(정답셋 구분, 시나리오 관계, 의도된 오류 유형, 기대 오류 코드 등)을 넣지 않았습니다.

## 파일
| 파일 | 내용 |
|---|---|
| `G013.md`, `G020.md`, `G023.md`, `G025.md`, `G026.md` | 질문별 분석 보고서 |
| `questions_gold.csv` | 질문 원문, Gold 정답, Hard Negative, 선정 이유 |
| `gold_doc_ranks.csv` | 정답·HN 문서의 BM25/Dense/RRF 순위 (문서 단위) |
| `x4a_top10.csv` | X4-a Top10 |
| `documents_metadata.csv` | 포함 문서 메타데이터 (DB 정본 필드) |
| `pdf_manifest.csv` | PDF SHA-256 (원본 파일·DB `documents.sha256`과 일치 확인) |
| `pdfs/` | 원본 PDF 사본 (여러 질문에 나오는 문서도 한 번만 포함) |

## 질문별로 읽을 PDF

### G013 — CAPA-2507-01과 DEV-2507-03-CAPA는 같은 기록이야?
선정 이유: 두 문서를 비교해야 답할 수 있는 질문 (문서 하나씩으로는 판단이 어려움)

- DOC-031: `pdfs/DOC-031_CHG-2507-DEV_일탈 연계 검토.pdf` (X4-a Top10)
- DOC-071: `pdfs/DOC-071_DEV-2507-03_CHG-2507 원자재 변경 관련 Deviation 보고서.pdf` (Hard Negative)
- DOC-072: `pdfs/DOC-072_DEV-2507-03-INV.pdf` (Hard Negative)
- DOC-073: `pdfs/DOC-073_DEV-2507-03-CAPA.pdf` (정답)
- DOC-074: `pdfs/DOC-074_DEV-2507-03-DRAFT.pdf` (X4-a Top10)
- DOC-075: `pdfs/DOC-075_DEV-2507-03-REDACT.pdf` (X4-a Top10)
- DOC-077: `pdfs/DOC-077_CAPA-2507-01_CHG-2507 공급업체 관리 CAPA.pdf` (정답)
- DOC-078: `pdfs/DOC-078_DEV-2507-LOG.pdf` (X4-a Top10)
- DOC-080: `pdfs/DOC-080_DEV-2511.pdf` (X4-a Top10)
- DOC-088: `pdfs/DOC-088_DEV-2519.pdf` (X4-a Top10)

### G023 — RM17-SPEC 최신 규격은?
선정 이유: 질문 식별자(RM17-SPEC)와 Gold 정답(DOC-094 CoA)의 불일치 가능성

- DOC-021: `pdfs/DOC-021_CHG-2507_변경관리_마스터예시.pdf` (정답)
- DOC-022: `pdfs/DOC-022_CHG-2507-RA_변경 영향 평가.pdf` (Hard Negative)
- DOC-023: `pdfs/DOC-023_CHG-2507-APP_변경 승인 기록.pdf` (X4-a Top10)
- DOC-027: `pdfs/DOC-027_CHG-2507-SPEC_RM-17 규격 개정 비교.pdf` (X4-a Top10)
- DOC-028: `pdfs/DOC-028_CHG-2507-SUP_RM-17 공급업체 평가 기록.pdf` (X4-a Top10)
- DOC-036: `pdfs/DOC-036_VR-0412_원자재 RM-17 변경 Validation Report.pdf` (X4-a Top10)
- DOC-037: `pdfs/DOC-037_VP-0412_원자재 RM-17 변경 Validation Protocol.pdf` (X4-a Top10)
- DOC-044: `pdfs/DOC-044_VR-0422_시험법 영향 평가 보고서.pdf` (X4-a Top10)
- DOC-045: `pdfs/DOC-045_VR-0423_변경 전후 비교 Validation 요약.pdf` (X4-a Top10)
- DOC-060: `pdfs/DOC-060_STB-0107-DRAFT_RM-17 Stability 중간 검토본.pdf` (X4-a Top10)
- DOC-094: `pdfs/DOC-094_RM-17-COA-2507.pdf` (정답)

### G025 — 반복 값 중 하나가 기준을 벗어나면 평균으로 통과시킬 수 있어?
선정 이유: 관련 문서 누락 가능성 (Gold에 없는 절차서가 질문에 직접 답하는 문장을 포함하는지)

- DOC-003: `pdfs/DOC-003_SOP-QA-034_v1.0.pdf` (정답)
- DOC-006: `pdfs/DOC-006_SOP-QA-060_v1.0.pdf` (X4-a Top10)
- DOC-007: `pdfs/DOC-007_SOP-PR-010_v1.0.pdf` (X4-a Top10)
- DOC-014: `pdfs/DOC-014_SOP-QA-105_v1.0.pdf` (X4-a Top10)
- DOC-018: `pdfs/DOC-018_SOP-PR-031_v1.0.pdf` (X4-a Top10)
- DOC-029: `pdfs/DOC-029_CHG-2507-VAL_Validation 영향평가.pdf` (X4-a Top10)
- DOC-032: `pdfs/DOC-032_CHG-2507-PLAN_실행 및 전환 계획.pdf` (X4-a Top10)
- DOC-036: `pdfs/DOC-036_VR-0412_원자재 RM-17 변경 Validation Report.pdf` (정답)
- DOC-037: `pdfs/DOC-037_VP-0412_원자재 RM-17 변경 Validation Protocol.pdf` (정답)
- DOC-042: `pdfs/DOC-042_VR-0420_원자재 변경 재현성 검증 보고서.pdf` (X4-a Top10)
- DOC-058: `pdfs/DOC-058_STB-0107-DATA_RM-17 Stability 원자료 및 결과표.pdf` (Hard Negative)

### G020 — 승인된 문서 보여줘
선정 이유: 후보 내부 누락이 가장 많은 실패 사례 (7건). 범위 없는 모호한 질문, SOP가 상위 점유

- DOC-008: `pdfs/DOC-008_SOP-PR-018_v1.0.pdf` (X4-a Top10)
- DOC-010: `pdfs/DOC-010_SOP-QA-073_v1.0.pdf` (X4-a Top10)
- DOC-011: `pdfs/DOC-011_SOP-QA-081_v1.0.pdf` (X4-a Top10)
- DOC-015: `pdfs/DOC-015_SOP-QA-111_v1.0.pdf` (X4-a Top10)
- DOC-016: `pdfs/DOC-016_SOP-VC-012_v1.0.pdf` (X4-a Top10)
- DOC-018: `pdfs/DOC-018_SOP-PR-031_v1.0.pdf` (X4-a Top10)
- DOC-021: `pdfs/DOC-021_CHG-2507_변경관리_마스터예시.pdf` (정답)
- DOC-023: `pdfs/DOC-023_CHG-2507-APP_변경 승인 기록.pdf` (정답)
- DOC-036: `pdfs/DOC-036_VR-0412_원자재 RM-17 변경 Validation Report.pdf` (정답)
- DOC-037: `pdfs/DOC-037_VP-0412_원자재 RM-17 변경 Validation Protocol.pdf` (정답)
- DOC-046: `pdfs/DOC-046_VR-0424_샘플링 계획 및 근거.pdf` (X4-a Top10)
- DOC-056: `pdfs/DOC-056_STB-0107_RM-17 변경 원자재 Stability Test Report.pdf` (정답)
- DOC-057: `pdfs/DOC-057_STB-0107-PLAN_RM-17 Stability 시험 계획서.pdf` (정답)
- DOC-058: `pdfs/DOC-058_STB-0107-DATA_RM-17 Stability 원자료 및 결과표.pdf` (정답)
- DOC-060: `pdfs/DOC-060_STB-0107-DRAFT_RM-17 Stability 중간 검토본.pdf` (X4-a Top10)
- DOC-068: `pdfs/DOC-068_STB-0116_시험 결과 승인 기록.pdf` (X4-a Top10)
- DOC-088: `pdfs/DOC-088_DEV-2519.pdf` (X4-a Top10)
- DOC-100: `pdfs/DOC-100_RECON-2507.pdf` (Hard Negative)

### G026 — 문서 관계도에서 변경 승인부터 Stability 결과까지 따라가줘
선정 이유: 후보 내부 누락 2건. 같은 유형 형제 문서 경쟁 + 한쪽 검색기에서만 높은 순위

- DOC-021: `pdfs/DOC-021_CHG-2507_변경관리_마스터예시.pdf` (정답)
- DOC-023: `pdfs/DOC-023_CHG-2507-APP_변경 승인 기록.pdf` (정답)
- DOC-030: `pdfs/DOC-030_CHG-2507-STB_안정성 영향평가.pdf` (X4-a Top10)
- DOC-036: `pdfs/DOC-036_VR-0412_원자재 RM-17 변경 Validation Report.pdf` (Hard Negative)
- DOC-056: `pdfs/DOC-056_STB-0107_RM-17 변경 원자재 Stability Test Report.pdf` (정답)
- DOC-057: `pdfs/DOC-057_STB-0107-PLAN_RM-17 Stability 시험 계획서.pdf` (정답)
- DOC-058: `pdfs/DOC-058_STB-0107-DATA_RM-17 Stability 원자료 및 결과표.pdf` (정답)
- DOC-062: `pdfs/DOC-062_STB-0110_가속 안정성 시험 결과.pdf` (X4-a Top10)
- DOC-064: `pdfs/DOC-064_STB-0112_시점별 시험 결과 요약.pdf` (X4-a Top10)
- DOC-068: `pdfs/DOC-068_STB-0116_시험 결과 승인 기록.pdf` (X4-a Top10)
- DOC-097: `pdfs/DOC-097_SAMPLE-2507.pdf` (X4-a Top10)
- DOC-100: `pdfs/DOC-100_RECON-2507.pdf` (정답)
- DOC-105: `pdfs/DOC-105_QI-2601-01_감사대응_품질기록_검색개선.pdf` (X4-a Top10)

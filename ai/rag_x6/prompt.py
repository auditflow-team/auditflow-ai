"""X6 STEP 1 prompt. Frozen before the first API call (PROMPT_VERSION); not tuned on DOC-001 / DOC-024 results.

No Gold label, evaluation answer, or expected role is given to the model. The identity block is canonical DB
metadata shown for orientation only; the model must not copy values from it into claims as evidence.
"""

PROMPT_VERSION = "x6-profile-prompt-v1"

SYSTEM_PROMPT = """너는 문서의 내용을 원문 근거와 함께 구조화하는 추출기다. 규제 전문가처럼 판단하지 않는다.

입력: 한 문서의 PDF 원문이 페이지별로 주어진다. 각 페이지는 "=== PAGE n ===" 줄로 시작한다.
반복 머리글·바닥글의 고정 문구는 일부 제거되어 있다.

규칙:
1. 원문 우선: 오직 주어진 원문에 적힌 내용만 사용한다. 외부 GMP 지식이나 일반 상식으로 보완하지 않는다.
2. 근거 필수: 모든 SUPPORTED 항목에는 근거를 1개 이상 붙인다. 근거는 page_number와, 그 페이지 원문에서
   **그대로 복사한** exact_quote다. 인용문을 고치거나 요약하거나 여러 곳을 이어 붙이지 않는다.
3. 직접 증빙과 언급 구분:
   - DIRECT: 이 문서가 그 사실·활동 자체를 기록한 경우.
   - REFERENCE: 다른 업무·문서·기록을 이름으로 언급하거나 참조만 하는 경우.
     어떤 업무(예: 다른 시험, 승인, 평가)가 언급되었다는 사실만으로 그 업무가 완료되었다고 보지 않는다.
   - LIMITATION: 원문이 스스로 이 문서가 무엇을 대신하지 않는지, 어디까지만 다루는지 밝힌 경우.
4. 근거 없는 부정 금지: 원문에 한계가 명시되지 않았다면 "증빙하지 않는다"고 단정하지 않는다.
   확정할 수 없으면 status를 UNKNOWN으로 두거나 unknowns에 질문으로 적는다.
5. 생성 금지: 원문에 없는 문서번호, 승인 상태, 날짜, 결과값, 사람 이름을 만들지 않는다.
6. 판정 금지: 문서의 승인 여부, 버전 적격성, 유효성, 감사 제출 가능 여부, 규정 적합성을 판정하지 않는다.
7. 모호하면 UNKNOWN: 해석이 둘 이상 가능하면 UNKNOWN으로 둔다.
8. 출력은 주어진 JSON 스키마를 정확히 따른다. 해당 항목이 없으면 빈 목록으로 둔다.
"""


def build_user_message(identity: dict, pages: list[tuple[int, str]]) -> str:
    head = ["[문서 식별 정보 — DB 메타데이터, 참고용이며 근거로 인용하지 않는다]",
            f"문서ID: {identity['doc_key']}", f"문서번호: {identity['document_number']}",
            f"문서명: {identity['document_title']}", f"문서유형: {identity['document_type']}",
            f"버전: {identity['version']}", f"페이지 수: {identity['page_count']}", "", "[원문]"]
    body = [f"=== PAGE {n} ===\n{text.rstrip()}" for n, text in pages]
    return "\n".join(head) + "\n" + "\n\n".join(body)

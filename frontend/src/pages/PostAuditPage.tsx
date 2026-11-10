// Post-Audit · QA Head 감사 종료 · ZIP 다운로드 UI (담당: 유수환)
// - 감사 종료: 신예림 API(POST /audit-sessions/{id}/close, contracts §3.5)를 호출만 함
// - ZIP Export: 유수환 API(POST /audit-sessions/{id}/export, contracts §7). 서버가 요청마다 Release Gate를 다시 거침
// - 화면에서 공개 여부를 판단하지 않음. 감사 종료 ≠ 공개 승인
import { CloseSessionCard } from "@/features/post-audit/CloseSessionCard";
import { ZipExportCard } from "@/features/post-audit/ZipExportCard";
import { MOCK_SESSION } from "@/mocks";

export function PostAuditPage() {
  return (
    <div className="grid max-w-3xl gap-4">
      <CloseSessionCard sessionId={MOCK_SESSION.audit_session_id} />
      <ZipExportCard sessionId={MOCK_SESSION.audit_session_id} />
    </div>
  );
}

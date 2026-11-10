// Post-Audit · QA Head 감사 종료 · ZIP 다운로드 UI (담당: 유수환)
// - 감사 종료: 신예림 API(POST /audit-sessions/{id}/close, contracts §3.5)를 호출만 함
// - ZIP Export: 유수환 — 미구현. ZIP 내부 구성(contracts §7-10)이 TBD라 합의 후 구현
// - ZIP은 다운로드 직전 서버에서 Release Gate를 다시 거침 (contracts §5-C). 화면에서 공개 여부를 판단하지 않음.
import { Card, CardHeader } from "@/shared/ui/card";
import { Button } from "@/shared/ui/button";
import { CloseSessionCard } from "@/features/post-audit/CloseSessionCard";
import { MOCK_SESSION } from "@/mocks";

export function PostAuditPage() {
  return (
    <div className="grid max-w-3xl gap-4">
      <CloseSessionCard sessionId={MOCK_SESSION.audit_session_id} />
      <Card>
        <CardHeader title="ZIP Export" />
        <div className="space-y-3 p-4 text-sm">
          <p className="text-muted">공개 승인된 문서만 포함됩니다. 다운로드할 때마다 서버가 Release Gate를 다시 실행합니다.</p>
          <p className="text-muted">ZIP 내부 폴더 구성은 TBD입니다 (합의 후 구현).</p>
          <Button disabled>ZIP 다운로드 (미구현)</Button>
        </div>
      </Card>
    </div>
  );
}

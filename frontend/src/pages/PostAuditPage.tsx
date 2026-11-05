// Post-Audit · QA Head 감사 종료 · ZIP 다운로드 UI (담당: 유수환)
// - 감사 종료 API: 신예림 (PROPOSED) / ZIP Export API: 유수환 — 둘 다 미구현
// - ZIP은 다운로드 직전 서버에서 Release Gate를 다시 거침 (contracts §5-C). 화면에서 공개 여부를 판단하지 않음.
import { Card, CardHeader } from "@/shared/ui/card";
import { Button } from "@/shared/ui/button";

export function PostAuditPage() {
  return (
    <div className="grid max-w-3xl gap-4">
      <Card>
        <CardHeader title="QA Head 감사 종료" />
        <div className="space-y-3 p-4 text-sm">
          <p className="text-muted">감사 종료와 문서 공개 승인은 별개입니다. 종료해도 미승인 문서는 공개되지 않습니다.</p>
          <p className="text-muted">미완료 요청이 있을 때 종료를 허용할지는 TBD입니다.</p>
          <Button disabled>감사 종료 (미구현)</Button>
        </div>
      </Card>
      <Card>
        <CardHeader title="ZIP Export" />
        <div className="space-y-3 p-4 text-sm">
          <p className="text-muted">공개 승인된 문서만 포함됩니다. 다운로드할 때마다 서버가 Release Gate를 다시 실행합니다.</p>
          <p className="text-muted">ZIP 내부 폴더 구성은 TBD입니다.</p>
          <Button disabled>ZIP 다운로드 (미구현)</Button>
        </div>
      </Card>
    </div>
  );
}

// ZIP Export 카드 (담당: 유수환, contracts §7). 넣을지 말지는 서버 Release Gate가 요청마다 다시 정합니다.
import { Card, CardHeader } from "@/shared/ui/card";
import { Button } from "@/shared/ui/button";
import { ApiError } from "@/shared/api/client";
import { useCurrentActorOption } from "@/app/actor";
import { USE_MOCK } from "@/mocks";
import { personName, usePeople } from "@/features/action-items/people";
import { cn } from "@/shared/lib/utils";
import { useDownloadExport, useExportHistory } from "./zip";

const when = (iso: string) => new Date(iso).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });

export function ZipExportCard({ sessionId }: { sessionId: string }) {
  const { actor } = useCurrentActorOption();
  const isHead = actor.role === "QA_HEAD";
  const download = useDownloadExport(sessionId);
  const { data: history = [] } = useExportHistory(sessionId);
  const { data: people = [] } = usePeople();
  const error = download.error instanceof ApiError ? download.error.message : download.error ? "내려받지 못했습니다. 다시 시도해 주세요" : null;

  return (
    <Card>
      <CardHeader title="ZIP Export" />
      <div className="space-y-3 p-4 text-sm">
        <p className="text-muted">
          내려받을 때마다 서버가 <b className="font-medium text-ink">Release Gate를 다시 실행</b>해 통과한 공개 승인 문서만 넣습니다. 빠진 문서는 이름도 들어가지 않고
          Audit Trail에만 남습니다. 감사 종료 전후 모두 내려받을 수 있습니다.
        </p>
        <pre className="overflow-x-auto rounded-lg bg-canvas p-3 text-xs leading-relaxed text-muted">{`AuditFlow_<세션>_<시각>KST.zip
├─ README.txt      SIMULATION 표시 · 세션 · 생성 시각 · 생성자
├─ manifest.csv    파일마다 Action Item · 문서 · 버전 · 해시
├─ A-01_<제목>/    제출된 Action Item별 (여러 건이면 각 폴더에)
└─ 기타/           승인됐지만 같은 버전으로 제출된 건이 없는 문서`}</pre>

        {!isHead ? (
          <p className="text-xs text-muted">ZIP 다운로드는 QA Head(최현우 / QA_HEAD)만 할 수 있습니다</p>
        ) : (
          <div className="flex items-center gap-3">
            <Button onClick={() => download.mutate()} disabled={download.isPending || USE_MOCK}>
              {download.isPending ? "만드는 중…" : "ZIP 다운로드"}
            </Button>
            {USE_MOCK && <span className="text-xs text-amber">[MOCK] 실제 API 모드(?api=real)에서만 내려받을 수 있습니다</span>}
            {download.isSuccess && <span className="text-xs text-ok">{download.data} 내려받음</span>}
          </div>
        )}
        {error && <p className="text-xs text-bad" role="alert">{error}</p>}

        {history.length > 0 && (
          <div>
            <div className="mb-1 text-xs font-semibold">최근 기록</div>
            <ul className="space-y-0.5 text-xs">
              {history.map((h, i) => (
                <li key={`${h.at}-${i}`} className={cn(h.ok ? "text-ink" : "text-bad")}>
                  {when(h.at)} · {personName(people, h.who) ?? h.who} · {h.text}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Card>
  );
}

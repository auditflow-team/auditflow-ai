// ZIP Export 아이콘 버튼 (담당: 유수환, contracts §7). 2026-11-14 화면 피드백: 감사 종료 탭에 설명 없이 아이콘만.
// 넣을지 말지는 서버 Release Gate가 요청마다 다시 정합니다 (화면은 판단하지 않음). 내려받기는 QA Head만.
import { FileArchive } from "lucide-react";
import { Button } from "@/shared/ui/button";
import { ApiError } from "@/shared/api/client";
import { useCurrentActorOption } from "@/app/actor";
import { USE_MOCK } from "@/mocks";
import { useDownloadExport } from "./zip";

export function ZipIconButton({ sessionId }: { sessionId: string }) {
  const { actor } = useCurrentActorOption();
  const isHead = actor.role === "QA_HEAD";
  const download = useDownloadExport(sessionId);
  const error = download.error instanceof ApiError ? download.error.message : download.error ? "내려받지 못했습니다" : null;
  const title = !isHead
    ? "ZIP 다운로드는 QA Head만 할 수 있습니다"
    : USE_MOCK
      ? "[MOCK] 실제 API 모드(?api=real)에서만 내려받을 수 있습니다"
      : download.isPending
        ? "만드는 중…"
        : (error ?? "ZIP 다운로드");

  return (
    <Button
      size="sm"
      variant="outline"
      aria-label="ZIP 다운로드"
      title={title}
      disabled={!isHead || USE_MOCK || download.isPending}
      onClick={() => download.mutate()}
      className={error ? "border-bad text-bad" : undefined}
    >
      <FileArchive className="size-4" aria-hidden />
      ZIP
    </Button>
  );
}

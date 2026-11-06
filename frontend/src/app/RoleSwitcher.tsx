// [MOCK] 시연용 역할 전환 선택기 (담당: 유수환). 로그인 기능이 아닙니다.
import { UserCog } from "lucide-react";
import { DEMO_ACTORS, setCurrentActor, useCurrentActorOption } from "./actor";

export function RoleSwitcher() {
  const current = useCurrentActorOption();
  return (
    <div className="flex items-center gap-2 border-b border-line bg-surface px-6 py-2 text-sm">
      <UserCog className="size-4 text-muted" aria-hidden />
      <label htmlFor="demo-actor" className="text-muted">
        지금 행동하는 사람
      </label>
      <select
        id="demo-actor"
        value={current.key}
        onChange={(e) => setCurrentActor(e.target.value)}
        className="rounded-md border border-line bg-surface px-2 py-1"
      >
        {DEMO_ACTORS.map((o) => (
          <option key={o.key} value={o.key}>
            {o.actor.actor_id} {o.name} · {o.actor.role} — {o.does}
          </option>
        ))}
      </select>
      <span className="rounded bg-amber-soft px-1.5 py-0.5 text-xs text-amber">시연용 역할 전환 — 실제 로그인 아님</span>
    </div>
  );
}

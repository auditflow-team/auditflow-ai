// contracts §0-1 (CONFIRMED): 화면에 SIMULATION / NOT FOR REGULATORY USE 표시 (표시 방법은 담당자 자율)
// 2026-11-14 화면 결정: 맨 위 빨간 띠를 없애고 사이드바 맨 아래 작은 한 줄로 표시합니다. 문구 자체는 지우지 않습니다.
export function SimulationBanner() {
  return (
    <div className="text-[10px] leading-snug tracking-wide text-white/65">
      SIMULATION / NOT FOR REGULATORY USE
      <span className="block tracking-normal">합성 데이터 기반 시뮬레이션</span>
    </div>
  );
}

// contracts §0-1 (CONFIRMED): 화면에 SIMULATION / NOT FOR REGULATORY USE 표시
export function SimulationBanner() {
  return (
    <div className="bg-bad px-4 py-1 text-center text-xs font-semibold tracking-wide text-white">
      SIMULATION / NOT FOR REGULATORY USE — 합성 데이터 기반 시뮬레이션
    </div>
  );
}

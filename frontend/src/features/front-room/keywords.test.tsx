import { describe, expect, it } from "vitest";
import { keywordsFor, splitByKeywords } from "./keywords";

describe("Action Item 확인 — 키워드 강조", () => {
  const text = "2025년 7월 변경 원자재(CHG-2507)의 Validation Report와 안정성 시험";

  it("범위 값 · 고른 증빙 이름과 별칭 · 본문의 코드·연월을 모음", () => {
    const ks = keywordsFor(text, ["P-01", "", "CHG-2507"], ["VALIDATION", "STABILITY"]);
    for (const k of ["P-01", "CHG-2507", "Validation", "Stability", "안정성", "2025년 7월"]) expect(ks.includes(k)).toBe(true);
    expect(ks.includes("")).toBe(false);
  });

  it("본문을 키워드와 나머지로 나눔 (대소문자 무시, 긴 것 먼저)", () => {
    const parts = splitByKeywords(text, ["validation", "CHG-2507", "2025년 7월", "안정성"]);
    expect(parts.filter((p) => p.hit).map((p) => p.text)).toEqual(["2025년 7월", "CHG-2507", "Validation", "안정성"]);
    expect(parts.map((p) => p.text).join("")).toBe(text); // 글자를 잃지 않음
  });

  it("키워드가 없으면 통째로", () => {
    expect(splitByKeywords("메모", [])).toEqual([{ text: "메모", hit: false }]);
    expect(splitByKeywords("", ["x"])).toEqual([]);
  });
});

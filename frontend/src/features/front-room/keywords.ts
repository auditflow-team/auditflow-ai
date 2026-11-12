// Action Item 확인 카드의 키워드 강조 (담당: 유수환, 2026-11-11 결정). 화면 표시만 — 판정·검색에 쓰지 않습니다.
// 키워드 = 확인할 범위 값(제품·Lot·변경번호) + 고른 증빙 유형의 이름·별칭 + 본문의 코드 모양(P-01, L-2507, CHG-2507)·연월(2025년 7월)
import { MOCK_EVIDENCE_TYPES } from "@/mocks/masterData.mock";

const CODE_LIKE = /\b(?:P|L|CHG)-\d+\b|\d{4}년\s?\d{1,2}월/gi;

export interface Part {
  text: string;
  hit: boolean;
}

export function keywordsFor(text: string, scopeValues: readonly string[], evidenceCodes: readonly string[]): string[] {
  const words = new Set<string>();
  for (const v of scopeValues) if (v.trim()) words.add(v.trim());
  for (const code of evidenceCodes) {
    const t = MOCK_EVIDENCE_TYPES.find((e) => e.code === code);
    if (!t) continue;
    words.add(t.label);
    for (const k of t.keywords) if (k.length > 2 && !k.endsWith("-")) words.add(k);
  }
  for (const m of text.matchAll(CODE_LIKE)) words.add(m[0]);
  return [...words];
}

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** 본문을 키워드(대소문자 무시)와 나머지로 나눔. 긴 키워드 먼저 맞춤 */
export function splitByKeywords(text: string, keywords: readonly string[]): Part[] {
  const ks = [...keywords].filter(Boolean).sort((a, b) => b.length - a.length);
  if (!ks.length || !text) return text ? [{ text, hit: false }] : [];
  const re = new RegExp(`(${ks.map(escape).join("|")})`, "gi");
  return text
    .split(re)
    .filter((s) => s !== "")
    .map((s) => ({ text: s, hit: ks.some((k) => k.toLowerCase() === s.toLowerCase()) }));
}

// Back Room 틀 → 패널 데이터 전달 (contracts §5-E, PROPOSED).
// 전달 방식은 세 명이 구현할 때 정하기로 함 — 현재는 React Context 초안.
import { createContext, useContext } from "react";
import type { BackRoomPanelContext } from "@/shared/contracts";

export const BackRoomContext = createContext<BackRoomPanelContext | null>(null);

/** 검색 패널(최윤지)·증빙 패널(신예림)에서 사용 */
export function useBackRoomContext(): BackRoomPanelContext {
  const ctx = useContext(BackRoomContext);
  if (!ctx) throw new Error("useBackRoomContext는 BackRoomFrame 안에서만 사용할 수 있습니다");
  return ctx;
}

"use client";

import { createContext, useContext } from "react";
import type {
  Campaign,
  CampaignDay,
  CampaignDayStatus,
  PlacementStatus,
} from "@/lib/types";

/**
 * What every panel in the workspace needs from the shell: the campaign, the
 * selected day with its unsaved edits applied, and one way to change it. The
 * shell owns campaign revision, drafts, save state and job identity, so a
 * panel can never invent a second copy of any of them.
 */

export type SaveState = "idle" | "editing" | "saving" | "saved" | "failed";

export type WorkspaceValue = {
  agentId: string;
  agentName: string;
  campaign: Campaign;
  /** The day with its unsaved draft applied, or undefined for an unknown id. */
  dayOf: (dayId: string) => CampaignDay | undefined;
  patch: (
    dayId: string,
    patch: Partial<CampaignDay>,
    options?: { immediate?: boolean },
  ) => void;
  saveNow: (dayId: string) => void;
  saveState: (dayId: string) => SaveState;
  saveError: (dayId: string) => string | null;
  dirty: (dayId: string) => boolean;
  replace: (campaign: Campaign) => void;
  announce: (message: string) => void;
  /**
   * One route, two records: no `placementId` sets the day's own status, one
   * sets that channel placement's manual post status.
   */
  setDayStatus: (
    dayId: string,
    status: CampaignDayStatus | PlacementStatus,
    placementId?: string,
  ) => void;
  selectDay: (dayId: string) => void;
  openDayNumber: (day: number) => void;
  busy: boolean;
};

export const CampaignContext = createContext<WorkspaceValue | null>(null);

export function useCampaign(): WorkspaceValue {
  const value = useContext(CampaignContext);
  if (!value) throw new Error("useCampaign must be used inside the campaign workspace");
  return value;
}

/** A lock is a path prefix; `creative` protects everything under it. */
export function isLocked(locked: string[], path: string): boolean {
  return locked.some(
    (entry) => entry === path || path.startsWith(`${entry}.`),
  );
}

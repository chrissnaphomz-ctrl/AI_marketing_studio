"use client";

import type { AgentPayload } from "@/lib/types";
import { SkillPlan } from "./skill/SkillPlan";

/** The profile's single marketing deliverable: a focused seven-day plan. */
export function AgentMarketing({
  agent,
  autoBuild,
  waiting,
}: {
  agent: AgentPayload;
  /** Bumped by the profile when the record is complete; the plan then starts itself. */
  autoBuild: number;
  /** Why the plan has not started, while the record is still being pulled. */
  waiting: string | null;
}) {
  return (
    <div id={`campaign-workspace-${agent.id}`} className="scroll-mt-[calc(var(--header-h)+8px)]">
      <SkillPlan agent={agent} autoBuild={autoBuild} waiting={waiting} />
    </div>
  );
}

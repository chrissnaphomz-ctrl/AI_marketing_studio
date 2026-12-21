"use client";

import type { AgentPayload } from "@/lib/types";
import { SkillPlan } from "./skill/SkillPlan";

/** The profile's single marketing deliverable: a focused seven-day plan. */
export function AgentMarketing({ agent }: { agent: AgentPayload }) {
  return (
    <div id="campaign-workspace" className="scroll-mt-[calc(var(--header-h)+8px)]">
      <SkillPlan agent={agent} />
    </div>
  );
}

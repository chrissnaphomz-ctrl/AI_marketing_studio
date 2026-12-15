import type { Metadata } from "next";
import { WorkspaceDashboard } from "@/components/workspace/WorkspaceDashboard";

export const metadata: Metadata = {
  title: "Workspace — AI Marketing Studio",
  description:
    "Brand, property and campaign studios for real-estate marketing, in one warm editorial workspace.",
};

export default function WorkspacePage() {
  return <WorkspaceDashboard />;
}

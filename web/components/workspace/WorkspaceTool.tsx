"use client";
import { AgentStudio } from "./AgentStudio";
import { BrandStudio } from "./BrandStudio";
import { PropertyStudio } from "./PropertyStudio";
import { ContentStudio } from "./ContentStudio";
import { WebsiteStudio } from "./WebsiteStudio";
import { DesignStudio } from "./DesignStudio";
import { PhotoWorkspace } from "./PhotoWorkspace";
import { VideoWorkspace } from "./VideoWorkspace";
import { CampaignStudio } from "./CampaignStudio";
import { CalendarStudio } from "./CalendarStudio";
import { InsightsStudio } from "./InsightsStudio";
import { AssetLibrary } from "./AssetLibrary";
import { SellerPresentation } from "./SellerPresentation";
import { DemoGuide } from "./DemoGuide";
import { WorkspaceStatus } from "./WorkspaceStatus";
export const WORKSPACE_TOOLS = ["agent","brand","properties","content","websites","design","photos","video","campaigns","calendar","insights","assets","presentation","tour"] as const;
export function WorkspaceTool({tool}:{tool:string}) {
 const tools:Record<string,React.ComponentType>={agent:AgentStudio,brand:BrandStudio,properties:PropertyStudio,content:ContentStudio,websites:WebsiteStudio,design:DesignStudio,photos:PhotoWorkspace,video:VideoWorkspace,campaigns:CampaignStudio,calendar:CalendarStudio,insights:InsightsStudio,assets:AssetLibrary,presentation:SellerPresentation,tour:DemoGuide};
 const Tool=tools[tool];return <WorkspaceStatus>{Tool?<Tool/>:<p>Choose a studio from the navigation.</p>}</WorkspaceStatus>;
}

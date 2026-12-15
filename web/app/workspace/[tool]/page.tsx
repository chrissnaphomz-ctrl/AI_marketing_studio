import { notFound } from "next/navigation";
import { WorkspaceTool } from "@/components/workspace/WorkspaceTool";
const TOOLS = ["agent","brand","properties","content","websites","design","photos","video","campaigns","calendar","insights","assets","presentation","tour"];
export default async function ToolPage({params}:{params:Promise<{tool:string}>}){const {tool}=await params;if(!TOOLS.includes(tool))notFound();return <WorkspaceTool tool={tool}/>;}

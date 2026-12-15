"use client";
import Link from "next/link";
import { useWorkspace } from "./WorkspaceProvider";
export function WorkspaceStatus({children}:{children:React.ReactNode}) {
 const {loading,error,refresh,mode}=useWorkspace();
 if(loading)return <div style={{padding:32,color:"var(--ws-muted)"}} role="status">Opening your {mode==="demo"?"demo ":""}workspace…</div>;
 if(error)return <div style={{padding:32}} role="alert"><h1 style={{fontSize:24,marginBottom:12}}>The workspace could not load.</h1><p style={{marginBottom:20}}>{error}</p><button onClick={()=>void refresh()} style={{padding:"10px 18px",border:"1px solid var(--ws-line)",borderRadius:8}}>Try again</button> <Link href="/profile">Open existing agent profile</Link></div>;
 return children;
}

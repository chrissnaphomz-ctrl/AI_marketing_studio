"use client";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { deleteRecord, getWorkspace, saveRecord } from "@/lib/workspace-api";
import type { WorkspaceCollection, WorkspaceMode, WorkspaceRecord, WorkspaceState } from "@/lib/workspace-types";
const EMPTY: WorkspaceState = {mode:"live",brandKits:[],activeBrandKitId:null,properties:[],campaigns:[],assets:[],events:[],agent:null};
type Context = {state:WorkspaceState;loading:boolean;error:string|null;mode:WorkspaceMode;refresh:()=>Promise<void>;save:<T extends WorkspaceRecord>(collection:WorkspaceCollection,record:T)=>Promise<T>;remove:(collection:WorkspaceCollection,id:string)=>Promise<void>;activePropertyId:string|null;setActivePropertyId:(id:string|null)=>void};
const WorkspaceContext=createContext<Context|null>(null);
export function WorkspaceProvider({children}:{children:React.ReactNode}) {
 const params=useSearchParams(); const mode:WorkspaceMode=params.get("mode")==="demo"?"demo":"live";
 const currentMode=useRef(mode); const sequence=useRef(0);
 const [state,setState]=useState<WorkspaceState>(EMPTY);const [loading,setLoading]=useState(true);const [error,setError]=useState<string|null>(null);const [activePropertyId,setActivePropertyId]=useState<string|null>(null);
 const refresh=useCallback(async()=>{const request=++sequence.current;try{const next=await getWorkspace(mode);if(currentMode.current!==mode||sequence.current!==request)return;setState(next);setError(null);setActivePropertyId(old=>next.properties.some(p=>p.id===old)?old:next.properties[0]?.id??null);}catch(e){if(currentMode.current===mode&&sequence.current===request)setError(e instanceof Error?e.message:String(e));}finally{if(currentMode.current===mode&&sequence.current===request)setLoading(false);}},[mode]);
 useEffect(()=>{currentMode.current=mode;const timer=setTimeout(()=>{setLoading(true);setState({...EMPTY,mode});void refresh();},0);return()=>{clearTimeout(timer);sequence.current+=1;};},[refresh,mode]);
 const save=useCallback(async<T extends WorkspaceRecord,>(collection:WorkspaceCollection,record:T)=>{const result=await saveRecord(mode,collection,record);await refresh();return result;},[mode,refresh]);
 const remove=useCallback(async(collection:WorkspaceCollection,id:string)=>{await deleteRecord(mode,collection,id);await refresh();},[mode,refresh]);
 return <WorkspaceContext.Provider value={{state,loading,error,mode,refresh,save,remove,activePropertyId,setActivePropertyId}}>{children}</WorkspaceContext.Provider>;
}
export function useWorkspace(){const context=useContext(WorkspaceContext);if(!context)throw new Error("WorkspaceProvider is required");return context;}

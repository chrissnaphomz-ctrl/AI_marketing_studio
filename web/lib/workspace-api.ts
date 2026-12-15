import { request } from "./api";
import type { WorkspaceCollection, WorkspaceMode, WorkspaceRecord, WorkspaceState } from "./workspace-types";

export function workspaceRequest<T>(path: string, mode: WorkspaceMode, options?: RequestInit): Promise<T> {
  const separator = path.includes("?") ? "&" : "?";
  return request<T>(`/api/workspace${path}${separator}mode=${mode}`, options);
}
export const getWorkspace = (mode: WorkspaceMode) => workspaceRequest<WorkspaceState>("/state", mode);
export const saveRecord = <T extends WorkspaceRecord>(mode: WorkspaceMode, collection: WorkspaceCollection, record: T) => workspaceRequest<T>(`/records/${collection}/${encodeURIComponent(record.id)}`, mode, {method: "PUT", body: JSON.stringify(record)});
export const patchRecord = <T extends WorkspaceRecord>(mode: WorkspaceMode, collection: WorkspaceCollection, id: string, patch: Partial<T>) => workspaceRequest<T>(`/records/${collection}/${encodeURIComponent(id)}`, mode, {method: "PATCH", body: JSON.stringify(patch)});
export const deleteRecord = (mode: WorkspaceMode, collection: WorkspaceCollection, id: string) => workspaceRequest<{ok:boolean}>(`/records/${collection}/${encodeURIComponent(id)}`, mode, {method: "DELETE"});

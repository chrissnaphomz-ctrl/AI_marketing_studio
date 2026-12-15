import { Suspense } from "react";
import "@/components/workspace/workspace.css";
import { WorkspaceProvider } from "@/components/workspace/WorkspaceProvider";
import { WorkspaceShell } from "@/components/workspace/WorkspaceShell";

/**
 * The workspace frame.
 *
 * `WorkspaceProvider` reads `?mode=demo` through `useSearchParams`, which
 * forces a client-side boundary during prerender, so it sits inside `<Suspense>`
 * with a matching boot shell rather than opting the whole segment out of
 * instant navigation.
 */
export default function WorkspaceLayout({ children }: LayoutProps<"/workspace">) {
  return (
    <Suspense
      fallback={
        <div className="ws-boot" role="status">
          Opening your workspace…
        </div>
      }
    >
      <WorkspaceProvider>
        <WorkspaceShell>{children}</WorkspaceShell>
      </WorkspaceProvider>
    </Suspense>
  );
}

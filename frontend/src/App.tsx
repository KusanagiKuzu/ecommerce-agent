import * as React from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { PendingApprovals } from "@/components/chat/ToolPermissions";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { operationsApi } from "@/api/operations";
import { AppShell } from "@/components/layout/AppShell";
import { Button } from "@/components/ui/button";
import { getStoredUser } from "@/api/client";
import { AssistantPage } from "@/pages/AssistantPage";
import { CompetitorsPage } from "@/pages/CompetitorsPage";
import { CopyPage } from "@/pages/CopyPage";
import { LoginPage } from "@/pages/LoginPage";
import { OverviewPage } from "@/pages/OverviewPage";
import { RagPage } from "@/pages/RagPage";
import { ResearchWorkbenchPage } from "@/pages/ResearchWorkbenchPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { UsersPage } from "@/pages/UsersPage";
import { WorkbenchPage } from "@/pages/WorkbenchPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});

const TaskCenterPage = React.lazy(() => import("@/pages/TaskCenterPage"));

function TaskCenterRoute() {
  const status = useQuery({
    queryKey: ["system-status"],
    queryFn: operationsApi.getStatus,
    refetchOnWindowFocus: true,
    refetchInterval: 60_000,
  });
  if (status.isError || !status.data?.ad_reports_enabled) {
    return (
      <AppShell title="经营任务中心" status={status.isError ? undefined : status.data}>
        <div className="space-y-3 py-8 text-center">
          <p role="status">{status.isError ? "暂时无法核对店铺权限。" : status.isPending
            ? "正在核对店铺权限…" : "尚未启用广告调查，或当前账号没有可查看的店铺。"}</p>
          {!status.isPending && <Button variant="outline" onClick={() => status.refetch()}>重新检查</Button>}
        </div>
      </AppShell>
    );
  }
  return (
    <React.Suspense fallback={<p role="status" className="p-6">正在加载经营任务…</p>}>
      <TaskCenterPage status={status.data} />
    </React.Suspense>
  );
}

function RequireAuth({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  const user = getStoredUser();
  if (!user) {
    const target = location.pathname + location.search;
    return <Navigate to={`/login?redirect=${encodeURIComponent(target)}`} replace />;
  }
  return <>{children}<PendingApprovals /></>;
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/tasks" element={<RequireAuth><TaskCenterRoute /></RequireAuth>} />
          <Route
            path="/"
            element={
              <RequireAuth>
                <WorkbenchPage />
              </RequireAuth>
            }
          />
          <Route
            path="/workbench"
            element={
              <RequireAuth>
                <WorkbenchPage />
              </RequireAuth>
            }
          />
          <Route
            path="/overview"
            element={
              <RequireAuth>
                <OverviewPage />
              </RequireAuth>
            }
          />
          <Route
            path="/competitors"
            element={
              <RequireAuth>
                <CompetitorsPage />
              </RequireAuth>
            }
          />
          <Route
            path="/research"
            element={
              <RequireAuth>
                <ResearchWorkbenchPage />
              </RequireAuth>
            }
          />
          <Route path="/market" element={<Navigate to="/research" replace />} />
          <Route path="/consumer" element={<Navigate to="/research" replace />} />
          <Route
            path="/copy"
            element={
              <RequireAuth>
                <CopyPage />
              </RequireAuth>
            }
          />
          <Route
            path="/assistant"
            element={
              <RequireAuth>
                <AssistantPage />
              </RequireAuth>
            }
          />
          <Route
            path="/rag"
            element={
              <RequireAuth>
                <RagPage />
              </RequireAuth>
            }
          />
          <Route
            path="/settings"
            element={
              <RequireAuth>
                <SettingsPage />
              </RequireAuth>
            }
          />
          <Route
            path="/users"
            element={
              <RequireAuth>
                <UsersPage />
              </RequireAuth>
            }
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}

export default App;

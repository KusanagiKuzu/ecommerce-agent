import * as React from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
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

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});

function RequireAuth({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  const user = getStoredUser();
  if (!user) {
    const target = location.pathname + location.search;
    return <Navigate to={`/login?redirect=${encodeURIComponent(target)}`} replace />;
  }
  return <>{children}</>;
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/"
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
            path="/market"
            element={
              <RequireAuth>
                <ResearchWorkbenchPage kind="market" />
              </RequireAuth>
            }
          />
          <Route
            path="/consumer"
            element={
              <RequireAuth>
                <ResearchWorkbenchPage kind="consumer" />
              </RequireAuth>
            }
          />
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
            path="/rag-bridge"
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

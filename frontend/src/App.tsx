import * as React from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { getStoredUser } from "@/api/client";
import { ComingSoonBridge } from "@/pages/ComingSoonBridge";
import { LoginPage } from "@/pages/LoginPage";
import { OverviewPage } from "@/pages/OverviewPage";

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
                <ComingSoonBridge
                  title="市场商品动态"
                  phase="Phase 3"
                  description="该模块将在 Phase 3 按 Square + Klaviyo 商用数据表结构迁移至 React + TanStack Table，当前可一键进入旧版工作台正常使用全部竞品监控功能。"
                  legacyHref="/legacy#product-dynamics"
                />
              </RequireAuth>
            }
          />
          <Route
            path="/market"
            element={
              <RequireAuth>
                <ComingSoonBridge
                  title="市场趋势与推广"
                  phase="Phase 4"
                  description="该模块将在 Phase 4 迁移至新版左右分栏选品工作台，当前可一键进入旧版工作台正常使用。"
                  legacyHref="/legacy#market"
                />
              </RequireAuth>
            }
          />
          <Route
            path="/consumer"
            element={
              <RequireAuth>
                <ComingSoonBridge
                  title="商品开发洞察"
                  phase="Phase 4"
                  description="该模块将在 Phase 4 迁移至新版洞察工作台，当前可一键进入旧版工作台正常使用。"
                  legacyHref="/legacy#consumer"
                />
              </RequireAuth>
            }
          />
          <Route
            path="/copy"
            element={
              <RequireAuth>
                <ComingSoonBridge
                  title="商品文案"
                  phase="Phase 4"
                  description="该模块将在 Phase 4 迁移至新版文案生成与质量诊断工作台，当前可一键进入旧版工作台正常使用。"
                  legacyHref="/legacy#copy"
                />
              </RequireAuth>
            }
          />
          <Route
            path="/assistant"
            element={
              <RequireAuth>
                <ComingSoonBridge
                  title="AI 助手"
                  phase="Phase 4"
                  description="该模块将在 Phase 4 按 Braintrust + Intercom 沉浸式对话流重构，当前可一键进入旧版工作台正常使用。"
                  legacyHref="/legacy#assistant"
                />
              </RequireAuth>
            }
          />
          <Route
            path="/rag-bridge"
            element={
              <RequireAuth>
                <ComingSoonBridge
                  title="业务知识库"
                  phase="Phase 4"
                  description="知识库模块将在 Phase 4 并入统一 SPA，当前可一键打开原知识库页面正常上传与检索。"
                  legacyHref="/rag"
                />
              </RequireAuth>
            }
          />
          <Route
            path="/settings"
            element={
              <RequireAuth>
                <ComingSoonBridge
                  title="MCP 对接"
                  phase="Phase 5"
                  description="MCP 连接配置与用户管理将在 Phase 5 迁移至新版设置页，当前可一键进入旧版工作台正常配置。"
                  legacyHref="/legacy#settings"
                />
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

"""Frontend source contracts after the Phase 4 React migration."""
from pathlib import Path
import unittest

FRONT = Path(__file__).resolve().parents[1] / "frontend"
SRC = FRONT / "src"


class StaticDesignSystemTests(unittest.TestCase):
    def check_file(self, path, *expected):
        content = (SRC / path).read_text(encoding="utf-8")
        for marker in expected:
            self.assertIn(marker, content, f"{path} missing {marker}")

    def test_spa_entrypoint(self):
        html = (FRONT / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="root"', html)
        self.assertIn('src="/src/main.tsx"', html)
        self.assertNotRegex(html, r"(?i)\son\w+\s*=")
        self.check_file("main.tsx", "createRoot", "<App")

    def test_theme_and_dark(self):
        self.check_file("index.css", "--surface:", "--canvas:", "--primary:", "--danger:", ".dark", "@theme")

    def test_routes_protected(self):
        routes = (SRC / "App.tsx").read_text(encoding="utf-8")
        for path in ("/", "/assistant", "/competitors", "/research", "/copy", "/settings", "/users", "/rag"):
            self.assertRegex(routes, f'path="{path}"' + r"\s+element=\{\s*<RequireAuth>")
        for legacy in ("/market", "/consumer"):
            self.assertRegex(routes, f'path="{legacy}"' + r'\s+element=\{<Navigate to="/research" replace />\s*\}')
        self.assertIn("getStoredUser()", routes)

    def test_theme_persistence(self):
        self.check_file("components/layout/AppShell.tsx", "app_theme", "dataset.theme", "localStorage.setItem")

    def test_typography_and_markdown(self):
        self.check_file("index.css", "font-variant-numeric: tabular-nums")
        self.check_file("components/chat/MarkdownContent.tsx", "break-words", "overflow-x-auto", "remarkGfm")

    def test_finance_dashboard(self):
        self.check_file("pages/OverviewPage.tsx", "financeQuery", "dailyPoints", "platformParam", "FinanceTrendChart")

    def test_mcp_settings(self):
        self.check_file("pages/SettingsPage.tsx", "stdio", "streamable_http", "sse", "cacheQuery", "command.trim()")

    def test_export_and_print(self):
        self.check_file("pages/OverviewPage.tsx", "exportFinanceCsv", "exportDailyReport")
        self.check_file("index.css", "@media print", ".no-print", "display: none !important")

    def test_password_visibility(self):
        self.check_file("pages/LoginPage.tsx", 'type={showPassword ? "text" : "password"}', "aria-label", "current-password")

    def test_shell(self):
        self.check_file("components/layout/AppShell.tsx", "<aside", "<nav", "mobileOpen", "sidebarCollapsed")

    def test_import_and_profit(self):
        self.check_file("pages/OverviewPage.tsx", "setImportFile", "importOpen", "保本 ROI", "亏本投放预警")

    def test_competitors_research_and_listing(self):
        self.check_file("pages/CompetitorsPage.tsx", "collectWatch", "pollProductSearch", "getHistory")
        self.check_file("pages/ResearchWorkbenchPage.tsx", "mcpTools", "mcpSelectedToolName")
        self.check_file("pages/CopyPage.tsx", "generateCopy")

    def test_knowledge_base(self):
        self.check_file("pages/RagPage.tsx", "uploadRagDocument", "searchRag", "chatRag", "listRagDocuments")

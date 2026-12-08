"""Visual and accessibility invariants against the current React theme."""
import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "frontend" / "src"


def _srgb_channel_to_linear(channel_255: int) -> float:
    channel = channel_255 / 255.0
    if channel <= 0.04045:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def _relative_luminance(hex_color: str) -> float:
    clean = hex_color.strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(ch * 2 for ch in clean)
    if len(clean) != 6:
        raise ValueError(f"Unsupported hex color: {hex_color}")
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    return (
        0.2126 * _srgb_channel_to_linear(r)
        + 0.7152 * _srgb_channel_to_linear(g)
        + 0.0722 * _srgb_channel_to_linear(b)
    )


def _wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _relative_luminance(fg_hex)
    l2 = _relative_luminance(bg_hex)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def _extract_hex_tokens(css_block: str) -> dict[str, str]:
    return dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\b", css_block))


class Phase3RegressionTests(unittest.TestCase):
    def test_theme_wcag_contrast_and_dark_coverage(self):
        css = (SRC / "index.css").read_text(encoding="utf-8")
        light, dark = css.split('[data-theme="dark"] {', 1)
        for block in (light, dark):
            colors = _extract_hex_tokens(block)
            for fg, bg in (("foreground", "surface"), ("foreground-secondary", "canvas"),
                           ("primary-foreground", "primary"), ("foreground", "surface-subtle")):
                self.assertGreaterEqual(_wcag_contrast_ratio(colors["--" + fg], colors["--" + bg]), 4.5)

    def test_visual_contracts_and_calculator_copy(self):
        page = (SRC / "pages/OverviewPage.tsx").read_text(encoding="utf-8")
        for marker in ("保本 ROI", "亏本投放预警", "breakeven", "tabular-nums"):
            self.assertIn(marker, page)

    def test_responsive_breakpoints_and_navigation(self):
        shell = (SRC / "components/layout/AppShell.tsx").read_text(encoding="utf-8")
        for token in ("mobileOpen", "lg:hidden", "lg:sticky", "sidebarCollapsed", "overflow-y-auto"):
            self.assertIn(token, shell)

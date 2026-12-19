#!/usr/bin/env python3
"""Real-browser end-to-end verification for 3BP (macOS / Linux / Windows)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tribody.server import TriBodyApp, make_handler  # noqa: E402


def _launch_browser(playwright):
    # On CI VMs Playwright's bundled chromium is installed; locally fall back to system Chrome if needed.
    try:
        return playwright.chromium.launch(headless=True)
    except Exception:
        return playwright.chromium.launch(channel="chrome", headless=True)


def _check_pwa_and_controls(page, base):
    for route in ("/manifest.webmanifest", "/icon-512.png", "/favicon.svg"):
        response = page.request.get(base + route)
        assert response.status == 200, route
        if route.endswith("webmanifest"):
            assert response.json()["display"] == "standalone"
        else:
            assert len(response.body()) > 50
    initial = page.locator("html").get_attribute("data-theme")
    page.keyboard.press("t")
    assert page.locator("html").get_attribute("data-theme") != initial
    page.keyboard.press("t")
    assert page.locator("html").get_attribute("data-theme") == initial
    assert page.locator("#demoToggle, #tab-setup, #lanDialog, #lanBtn").count() == 0
    assert page.locator('[data-tab]').count() == 3
    assert page.locator(".sky-label").count() == 3
    assert page.locator("#orbitMount .orbit-sync").inner_text().startswith(("快照时间 ", "Snapshot "))
    assert page.locator("#skyKey").evaluate("e => parseFloat(getComputedStyle(e).fontSize)") >= 13
    assert page.locator("#newTaskBtn, #newTaskDialog, #newTaskForm").count() == 0
    page.keyboard.press("n")
    assert page.locator("dialog[open]").count() == 0
    page.keyboard.press("d")
    page.keyboard.press("4")
    assert page.request.get(base + "/api/state").json()["is_demo"] is True
    assert page.locator("#tab-overview").is_visible()


def _check_relay(page):
    """Observe packet fills from the demo canvas, independent of frame rate."""
    try:
        page.evaluate("""() => {
            const proto = CanvasRenderingContext2D.prototype;
            if (!window.__relayOrigArc) window.__relayOrigArc = proto.arc;
            window.__relayColors = [];
            const orig = window.__relayOrigArc;
            proto.arc = function (x, y, r) {
                if (r === 6 && document.querySelector('#relayPreview')?.ariaPressed === 'true' &&
                    this.canvas?.matches('#orbitMount canvas') && typeof this.fillStyle === 'string') {
                    window.__relayColors.push(this.fillStyle.toLowerCase());
                }
                return orig.apply(this, arguments);
            };
        }""")
        page.locator("#relayPreview").click()
        page.wait_for_function("() => document.querySelector('#relayPreview')?.getAttribute('aria-pressed') === 'true'", timeout=5000)
        page.wait_for_function("() => document.querySelector('#relayPreview')?.getAttribute('aria-pressed') === 'false'", timeout=15000)
        colors = page.evaluate("() => window.__relayColors || []")
        dedup = [c for i, c in enumerate(colors) if i == 0 or c != colors[i - 1]]
        assert dedup == ["#5ed6b2", "#ffa45e", "#7ea4ff"], f"Unexpected relay colors: {dedup}"
    finally:
        page.evaluate("""() => {
            if (window.__relayOrigArc) {
                CanvasRenderingContext2D.prototype.arc = window.__relayOrigArc;
                delete window.__relayOrigArc;
                delete window.__relayColors;
            }
        }""")


def _check_antigravity(page, base):
    """Drive the actual UI against synthetic responses, never starting a local collector."""
    snapshot = page.request.get(base + "/api/state?demo=0").json()
    ag = {"enabled": False, "roles": {"hub": "gemini", "advisor": "claude"}}
    snapshot.update(antigravity=ag, can_configure_antigravity=True)
    nodes = {n["id"]: n for n in snapshot["orbit"]["nodes"]}
    changes = []

    def toggle(route):
        req = route.request
        changes.append((req.method, req.headers.get("x-tribody-local"), req.post_data_json))
        ag.update(enabled=req.post_data_json["enabled"], quota_status="ok", activity_status="ok")
        nodes["hub"].update(activity="idle", source="agy_usage", pool="gemini", window="7d", remaining_pct=23)
        nodes["advisor"].update(activity="running", source="agy_usage", pool="claude_gpt", window="5h",
                                remaining_pct=0, active=True, concurrent=1)
        route.fulfill(json={"ok": True})

    page.route("**/api/state*", lambda route: route.fulfill(json=snapshot))
    page.route("**/api/antigravity", toggle)
    page.goto(base + "/?lang=zh")
    page.click("#agyToggle")
    page.wait_for_selector('#agyToggle[aria-pressed="true"]')
    assert "Claude/GPT 共享" in page.locator("#quotaGrid").inner_text()
    assert "空闲" in page.locator("#quotaGrid").inner_text()
    assert "运行中" in page.locator("#quotaGrid").inner_text()
    assert page.locator("#orbitMount .orbit-legend, #orbitMount .star-dot, #quotaGrid .role-orb").count() == 0
    assert page.locator("#orbitMount .orbit-nodes").count() == 0
    assert page.locator("#quotaGrid .period").count() == 6
    exec_card = page.locator('#quotaGrid .quota-card[data-focus-star="executor"]')
    exec_card.hover()
    page.wait_for_selector('#orbitMount[data-focus="executor"]')
    exec_card.click()
    assert page.locator(".orbit-card").is_visible()
    page.click(".orbit-close")
    page.mouse.move(0, 0)
    page.wait_for_selector('#orbitMount[data-focus=""]')
    assert page.locator('#quotaForm option:disabled').count() == 2
    assert page.locator("#quotaGrid .period b").all_text_contents() == ["—", "23%", "—", "—", "0%", "—"]
    assert page.locator("[data-edit-quota]").count() == 1
    page.click('[data-set-lang="en"]')
    page.wait_for_selector("#agyStatus:has-text('Quotas synced')")
    ag.update(quota_status="missing_cli", activity_status="partial", unattributed=1)
    for key in ag["roles"]:
        nodes[key].update(remaining_pct=None, activity="unknown", active=False, concurrent=0)
    page.click("#refreshBtn")
    page.wait_for_selector("#agyStatus:has-text('PATH')")
    assert "Unidentified model" in page.locator("#agyStatus").inner_text()
    assert page.locator('#quotaGrid [data-activity="unknown"]').count() == 3
    assert page.locator("#quotaGrid .period b").all_text_contents() == ["—"] * 6
    page.click("#agyToggle")
    page.wait_for_selector('#agyToggle[aria-pressed="false"]')
    assert changes == [("POST", "1", {"enabled": enabled}) for enabled in (True, False)]
    snapshot["can_configure_antigravity"] = False
    page.click("#refreshBtn")
    page.wait_for_selector("#agyToggle", state="hidden")
    assert page.locator("#agySync").is_visible()


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright is required: pip install playwright && playwright install chromium", file=sys.stderr)
        return 2

    errors: list[str] = []
    checks: dict[str, bool] = {}
    browsers = {}

    with tempfile.TemporaryDirectory(prefix="tribody-browser-") as tmp:
        app = TriBodyApp(Path(tmp), demo_mode=True, listen_host="0.0.0.0", listen_port=8765, read_only_lan=True)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as p:
                for channel in (["chromium", "msedge"] if sys.platform == "win32" else ["chromium"]):
                    checks = {}
                    before = len(errors)
                    app.demo_mode = True
                    try:
                        browser = p.chromium.launch(channel="msedge", headless=True) if channel == "msedge" else _launch_browser(p)
                    except Exception as exc:
                        missing_edge = any(message in str(exc).lower() for message in (
                            "executable doesn't exist", "chromium distribution 'msedge' is not found"))
                        if channel == "msedge" and missing_edge:
                            browsers[channel] = {"status": "skipped", "reason": "Microsoft Edge is not installed"}
                        else:
                            errors.append(f"{channel} launch failed: {exc}")
                            browsers[channel] = {"status": "failed"}
                        continue
                    try:
                        # 1. Desktop viewport (1440x960)
                        ctx = browser.new_context(viewport={"width": 1440, "height": 960})
                        page = ctx.new_page()
                        page.on("pageerror", lambda e: errors.append(f"desktop pageerror: {e}"))
                        page.on("console", lambda m: errors.append(f"desktop console.{m.type}: {m.text}") if m.type == "error" else None)

                        page.goto(f"{base}/", wait_until="networkidle")
                        page.wait_for_timeout(900)
                        assert page.title().startswith("3BP")
                        assert page.locator(".wordmark-latin").inner_text() == "3BP"
                        assert page.request.get(f"{base}/manifest.webmanifest").json()["short_name"] == "3BP"
                        assert "夜观台" in page.locator(".wordmark").inner_text(), "Default UI should be Simplified Chinese"

                        # Verify 3 quota rings + non-blank 3D canvas
                        rings = page.locator("#quotaGrid .quota-card").count()
                        assert rings == 3, f"Expected 3 quota cards, got {rings}"
                        non_blank = page.evaluate("""() => {
                            const c = document.querySelector('#orbitMount canvas');
                            if (!c || !c.width || !c.height) return false;
                            const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
                            for (let i = 3; i < d.length; i += 64) { if (d[i] > 0) return true; }
                            return false;
                        }""")
                        assert non_blank, "3D orbit canvas rendered blank"
                        relay = page.locator("#relayPreview")
                        relay.click()
                        assert relay.get_attribute("aria-pressed") == "true"
                        relay.click()
                        assert relay.get_attribute("aria-pressed") == "false"
                        _check_relay(page)
                        checks["relay_preview_toggle_and_colors"] = True
                        checks["desktop_cockpit_and_3d_canvas"] = True
                        _check_pwa_and_controls(page, base)
                        checks["pwa_theme_and_local_navigation"] = True
                        assert not page.locator("#agySync").is_visible()
                        ag_page = ctx.new_page()
                        ag_page.on("pageerror", lambda e: errors.append(f"antigravity pageerror: {e}"))
                        _check_antigravity(ag_page, base)
                        ag_page.close()
                        checks["local_antigravity_switch_and_status"] = True

                        # Verify zero-permission Menu-Bar Dropdown (click + shortcut M)
                        page.click("#menuBarBtn")
                        page.wait_for_timeout(200)
                        assert page.locator("#menuBarPopover").is_visible()
                        assert page.locator("#popoverRings .popover-ring-item").count() == 3
                        assert page.locator("#popoverTasks .popover-task-row").count() >= 1
                        checks["menubar_dropdown_popover"] = True

                        # Close popover, test Command Palette, Usage tab & Bilingual switch
                        page.keyboard.press("Escape")
                        page.wait_for_timeout(150)
                        assert not page.locator("#menuBarPopover").is_visible()

                        for shortcut in ("Control+k", "Meta+k"):
                            page.keyboard.press(shortcut)
                            assert page.locator("#cmdDialog").is_visible(), shortcut
                            assert page.locator("#cmdQuery").evaluate("(el) => el === document.activeElement")
                            page.fill("#cmdQuery", "> New Task")
                            assert "New Task (N)" not in page.locator("#cmdDialog").inner_text()
                            page.keyboard.press(shortcut)
                            assert not page.locator("#cmdDialog").is_visible(), shortcut
                        expected_shortcut = page.evaluate("() => /Mac|iPhone|iPad|iPod/i.test(navigator.userAgentData?.platform || navigator.platform) ? '⌘K' : 'Ctrl+K'")
                        assert page.locator("#cmdBtn").inner_text() == expected_shortcut
                        checks["command_palette_shortcuts"] = True

                        # Exercise both label branches even on a single OS runner.
                        for platform, label in (("Win32", "Ctrl+K"), ("MacIntel", "⌘K")):
                            platform_ctx = browser.new_context()
                            platform_ctx.add_init_script(
                                "Object.defineProperty(navigator, 'platform', {value: " + json.dumps(platform) + "});"
                                "Object.defineProperty(navigator, 'userAgentData', {value: undefined});"
                            )
                            platform_page = platform_ctx.new_page()
                            platform_page.goto(base, wait_until="networkidle")
                            assert platform_page.locator("#cmdBtn").inner_text() == label
                            platform_page.click('[data-set-lang="en"]')
                            assert platform_page.locator("#cmdBtn").inner_text() == label
                            assert platform_page.locator('#helpDialog [data-i18n="btnCmd"]').inner_text() == label
                            platform_ctx.close()
                        checks["windows_and_mac_shortcut_labels"] = True

                        page.click('[data-set-lang="en"]')
                        page.wait_for_timeout(250)
                        assert "Night Observatory" in page.locator(".wordmark").inner_text()
                        checks["bilingual_en_switch"] = True

                        page.click('[data-tab="usage"]')
                        page.wait_for_timeout(350)
                        assert page.locator("#donutWrap svg").count() == 1
                        assert page.locator("#barsWrap svg").count() == 1
                        page.locator('[data-day="1"]').click()
                        page.keyboard.press("ArrowRight")
                        assert page.locator('[data-day="2"]').get_attribute("aria-pressed") == "true"
                        checks["usage_charts"] = True

                        page.click('[data-tab="strategy"]')
                        assert page.locator(".threshold-item input[type=range]").count() == 5
                        assert page.locator(".contract-preview, #copyStrategyJsonBtn").count() == 0
                        page.click('[data-preset="quota_conservation"]')
                        for primary in page.locator("[data-matrix-primary]").all():
                            key = primary.get_attribute("data-matrix-primary")
                            reviewer = page.locator(f'[data-matrix-reviewer="{key}"]')
                            if key == "visual_aesthetic_design":
                                assert (primary.input_value(), reviewer.input_value()) == ("hub", "advisor")
                            else:
                                assert {primary.input_value(), reviewer.input_value()} == {"hub", "executor"}
                        page.locator("[data-review-key]").press("Home")
                        with page.expect_response(lambda response: "/api/state?" in response.url) as refresh:
                            page.click("#refreshBtn")
                        refresh.value.finished()
                        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
                        assert page.locator("[data-review-key]").input_value() == "1"
                        assert page.locator("[data-preset][aria-pressed=true]").count() == 0
                        checks["strategy_draft_controls"] = True

                        # 2. Standalone /orbit & /widget pages
                        orbit_page = ctx.new_page()
                        orbit_page.on("pageerror", lambda e: errors.append(f"orbit pageerror: {e}"))
                        orbit_page.goto(f"{base}/orbit?lang=en", wait_until="networkidle")
                        orbit_page.wait_for_timeout(800)
                        assert orbit_page.locator("#sideQuotas .quota-card").count() == 3
                        assert orbit_page.locator("#orbitFull .orbit-nodes button").count() == 3
                        assert orbit_page.evaluate("""() => {
                          const doc = document.documentElement;
                          return doc.scrollHeight === innerHeight && doc.scrollWidth === innerWidth;
                        }""")
                        checks["standalone_orbit_hud"] = True

                        # Exercise different close-pass phases without depending on browser frame rate.
                        bounded = orbit_page.evaluate("""() => {
                          const engine = window.TriBodyPhysics.createEngine();
                          for (const delay of [25, 80, 135, 250]) {
                            engine.setRegime('chaos');
                            for (let i = 0; i < delay; i++) engine.step(0.02);
                            engine.setRegime('stable');
                            for (let i = 0; i < 1000; i++) {
                              engine.step(0.02);
                              if (i < 70) continue;
                              for (const body of Object.values(engine.bodies)) {
                                if (!(Math.hypot(...body.pos) < 1.6)) return false;
                              }
                              if (!(engine.getMetrics().minDistance > 0.9)) return false;
                            }
                          }
                          return true;
                        }""")
                        assert bounded, "Figure-eight capture drifted away from the reference orbit"
                        checks["figure_eight_capture"] = True

                        widget_page = ctx.new_page()
                        widget_page.on("pageerror", lambda e: errors.append(f"widget pageerror: {e}"))
                        widget_page.goto(f"{base}/widget", wait_until="networkidle")
                        widget_page.wait_for_timeout(500)
                        assert widget_page.title().startswith("3BP")
                        assert widget_page.locator("#widgetRings .popover-ring-item").count() == 3
                        checks["standalone_widget_hud"] = True

                        # 3. Narrow iPad / mobile viewport (390x844)
                        mobile_ctx = browser.new_context(viewport={"width": 390, "height": 844})
                        m_page = mobile_ctx.new_page()
                        m_page.on("pageerror", lambda e: errors.append(f"mobile pageerror: {e}"))
                        m_page.goto(f"{base}/orbit?lang=en", wait_until="networkidle")
                        m_page.wait_for_timeout(600)
                        assert m_page.locator(".wordmark-latin").is_visible()
                        assert m_page.title().startswith("3BP")
                        assert m_page.locator("#orbitFull canvas").is_visible()
                        checks["narrow_viewport_orbit"] = True

                        # 4. Verify independent single-planet active pulse WITHOUT any active links
                        pulse_page = ctx.new_page()
                        pulse_page.on("pageerror", lambda e: errors.append(f"pulse pageerror: {e}"))
                        pulse_page.route("**/api/state*", lambda route: route.fulfill(
                            status=200,
                            content_type="application/json",
                            body=json.dumps({
                                "is_demo": False,
                                "server_time": "2026-12-09T00:00:00Z",
                                "routing": {"summary_zh": "测试单星脉冲", "summary_en": "Single-node pulse test"},
                                "orbit": {
                                    "is_demo": False,
                                    "server_time": "2026-12-09T00:00:00Z",
                                    "nodes": [
                                        {"id": "hub", "name": "Hub", "provider": "Gemini", "color": "#3B82F6", "accent": "#7C3AED", "radius": 0.59, "active": False, "concurrent": 0, "satellites": [], "pressure": "normal", "remaining_pct": 80},
                                        {"id": "executor", "name": "Executor", "provider": "Codex", "color": "#10A37F", "accent": "#34D399", "radius": 0.31, "active": True, "concurrent": 1, "satellites": [{"id": "S-1", "label": "Solo work"}], "pressure": "normal", "remaining_pct": 65},
                                        {"id": "advisor", "name": "Advisor", "provider": "Claude", "color": "#D97757", "accent": "#FFB547", "radius": 0.34, "active": False, "concurrent": 0, "satellites": [], "pressure": "normal", "remaining_pct": 55},
                                    ],
                                    "links": [],
                                    "events": [],
                                },
                            }),
                        ))
                        pulse_page.goto(f"{base}/orbit", wait_until="networkidle")
                        pulse_page.wait_for_timeout(400)
                        assert pulse_page.locator("#orbitFull").get_attribute("data-active-pulses") == "executor"
                        snap1 = pulse_page.locator("#orbitFull canvas").screenshot()
                        pulse_page.wait_for_timeout(650)
                        snap2 = pulse_page.locator("#orbitFull canvas").screenshot()
                        assert snap1 != snap2, "Active planet without links must animate visible pulse frames"
                        checks["independent_single_planet_pulse_without_links"] = True
                    except Exception as exc:
                        errors.append(f"{channel}: {type(exc).__name__}: {exc}")
                    finally:
                        browser.close()
                        browsers[channel] = {"status": "failed" if len(errors) > before else "passed", "checks": dict(checks)}
        finally:
            server.shutdown()
            server.server_close()

    report = {
        "ok": len(errors) == 0,
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "checks": checks,
        "browsers": browsers,
        "errors": errors,
    }
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

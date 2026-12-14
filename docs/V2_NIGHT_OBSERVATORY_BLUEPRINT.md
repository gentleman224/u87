# TriBody v2 — Creative Critique & Visual Direction Blueprint
Author: opus-director (Claude Opus 5.5 High) · Status: Locked Phase 1/2 spec (implemented in HTML/SVG/i18n/JS; CSS & widget.html pending in draft)

---

## Part A — v1 critique (candid)

Evidence: live v1 captures and verifier baseline frames.

### A1. The centerpiece is overcrowded
1. **Wrong scale.** The stars are ~140px fuzzy "marbles" in a sky about 1000px wide. During close passes (orbit_2, cockpit_light) blue, orange and green melt into one white-hot blob. Nothing reads as vast, and with no empty space there is no tension. The beauty of three-body motion is *small bright points drawing long calligraphy across a lot of emptiness*. v1 inverts that.
2. **Atom iconography.** Every star wears tilted satellite ellipses, so they look like Bohr atoms or Saturn clip-art, not stars.
3. **Ten things on screen at once:** wireframe spacetime well, satellite rings, plasma bridges, dashed drop-lines, route chips ("Dispatch/Consult"), boxed node labels, era pill, DEMO badge, hint text, two toolbars, plus header and footer captions. They all compete and none of them wins. Chips collide with labels in almost every frame.
4. **Wireframe gravity well** looks like 2010-era sci-fi. It gets clipped by the frame bottom and drags the eye down and away from the bodies.
5. **Trails** break into beads on fast arcs (verifier t1–t3). They are short (TRAIL_MAX 140), so the history of the chaos, which is the whole story, disappears.
6. **Light theme**: pastel bronze, teal and blue spheres on parchment. A night sky printed on paper just looks washed out.

### A2. The page is a generic SaaS dashboard wrapped around a box
7. **Four chrome bands before the content:** a topbar with 11 controls, a nav plus routing-sentence strip, a hero kicker/h1/tagline, and an orbit card header. The quota strip is cut off at 1440×960. On mobile the topbar takes 4 rows and the sky starts at about y=620.
8. **Marketing copy inside a tool.** "Gravitational orchestration across three intelligences." and "Chaos · Division · Mutual Review · Quota" do nothing for an operator.
9. **Demo shown 4 times at once** (pill, toggle, orbit timestamp, badge). Honest, but noisy. One clear tag is enough.
10. **The centerpiece is caged** in a bordered card with a header ("THREE-BODY OBSERVATORY", repeated) and a filler footer ("Tidal Stream & Handoff Log" / "Mass, corona… mirror live telemetry").
11. **Box-in-box everywhere.** Panels hold cards that hold chips that hold option-cards. Every surface has a border, so nothing has priority. Decisions (the only thing that needs a human) look exactly like a feed item.
12. **Quota cards** repeat a ring, 4-stat grid, "Healthy" badge and "7d window / Set manually" three times. They are visually cut off from the stars they describe.
13. **Default type stack** (Space Grotesk + Inter + JetBrains Mono) and letter-spaced mono caps on every label. Off-the-shelf look, no personality.
14. **Strategy tab:** a wall of selects plus default-blue range sliders that ignore role color. A raw JSON textarea gets the same weight as the controls. Four preset cards look identical.
15. **Standalone /orbit**: 15px of vertical scroll, a half-empty right rail, and the canvas boxed in again.

---

## Part B — v2 direction: "夜观 · Night Observatory"

> The sky is the interface. The rest of the page is the observer's notebook.
> **Color is mass.** Only the three bodies carry hue. All chrome is ink.

### B1. Centerpiece: the three-body sky (spec for orbit.js / physics.js)
| Element | v1 | v2 |
|---|---|---|
| Stars | 140px fuzzy spheres | **Core 4–9px CSS**, near-white (hue < 15% chroma), tight bloom about 3× core plus one wide faint halo (about 14× core, cached sprite). Hue lives **in the halo and trail**, never in the core. Mass → core radius on a gentle sqrt scale. |
| Scale | stars fill frame | Orbital extent about 60–70% of sky height. Emptiness is a design element. |
| Trails | 140 pts, beaded | **Long calligraphy**: about 600–900 pts (or time-based, about 3 orbital periods). Continuous smooth polyline, width 1.6→0.3px, alpha 0.9→0, additive (`lighter`). **Brightness and width scale with speed**, so close encounters flare. That flare is the gravitational tension. Batch into about 8–10 alpha bands per trail to save strokes. |
| Gravity | wireframe well + plasma bridges | **Barycenter**: a tiny 7px hairline ⊕ at the center of mass, the invisible point all three dance around. **Tension filaments**: one neutral hairline per pair with alpha ∝ force (1/r²), invisible when the bodies are far apart and glowing during close passes. The well defaults OFF; when toggled ON, use faint dotted equipotential contours instead of a mesh. |
| Agent work | route chips + plasma bridges | **Photons**: a dispatch/consult/receipt is a single bright particle in the *source* color travelling a gentle arc for about 1.2s. On arrival it makes a soft ring ripple on the target. No text chips on canvas; the text goes to the event log. |
| Sessions | satellite ellipses | 1–3 tiny moons (1.5px dots) on an *invisible* orbit, each with a short 12-pt trail. No drawn rings. |
| Active state | — | Corona "breathes": halo scale 0.9↔1.1 at about 0.6Hz plus slight luminance lift. Keeps `data-active-pulses` and visible frame change within 650ms (E2E). |
| Depth | flat | Depth cueing: far bodies (camera z) get dimmer and slightly smaller, trail segments depth-faded. Very slow auto-drift of the camera azimuth (about 1 rev / 6 min) for parallax. Stops on user drag and resumes after 8s idle. |
| Close encounter | eclipse/overlap | **Time dilation**: as min pair distance falls below a threshold, ease sim speed to about 0.35× and back over about 1s, so the slingshot is *felt*. Draw order by z, with a faint lensing ring only on the nearer star. |
| Starfield | dots + nebula | 3 parallax layers, mostly 0.5–1px at low contrast, a few with faint warm/cool tint. One extremely faint diagonal dust band rendered once offscreen. No saturated nebula blobs. Subtle vignette. |
| Reduced motion | pause | Sim at 0.25×, no auto-drift, no time-dilation easing. |

**Body palette (canvas + CSS tokens must match):**
| Body | core | halo/trail | CSS token |
|---|---|---|---|
| Hub · Gemini | `#EEF3FF` | `#7EA4FF` (B-class blue) | `--body-hub` |
| Executor · Codex | `#ECFFF8` | `#5ED6B2` (aurora jade, desaturated) | `--body-executor` |
| Advisor · Claude | `#FFF4E8` | `#FFA45E` (K-class amber) | `--body-advisor` |
| Danger (only other hue) | — | `#FF6B5E` | `--signal` |

Keep the `STELLAR_COLOR_UPGRADE` mapping, pointed at these values.

**The sky is always night.** In the light theme the canvas stays dark. It becomes an *aperture* (rounded 18px window with inset margins) set into the paper notebook. That contrast is the light-theme signature.

### B2. Atmosphere & light
- Background ink `#05070B` (dark), sky gradient: horizon lift `#0A0F1A` at bottom → `#04060A` at zenith, plus vignette. No purple. No blue tint in the chrome.
- The sky bleeds into the page: no frame. A 120px bottom fade into `--bg`, so the notebook sits "below the horizon".
- Light theme paper `#F2EEE6`, ink `#14171C`.

### B3. Layout: CUT vs ELEVATE
**CUT:** hero kicker, h1 and tagline · orbit card frame, header and footer captions · nav-strip as a separate band · wireframe well (default) · satellite ellipses · route chips · drop-lines (hover-only at most) · "Healthy" badges (show state only when not healthy) · duplicate Demo indicators · box-in-box panels · default blue accent on controls · inline styles in orbit.html.

**ELEVATE:**
1. **Single 56px topbar** over the sky (transparent, hairline bottom on scroll):
   `[mark] 三体 TriBody · sub` · `[statusPill][demoToggle]` grouped as one "Live / Demo" segment · **centered tabs** (text-only segmented control, moved into the topbar; `data-tab` buttons unchanged) · right: `menuBarBtn` (3 mini dots) · `cmdBtn` (text stays exactly Ctrl+K/⌘K) · icon buttons `lanBtn`, `refreshBtn`, `themeBtn` · `中/EN` · primary **+ New Task** (ink-white).
   The "3D Orbit ↗" link moves into the sky as a ⤢ icon (top-right).
2. **Sky** (`#orbitMount`), full-bleed, `height: clamp(520px, 64vh, 780px)`. Overlays sit on a 24px safe inset:
   - top-left: era readout as plain text (`Chaotic era · 0.80 AU · λ 0.97`, mono numerals, no pill).
   - top-right: one honest `DEMO · synthetic` tag (amber hairline) plus ⤢ fullscreen.
   - bottom-left: regime segmented control (Chaos / Figure-8 / Syzygy).
   - bottom-right: tools as small icon buttons with tooltips.
   - hint: shown only on first visit or idle hover, fading out.
   - routing summary: one quiet line just under the horizon (or bottom-center of sky), `routingTier` as a tiny tag.
3. **Horizon telemetry strip** (`#quotaGrid`): three columns divided by hairlines, *not* boxes. Each `.quota-card` holds: color dot + name + provider, a thin 2px ring (big serif numeral inside), and burn / ETA / reset in tabular mono. Hovering a column highlights that body in the sky (`highlightStar`) and dims the others. The data and the body become one object.
4. **Decisions first.** If any are pending, show a single elevated callout under the strip: amber left rule, question, options as quiet buttons. If none, it collapses to nothing.
5. **Notebook grid** 8/4: tasks as *rows* (dot · title · mono meta · 1px progress hairline in role color), hover-lift only. The right column holds dispatch feed and gate ledger, stacked and separated by typography and spacing, without boxes.
6. **Strategy:** presets as 4 options, each with a tiny *three-dot glyph* (dot sizes show the division weighting). Sliders tinted by the role they govern (custom track/thumb). Policy JSON collapsed in a `<details>` "Codex scheduler contract".
7. **/orbit standalone:** a 100vh full-bleed sky, zero scroll. `#sideQuotas` becomes a slim transparent right rail of three readouts (bottom sheet on ≤760px). All inline styles move to CSS.
8. **Mobile (≤760px):** topbar = mark + status + ⌘K + New Task. Tabs go to a bottom-safe scrollable row. The sky comes first at 58vh. Secondary actions remain reachable via the palette.

### B4. Typography & brand
- **UI sans: Geist** (fallbacks: PingFang SC, Noto Sans SC, system).
- **Telemetry: Geist Mono**, always `tabular-nums`.
- **Display: Instrument Serif**, used rarely: the wordmark Latin "TriBody", quota numerals, dialog titles, empty states. Italic for poetic moments only.
- **Wordmark 三体:** Noto Serif SC 600, loaded via the Google Fonts `&text=三体` subset (a few KB).
- Labels in sentence case, sans 12.5–13px medium, ink-2. **Letter-spaced mono caps are banned** except the DEMO tag.
- Scale: 12 / 13 / 14 / 16 / 20 / 28 / 40. Weights 400/500/600 only.
- **Mark (favicon.svg):** a single hairline **figure-8 lemniscate** (the Chenciner–Montgomery choreography) carrying three dots of different sizes in the three body hues. It is the only stable three-body solution, which makes it a quiet, apt symbol for "chaos made cooperative".

### B5. Interaction & motion feel
- UI transitions 160–220ms `cubic-bezier(.2,.7,.2,1)`, no bounce, no scale-pop. The sky is the only thing in perpetual motion.
- Focus states: a 1px ink ring at 2px offset. Never a glow.
- Star hover: the other bodies dim to 35%, its trail goes to full alpha, and the leader label expands (role · sessions · activity).
- Node labels (`.orbit-nodes button`): **no box**. Transparent, a 18px hairline leader at a fixed 45° (flips near edges, drawn on canvas), text-shadow for legibility, and no backdrop-filter (guardrail). Content: `Name · Provider` / `%`.
- Every number change (quota %, task progress) crossfades. Nothing jumps.

---

## Part C — Contracts & guardrails

### C1. Must-keep (verify_browser.py / unit tests)
- `.wordmark` contains "三体" (zh) and "Three-Body Agent Cockpit" (en). The sub must stay inside `.wordmark`.
- `#cmdBtn` innerText is **exactly** `Ctrl+K` / `⌘K` (no icon glyph text). `#helpDialog [data-i18n=btnCmd]` stays.
- `#refreshBtn`, `#lanBtn`, `#demoToggle`, `#agyToggle`, `[data-set-lang=en]`, `[data-tab=usage]`, `#menuBarBtn` stay **visible and clickable at 1440px**. Icon-only is fine.
- `#statusPill[data-mode]`, `#quotaGrid .quota-card` ×3 with `.ring-center`, `[data-edit-quota]`, `#agySync/#agyStatus`, `#popoverRings .popover-ring-item`, `#popoverTasks .popover-task-row`, `#donutWrap svg`, `#barsWrap svg`, `#sideQuotas .quota-card` ×3, `#widgetRings .popover-ring-item`, `#orbitFull canvas` visible at 390px, `#orbitFull[data-active-pulses]`.
- `.orbit-nodes` innerText includes activity text ("运行中").
- Canvas 2D on `#orbitMount canvas` and `#orbitFull canvas`. `IntersectionObserver`, `targetFrameMs`, `measureNodeSizes` stay in orbit.js. No `clip('evenodd')`. `.orbit-nodes button {` block has no `backdrop-filter`. `visibilitychange` + `document.hidden` stay in cockpit.js, orbit.html and widget.js.

### C2. Orbit overlay DOM contract
Keep the existing class names: `.orbit-stage`, `.orbit-nodes`, `.orbit-toolbar`, `.orbit-regime-group`, `.orbit-tools`, `.orbit-hint`, `.orbit-card`, `.orbit-demo-badge`, `.orbit-era-pill/.orbit-era-text/.orbit-era-metric`, `.orbit-sync`.
New / updated:
- `.orbit-expand` (⤢ link to `/orbit`, cockpit only — omitted when `standalone: true`)
- node button inner `<i class="star-dot">` + `<strong>` + `<em class="star-pct">` + `<small>` (keep), with `data-side="left|right"` and `data-dim="true|false"`
- `.orbit-route-labels` and `.orbit-events` dropped
- tools buttons have `data-icon` + `aria-label` + `title` + inner `<span>` text label, plus `aria-pressed` on `well` and `pause`, so CSS `::before` renders icon glyphs (well `◌`, perturb `✦`, reset `⟲`, in `+`, out `−`, pause `❙❙`/`▶` via `aria-pressed`).

### C3. Quota card / task row markup (cockpit.js)
Keep `.quota-card > .quota-head .quota-name`, `.quota-ring-layout .ring-box .ring-center`, `.quota-stats`, `.quota-foot`. Drop the "Healthy" badge when pressure is normal. Add `data-pressure` on `.quota-card`. Task rows: keep `.task-row` and drop `.task-pipeline` to a single hairline (`.task-charge-strip` is enough).

### C4. Phase-2 Locked Refinements (Opus + Gemini Alignment)
1. **Flare ceiling**: Speed flare never blows cores out (`alpha ≤ 0.55`, `width ≤ 2.4px`; cores stay `4–9px` CSS at zoom 1).
2. **Barycenter `⊕` & tension filaments**: `⊕` has 7px arms, 1px stroke, ~18% ink alpha, zero glow, never animates. Filaments are neutral warm-white (`rgba(232,228,220,α)`), `0.75px`, max `0.28` alpha.
3. **Always-night sky**: Canvas always renders `#04060A → #0A0F1A` night palette even when `data-theme="light"`. CSS frames it as a rounded aperture (`18px` radius + inset margin) in light theme, and applies a `120px` bottom horizon fade via `::after` (`pointer-events: none`) in dark theme.
4. **Dotted equipotentials**: `data-action="well"` defaults `false` (OFF) and renders stippled Roche equipotential contours when toggled ON.
5. **Canvas leader lines**: 18px 45° hairline leader + anchor dot drawn directly on Canvas into transparent `.orbit-nodes button`.

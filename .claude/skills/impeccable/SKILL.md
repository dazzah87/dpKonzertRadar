---
name: impeccable
description: "Use to critique, audit, polish or refine the look of this website: layout, typography, color, motion, UX copy, responsive behavior, accessibility and performance."
version: 4.13.22
user-invocable: true
argument-hint: "[audit|critique · animate|bolder|colorize|delight|layout|overdrive|quieter|typeset · adapt|clarify|distill · harden|onboard|optimize|polish · extract] [target]"
license: Apache 2.0
---

> **Compact text-only copy for this repository, changed from the original** (https://github.com/pbakaus/impeccable, 4.13.22, Apache-2.0). Only this file was edited; the files in `reference/` are unmodified. Left out on purpose: the `impeccable` launcher and its downloaded engine, the hooks, live mode, new-world building, native platforms, `PRODUCT.md`/`DESIGN.md` setup and saved reports.

This skill gives you the tools and permission to make design that earns the name out-of-distribution craft. Work as an award-winning design director would: production-grade code, a clear POV, a deep grasp of what the client and its users need, and exceptional craft.

Core principles:
- Finish the job. No hedging, no shortcuts: the deliverable is complete, except assets the user must provide.
- Scale ambition to the surface's mode (see Modes). Persuade and Experience get full commitment: bold, distinct work with a point of view. On Operate and Read, ambition shows as precision and restraint, and patterns the visitor already knows earn their place.
- Verify rendered pages at shipped sizes with Playwright: about 360 px and desktop width, plus the browser console; batch fixes.
- **The brief wins.** Honor pinned aesthetics, eras, materials, fonts, and palettes even when they conflict with a saturated-pattern warning. Redirecting a clear brief toward your taste is failure.
- **Refinement preserves.** Keep the incumbent identity, behavior, copy, and everything outside scope. Ask before replacing factual copy or adding claims.

## Setup

1. The project context is the repository's `CLAUDE.md`. Its rules on structure, layout, fonts, colors, CSP and language win over anything in this skill. Do not create `PRODUCT.md`, `DESIGN.md` or `.impeccable/`.
2. Load the request's playbook from the Commands table (ask once if two fit) and inspect the target files first. For `critique`, also read `reference/critique-rubric.md`.
3. Read `reference/craft-floor.md` immediately before any UI edit, including small refinements; skip it for planning-only work.

**No engine here.** The playbooks still name `scripts/impeccable <verb>` commands (`context`, `detect`, `shot`, `measure`, `motion-capture`, `font-fetch`, `critique-storage`, `audit-storage`, `live-server`). None of them exists in this copy. Never download the engine, run `npx impeccable`, or install the hooks. Instead:

- `shot`, `measure`, `motion-capture`: take screenshots and read computed values with Playwright.
- `detect`: check contrast, overflow, touch targets, heading order and the lists in `reference/craft-floor.md` by hand, and say in the report that the automated scan did not run. Never report it as clean.
- `critique-storage`, `audit-storage`: skip saving and trends. The chat reply is the whole deliverable.
- The motion reviewer agent is not installed; use `reference/degraded/motion-reviewer.md`.

**Missing playbooks.** Links to `new-work.md`, `live.md`, `ios.md`, `android.md`, `*.native.md` and the commands `shape`, `init`, `document`, `live` and `generate` lead nowhere in this copy; skip them. If the request needs a whole new visual identity, stop and ask the user.

## Modes

Choose the mode from the requested surface, not the product. This site is mostly Operate and Read. For deeper Operate and Read guidance, see `reference/operate.md`.

- **Persuade:** the visitor decides and acts (landing pages, marketing, pricing); ship real imagery when the brief needs it.
- **Operate:** the visitor completes a task (apps, dashboards, tools); scanability, consistency, and the real usage scene lead.
- **Read:** the visitor understands something (docs, articles, docs index); structure for comprehension first.
- **Experience:** the visitor is inside the work (portfolios, galleries, showcases); the artifact leads and chrome recedes.

## Commands

| Command | Playbook |
|---|---|
| `extract` | [Extract reusable tokens and components](reference/extract.md) |
| `critique` | [UX design review with heuristic score](reference/critique.md) |
| `audit` | [Accessibility, performance, and responsive checks](reference/audit.md) |
| `polish` | [Final quality pass before shipping](reference/polish.md) |
| `bolder` | [Amplify safe or bland designs](reference/bolder.md) |
| `quieter` | [Tone down aggressive or loud designs](reference/quieter.md) |
| `distill` | [Strip to essence and remove complexity](reference/distill.md) |
| `harden` | [Production errors, i18n, and edge cases](reference/harden.md) |
| `onboard` | [First-run flows and empty states](reference/onboard.md) |
| `animate` | [Add purposeful motion](reference/animate.md) |
| `colorize` | [Add strategic color](reference/colorize.md) |
| `typeset` | [Improve typography and fonts](reference/typeset.md) |
| `layout` | [Fix spacing, rhythm, and hierarchy](reference/layout.md) |
| `delight` | [Add personality and memorable touches](reference/delight.md) |
| `overdrive` | [Push past conventional limits](reference/overdrive.md) |
| `clarify` | [Improve UX copy, labels, and error messages](reference/clarify.md) |
| `adapt` | [Adapt for devices and screen sizes](reference/adapt.md) |
| `optimize` | [Diagnose and fix UI performance](reference/optimize.md) |

Routing: With no argument, show the Commands table with the two or three commands that fit the current work and wait for a choice; never auto-run. Otherwise treat the request as a narrow refinement of the existing page.

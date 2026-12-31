---
name: ui-ux-playbook
description: "Use when designing, building, reshaping or reviewing any user interface: a web page, app screen, component, form, dashboard, admin panel or terminal/CLI output, including loading states, layout, motion, accessibility, forms, filters, interface text and multilingual UI. Not for backend-only work."
---

# UI/UX playbook

The one standard for designing and building user interfaces, for an assistant and for designer and engineer agents. Web first, terminal briefly. It plays the role for UI that a minimal-diff policy plays for code: rules with numbers, each with its source in brackets, short enough to keep in context. Sources are paraphrased, never quoted. Rules without a source tag are this playbook's own prescriptions.

## 0. How to use

Precedence: the task brief and the product's existing design system win; then this file; then the files in `references/`.

- Visual design or a new screen: read [references/visual-direction.md](references/visual-direction.md).
- Building or reviewing web UI: read [references/web-interface-guidelines.md](references/web-interface-guidelines.md) (Vercel Web Interface Guidelines, unchanged) as the detailed checklist. This file does not restate it; it adds gaps and overrides.
- `design:*`-style skills (critique, accessibility review, UX copy, handoff), where installed, are tools, not rules. An accessibility review uses the WCAG 2.2 AA floor of section 5, not its own default of 2.1.
- Where the environment can take a screenshot, finish with a self-critique against it: check section 11 on the real result, at phone and desktop width.
- Provenance and licences of the two vendored texts: [UPSTREAM.md](UPSTREAM.md), [LICENSE-web-interface-guidelines.txt](LICENSE-web-interface-guidelines.txt) (MIT), [LICENSE-frontend-design.txt](LICENSE-frontend-design.txt) (Apache-2.0).

**Explicit overrides of the Vercel copy:**

- Contrast threshold is WCAG 2.2 AA. Vercel's "prefer APCA over WCAG 2" is advisory only.
- After a failed submit, focus goes to the error summary (GOV.UK), not to the first invalid field as the Vercel copy says.
- Section 5 replaces its whole hit-target MUST, both the 24px and the "mobile ≥44px" parts.
- Its 16px mobile input MUST applies only to web pages on iOS (section 2, Phone density).

## 1. Process and anti-generic design

Full text in [references/visual-direction.md](references/visual-direction.md). In short:

1. Name the subject, the audience and the main job before choosing anything.
2. Write a plan first: 4-6 named colours, typefaces with roles, grid and layout, principles. Review the plan for defaults you would produce for any similar page, revise, then code.
3. Know the tells of generic AI-generated design and do not spend free choices on them: cream background with terracotta accent; near-black with one acid accent; the SaaS-card kit (identical rounded cards, one radius, same soft shadow, gradient washes); an all-caps tracked eyebrow above every heading; `→` appended to buttons and links; 01/02/03 numbering on things that are not a sequence; a fade-up entrance on every section.
4. Be distinctive where the brief leaves freedom. For tools, admin panels and data-heavy screens clarity and consistency come first; spend boldness in one place.
5. The brief's own words win, including when it asks for one of the tells.
6. Small craft details carry much of the feel; spend them deliberately. Examples: continuous (squircle) corners with `corner-shape: squircle` on top of `border-radius`; layered soft shadows for a control's depth; fine grain against gradient banding. These are options for a chosen visual direction, never defaults. A detail that is not Baseline yet (MDN) is progressive enhancement behind `@supports`; the design must look right without it.

## 2. Layout consistency across pages

- One page template per class of view (list, detail, form, settings). Every page of a class uses it.
- The page header has the same place, shape and parts on every page of a class. It is never present on some pages of a class and missing on others.
- Fixed content width and grid per template. Spacing and sizes come from a token scale (for example a 4 px base: 4, 8, 12, 16, 24, 32, 48); no ad-hoc values.
- Primary actions sit in a fixed position (for example top right of the header, or the form's bottom edge); destructive actions are visually and spatially separate.
- A table or list row shows at most one or two frequent actions; the rest go in an overflow menu with an accessible name, destructive ones last and set apart. "View" is usually the row itself, with a real link for keyboard and screen readers. An action repeated across rows becomes a bulk action on the selection.
- Reserve space for content that loads, so nothing shifts: explicit image sizes, skeletons of final size. Target Cumulative Layout Shift at or below 0.1 (web.dev Core Web Vitals; Vercel).
- Hierarchy, spacing and colour follow the spirit of the book Refactoring UI: build hierarchy with size, weight and colour together instead of size alone; on marketing and reading pages start with more white space than looks needed and tighten; use a limited scale for type, spacing and shadow; use few greys and a few colour shades chosen up front; do not put grey text on a coloured background. Tools on a phone start compact instead.

### Phone density

Content is the main thing; everything around it is small.

- Compare two or three good, current apps of the same kind (body text, line and row height, chrome share); stay near them unless the brief says otherwise.
- Starting scale for tools and messaging, CSS px: body 14-15 on about 20 px lines, secondary text 12-13, visible buttons and inputs about 32-40 high. This playbook's own, deliberately compact: below Material 3's 16 body large, the 17 pt iOS default body and Material's 56 dp text field (Compose Material 3; Apple HIG).
- Typed text is the same size as message or body text. Exception: web pages on iOS (any browser, home-screen app or web view) need at least 16 px in fields, or iOS zooms on focus (Vercel); native text fields and Android do not. When one page serves both, scope it with `@supports (-webkit-touch-callout: none)`, supported only by iOS WebKit (MDN). Never disable page zoom to avoid it.
- Message field: one outline almost the full screen width (margins only) holds every control, send included. At rest and empty on a phone it is one row about 40 px high: attach, placeholder, dictate, send. When the text area (not a button) gets focus or holds text, it expands, never midway through typing: text takes the full inner width, above a bar with attach at the start, dictate (visible while typing) and send at the end. It collapses only when empty and focus has left the whole field, so a tap on a bar button never moves the bar first.
- It grows to a limit, then the text scrolls inside and the bar stays put; any other growing input also stops at a limit. The outline shows the text area's focus, with no second indicator inside; buttons keep their own focus ring. Why: in Signal, Google Messages and Instagram on Android typed text gets about 60-70% of the screen width, here close to 90%.
- Use scalable units (`rem` on the web): people who need larger text set it in their browser or system; do not enlarge this scale for them.
- When content does not fit, cut or group it (section 7); do not cram or shrink below this scale.
- Check at 360 x 800 CSS px (this playbook's own numbers): fixed chrome at rest (header, tabs, composer, bars) takes at most about a quarter of the height; state how many lines of real content show, beside the comparison apps' count, and the width of typed text.

## 3. Perceived performance and loading without flicker

Response-time limits (NN/g): about 0.1 s feels instant, 1 s keeps the flow of thought, 10 s is the limit of attention.

1. The control that triggered an action changes state within 0.1 s. A pending button keeps its label and adds a spinner; it does not go blank or change width.
2. A content-area indicator (spinner or skeleton) appears only after 300 ms. Once shown it stays at least 500 ms. Canonical values here. Context: the full Vercel guidelines (README, not vendored here) give about 150-300 ms show-delay and about 300-500 ms minimum; NN/g says under about 1 s needs no indicator; the `spin-delay` library defaults to 500 ms delay and 200 ms minimum.
3. On a filter, tab, sort or page change, keep the previous data visible, dimmed and marked as updating (for example `aria-busy`), instead of blanking to a skeleton. Examples: React `useTransition`; TanStack Query `placeholderData: keepPreviousData`.
4. Skeletons mirror the final content and layout. Use a skeleton for a whole first page load (NN/g); a spinner with a text for waits of about 2-10 s (NN/g); from 10 s a progress bar with a way to cancel (NN/g).
5. A skeleton never replaces a progress bar for uploads and submissions: those show real progress.
6. Mutations are optimistic where safe, reconcile on the response, and offer undo or rollback on failure (Vercel). Target under 500 ms for a mutation (Vercel).
7. Never show a spinner and then the content for a few milliseconds; that flicker is worse than a short wait. If a request can finish under 300 ms, show no content indicator; the control from rule 1 is enough.

## 4. Motion

- Use motion only to show what changed: where something came from, went to, or is now different.
- Ordinary elements animate for 100-400 ms by size and distance: small and near is short, large and far is longer (Material 3 short and medium duration tokens). Only whole-screen transitions go up to 500 ms.
- Enter with deceleration (ease-out), exit with acceleration (ease-in) (Material 3 easing).
- No motion on frequent, repeated actions such as typing, row selection or keyboard navigation (Apple HIG, paraphrased).
- `prefers-reduced-motion: reduce` removes spatial motion (sliding, zooming, parallax) and replaces it with an instant change or a fade. A spinner may still spin, because it carries information (WCAG 2.3.3, a level AAA criterion adopted here; MDN).

## 5. Accessibility floor: WCAG 2.2 AA

This is the floor, including contrast, not a stretch goal.

- Contrast: 4.5:1 for text, 3:1 for large text and for interface components and graphics (WCAG 1.4.3, 1.4.11).
- Focus is visible and not obscured by sticky headers or footers (2.4.7, 2.4.11).
- Targets are at least 24x24 CSS px, or meet the spacing exception (2.5.8).
- Visible size is not touch area: extend a small control invisibly to about 44 px where it overlaps no neighbour (beyond this floor: 44 is level AAA, WCAG 2.5.5; Apple HIG asks 44 pt, Android 48 dp). A full-width row is easy to hit and need not be 44 px high.
- Anything done by dragging also has a single-pointer alternative (2.5.7).
- Every control works from the keyboard, with focus management as in the WAI-ARIA Authoring Practices (APG); native elements before ARIA.
- Every input has a label; the page has `lang` (3.1.1); a foreign-language fragment has its own `lang` (3.1.2).
- Information is never carried by colour alone (1.4.1): add text, icon or pattern.
- Do not ask for the same information twice in one flow (3.3.7). Login does not rely on a cognitive test; allow paste and password managers (3.3.8).
- Zoom to 200% and a 320 px wide viewport work without losing content or function (1.4.4, 1.4.10).

## 6. Forms and errors

(GOV.UK Design System, NN/g, Vercel)

- Validate on submit, not on blur or on every keystroke. Accept free text and validate after; never block typing.
- Show the message next to its field and also an error summary at the top of the page. The summary links to each field and receives focus after a failed submit.
- Prefix the page title with "Error:" (in the UI language) while errors are shown.
- Keep what the user entered. Never clear a form because of an error.
- A message says what happened and how to fix it. No "invalid", no "oops", no blame, no apology.
- Never block paste. Allow password managers and one-time codes.
- The submit button stays enabled until the request starts, then shows a spinner and keeps its label.
- Ask only for what the task needs; mark exceptions, not every required field when most are required.
- A file drop zone reacts to a dragged file, shows its preview or name and size, and keeps an ordinary file button.

## 7. Filters and navigation

- Filter, sort, tab and pagination state live in the URL, so a view can be shared and Back works.
- Filter order is stable. The most-used filters come first (for example status, source, recently added); long groups such as tags come after, collapsed.
- Active filters appear as removable chips together with a "Clear all" control.
- Show the result count, and say so when the filter produces nothing, with a way to clear it.
- Mark the current location in navigation (`aria-current`), and keep the navigation in the same place on every page.
- Limit how many choices are visible at once; more choices slow decisions (Hick's law). Group or collapse the long tail.
- Hover-opened submenus, navigation flyouts and hover cards meet WCAG 1.4.13 (AA): Esc dismisses them, the pointer can move onto them, and they stay until both hover and keyboard focus have left them, or they are dismissed. Keep them open while the pointer travels toward them with a pointer-intent area (Floating UI `safePolygon`, Ariakit hover intent) instead of a long close delay, and use a short open delay (about 150 ms, Ariakit's menu default) so passing over a trigger does not open it. Anything that opens on hover also opens on click or tap and from the keyboard, since touch has no hover.

## 8. Interface text

- Name things the way the user does, not the way the system is built: users manage notifications, not webhook config.
- A button says what it does ("Save changes", not "Submit"). The same verb carries through the flow: "Publish" leads to "Published".
- Sentence case. No filler, no selling, no cleverness. One job per piece of text.
- An empty state says what belongs here and offers the action that fills it.
- One term for one thing across the whole app; pick it once and keep it.
- Errors and empty states give direction, not mood (see section 6).

## 9. Multilingual UI

- All strings live in translation files. Use ICU MessageFormat or MessageFormat 2; never build a sentence by concatenating pieces.
- Plural forms come from `Intl.PluralRules` / CLDR plural rules, not from "if n is 1". Polish has one, few, many and other: 1 model, 2 modele, 5 modeli.
- The layout survives expansion: short labels up to about 10 characters can reach 200-300% of their English length, longer text grows about 30-70% (W3C i18n). Do not size a button to its English label.
- Dates, times, numbers, currencies and lists go through `Intl` with the user's locale (Vercel).
- Set `lang` on the page and on foreign-language fragments.
- Content stored in data: one source field per text with optional translations and a visible "missing translation" state. Never two independent fields filled by hand, which drift apart.

## 10. Terminal interfaces (what changes)

Everything above about hierarchy, text, loading and accessibility still holds; these are the differences (clig.dev, no-color.org).

- The first response appears within 100 ms. If work takes longer, print a line that says what is happening.
- Spinners and progress bars only when the stream is a TTY; plain lines otherwise (pipes, CI, logs).
- Colour is off when `NO_COLOR` is set to a non-empty value, when `TERM=dumb`, or with `--no-color`; an explicit `--color` flag or user config may turn it back on. Decide per stream (stdout and stderr separately).
- Errors are written for humans: what failed and how to fix it, the most important line last. Where logs are hidden, show them on failure.
- Loading follows section 3 without skeletons: no flicker, no output that rewrites itself in a non-TTY.
- Accessibility means never colour alone (add a word or symbol) and a no-animation mode.

## 11. Checklist before hand-off

For the designer and the engineer. Answer each yes or no; a no needs a fix or a stated reason.

1. Are the subject, audience and main job named, and does the design avoid the generic tells of section 1?
2. Does every page of a class use the same template, with the page header in the same place and shape?
3. Do all spacing and sizes come from the token scale?
4. Does nothing shift while content loads (reserved space, CLS at or below 0.1)?
5. Does the triggering control react within 0.1 s, and does a content indicator wait 300 ms and then stay 500 ms?
6. When a filter, tab or page changes, does the old data stay visible and marked as updating?
7. Does motion show only what changed, within the durations of section 4, and honour `prefers-reduced-motion`?
8. Does the screen meet WCAG 2.2 AA: contrast, focus, target size, keyboard, labels, `lang`, not colour alone, and hover content per 1.4.13; and, beyond AA, do small controls get the touch area of section 5?
9. Is there an alternative to every drag gesture?
10. Are forms validated on submit, with messages next to fields, a focused error summary, an "Error:" title and the entered data kept?
11. Do filter, tab and pagination state live in the URL, with active filters as chips, "Clear all" and a result count?
12. Does every button say what it does, with one term per thing across the app?
13. Does the empty state invite an action, and are error, loading and very long content designed?
14. Are all strings in translation files, with correct plurals, expansion room and `Intl` formatting?
15. Is stored multilingual content one source field plus translations, with a visible missing-translation state?
16. For a terminal: are TTY, `NO_COLOR` and non-TTY output handled, and does the first output appear within 100 ms?
17. Does the detailed Vercel checklist show no unresolved MUST item (the overrides in section 0 win)?
18. On a phone, does the screen pass the check under Phone density (section 2)?

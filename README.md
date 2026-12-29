# ezop-skills

A small, growing collection of portable agent skills. Each skill is a folder with a `SKILL.md` that follows the common Agent Skills layout (`name` and `description` frontmatter), so it can be copied into the skill locations that supported clients read.

## Current skills

| Skill | Purpose | Needs |
|---|---|---|
| [scope-discipline](scope-discipline/) | Keeps design and planning tied to what you asked for | Nothing |
| [cad-modeling-and-reverse-engineering](cad-modeling-and-reverse-engineering/) | Geometry: design, edit and reverse-engineer STL, STEP and project 3MF; fit and printability gates | Optional tools named in references; two stdlib Python helpers; the print-strength helpers need `uv` or their listed packages |
| [3d-printing-workflows](3d-printing-workflows/) | Printing: slicer semantics, materials, calibration, diagnostics, storage, printer operation | Optional vendor references; two stdlib Python analysers |
| [skill-creator](skill-creator/) | Author, test, review and iterate a skill; adapted from the Anthropic skill-creator (Apache-2.0) | Nothing: a manual method; no upstream automation is supplied |
| [paperclip-work](paperclip-work/) | Hand coordinated work to a Paperclip orchestrator through its MCP server: file it, follow it, relay decisions, instead of leading it in a session | A Paperclip instance and its MCP server |
| [context-continuity](context-continuity/) | After a context compaction or a resumed session: re-read the work's real sources before acting, and never repeat a side effect you cannot see | Nothing |
| [security-audit](security-audit/) | Full security audit of a codebase with independently verified findings; vendored from Cloudflare (MIT) | A client with parallel subagents; Node.js for its two validators |
| [operator-pages](operator-pages/) | A decision page or a status page for the operator, published as a private Artifact from a fixed HTML template where only the data changes | A client that can publish a page file as a private Artifact (for example Claude Code) |
| [ui-ux-playbook](ui-ux-playbook/) | One standard for designing and building user interfaces, web first and terminal briefly: numbered rules with sources; vendors the Vercel Web Interface Guidelines (MIT) and an adapted Anthropic frontend-design (Apache-2.0) | Nothing |

Each skill is independent: install only the folders you want. The two 3D skills split ownership (geometry versus printing) and say what to do when the other is not installed. None requires a particular client, a private service or a specific CAD tool.

### scope-discipline

Keeps design and planning work tied to what you actually asked for. It targets the point where an agent quietly turns a simple request into roles, approvals, state machines and extra services nobody requested.

- **Coaching first.** For ambiguous or consequential design, the agent talks it through in short steps: outcome, normal user journey, what "done" means, non-goals, and how much complexity you want to own. It asks the most decision-relevant open question rather than handing over a large document for blanket approval.
- **Real alternatives only.** When a choice is material, you get the simplest complete approach, the heavier option that is actually relevant, what each costs, a recommendation, and whether the heavier one can be added later.
- **Small tasks stay fast.** A clear, small task is simply done: no interview, no design file, no extra approval step.
- **Review against intent.** Plans and diffs are checked against your original request: what is missing, what was added unasked, and what could go without losing a required guarantee.
- **Safety stays.** Existing policies, data-loss prevention, input validation and security that a law, a provider or the user requires remain in force. This is not a ban on locks or approvals, only on adding them without a reason.

The skill is guidance that lowers risk. It does not enforce anything.

### Using it

Describe your task in natural language. A client that supports skills can pick the skill from its description when you are designing a tool or workflow, planning an implementation, or asking for a scope or overengineering review. Naming the skill explicitly is optional, and how (or whether) a client supports that depends on the client.

### cad-modeling-and-reverse-engineering

Owns geometry. It routes by what you have (native source, STEP, STL, project 3MF, physical part or scan) and keeps the safeguards that are easy to lose: never edit an original, state units and frames, verify a feature before editing it, never flatten a painted or multi-part 3MF and call it a colour-preserving delivery, and keep kernel validity, export readback, slicer acceptance and physical fit as separate claims. ScanRuler is an optional tool; the skill says when to prefer it (core rule 2). Two helpers apply and verify reviewed whole-face paint relabels on a 3MF sibling. A third compares the build poses of a functional part under a stated load (walls, top and bottom layers and infill counted), shows where its layers would part and exports the STL turned to the better pose; it is a comparison, not a load rating. A fourth draws such a comparison as a before/after picture and a short film of the part giving way, and a fifth path-traces a slower show film of a finished part; it ships a subset of the Inter typeface under the SIL Open Font License (`assets/fonts/OFL.txt`). It gives starting points to test, not universal tolerances, and it does not promise that a printed part fits.

### 3d-printing-workflows

Owns printing. Short standing safeguards (verify slicer semantics, measure instead of copying settings, read-only investigation during a job, authorised setup changes only when idle, an explicitly authorised paused-job recovery as the one scoped exception, redact secrets) with optional topical references: OrcaSlicer seams, supports and forks, FDM baselines, filament storage and inventory, and vendor-specific Snapmaker U1 material that is clearly version-dependent. Two helpers analyse OrcaSlicer G-code offline. It does not control a printer by itself.

### skill-creator

A method for writing a skill, proving it changes behaviour, and revising in proportion: baseline first, realistic and should-not-trigger cases, comparison, untouched final cases, and no automatic publication or adoption. It works by hand with any capable agent and needs no backend. Only the upstream Apache-2.0 license text ships inside the folder (see its `UPSTREAM.md` for the pinned source commit and attribution). The upstream Claude-specific automation (trigger tests, description optimiser, review viewer, agent prompts) is not supplied and not qualified by this release, and the skill does not tell you to download or run it; `UPSTREAM.md` and `references/claude-code-evaluation.md` explain why.

### paperclip-work

For teams that run coordinated work in [Paperclip](https://github.com/paperclipai/paperclip). Your assistant files a request to the Paperclip Coordinator, follows it by reading the board, relays your decisions and checks results at the source, instead of leading the work itself.

- **File it or do it.** Small things are simply done, except code in a repository whose work runs in Paperclip, which is always filed. Work that needs several sessions, agents or decisions becomes one request per outcome, written from a template: goal, result type, done when, constraints, authority, state, links.
- **One place for each kind of work.** Coordinated work has one record, its Paperclip task, and is never tracked on a side board as well. GitHub issues are linked to the task, not synchronised with it.
- **Reads are free, comments wake agents.** It follows work by reading and comments only to deliver your input. It never comments on finished work, which would reopen it.
- **Decisions stay yours.** It relays your answers in your words, and gives you a short card for anything you do yourself: a deploy, an apply, a command on a host.
- **Reserved steps stay yours.** It carries out a deploy, a release or an admin change only when you ask, or under a standing grant recorded for the product. It administers the orchestrator (agent settings, projects, runs) only when you ask or confirm its proposal; changes to the orchestrator's code, tooling or instruction sources go to its maintainer.
- **Honest continuation.** Unless the environment says Paperclip events reach the assistant, nothing wakes it when a request finishes; it says so, and reads the task again before it speaks about it. Requests filed from Claude Code, or from another client whose marker form the environment names, end with a line naming the session or conversation (id, name, host) so events can find it.
- **Environment facts live elsewhere.** The instance, the agents, the project map and the onboarding runbook come from your team's knowledge base. The skill only points there.

It needs a reachable Paperclip MCP server. Without one it stops and says so.

`project-coordination`, the dossier-based method this collection used to carry, was retired on 2026-11-15 when its work moved to Paperclip. Its last version is the tag `project-coordination-final`.

### context-continuity

For agents whose context gets compacted or summarised, or that pick up work from an earlier session. A summary is lossy, so the skill re-grounds the agent before it acts.

- **The latest request wins.** A summary, a replayed event or a saved next step is reference material, not an instruction.
- **Sources over summary.** It reads the task, the knowledge-base page and the repository again instead of trusting what the summary says about them.
- **No repeated side effects.** Before sending, posting, filing, deploying or deleting again, it checks at the source whether that already happened.
- **Honest state.** It says what it re-checked, what is still uncertain, and whether anything will wake it later.

It needs nothing and installs nothing.

### security-audit

Cloudflare's `security-audit` skill, vendored at a pinned commit (see its `UPSTREAM.md`). It audits a whole codebase:

- reconnaissance of architecture and trust boundaries;
- hunting led by a coverage ledger;
- a fresh verifier that tries to disprove each candidate;
- schema-checked findings, sorted into `confirmed`, `needs_validation` and `rejected`;
- a report.

It runs code of the audited target only inside an OS-enforced sandbox and otherwise leaves such leads as `needs_validation`. Its artifacts go to a directory outside the target by default.

The one local change is a narrower description, so the skill is used for an explicit audit request or when named, not for every security question. It looks for committed secrets, history and vulnerable dependencies by reading, with no dedicated scanner, so run one such as `gitleaks` as well when those matter. A single run finds only part of what repeated runs find.

### operator-pages

For an assistant that gives one operator bigger decisions and long status lists. A wall of chat text is slow to read, and a page built from scratch is slow and costly to write, so the skill ships two fixed templates and tells the assistant to change only their data.

- **Chat first.** A decision page is for three or more real options, three or more related decisions or a hard-to-reverse effect; a status page is for five or more items tracked over more than a day. Otherwise the assistant answers in chat.
- **Two templates.** `decision.html` and `status.html` hold their data in one JSON block that the page's own script draws. They follow the Artifact page contract (light and dark theme, phone first, one column, no external scripts; the only thing loaded from outside is one Google Fonts stylesheet, with a system-font fallback) and insert all data as text, with links only when they start with `https://`.
- **Cheap, but not at the operator's expense.** The assistant copies a template, replaces the JSON, runs `scripts/check_page.py` and publishes. A page built from a template costs several thousand output tokens; one built from scratch costs several times that, so a one-off is never built from scratch and falls back to Markdown. The checker is the single completeness gate: every decision needs its options with what happens if each is picked, figures with their sources, and how to go back. There is no cap on the number of decisions or on the data size.
- **The choice returns in chat.** The operator taps an option in each decision and copies a ready sentence with one button. The page has no database and sends nothing back.
- **Honest labels.** Every option and decision has a short name instead of a bare code, and reversibility is always a word plus an icon and a colour.

The template wording is Polish. It needs a way to publish a page file as a private Artifact; without it the skill falls back to chat. Chat-reply length and structure are not part of it.

### ui-ux-playbook

The single standard for designing and building user interfaces, for an assistant and for designer and engineer agents. It does for UI what a minimal-diff policy does for code: short rules with numbers and an inline source for each, small enough to stay in context. The task brief and the product's own design system always win over it.

- **`SKILL.md`** holds the standard: process and anti-generic design, layout consistency across pages, loading without flicker (a 300 ms delay and a 500 ms minimum for indicators, previous data kept on filter changes), motion, a WCAG 2.2 AA accessibility floor, forms and errors, filters and navigation, interface text, multilingual UI, a short terminal section and a hand-off checklist. It lists the explicit overrides of the vendored Vercel text.
- **Two vendored upstream texts**, each with its licence and pinned commit in `UPSTREAM.md`: the Vercel Web Interface Guidelines, byte for byte (MIT), and an adaptation of Anthropic's `frontend-design` (Apache-2.0, with a change notice at the top of the file).
- It treats review-style design skills (critique, accessibility review, UX copy, handoff) as tools, not rules, and replaces `frontend-design` as the trigger for UI work.

No scripts, hooks or network access; guidance only.

## Installation and updates

See [INSTALLATION.md](INSTALLATION.md). A checkout of this repository is only a source; it does not activate anything by itself, and copying a folder does not prove a client loads it.

## Checking the source

`python3 scripts/check_skills.py` runs offline structural checks (names, frontmatter, links, dependency closure, public-data boundaries) and `python3 -m unittest discover -s tests` exercises the checker and the bundled helpers on synthetic fixtures. These are structure and helper tests, not proof of behaviour in any client. The print-strength tests skip there, because they need packages outside the standard library; run them with `uv run tests/test_print_strength.py` and `uv run tests/test_print_strength_show.py`.

## Earlier packages

This repository used to hold eight other skill packages and a bundle of community material. They were removed from the current tree and remain recoverable from Git history. Removing them here does not uninstall copies you installed earlier; those stay wherever you put them until you remove them yourself.

## Adding skills later

Each skill lives in its own top-level folder, named after the skill, with a `SKILL.md` inside. Nothing else is required; optional `references/`, `scripts/` and `assets/` must ship inside the folder and resolve from where it is installed.

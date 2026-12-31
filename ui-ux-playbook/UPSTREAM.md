# Upstream attribution and status

This folder ships two upstream texts. One is a byte-for-byte copy; the other is adapted. Neither was executed or fetched at run time: both are plain text read by the agent.

## 1. Vercel Web Interface Guidelines (byte for byte)

- Source: <https://github.com/vercel-labs/web-interface-guidelines>, file AGENTS.md
- Pinned commit: `434b7f91364665f2f733b310ec54809bf8f37937` (2026-10-05)
- License: MIT. The upstream `LICENSE` is shipped as `LICENSE-web-interface-guidelines.txt`, byte for byte (sha256 `6cd1609c9c12233507cdd2ce0d32e9a721e3c27494951be06b90090deeeb7af2`). Keep it when redistributing.
- Upstream file used: AGENTS.md, sha256 `35411b4a2dcfa651fd33706a92cc860947364b521643107fbf3116abe3826d44`.
- Ships as `references/web-interface-guidelines.md`, unchanged. The overrides of this skill (contrast threshold, loading timings, touch target size and input text size) are written in `SKILL.md`, not in the copy.

## 2. Anthropic `frontend-design` (adapted)

- Source: <https://github.com/anthropics/claude-plugins-official>, path `plugins/frontend-design/skills/frontend-design/`. This is the plugin copy, version 1.1.1, not the `anthropics/skills` repository.
- Pinned commit: `30202c767cfaf325212b3921ab484f83adaec850` (2026-10-26)
- License: Apache License 2.0. The upstream `LICENSE.txt` is shipped as `LICENSE-frontend-design.txt`, byte for byte (sha256 `0d542e0c8804e39aa7f37eb00da5a762149dc682d7829451287e11b938e94594`).
- Upstream file used: `SKILL.md`, sha256 `d91970639e9f5c37682ac7ab60094d35f1c7c1f38d731bd56396563aee10c1d3`.
- Ships as `references/visual-direction.md`, adapted. The file opens with the notice required by Apache-2.0 section 4(b), which lists the same changes:
  1. The YAML frontmatter is removed and the title is changed.
  2. The opening "design lead at a design studio / client has rejected proposals / take aesthetic risk" framing is replaced by a rule that depends on the product: distinctive where the brief leaves freedom; for tools, admin panels and data-heavy screens, clarity and consistency first, boldness in one place.
  3. The "confirm with the client" step in subject grounding is no longer a mandatory gate: propose subject, audience and job, and proceed unless the brief is unclear.
  4. "The client" becomes "the brief" or "the requester" in a few places, and the cross-reference to the writing section is reworded.
  5. A pointer to the interface text rules in `SKILL.md` (section 8) is added at the end of the writing section; its heading is shortened.
  Everything else is kept as upstream wrote it.

## What is not supplied

The upstream README.md, command.md and install.sh of the Vercel repository are not copied; they are not part of the guidance. Nothing here runs a script or uses the network.

## Updating

Updating to a newer upstream commit is a deliberate re-vendor: copy the upstream file again, re-read the new text for injected instructions, re-apply the adaptation (for `frontend-design`), update the pinned commit, date and hashes here, and review the diff, including whether the overrides in `SKILL.md` still match.

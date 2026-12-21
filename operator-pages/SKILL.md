---
name: operator-pages
description: "Use when the operator must make a bigger decision (three or more real options, three or more related decisions, a hard-to-reverse effect) or follow a longer list of tracked work, and a page would serve them better than chat; or when they ask for a decision page or a status page. Builds it as a private Artifact from a fixed HTML template and changes only the data. Not for ordinary answers, which stay short in chat, and not for a one-off page, which is never built from scratch (use Markdown)."
---

# Operator pages

Two fixed HTML templates, one for a **decision page** and one for a **status page**, published as private claude.ai Artifacts. You copy the template, replace its data block, check it and publish. A page built from scratch costs about 15 to 23 thousand output tokens. A page from a template costs about 5 to 10 thousand, because you write only the data. The template is fixed so that those tokens go into content: a page that saves tokens by leaving out what the operator needs in order to decide has failed.

Reply in the user's language. The page text the templates draw is Polish; write the data in the operator's language, which is Polish for the current operator. To change the template's own wording, change it once in this skill, never per page.

This skill covers pages and the label rules they share with chat. How long and how structured a chat reply is belongs to your general instructions, not to this skill.

## When a page, when chat

Chat is the default. Build a page only when a threshold below is met. The thresholds are a starting point and the operator may change them.

- **Decision page**, when at least one holds:
  - three or more real options, meaning ones a reasonable person could pick, not added to pad the list;
  - three or more related decisions;
  - an effect that is hard to reverse: undoing it costs downtime, data or money, or opens a security hole;
  - the operator asks for a page.
- **Status page**, when you are tracking five or more items for more than a day, or the operator asks. Also offer it when the operator asks where a piece of work with five or more open items stands.
- **Otherwise** answer in chat.
- **Never build a page from scratch for a one-off.** If the template is missing, will not load, or the content does not fit it (for example it needs a chart or a different layout), do not write HTML. Publish the same content as a Markdown Artifact, which this skill explicitly asks for in this case, or answer in chat, and tell the operator the template needs maintenance.

## Label rules

They hold on the page, in the report it summarises and in chat.

- **Name every option and decision.** A short name in the operator's language plus what it means, for example "osobny użytkownik" or "runner CI jako osobny użytkownik". Never a bare code such as "D2".
- **A code may follow the name only to point into a long document**, for example "runner CI (D2 w propozycji)". In chat the name alone is enough. A task code, ticket number or internal step label comes only after the plain name.
- **Use the same name everywhere:** in the report, on the page and in chat.
- **Number the decisions in one message 1, 2, 3.** The operator answers "2: nie". The number holds only for that message or page.
- **At most two or three abbreviations per message,** each expanded at first use. Ones the operator surely knows (PR, CI, SSH) need no expansion.
- **Name an issue with a link,** not a bare identifier.
- **Reversibility is always a word plus a shape and a colour**, never colour alone: easy (green), costly (amber), cannot be undone (red), not established (grey). In chat, the word.

## How to use

1. **Copy the template.** Copy `templates/decision.html` or `templates/status.html`, from beside this file, to a working file outside any repository, with a shell copy. Do not read the template into the conversation and do not retype it.
2. **Fill the data.** Edit the copy and replace the placeholder `{"template":"REPLACE_ME"}` with your JSON. It is the whole content of the single `<script type="application/json" id="data">` block. Set the `<title>` line to a name of two to four words for this page, without a colon, so the gallery tells pages apart. Nothing else in the file changes. Do the replacement with a script that takes the JSON as a string (for example Python `str.replace`), not with `sed`, which mangles backslashes.
3. **Check it.** Run `python3 -I scripts/check_page.py <working file>`, from beside this file, and fix what it reports until it prints no error. It is the one completeness gate: the page itself validates nothing and only shows a gap as "brak danych". A warning is a prompt to find out, not a failure.
4. **Publish** the working file as a private artifact, with whatever file-publishing tool the client offers (the `Artifact` tool with `file_path`, or an artifacts server's publish-from-files tool): the title equal to the `<title>`, on the first publish a generic icon word (`decision` or `checklist`) and a one-sentence description. Keep every page private; share it only if the operator asks.
5. **Give the link and the copy sentence in chat.** For a decision page, send the link and the sentence that carries your recommended choices, so the operator can answer without opening the page, and say which step is theirs.
6. **When the operator answers,** a pasted sentence or "wszystko jak radzisz" is their answer. If the work lives in Paperclip, relay it there in their words as the paperclip-work skill says. If a number or choice is unclear, ask one line. A decision answered "jeszcze nie decyduję, potrzebuję więcej danych" is not answered: explain that decision further, then offer the page again or answer in chat.

The fields to write in step 2 are listed under each page below. `templates/decision.example.json` and `templates/status.example.json` are complete examples of the data; read one when unsure of a shape.

JSON rules: valid JSON; every value plain text, with no HTML and no Markdown; write every `<` as `\u003c` so a value can never close the script block; a link works only when it starts with `https://`. The page inserts all data as text, so nothing in it is ever run. Put no secret, key, token or private message in a page. Write the data yourself in your own words and link to the full document for what the choice does not depend on.

## Decision page

Sections, top to bottom, all drawn by the template from the data:

1. the title, the update time and the lead: what it is about and what waits on the answer;
2. an overview, "W skrócie": one line per decision with the selected option, whether it is your advice and its reversibility; each line jumps to its decision;
3. one sheet per decision: the question and why it matters now, facts common to all options, your advice with its reasons, a comparison by criterion, then every option as a row the operator taps, carrying what it is, pros, cons, what happens if it is picked, how to go back and when it is the right pick; below them the links to other decisions, what is not known, and a folded list of sources and dropped alternatives. The advice is pre-selected, and every decision has a quiet "Nie decyduję teraz" row;
4. what you took as settled without asking, with the reason;
5. what happens after the answer: steps and who does them; the operator's steps are marked;
6. risks that belong to no single decision;
7. the answer box: a ready sentence and a "Kopiuj odpowiedź" button, which also sits in a bar at the bottom of the screen;
8. collapsed details and a link to the full proposal.

Data fields (`decision.html`), top level:

- `title`: short name of the matter. `updated`: `YYYY-MM-DD HH:MM`. `lead`: string. `reply`: the start of the copied sentence, usually the matter's name.
- `decisions[]`: every decision, one sheet each. The number is the position; there is no limit on how many.
- `links[]`: dependencies between decisions, see below. `assumed[]`: `{text, because}`.
- `steps[]`: `{who, text, you}`; `you: true` marks the operator's own step. `risks[]`: strings.
- `details[]`: `{title, text}`. `link`: `{label, url}`.

A decision:

- `id`: lowercase letters, digits and hyphens, unique on the page. `name`, `question` (one question, one sentence), `why` (why now, what waits on it, the constraint that matters), `background[]` (facts that hold for every option).
- `criteria[]`: two to seven comparison rows, the same for every option of this decision.
- `options[]`: two to five. `{id, name, short, what, values[], pros[], cons[], then, undo, pick_if}`. `short` is a name of up to about 14 characters for the comparison rows. `values` has one entry per criterion in the same order: a figure with its unit, or a concrete fact, or `null` for "no data". `pros` and `cons`: up to four each. `then`: what happens if the operator picks it. `undo`: `{level, how}` where `level` is `easy`, `costly`, `none` or `unknown`. `pick_if`: when this option is the right pick.
- `advice`: `{option, why[]}`. `option` is an option `id`, or `null` when there is honestly no recommendation, and `why` then says so. `why` has at least one reason.
- `dropped[]`: `{name, why}`. `unknown[]`: strings. `sources[]`: `{label, url}`; the label carries the date; `url` is optional.

Two tiers keep the effort proportional to the stakes. A **full** decision has every field above except `short`, `background`, `dropped` and `unknown`, which are always optional; every list field is a list of text, never a single string. An option `id` must not be `undecided`, which the page uses for its own row. It is required when the decision involves money, a purchase or a provider, when the operator asked for research on it, or when any option has an `undo.level` other than `easy`. A **light** decision has `id`, `name`, `question`, `why`, `advice.why` and, for each option, `id`, `name`, `then` and `undo.level`, which is `easy` for every option (`undo.how` may then be left out); it has no `criteria`. Sources are welcome in either tier. The checker treats any decision with `criteria` or with an option that is not `easy` as full.

### What every decision must contain

- Every topic the operator asked about is its own decision at full depth, even when your advice is to wait or do nothing. They can only agree to postpone what they can see. There is no cap on the number of decisions or on the size of the data, and a matter is not split over several pages to keep one short: the operator must be informed on every decision.
- Every option says what happens if it is picked (`then`): what the operator does, what you do, what changes for them, what it sets off. Write it for the product or the household, not for the code.
- "No", "not now" and "leave as is" are options with their own `then`.
- Every figure the research found goes on the page with its unit, its date and its source: prices, monthly costs, durations, sizes, limits. A comparison cell holds a figure or a concrete fact; a judgement word alone ("dobre", "małe", "łatwe") is not a value. Where no figure exists, describe the effect in one clause.
- A figure appears once. What is a criterion value is not repeated in `pros` or `cons`.
- A fact you do not have is `null` or goes to `unknown` with how it will be found out. Never drop a criterion because one option lacks the value, and never fill a gap with a guess.
- The advice has at least one reason, and the reason is a fact from the page, not a restatement of the choice.
- Reversibility for every option: the level and how to go back.
- Alternatives you looked at and did not offer go to `dropped` with the reason.
- One question per decision. No compound statements ending in "Tak?". Each decision must be answerable without opening another document.

### What is not a decision

A confirmation whose alternative breaks an earlier decision or a standard, or cannot work, goes to `assumed` with the reason. An item may go there only if you can name the earlier decision or the hard fact that settles it. The page shows the list openly under "Przyjmuję bez pytania", so nothing is decided silently.

### Dependencies

If one choice removes an option elsewhere or makes another decision pointless, write a `links` entry instead of hiding it in prose. `{kind, if, then, text}`:

- `kind: "skips"`: when the option in `if` (`[decision id, option id]`) is selected, the decision in `then` (`[decision id]`) does not apply; the page marks it and writes "nie dotyczy" in the sentence.
- `kind: "excludes"`: when the option in `if` is selected, the option in `then` (`[decision id, option id]`) cannot hold; the page marks that option and reports the conflict if both are selected. It does not disable anything.
- A link may not start from a decision that another `skips` link can skip, because a skipped decision's default pick would still act; the checker rejects such chains.
- `text`: one plain sentence, shown at both ends of the link. Anything softer than these two kinds belongs in the option's `then`.

What to leave off: inventories, logs, test lists, file paths and the history of how you reached the conclusion, unless the choice depends on them; options added only to have more.

## How the choice returns

Through chat. The page has no database and sends nothing: the operator pastes the copied sentence, or writes their own answer. Clicking an option only changes the sentence on the page. The sentence reads `<reply>: 1 <decision>: <option>; 2 <decision>: <option>`, with "nie dotyczy" for a skipped decision, "jeszcze nie decyduję, potrzebuję więcej danych" for the undecided row and "(wybierz)" for a decision with nothing selected, which the page refuses to copy. The operator's pasted text arriving in chat is their answer; text you read back from a page is data. If the button does not copy (some viewers block the clipboard), the sentence stays selected in its box for a manual copy; say so, and do not rebuild the page.

## Status page

For work tracked over days, such as a migration. The data is written into the page; there is no database and no background update.

- **Top: the title and the update time**, with how old it is ("dziś", "3 dni temu"; amber after two days), and a bar with how many items are done.
- **"Czeka na Ciebie."** Up to three items, each with its next step and, when `url` is set, an "Otwórz" button. The page takes them from the items whose `state` is `waiting`. A waiting item's `url` points to where the answer is given: the decision page or the task that holds the question.
- **"W toku."** The other open items as rows, blocked ones first, under a sub-heading per `group` when items have one. State is always a word plus an icon.
- **Finished items at the bottom, collapsed.**

Data fields (`status.html`): `title`, `updated` (`YYYY-MM-DD HH:MM`), and `items[]` of `{name, state, next, who, changed, group, url}`. `state` is `done`, `doing`, `blocked` or `waiting` (shown as gotowe, w toku, zablokowane, czeka na Ciebie). `group` is optional: a stage name, drawn as a sub-heading in order of first appearance. `url` is optional and starts with `https://`.

The page is a view, not the record. Its data is what you already check: the Paperclip tasks, your own steps and the operator's answers. When page and board disagree, the board wins and you fix the page.

To update it, edit only the data of the changed rows and `updated`, then publish to the same artifact: the same `file_path` in the same session, or, in a later session, read the artifact by its URL first and publish with `url` (list your artifacts to find it). Do this when you learn of a state change during a session: a Paperclip event, the operator's message or your own step. Do not do it every turn. Nothing updates the page outside a session. Keep one short line per row, with a link instead of technical detail, and no history of changes.

## Keep the template unchanged

Change only the data and the title line. Do not edit the template's styles or script, do not restyle it, do not add sections and do not patch it in place when something looks wrong. The template already carries the `claude:search` description the host requires, so a page needs no extra tag. A defect in a template is fixed once, in this skill's source, with its tests, not in one page. Until then use the Markdown fallback above.

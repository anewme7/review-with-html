---
name: review-with-html
description: Turn proposals, specs, Markdown, or long drafts into a single-file offline dual-view HTML review page with inline text comments, strikethroughs, diagram/image annotations, element style inspection, and one-click structured feedback export for AI agents (with live EN/中文 switching). Use when the user asks to review a draft, annotate a plan before editing, compare prose side-by-side with a visual summary/diagram, or says "给我过稿" / "先别改，出个方案我审一下" / "做一版能直接标意见的" / "review with html". Do not trigger for quick Q&A, debugging, status updates, or plain visual dashboards.
---

# review-with-html (Dual-View Offline Review Page)

Generate a self-contained, zero-dependency HTML workbench for reviewing plans, specs, and long documents:
- **Document view**: Preserves the complete original text/proposal.
- **Visual view**: Shows a synchronized summary, comparison tables, static inline SVG diagrams, or embedded local images.
- **Interactive feedback**: Text selection comments, strikethrough deletions, per-figure **Annotate figure / 批注这张图** buttons (for both `<svg>` diagrams and `<img>` screenshots), element style inspection, light/dark theme, live **EN / 中文** UI switching, and **one-click Copy for Agent**.

Works across Claude Code, Codex, Antigravity, Kimi Code, Cursor, and any agent that reads `SKILL.md`.

## Strict 3-Step Workflow (Consistent Across All Agents)

> **Hard rules**: When generating a review page, always use `render.py` for Markdown/HTML conversion, base64 image embedding, structural self-checks, and optional preview management. **Do NOT launch Playwright / Puppeteer / headless browsers**, and **do NOT scan unrelated repositories**. Read `assets/workbench.html` only when developing or auditing the skill itself; do not manually copy it into generated reviews.

### Step 1: Check Configuration (Output Directory & Optional Remote Preview)
Run `python3 "<skill-dir>/scripts/render.py" --show-config --project "<project-name>"` (where `<skill-dir>` is the parent directory of this `SKILL.md`):
- **Already configured (`configured: true`)**: Reuse the returned `project_dir` and preview settings without asking again.
- **Revision of the active review**: If `active_source_path` and `active_output_path` are present, edit that source draft in place and reuse the same project. Never create `v2`, timestamped, or renamed revision drafts/HTML files.
- **New document or explicitly separate review**: Use a new source draft and pass `--new` in Step 3. Otherwise the active HTML is updated in place.
- **Not configured (`configured: false`)**: Generate into the default directory `~/review-with-html/<project-name>/` first, and briefly mention in your reply that the user can customize the folder (`--set-output-dir`) or enable a remote/tailnet preview URL (`--set-preview-url` / `--set-preview-port`).
- **Preview lifecycle**: No server starts by default. Configuring a preview port starts a persistent server bound only to `127.0.0.1`; it serves only generated review HTML, never source drafts, state files, or directory listings. Tailscale Serve separately controls tailnet access. Use `--stop-preview` to stop it while keeping settings, or `--clear-preview` to stop and disable it. `--show-config` reports `preview_running` and `preview_bind`.

### Step 2: Write the Source Draft in `project_dir` (Never Pollute the Project Repo)
- **Default (Markdown `.md`)**: Write a clean `.md` file in `project_dir`. Put the full original document first, add a standalone separator line `<!-- view:visual -->`, and put the concise visual summary / decision table / local images after it. Local images (`![caption](path)` or `<img src="...">`) are automatically base64-embedded into the single HTML file with an **Annotate figure** button.
- **When custom vector diagrams are needed (`.html`)**: Write a paired HTML draft containing one `<article data-view="document">` and one `<article data-view="visual">`. Use `<h2>` headings for the table of contents and static inline `<svg>` for diagrams. For diagram colors that also match the dark theme, prefer fills `#ffffff`, `#eaf2fa`, `#ecfdf3`, `#fdf0eb`, `#f0fdfa`, text `#1e2430`, `#525d70`, and accents `#0f4c81`, `#166534`, `#bf4520`, `#0f766e`; any other color is still adapted automatically so text stays readable in dark mode.
- **Hard rule — open each view with a summary**: Start the Document view with a short text summary of the whole document (for merged documents, one or two sentences per part) and start the Visual view with one flowchart or structure diagram that ties all parts together. Wrap each in `<section data-role="summary">` (Markdown: a `<!-- summary -->` line before it and a `<!-- /summary -->` line after it). Both show up first in the outline as the overview.
- **Hard rule — the Document view is lossless**: Apart from that summary block, keep every paragraph, list item, table row and column, and code block of the source `.md` / draft. Only convert it to HTML and align heading levels. Never shorten, summarize, or drop tables in the Document view. Put every other condensed summary and diagram in the Visual view.
- **Hard rule — merged documents share one heading depth**: Give each part (上篇 / 下篇 / Part 1 …) an `<h2>` and every section inside any part an `<h3>`, demoting deeper levels to match. The outline shows `<h2>` and `<h3>`, so every part gets the same two-level outline.

Draw only what a sentence or table cannot say as well, in the cheapest form that fits:

| Content | Use |
|---|---|
| Ordered stages, phases, releases | `flow` |
| Parallel pillars, options, modes | numbered `grid` |
| Values across rows and columns | Markdown table |
| Hub and spokes, branches, UI wireframes | hand-drawn `<svg>`, first child `<title>` |

Write `flow`/`grid` as a `diagram` fence in the Visual view (HTML: `<pre data-diagram>`); `mermaid` is not drawn. Choose the takeaways yourself. Each `|` starts a status or detail. `link N | Label` joins flow card N (from 1) to the next group. Mark the current step or the key decision with `*` (at most 2 cards). Above 9 cards, split into an overview and a detail diagram.

```diagram
flow Release | Pilot ready
- *Trial | Test with 5 readers
- Ship | Roll out | Measure retention
link 2 | Release depends on these checks
grid Checks | Before launch
- Usability | Finish unaided
- Reliability | Recover offline
caption From pilot to release
```

### Step 3: Render, Self-Check, and Deliver
Run:

```sh
python3 "<skill-dir>/scripts/render.py" "<source-path>" --project "<project-name>" --title "<title>"
```

When the Document view reproduces existing Markdown files (converted or merged), pass each original with `--original <file.md>` so `render.py` checks that every line, list item, table cell, and code line survived.

Optional flags: `--lang auto|en|zh` (defaults to `auto`, detecting language from the document; users can also switch live inside the HTML page). Use `--new` only for a different document or an explicitly separate review; otherwise the project's active HTML is overwritten in place.

`render.py` outputs a JSON summary with `self_check`, `output_path`, `open_cmd`, and optional `preview_url`. If `self_check` is `"WARN"`, fix every item in `warnings` (missing summary, uneven heading levels, missing original lines) in the source draft and render again before delivering. Deliver cleanly:
1. **If `preview_url` is present** (remote/tailnet preview enabled): Present the HTTPS `preview_url` as the primary clickable link, and show `output_path` as plain inline code alongside `open_cmd`.
2. **If offline-only**: Provide the local `output_path` and `open_cmd`.
3. Briefly summarize what is in the Document view vs. Visual view, and remind the user to click **Copy for Agent / 一键复制给 Agent** when done. When feedback comes back, revise the existing source draft by source view, section, and quote, then re-run Step 3 with the same project and without `--new`. Use the copied review ID and pass one `--applied` per annotation you have implemented and verified, for example `--review-id <review-id> --applied <first-annotation-id> --applied <second-annotation-id>`. For a grouped annotation with multiple IDs, pass each of its IDs. Use the original output path with `-o` when a different review is now active. Leave deferred, unclear, or unapplied items visible and tell the user which ones remain. Feedback from older pages without IDs needs a plain render. Copying feedback and plain rendering keep pending annotations, and a later edit to an annotation gets a fresh ID.

## Help & Configuration Reference

When the user asks how to configure output paths, toggle remote preview, or runs `review-with-html help`, execute `python3 "<skill-dir>/scripts/render.py" help` and summarize the available commands concisely.

## Trigger Boundaries

- **Trigger**: Long proposals, architecture specs, copy/articles that need line-by-line review and annotation before implementation; or explicit requests like "review with html", "make an annotatable draft", "给我过稿", "出个方案我审一下".
- **Do not trigger**: Short Q&A, bug root-cause hunting, progress updates, simple 2–3 line choices, or non-review visualization pages.
- **Session-sticky mode**: If the user asks to attach a review page to every revision in the current session, follow that for the current session only; do not modify `AGENTS.md` or global rules.

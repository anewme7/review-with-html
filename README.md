# review-with-html

**English** · [中文文档](README.zh-CN.md)

Turn AI-generated proposals, technical specs, Markdown drafts, or paired HTML documents into a **single-file, offline, dual-view HTML review workbench**—annotate line by line, mark deletions, comment on diagrams/screenshots, tweak element styles, and copy structured feedback back to your coding agent in one click.

Works out of the box with **Claude Code**, **Codex**, **Antigravity**, **Kimi Code**, **Cursor**, and any agent that supports Agent Skills (`SKILL.md`).

- **Zero dependencies**: Uses only Python 3 standard library. No Node packages, no Playwright, no cloud uploads.
- **100% offline**: Local images (`.png`, `.jpg`, `.webp`, `.gif`, `.svg`) are automatically base64-embedded into the single HTML file.
- **Live EN / 中文 toggle**: Auto-detects document language (`--lang auto|en|zh`) and lets you switch the entire UI—including exported agent prompts—live in the top bar.
- **Light & dark themes**: Built-in light/dark palette switch with persistent browser storage.

## Screenshots

### Document View (English UI)
![Document view in English UI](docs/screenshots/review-en-light.png)

### Visual View with Embedded Diagram & "Annotate figure"
![Visual view with flowchart and Annotate figure button](docs/screenshots/review-en-visual.png)

## Quick Install (1 Command)

Install as a global Agent Skill:

```sh
npx skills add anewme7/review-with-html
```

Or install manually without Node.js:

```sh
git clone https://github.com/anewme7/review-with-html.git
cp -R review-with-html/skills/review-with-html ~/.agents/skills/review-with-html
```

Once installed, simply ask your AI coding agent:

> "Turn this proposal into an annotatable review HTML before editing any code."

## Try It Locally in 10 Seconds

```sh
python3 skills/review-with-html/scripts/render.py \
  examples/sample-proposal.md \
  --project demo \
  --title "Weekly Report CSV Export Proposal"
```

Open the generated HTML file printed in `output_path` (or run the printed `open_cmd`), select any text to add a comment or strikethrough, switch to **Visual** to annotate the diagram, then click **Copy for Agent** and paste the structured summary back into your agent chat.

For revisions, edit the same source draft and rerun with the same `--project`: the active HTML is updated in place. Copying feedback keeps every annotation in the review. After applying feedback, the agent passes the copied review ID and the IDs of the items it finished. On refresh, those items disappear and the rest stay available for the next round. Pass `--new` only when starting a separate review for a different document or at the user's explicit request.

## How Dual-View Markdown Works

Write normal Markdown and insert a single separator line `<!-- view:visual -->`:

```markdown
# Full Proposal
<!-- summary -->
A few sentences that sum up the whole document.
<!-- /summary -->
(Complete text goes in the Document view.)

<!-- view:visual -->

# Visual Summary
<!-- summary -->
![Overview diagram](overview.svg)
<!-- /summary -->
![Architecture Diagram](architecture.svg)

| Option | Pros | Trade-offs |
|---|---|---|
| A (Recommended) | Simple | ... |
```

You can also pass paired `.html` drafts (`<article data-view="document">` + `<article data-view="visual">`) with inline `<svg>` diagrams, or plain `.txt` files. The `<!-- summary -->` block (`<section data-role="summary">` in HTML) opens each view as the overview. Pass `--original <file.md>` to check that the Document view kept every line of the source; `self_check` turns `WARN` and lists anything missing. Hover an annotation in the page to read it; click it to find it in the list.

### Draw the visual overview

Choose the decisions, dependencies and takeaways as the author. For a sequence or parallel comparison, write one standalone block in the Visual view. The renderer draws it as an offline SVG with a figure annotation button. Use hand-drawn SVG for spatial layouts and interaction networks.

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

Group headers accept an optional status after `|`. Each `-` adds a card. Separate detail lines with `|`. A `link` after a flow picks its 1-based card number and points to the next group. End with an optional caption. HTML drafts use the same lines inside `<pre data-diagram>…</pre>` (escape literal HTML characters). Start a card with `*` to mark the current step or key decision (at most 2). Above 9 cards the renderer suggests splitting into an overview and a detail diagram. A malformed block stays visible as code and produces a warning. `mermaid` blocks are not drawn offline; the self-check asks for a rewrite.

The render result lists `diagrams`: how many were generated and the names of hand-drawn SVGs. Give each hand-drawn SVG a `<title>` first child (or a `<figcaption>`) so figure comments name it; unnamed ones produce a warning. A shape that keeps being hand-drawn is a candidate for the next block type.

## Configuration & Optional Remote Preview

By default, review pages are written to `~/review-with-html/<project>/` so your project repositories stay clean. No background server starts automatically. When a preview port is configured, the persistent server binds only to `127.0.0.1` and serves only generated review HTML, not source drafts, state files, or directory listings; a private reverse proxy such as Tailscale Serve separately controls tailnet access.

```sh
# View current configuration
python3 skills/review-with-html/scripts/render.py --show-config --project my-app

# Change output root directory
python3 skills/review-with-html/scripts/render.py --set-output-dir ~/Documents/reviews

# Optional: serve reviews over a private reverse proxy (e.g. Tailscale Serve)
python3 skills/review-with-html/scripts/render.py \
  --set-preview-url https://your-host.ts.net/reviews \
  --set-preview-port 50289

# Check whether the persistent preview server is running
python3 skills/review-with-html/scripts/render.py --show-config

# Stop the server but keep the preview settings
python3 skills/review-with-html/scripts/render.py --stop-preview

# Stop the server and disable preview
python3 skills/review-with-html/scripts/render.py --clear-preview

# Reset all settings
python3 skills/review-with-html/scripts/render.py --reset-config
```

## Development & Tests

```sh
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)

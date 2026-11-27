# Weekly Report CSV Export Proposal

This proposal adds a one-click CSV export button to the weekly sales report so operators can open snapshots directly in Excel or Numbers without copying tables by hand.

## Goals and Non-Goals

- **Goal**: Export the currently filtered report rows in under 2 seconds for up to 50,000 rows.
- **Goal**: Preserve UTF-8 characters cleanly in Excel on macOS and Windows by prepending a UTF-8 BOM.
- **Non-Goal**: Scheduled email exports and custom column templates are out of scope for v1.

## Open Questions

1. Should hidden columns be excluded by default, or included with a toggle?
2. Should formula-like cells starting with `=`, `+`, `-`, or `@` be prefixed with a single quote to prevent spreadsheet injection?

## Rollout Plan

1. Ship behind a workspace flag for internal verification.
2. Verify exported files in Excel, Numbers, and Google Sheets.
3. Enable for all users and monitor p95 export latency.

<!-- view:visual -->

# Visual Summary · CSV Export

## Pipeline Overview

![CSV Export Pipeline](export-flow.svg)

## Key Trade-offs

| Decision | Option A (Recommended) | Option B | Impact |
|---|---|---|---|
| Column selection | Export visible columns only | Export all schema fields | Keeps CSV clean and matches what the user sees on screen |
| Formula safety | Prefix leading `= + - @` | Raw cell values | Prevents accidental formula execution in Excel |
| File encoding | UTF-8 with BOM | Plain UTF-8 | Opens Chinese/Unicode headers cleanly in desktop Excel |

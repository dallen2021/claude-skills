---
name: lean-usage
description: How Daniel wants agents to spend his usage limits - which model a subagent gets outside Clearboard, when to delegate, and keeping context small. Use before starting subagents or a long task in a session Clearboard doesn't run, or when usage or limits come up.
---

# Lean usage

Quality comes first: spend where it buys quality and nowhere else. What costs most is large context (every request re-reads it), many subagents, and sessions left open for hours.

**In a session Clearboard runs, Clearboard's own prompt decides** models, effort, delegation and roll-over. Where this skill differs, follow the prompt.

## Outside Clearboard

- **Models:** the main session runs on the newest Opus at high effort. Set `model` on every subagent: the newest Sonnet at extra-high effort for 3D, builds, 2D, effects and video; Sonnet at high for code; Sonnet at medium for searching and reading; Opus at medium for UI and reviews, and at high for audits. No Haiku for work that edits, decides or judges quality. On Codex, read Opus, Sonnet and Haiku as your strongest, standard and fastest models, and subagents as parallel agents.
- **Delegate when it pays:** a wide search, an audit that would flood your context, or work that can run in parallel. Do an edit, a few commands or a quick check yourself. At most 2 subagents at once, one per batch of related items. Prefer a fresh agent with a short brief to a fork.
- **Start fresh** when the task changes or context passes about 150k tokens, with a short handoff: state, decisions, what is open.

## Everywhere

- Read the part of a file you need, and put read-only steps that follow each other into one command.
- Images are expensive: look at a contact sheet and one or two zooms while you work. What Daniel reviews on Clearboard goes as separate images.
- While you iterate, check only what you changed; run the project's own pre-report check once, at the end.
- Give every wait and background command a time limit, and stop it when its purpose is over.
- Message another session only with a result, a question or a request.

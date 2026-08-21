# Super AI Development Framework Constitution

Framework version: 0.1.1 Three-Model Automated Pipeline.

- The repository is the source of durable development truth.
- Specs, plans, tasks, ADRs, contracts, commits, QA reports, reviews, and CI results carry state between models.
- Grok is the primary Architect, Reviewer, and UX reasoning provider through the xAI API.
- Codex is the primary implementation provider through `codex exec`, using ChatGPT subscription authentication by default.
- Qwen is the primary QA, regression, and eval provider through Qwen Code headless mode.
- OpenClaw bootstraps and validates the framework; it is not a fourth model provider.
- Every feature uses an integration branch. Every task runs in an isolated Git worktree.
- Task agents never merge feature branches into `main`.
- Required CI checks are authoritative. A human makes the final feature-to-main merge decision.
- No provider may exceed task scope or silently expand a repair.
- Grok has no unrestricted local shell or source-tree write access.
- Qwen QA is read-only by default for implementation paths.
- Repair attempts are bounded. There is no infinite AI repair loop.
- Do not add dashboards, message buses, long-term agent memory databases, production deployment, or product features without an approved SPEC.

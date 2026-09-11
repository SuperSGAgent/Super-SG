# Super AI Development Framework Constitution

Framework version: 0.3.13 Three-Model Automated Pipeline.

- The repository is the source of durable development truth.
- Specs, plans, tasks, ADRs, contracts, commits, QA reports, reviews, and CI results carry state between models.
- Grok is the primary BUILD provider through the xAI API, subject to runtime qualification and its restricted artifact policy.
- Qwen is the QA, regression, eval, and escalation-review provider through Qwen Code headless mode.
- Codex is the orchestration, architecture, independent-review, and final-verification provider through `codex exec`, using ChatGPT subscription authentication by default.
- OpenClaw bootstraps and validates the framework; it is not a fourth model provider.
- Every feature uses an integration branch. Every task runs in an isolated Git worktree.
- Task agents never merge feature branches into `main`.
- Required CI checks are authoritative. A human makes the final feature-to-main merge decision.
- No provider may exceed task scope or silently expand a repair.
- Grok has no unrestricted local shell or source-tree write access; BUILD dispatch remains fail-closed until a compatible qualified implementation runtime is available.
- Qwen QA is read-only by default for implementation paths.
- Repair attempts are bounded. There is no infinite AI repair loop.
- Do not add dashboards, message buses, long-term agent memory databases, production deployment, or product features without an approved SPEC.

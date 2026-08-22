# Super AI Development Framework V0.1.1

Super SG Agent uses a repository-first, three-provider development pipeline:

- Grok via the xAI API: Architect, Reviewer, and UX reasoning.
- Codex CLI: Backend/Data, Frontend, and implementation. ChatGPT subscription authentication is the default.
- Qwen Code headless CLI: QA, regression, and eval.

OpenClaw is only the framework bootstrap and validation operator. It is not a fourth provider.

## Bootstrap

```bash
npm ci
./devctl validate
./devctl doctor
./devctl worktree-check
./devctl run SPEC-001 --dry-run
./devctl run SPEC-001
```

`doctor` reports provider authentication as blocked until the human configures it. Dry-run never calls a paid provider, creates a branch, or creates a worktree.

## Provider authentication

Codex uses ChatGPT subscription login by default:

```bash
npx codex login
npx codex login status
```

Grok requires local, uncommitted environment values:

```text
XAI_API_KEY
XAI_BASE_URL=https://api.x.ai/v1
XAI_MODEL
```

The model name is intentionally not committed. Qwen Code requires a supported Token Plan, Coding Plan, or provider API key. Run `npx qwen`, enter `/auth`, choose **Alibaba ModelStudio**, select the plan type actually purchased, choose its region, and enter the credential locally. Token Plan headless execution uses `BAILIAN_TOKEN_PLAN_API_KEY`; Coding Plan uses `BAILIAN_CODING_PLAN_API_KEY`. Never commit either value.

## Feature lifecycle

```bash
./devctl feature-start FEATURE-ID
./devctl run FEATURE-ID --dry-run
./devctl pipeline-status FEATURE-ID
./devctl pipeline-resume FEATURE-ID
./devctl pipeline-stop FEATURE-ID
./devctl feature-finish FEATURE-ID
```

Tasks are declared in `.ai/features/<FEATURE-ID>/tasks.yaml`. Dependencies are the only formal DAG edges. Database-mutating tasks are serialized, and the global worker limit is two. A live run requires an approved `readiness: READY` contract, a clean matching feature branch, an approved frozen Architect artifact, and healthy authentication for every routed provider.

The live runner owns task branches, isolated Git worktrees, commits, and cherry-pick integration. Providers must not commit or push. Every changed path is checked against the Task Contract before integration. Codex implements backend work; Qwen is read-only and returns structured QA; failed QA is bounded to two repair attempts; Grok produces the final scoped review artifact. The runner then executes framework, backend, frontend, and security validation, pushes only the feature branch, waits for required GitHub checks, and stops at `NEEDS_HUMAN_APPROVAL`. It never merges the feature pull request.

`pipeline-status` reads the local atomic state file. After inspecting and resolving a recorded blocker, `pipeline-resume` cleans only the interrupted task's named worktree/branch and resumes from already integrated tasks. Provider calls are bounded per run and never fall back to another provider.

Dry-run validates infrastructure without calling providers or creating worktrees. Formal execution remains locked until a human approves a real contract and marks it ready. Feature-to-main merge is always a human decision through a pull request with required CI checks.

## Runtime data

Worktrees, state, and provider logs live under `.ai/worktrees`, `.ai/state`, and `.ai/logs`. They are local runtime artifacts and are not committed.

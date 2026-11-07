# Execution gates

Runner.run uses the full gate for projects with a policy file. Projects without a
policy still run only in an isolated Git worktree, but do not receive the policy
reproduction, verification, or independent-review steps. Existing draft or invalid
policies block execution rather than falling back to direct execution. A non-Git
project or a project whose worktree cannot be created is blocked with an isolation
error; it is never run in place.
Plan and retrieval do not require execution policies.

## QA setup

To opt into gated Build, a human or independent QA owner must prepare a Git repository
with at least one commit and a failing acceptance test. Register the repository
root, not a subdirectory. Uncommitted, nonignored local changes are included in
an isolated baseline without committing to the user's branch or changing its index.

Create `data/policies/<registered-project-name>.json` next to the orchestrator
database. This is an administrative file, outside the worker worktree:

```json
{
  "reproduce": ["python3", "-B", "tests/reproduce_bug.py"],
  "expected_failure": "EXPECTED_BUG: incorrect total",
  "verify": [["python3", "-B", "-m", "unittest", "discover"]],
  "protected": ["scripts/verify.py", "requirements*.txt"]
}
```

Commands are argv arrays, not shell strings. Register lint commands in `verify`.
Provide dependencies in the test environment before execution. Ignored virtual
environments and node_modules are not copied into the worktree. Missing dependency
errors must not be used as expected bug evidence. Write a specific assertion marker.

Set `REVIEW_MODEL` to a model available through `OPENAI_BASE_URL`. The same model
as `OPENCODE_MODEL` is allowed. Every review uses a fresh two-message context and
an adversarial system prompt. `REVIEW_STRATEGY=auto` selects `reasoning_effort=high`
for o1/o3/o4 and GPT-5 names, otherwise `temperature=0`. For provider aliases use
`REVIEW_STRATEGY=reasoning` or `temperature` explicitly. Unsupported parameters fail
closed instead of silently removing review controls.

`allowNewTests` defaults to false and accepts only a JSON boolean. When true, new
test files are allowed, but existing tests cannot be modified/deleted. Configuration
files (including conftest.py) and explicit `protected` patterns remain protected.
The baseline includes uncommitted local files, so those are existing files too.

## Bootstrap drafts

From the orchestrator directory:

```bash
.venv/bin/python bootstrap_project.py /absolute/path/to/repo --project registered-name
```

This reads package.json scripts and source/test directories, detects npm/pnpm/yarn/bun,
and creates FEATURE_MAP.json plus a policy under the configured database's policies
directory. Override with `--policy-dir /path/to/policies`. No package scripts run.
Existing files are never overwritten. Generated policies have `draft: true`: review
the commands, replace the reproduction and failure marker, then set `draft: false`.
URLs and DOM selectors are left blank rather than invented.

## Sequence

1. Create a detached Git worktree, then execute the QA reproduction command.
2. Require a nonzero exit, the expected failure marker, and no source mutations.
   Save `repro.json` before allowing implementation.
3. Invoke the worker with the requirement, worktree path, allocated PORT and up to
   three relevant FEATURE_MAP entries.
4. Reject modifications, additions or deletions of protected tests and configuration.
5. Run the original reproduction again and every QA verification command. Every
   command must exit zero without modifying source files.
6. Send only the requirement, final diff and independently collected command logs
   to a fresh review API call. No worker explanations or transcript are provided.
7. Retain the patch, worktree, gate.json and maintenance.md for explicit integration.
   Do not mark staged work complete before integration. Failures stop immediately;
   there is no automatic retry that can weaken the QA contract.

`OPENCODE_TIMEOUT` bounds the complete gate as well as the worker invocation.
No failed verification is automatically retried. Completed worker `tool_use` events
are monitored live: failed command outputs are normalized and hashed; three failures
with the same signature stop the worker process group immediately. Paths, line numbers,
timestamps and durations are removed; duplicate events for the same call do not count.
Expected pre-implementation reproduction failures do not count. Gate command failures
use the same per-run counter. The hash, count and normalized error are recorded in
gate.json. Monitoring requires structured tool completion events; unstructured output
and unsupported event formats remain subject to the overall timebox.

## Explicit integration

An `awaiting_integration` run stores its patch and the original project's starting
state. After a human has reviewed the diff and verification result, call
`POST /runs/<run_id>/integrate`. The orchestrator fingerprints the original again
before applying the stored patch. If tracked or nonignored untracked files changed,
it returns `INTEGRATION_CONFLICT` and leaves the project untouched. A successful
apply stages the approved patch in the original worktree; committing remains an
explicit user action.

## Feature map

Add a small `FEATURE_MAP.json` array to each project, for example:

```json
[
  {
    "feature": "checkout payment",
    "files": ["src/services/payment.ts"],
    "tests": ["tests/payment.test.ts"],
    "url": "/checkout",
    "selectors": ["#pay-button"],
    "rules": ["Use chargeCustomer() from src/services/payment.ts"]
  }
]
```

QA owns this map. The review produces maintenance suggestions in maintenance.md;
it cannot silently change tests or verification policy. Review and update these
after integration. Automated merge hooks and an autonomous documentation updater
are not installed.

## Boundaries

This is a fail-closed integration gate, not a hostile-code sandbox. Worktrees share
Git metadata and user permissions. A worker with shell access can reach external
paths. Use a separate OS user/container and mount QA policy read-only for strict
enforcement. Ports are allocated and passed as environment variables, but unrelated
processes can claim a port before a development server binds, and applications must
honor PORT. There is no claim of complete prevention of deceptive code or logs.

# Release history

## v9.0.0

Based on v7.0.0, with project-specific GitHub version management.

- Add GitHub CLI browser/device authentication and account status.
- Connect registered local projects to existing GitHub repositories.
- Add sidebar controls for repository status, version listing, comparison,
  backup-before-restore, and commit/tag/atomic push.
- Support explicit Korean version commands for a single connected project,
  without launching OpenCode.
- Preserve current commits in backup branches and local modifications in stash
  before restoring tracked source files.
- Keep the v7 execution model: QA-policy projects use worktrees; other builds
  run directly. The v8 all-build isolation feature is not included.

Verification: 48 orchestrator tests and 42 application tests passed (application
suite requires STUDY_PATH to be set). Browser authentication requires interactive
GitHub approval and has not been end-to-end verified. Source restoration does
not automatically install dependencies or restart running services.

## Earlier versions

Tags v1.0.0 through v8.0.0 remain available on GitHub. The earlier detailed
history is preserved in commit e2a6910.

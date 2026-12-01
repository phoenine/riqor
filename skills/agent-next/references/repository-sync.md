# Selecting repositories for a run

Use this reference when the current feature, bug, or release needs source code.

1. Find repository URLs and branches in the requirement, PRD, MR, or existing
   repository evidence. If only a name is available, search the configured forge
   through its CLI and verify the namespace and repository before selecting it.
   Ask for the authoritative source when candidates remain ambiguous.
2. Check configuration for the current project with
   `agent-next env --project <project> --advise`. The company GitLab origin and
   credentials come from the shared `.env`.
3. Preview the selected checkout, then repeat the command without `--dry-run`:

   ```bash
   agent-next repositories --project <project> --run-id <run> --dry-run \
     --repo 'id=api,url=https://gitlab.example.com/team/api.git,branch=main'
   ```

   Repeat `--repo` for every repository this run needs. Omit `branch` when
   the remote default branch is the intended source. The command records each
   local path and resolved commit in Run State. Use these checkouts as source evidence.
4. Use the normal Git credential helper or SSH for a different origin. Never
   put credentials in clone URLs, configuration, or run evidence.

Existing profiles with reusable repository entries can still fetch an explicit
subset using `repositories --project <project> --only <repository-id>`.

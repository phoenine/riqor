# Committing only your change out of a WIP-heavy worktree

Use when the user asks you to commit your change, but the Project repo's working tree
already carries their in-progress edits (and possibly staged entries). Goal: a commit
containing exactly your change on top of `HEAD`, with the user's worktree and index
left byte-for-byte intact.

## 1. Classify each file you touched

Take `git status --short` at the START of the work (or the session snapshot). Files
already listed there may contain BOTH your change and theirs; files absent from it are
yours alone. For a mixed file, confirm separability:

```bash
git diff -U0 -- <file> | grep '^@@'   # hunks far outside the region you edited are theirs
```

## 2. Stage the clean files

```bash
git add -- <files that were unmodified before you started>
```

## 3. Stage only your hunks of a mixed file

`git add <file>` and `git commit -- <path>` both record the WORKTREE content, so they
include the user's WIP. Build `HEAD` + your change instead and put THAT blob in the
index:

```bash
git show HEAD:<path> > /tmp/base.py     # the pre-work version
# apply YOUR edits to /tmp/base.py (the same old/new strings you used on the worktree)
BLOB=$(git hash-object -w /tmp/base.py) # object = HEAD + your change
git update-index --add --cacheinfo 100644,$BLOB,<path>
```

(To leave the real index completely untouched, do all of this against a temporary
index: `GIT_INDEX_FILE=/tmp/idx git ...`, then `git commit` with the same env var — but
remember a temp-index commit leaves the real index looking like it reverts the commit,
so refresh it to the new `HEAD` afterwards.)

## 4. Stop a pre-staged user entry riding along

A whole-index `git commit` also commits anything the user already staged (a `D  <file>`
staged deletion is common). Unstage it, commit, put it back:

```bash
git reset -q -- <that-path>                    # temporarily unstage (file stays on disk)
git commit -m "..."
git update-index --force-remove <that-path>    # restore their staged deletion
```

## 5. Verify before and after

```bash
git diff --cached --stat              # exactly your files, nothing of theirs
git diff --cached -- <mixed-file>     # only your hunks
```

After the commit, `git status --short` must equal the pre-work snapshot — their WIP
present, staged entries restored, your files gone from the list.

## 6. Report the caveat

The commit is `HEAD` + your change only. If your verification ran against the full
worktree (`HEAD` + their WIP + your change), the committed revision is NOT the verified
tree — say so. Also state the branch the repo is actually on (it may not be `dev`) and
that nothing was pushed.

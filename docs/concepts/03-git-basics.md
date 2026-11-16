# 03 — Git basics: repos, staging, commits, branches

## In one sentence
**Git** is a save system for your project: each **commit** is a permanent snapshot you can return to, and **branches** let you work on changes separately without disturbing the main line.

## Analogy: packing moving boxes
| Git | Moving boxes |
|---|---|
| Working folder | Your desk, with the things you're working on |
| `git add` (staging) | Putting things *into* the box; you choose what goes in |
| `git commit` | Sealing the box, writing a label, putting it on the shelf for good |
| `git log` | Looking at the shelf of sealed boxes |
| `.gitignore` | A list of things that must never go in a box (secrets, caches) |

```
  Working folder ──git add──► Staging area ──git commit──► Repository (.git/)
  (files you edit)            (next snapshot)              (permanent history)
```

## How it works
- **Repository (repo):** the hidden **`.git/` folder** holds the entire history. `git init` creates it. Delete it and the history is gone (your files stay).
- **Commit:** a snapshot of the staged files plus metadata: author, date, message, and a pointer to the previous commit (its *parent*). The very first commit has no parent and is called the **root commit**.
- **Commit ID (hash):** a 40-character fingerprint calculated from the commit's *contents*, usually shown shortened (e.g. `7651838`). Change anything about the commit (even the author) and the ID changes.
- **Branch:** a movable label pointing at a commit. `main` is the main line of history. A new branch (`step/0.2-docker`) lets you commit freely, then **merge** back into `main` when the work is finished.
- **HEAD:** git's "you are here" pointer, normally pointing at the current branch (`HEAD -> main`).
- **Identity:** every commit records the author's name and email (`git config --global user.name/user.email`). **GitHub links commits to your profile by email**, so a wrong email means your commits don't appear on your profile.

### Reading the output (from our first commit)
| Output | Meaning |
|---|---|
| `fatal: not a git repository` | No `.git/` folder here or in any parent folder: run `git init` or `cd` to the right place |
| `Initialized empty Git repository in …/.git/` | Repo created, no commits yet |
| `git add .` printing nothing | Success (terminal tools are quiet when things work) |
| `Changes to be committed:` | What's staged, i.e. what the next commit will contain |
| `new file:` | A file git has never tracked before |
| `[main (root-commit) 1592576]` | Branch `main`, first-ever commit, short ID `1592576` |
| `27 files changed, 981 insertions(+)` | Lines added (`+`) and removed (`-`) |
| `create mode 100644` | New regular file (`100`) with permissions `644`: owner can read and write, others can only read |
| `Your name and email address were configured automatically` | Git guessed your identity from your Mac's username and hostname; set it properly |

### Amend: replacing the last commit
`git commit --amend` doesn't edit a commit; it creates a **new commit that replaces it**. We saw this happen: after `--amend --reset-author`, the ID changed from `1592576` to `7651838`.
**Rule:** only amend commits you haven't pushed or shared yet. Anyone who already has the old commit would now be out of sync.

## How Pagerless uses it
- **One branch per roadmap step** (`step/0.2-docker`, …), merged into `main` when the step is done. This matches how teams work with pull requests.
- **Commit messages name the step** ("Step 0.2: …"), so the history reads like the journal.
- `.gitignore` blocks secrets (`.env`, keys, kubeconfigs) from day one.
- Later (Phase 10), GitHub Actions runs tests on every push.

## Common mistakes
- **Running git in the wrong folder.** Check with `pwd`, or `git rev-parse --show-toplevel` (prints the repo root).
- **Committing secrets.** Once a secret is pushed, assume it's leaked; deleting it in a later commit doesn't remove it from history. Rotate the key.
- **Vague messages** like "fix" or "changes". Write what changed and why.
- **Amending or force-pushing shared commits.** This rewrites history other people depend on.
- **Committing everything to `main`.** Use branches so `main` always works.

## Interview questions
1. What's the difference between the working directory, the staging area and a commit?
2. Why does a commit's ID change after `git commit --amend`?
3. What is a branch, technically?
4. You accidentally committed an API key and pushed it. What do you do?
5. What does `HEAD` mean?

<details><summary>Answers</summary>

1. The **working directory** is your files as they are now. The **staging area** is the set of changes chosen for the next commit (`git add`). A **commit** is a permanent snapshot of what was staged, stored in `.git/`.
2. The ID is a hash of the commit's contents (files, author, date, message, parent). Amend creates a new commit with different contents, so it gets a new hash. The old commit is replaced, not modified.
3. A lightweight, movable **pointer to a commit**. Committing on a branch moves that pointer forward to the new commit.
4. **Revoke/rotate the key immediately**: it's compromised the moment it's public. Then remove it from history (e.g. `git filter-repo`), add the file to `.gitignore`, and use environment variables or a secret manager.
5. A pointer to **where you are now**, usually the current branch. It moves when you commit, switch branches or check out a commit.
</details>

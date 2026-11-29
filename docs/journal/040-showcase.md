# 040 — Showcase: README with numbers, architecture, write-up, and publishing it safely

**Date:** 2026-11-29 · **Roadmap step:** 10.4 · **Branch:** `step/10-polish` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
▶ Phase 10: production polish & showcase → M7
   ✅ 10.1 Helm chart · ✅ 10.2 CI · ✅ 10.3 MCP server
   ✅ 10.4 showcase          ← this entry
```
**Analogy:** opening night. The play (the system) exists; now the programme (README), the reviews (benchmark numbers) and the poster (diagram) go up, and you check nothing private is on the stage.

## 🎯 Goal
README with numbers, architecture diagram, demo, write-up. Done when: published.

## 🛠 What we built / changed
| File | What it is |
|---|---|
| `README.md` | results table (agent 58 % vs 25 % baselines, red herrings, bad releases) + accuracy chart, Mermaid architecture diagram, how it works (detect → diagnose → fix safely → learn), run it (k8s-up / Helm / agent / bench / MCP), stack table, CI badge |
| `docs/blog/pagerless.md` | write-up draft: the system, the exam, what 36 runs said, the three flattering numbers that were wrong, iterating |
| concepts 38–41, ADRs 0038–0041 | + the missing index rows for 37 / 0037 |
| `CLAUDE.md`, repo git config | commit authorship rule |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | Write README, blog; check every number against its journal | | 0 vs 71 false alarms (023), 91 alerts → 1 incident (026), 21.5 % → 0 % and 84 s revert (032), 58/25 % (035) |
| 2 | `git log --all --format='%an <%ae>' \| sort \| uniq -c`; count `Co-Authored-By` | The user asked: every commit by Tirth Chaudhari (Dr-Tee-01), never Claude or tirth-coder | 77 commits by "Tirth Chaudhari <(personal Gmail)>"; **60 with a "Co-Authored-By: Claude" trailer** |
| 3 | `gh auth status`; `gh api users/Dr-Tee-01` | Which account, which id? | logged in as Dr-Tee-01, id 162942631 |
| 4 | (user's choice) the account's noreply email | Always credited to Dr-Tee-01, Gmail stays private | `162942631+Dr-Tee-01@users.noreply.github.com` |
| 5 | `git bundle create .git/pagerless-before-author-rewrite.bundle --all` | Backup before rewriting history | 25 branches |
| 6 | `git filter-branch --env-filter '<author/committer>' --msg-filter '<drop Claude co-author lines>' -- --branches` | Rewrite every commit | 77 by Tirth Chaudhari (noreply), **0 co-author lines** |
| 7 | `git config user.name/user.email` (repo only); map old → new ids; update 7 ids in docs + memory | Future commits; references | global git config untouched |
| 8 | `gh repo view Dr-Tee-01/pagerless` | Is it on GitHub? | no repo, no remote |
| 9 | Full-history scan of the 3 branches to publish (`scan.py`: the real Gemini key and 3 cluster passwords compared in memory, never printed; key/token patterns; personal strings) | Before anything goes public | secrets: **none**; patterns: 0; no work email/Gmail/local paths; other projects' names found |
| 10 | (user: keep one other project's name private) `git filter-branch --tree-filter <scrub> -- --branches` after a new bundle | Remove it from every commit | 0 left in history; ids of 10 commits changed → docs updated |
| 11 | Chart `home:` URL; e2e only on PRs/manual (no red badge before it's verified) | | |
| 12 | `gh repo create Dr-Tee-01/pagerless --public --source . --remote origin` | | created; push over SSH failed: **Host key verification failed** |
| 13 | `git remote set-url origin https://…`; `git -c credential.helper='!gh auth git-credential' push -u origin main step/9.3-iterate step/10-polish` | HTTPS with the gh login, no global change | pushed; public; default `main`; commits show **author=Dr-Tee-01** |
| 14 | `git merge --no-ff step/10-polish` into main; push | The new README on the front page | CI run started |
| 15 | `gh run watch <id> --exit-status` | | **Tests ✅ · Helm chart ✅ · e2e skipped (push)**: green badge |

## 👀 What we observed, and what it means
- **Publishing is a one-way door**: a pushed secret is effectively public forever (forks, caches). So the scan checked the *real* secret values against the whole history, not just patterns.
- **Authorship is identity, not a name**: GitHub credits commits by email. The same name with another email would have credited a different account.
- **History rewrites change every later commit id**: references in docs were remapped, and the benchmark's stored ids are mapped in journal 035.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| `Host key verification failed` on push | `gh repo create` set an SSH remote; this Mac doesn't trust github.com's SSH key | HTTPS remote + `gh auth git-credential` for that push |
| Front page showed the old README | The new one was only on the step branch | Merge into main (user's OK) |

## 🤔 Decisions made
- Public repository, main + in-progress branches (user's choice); noreply email for authorship (user's choice); one other project's name scrubbed from history (user's choice).

## ✅ Check your understanding
1. Why compare the actual secret values against history instead of only searching for key-like patterns?
2. Why did the commits need a different email, not just the right name?
3. Why was the e2e job kept off pushes to main at publishing time?

<details><summary>Answers</summary>

1. Patterns miss secrets with no recognisable shape (random passwords). Comparing the real values (in memory, never printed) proves they're absent.
2. GitHub links a commit to the account that owns its email; the name is just text.
3. It hadn't run on a fresh cluster yet; a red badge on the first public view would undersell a working project. It runs on PRs and manual triggers.
</details>

## 💼 Interview talking points
- "Before publishing I scanned the entire git history for the actual secret values and personal details, rewrote authorship to my GitHub identity, and scrubbed a private name from every commit, with backups and an id map."

## ⏭ Next step
Finish 9.3 (v1 → v2 → v3), verify the Helm install on a fresh cluster, then M7.

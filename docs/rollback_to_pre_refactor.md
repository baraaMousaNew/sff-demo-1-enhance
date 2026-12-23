# Going back to the pre-refactor code

The code-quality refactor (branch `refactor/code-quality`) reworked the request
mappers, the SOAP senders and the Precondition rule. The last version before it
is kept under the git tag **`pre-refactor`** (commit `9f87bf9`). Use this page
if a serious problem is found after the refactor is merged.

Run every command from the project folder.

## 1. Check the tag is there

```
git fetch --tags origin
git show --no-patch pre-refactor
```

The tag never moves. On GitHub it is under **Releases → Tags**, where the old
code can also be downloaded as a zip without using git.

## 2. Run the old code for a while

Use this to confirm whether a problem comes from the refactor: run the same
Excel cases on both versions and compare the results.

```
git switch --detach pre-refactor
python run_tests.py ...            # same options as usual
git switch master                  # back to the current code
```

`--detach` means you are not on a branch: do not commit here. Commit or stash
your own work before switching (`git status` must be clean).

To keep both versions side by side instead of switching back and forth, check
the old one out into a second folder:

```
git worktree add ..\sff-demo-pre-refactor pre-refactor
cd ..\sff-demo-pre-refactor
python run_tests.py ...
```

Remove it when done: `git worktree remove ..\sff-demo-pre-refactor`.

## 3. Patch the old version

If the team must keep running the old code for some time and it needs a fix:

```
git switch -c hotfix-pre-refactor pre-refactor
# fix, test, commit
git push -u origin hotfix-pre-refactor
```

## 4. Undo the refactor on master

This adds a new commit that removes the refactor's changes. History is not
rewritten, so nobody else's clone breaks.

Find the merge commit of the refactor pull request:

```
git switch master
git pull
git log --merges --oneline -5
```

Undo the whole refactor:

```
git revert -m 1 <merge commit>
git push
```

Or undo only the step that caused the problem. This works only if the pull
request was merged with a merge commit, not squashed. List the refactor commits:

```
git log --oneline pre-refactor..<merge commit>^2
git revert <commit>
git push
```

Later commits may build on the one you revert; git then stops with a conflict
for you to resolve, or you revert those as well (newest first).

To bring the refactor back after a full revert, revert the revert commit:
`git revert <revert commit>`.

## 5. The packaged GUI app

`dist/` is not in git, so the tag does not hold the built app. Keep a copy of
the current build before rebuilding it after the merge. To rebuild the old app
from the tag:

```
git switch --detach pre-refactor
pyinstaller main.spec
git switch master
```

## Things that changed in behaviour

If old and new results differ, check these first. They are intended changes,
not regressions:

- A Precondition entry whose prefix does not name a step of the flow now fails
  the row, in full scenario and in single API, for SOAP, MDM and COC alike.
  `python tools/check_preconditions.py <cases.xlsx>` lists such rows.
- `claim submission (…)` now applies the row's Test Data and Precondition column
  as well as the text in brackets.
- `remittance advice tpa` in single API sends the TPA template with the TPA
  sender.
- `prior request multiple xmls` in full scenario no longer applies the row's
  Test Data to the upload envelope a second time.
- Precondition lines on the Assertion tab are passed correctly to a normal
  transaction (this used to crash).

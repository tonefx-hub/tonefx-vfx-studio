# Making a release: guide for an AI agent

For whoever maintains this repository. The SDK has [its own guide](https://github.com/tonefx-hub/tonefx-vfx-effects-sdk/blob/main/RELEASING.md).

## Rules (mandatory)

1. **Pushing the tag publishes.** `.github/workflows/release.yml` builds the Windows packages and publishes the release by itself, and the
   download link of the README then gives the new version to everybody.
2. **Push, tag and publish only with the owner's explicit yes** for this version. Preparing it on a local branch needs none.
3. **Never move or reuse a published tag.** A mistake is fixed in a new version.
4. **The notes claim only what was checked.** Say "in the emulator" when it was the emulator; "on the pedal" only if a person
   tried that build there.
5. No secrets, personal data, local paths, or code of closed effects in commits and notes.

## While working

A change that somebody who uses the studio would notice adds its line under `## [Não lançado]` in [CHANGELOG.md](CHANGELOG.md), in the same
commit. Internal refactors and test changes do not go there.

## Which version

Look at the last one published first: `gh release list` and `git ls-remote --tags origin`.

**Now, in 0.0.x, every release adds one to the last number**, whatever it brings: after 0.0.3 comes 0.0.4. Moving to 0.1.0 or 1.0.0 is the
owner's decision: do not propose it as the next version by yourself. What asks something of the person goes under **Compatibilidade**.

To try the packages before everybody gets them, use a pre-release: `vX.Y.Z-rc1`, with the version `X.Y.Z` in the files. It does not become
the latest release.

## The steps

1. **Start clean.** `git fetch --tags`; nothing uncommitted; the work to release is on `main`, or in a branch the owner wants in it. Create
   the branch `release-X.Y.Z`.
2. **See what changed**: `git log vLAST..HEAD --oneline` and the diff, not only the messages. Every change people notice must be in
   the changelog.
3. **The SDK comes first.** The packages carry the SDK of its `main` at the moment they are built. If the studio needs something new from
   it, such as a macro the AI instructions name (`RATE_RULE` in `backend/tonefx_studio/sdk.py`), that SDK release must be out. Check with the
   published SDK installed, not with a local copy.
4. **Write the version**: the same number in `pyproject.toml` and `backend/tonefx_studio/__init__.py`. In the changelog, turn
   `[Não lançado]` into `## [X.Y.Z] - YYYY-MM-DD`, leave an empty `[Não lançado]` above it, and update the links at the end.
5. **Check**:
   - `pytest` passes, with no new skip;
   - `npm ci && npm run build` in `frontend/` passes;
   - open the studio and use what changed: create, build, preview. What needs a pedal or a marketplace account, ask the owner to try, or
     say that it was not tried.
6. **Write the notes**: `python scripts/release_notes.py vX.Y.Z`. It refuses a version whose numbers or changelog do not match. The workflow
   puts the same text on the release page, under which file to download. Show it to the owner and ask for the yes.
7. **Publish**, after the yes. First `main`, through a pull request as usual; then, if the workflow or the scripts of `scripts/` changed, run
   it without publishing: `gh workflow run release.yml --ref main`. When it passes:

   ```sh
   git checkout main && git pull --ff-only
   git tag -a vX.Y.Z -m "X.Y.Z" && git push origin vX.Y.Z
   gh run watch "$(gh run list --workflow release.yml --limit 1 --json databaseId -q '.[0].databaseId')" --exit-status
   ```

   It tests on Linux and Windows, builds, installs and opens the studio on a clean Windows, and only then publishes.
8. **Confirm**: `gh release view vX.Y.Z` lists `tonefx-vfx-studio-launcher.zip` and the portable package, and the
   [download link](https://github.com/tonefx-hub/tonefx-vfx-studio/releases/latest/download/tonefx-vfx-studio-launcher.zip) answers.

## If it goes wrong

- The workflow failed before `publish`: nothing was released. If the cause was outside the code, run the failed jobs again
  (`gh run rerun ID --failed`). If the code must change, leave the tag as it is, fix it and release the next patch.
- It was published with a problem: release the next patch. Do not rewrite `main`, the tag or the files of the release.

## The notes

Written for guitarists who use the studio, **in Portuguese**, as the program is. Start with what they can do now, with the names they see on
the screen. **Compatibilidade** says whether their effects need a change and whether they must install something again.

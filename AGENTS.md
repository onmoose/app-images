# moose app-images

Container images that moose builds for apps whose upstream publishes none. moose installs every app from a prebuilt image. Some good apps never publish one, so this repo builds the image from upstream's own source and publishes it to `ghcr.io/onmoose/<image>`. The pitch, the `upstream.yml` format and the verify command are in `README.md`. Read it first.

**This repo is public, and so is every image it pushes.** Anyone can read the folders, the build logs and the images. Write every commit, PR, issue and comment so it reads on its own. Name the public `onmoose/os` repo when you need to, but never name a private repo, its issue numbers or its internals. Describe what the image must do, not the private work behind the request.

## What this repo is, and what it is not

- **Packaging only.** We write Dockerfiles, config files like `nginx.conf`, and `upstream.yml`. We never change an app's code. A fix to the app goes upstream as a pull request. An app that needs an ongoing source patch does not belong here.
- **No forks.** A folder points at upstream's repo at a pinned full commit SHA. The build fetches exactly that commit and nothing else (`tools/build.py` `fetch`).
- **Two exceptions, for terminal apps** (command-line tools such as AI coding agents, opened in a browser tab; `onmoose/os` `docs/specs/TERMINAL_APPS.md`):
  - **A folder with our own source.** `moose-terminal` is the base image of every terminal app. It has no upstream: its project page, start script and key bar are ours, in `images/moose-terminal/src/`. Its `upstream.yml` says `source: own`. This is the only kind of folder that holds code of ours, and it stays small. Code that belongs to one app still goes upstream.
  - **An upstream that is an npm package or a GitHub release binary**, not a git commit. `upstream.yml` names the package (`npm:`) or the repo (`release:`) and pins one exact `version:`. Our Dockerfile installs that version (it gets it as the `VERSION` build arg). Renovate moves `version:` to upstream's newest release. When the license does not let us give out copies (Claude Code is "All rights reserved"), the image never holds the binary: a `start.d` step installs the pinned version on the box at start (see `images/claude-code`). Never change such a Dockerfile to install the package. A terminal app image builds `FROM ghcr.io/onmoose/moose-terminal` by tag and digest, like any base image. So a change to the base is published first, and Renovate then moves each app image's `FROM` in its own weekly pull request.
- **We build upstream's release, not a version we pick.** Follow the newest release tag. When upstream has no tags, follow the default branch. The versions inside the app (its runtime, its dependencies) are upstream's call, taken from its lockfiles. An old version is not a finding.
- **Upstream's own image wins.** When upstream starts to publish an image, moose switches to it and the folder here is deleted.

## Layout

```
images/<image>/
  upstream.yml   # where the source comes from, the tag inputs, and how to probe the result
  Dockerfile     # ours, only when upstream has none (else upstream.yml names upstream's)
  ...            # any file our Dockerfile needs; the build sees this folder as the `packaging` context
                 # (with no git upstream, the folder is also the build context)
  src/           # moose-terminal only: our own source
tools/
  build.py       # fetch, build, probe, and (with --push) publish one image
  plan.py        # print the CI matrix: which images a change rebuilds
  terminal_checks.py, terminal_container.py   # extra probe checks for terminal apps (see README)
  provider_check.py, provider_mock.py   # the provider check and its mock server (see README)
tests/terminal/<image>/   # fixtures for those checks: sample session files and expected.json
tests/provider/<image>/   # the driver and the user's config for the provider check
.github/workflows/build.yml   # PRs build and probe; a merge to main publishes and signs
renovate.json                 # keeps pinned commits, base images and actions current
```

One image per folder. Several images can share one upstream commit (the three `openfuse-*` images do). Renovate groups those so they move in one PR. Every upstream needs a `packageRules` group in `renovate.json` that matches its folders by path (see the OpenFuse group), with the weekly schedule. The group also pulls in the base images of our Dockerfiles. A base image change alone keeps the tag the same, so its PR fails CI until someone bumps `revision:`. Next to a commit move, the tag changes on its own. When a base image moves in a week where upstream does not, push a `revision:` bump to the Renovate branch.

## Commands

```bash
python3 tools/build.py <image>              # fetch, build, probe; loads into local docker, pushes nothing
python3 tools/build.py <image> --check-tag  # also fail if the tag is already published (what a PR runs)
python3 tools/plan.py <base-sha> <head-sha> # the matrix CI would build for this change
python3 tools/plan.py --all
```

Needs Docker with buildx and Python with PyYAML. Builds are `linux/amd64` only. **Never run `--push` by hand.** Only the `publish` job on `main` publishes, because it also signs the image and records where it came from.

**Run `tools/build.py` on every image you touch, and let the probe pass, before you open a PR.** CI runs the same probe again, but a local run shows the log lines and is faster to fix.

## The rules a change must hold

**A published tag is never overwritten.** The tag is `<ref>-moose.<revision>` for a followed tag, `git-<short sha>-moose.<revision>` for a followed branch, `<version>-moose.<revision>` for an npm package or a release, and the revision alone (`1`, `2`) for our own source. Boxes pin images by digest, so a changed image under an old tag would lie about what it is. If you change anything in a folder and the upstream commit (or `version:`) stays the same, bump `revision:`. CI fails the PR until you do (`plan.py` marks a changed folder `if_exists: fail`). When Renovate moves the commit or the version, the tag changes on its own, so reset nothing. A folder with our own source has no upstream to move its tag, so every change to it bumps `revision:`, a Renovate one too.

**The probe is moose's sandbox.** It runs the image with `--cap-drop ALL` and `no-new-privileges`, once as root and once as uid 10001, and fails a start binary that carries file capabilities. An image that fails is never pushed. Terminal apps also get the checks in `tools/terminal_checks.py` (commands, flags, login status, saved sessions, a session start; see `README.md`). An app that lists saved sessions needs fixtures in `tests/terminal/<image>/`, with made-up content only. A change there rebuilds that image with `if_exists: skip`, so it needs no `revision:` bump. Do not weaken the probe to get an image through. If the image cannot pass under these rules, it cannot run on a box either. The probe copies how the moose OS runs an app, so a change to that model in `onmoose/os` needs the same change in `tools/build.py`, in the same unit of work.

**An image that takes a provider from `*_CUSTOM_*` variables carries the provider check.** `build.py` refuses it without a `provider_check:` block (`README.md` # The provider check). When a new app version fails the check, fix our setup for the new config format. Do not loosen the check or merge without it: a green build would then publish an image where the user's provider is gone.

**`as:` narrows the probe only for a real reason.** Drop `root` from `as:` only when moose runs that app as its own service user, and say why in a comment (see `images/openfuse-web/upstream.yml`).

**Probe `env:` holds throwaway values only.** This repo is public. Use obvious fake values like `probe-only-...`. Never a real key, token or password.

**Keep `repo`, `ref_type`, `ref` and `commit` as the first four keys of `upstream.yml`, in that order, with `host:` or else `revision:` right after `commit:`.** Renovate finds them with a regex over that exact shape. A reordered file silently stops getting updates. The other kinds start the same way: `npm:` (quoted, since it starts with `@` or holds a `/`), then `version:`, then `revision:`; `release:`, then `version:`, then `revision:`; `source: own`, then `revision:`. `tools/build.py` reads the kind from the first key.

**Everything is pinned.** Upstream by full commit SHA, or by one exact `version:` for an npm package or a release. Base images in our Dockerfiles by tag and digest (`node:24.21.0-bookworm-slim@sha256:...`). A tool our Dockerfile downloads by an `ARG <NAME>_VERSION=` line with a `# renovate: datasource=<name> depName=<name>` comment right above it, and checked against the checksum file of that release (see `images/moose-terminal/Dockerfile`). GitHub Actions by commit SHA with the version in a comment. Renovate moves all of them. Never add a floating tag or `latest`.

**Upstream code never sees a secret.** The build runs upstream's code in BuildKit `RUN` steps, in the job that holds `packages: write`. Keep it that way: no `--secret`, no secret in `build_args`, no token in the build context. The registry login sits outside BuildKit on purpose (see the comment in `build.yml`).

**Explain every non-default choice in a comment next to it.** The existing folders do this: why a Dockerfile is ours, why the probe runs in live mode, why `EXPO_PUBLIC_API_URL=/`. The next reader has only the folder and upstream's repo, so the comment has to say what upstream does and why we differ.

**Our Dockerfile runs upstream's own build and start commands.** Use upstream's documented commands (`pnpm build:server`, `pnpm start`) and its lockfile (`--frozen-lockfile` or the same for its tool). Leave out the `USER` line unless the app needs one: moose picks the runtime identity and chowns the data dirs to it.

**Keep the docs and the code in step.** `README.md` # upstream.yml documents every key that `tools/build.py` reads. A new key, or a new check in `load()`, updates the README in the same change.

## Adding an image

1. Check that upstream truly publishes no image, and that its license lets us give out binaries. MIT, Apache 2, BSD, GPL and AGPL do. No license means no. For anything else (SSPL, BSL, Commons Clause, source-available), ask the user before you build.
2. Add `images/<image>/upstream.yml`, plus a `Dockerfile` if upstream has none (an npm package or a release always needs ours). Start with `revision: 1`. For a tag, `commit:` is the commit the tag points to. `git ls-remote <url> 'refs/tags/<ref>*'` prints two lines for an annotated tag: take the `^{}` line, not the tag's own SHA. `tools/build.py` fails on a tag SHA. Add a Renovate group for its upstream in `renovate.json` (see # Layout).
3. Run `tools/build.py <image>` until the probe passes as every identity in `as:`.
4. Open the PR. **A request to build an image is also a request to open its PR, so do not ask again.** Before you push, read the commit message and the PR body once more: the repo is public, so neither may name a private repo or its internals.
5. Merge the PR once CI passes and nothing is left to check. Stop and ask instead when CI fails, a probe needed a narrowed `as:`, or the change holds a call the user has not made yet (a license outside the list in step 1, a dropped service).
6. After the merge, check that the `publish` job on `main` passed. A box pulls without logging in, so that job also reads the new image with no login and fails when the package came out private. If it fails there, make the package public in its GitHub settings and run the workflow again for that image.

## Renovate pull requests

Renovate opens one PR per upstream each week (see # Layout). Handle each one like this:

1. CI is green: merge it. We build what upstream releases, so there is no upstream code to review.
2. CI fails with `already exists. Bump revision:`: the tag did not change (a base image moved, or upstream did not). Push a `revision:` bump to the Renovate branch, wait for CI, then merge.
3. CI fails in the build or the probe: do not merge. Find out why, and fix our packaging on the Renovate branch, or ask the user.
4. After each merge, check that the `publish` job on `main` passed. It also checks the anonymous pull (# Adding an image, step 6).

## How to write

These rules are the same across the moose repos (`onmoose/os` `CLAUDE.md` # Working style is the source). Keep them in step so a person moving between repos reads the same voice.

- **Write everything at CEFR B1 level.** Chat replies, commit messages, PR and issue bodies, docs, and code comments. Short sentences, common words, one idea per sentence. "Use", not "leverage". Exact names stay exact: a file path, a flag, a key, an error string or a version is never simplified.
- **No em dashes.** Anywhere. Use a colon, a comma, or two sentences. This is a forward rule: fix them in text you are already changing, do not sweep old text.
- **No line wrapping in markdown.** One continuous line per paragraph. Viewers reflow, and hard wraps make diffs harder to read.
- **Explain a technical term once, in plain words, the first time it appears.** "an SBOM (a list of what is inside)", then just "SBOM".
- **Issue and PR titles are short and active.** Lead with a verb: "Add the Foo image", "Bump openfuse-web to revision 2".
- **Do not narrate your own process.** Write the finding and its evidence, not the story of how you got there.
- **Skip small issues.** Raise a follow-up only for a real bug, a security risk, or something a user will hit. Guesses and nice-to-haves are noise. Say them in one line, or drop them.

## Working style

- **Project knowledge lives in checked-in files, never in a coding agent's local memory.** Anything worth remembering about this repo (a rule, a gotcha, why a folder looks the way it does) goes in this file, `README.md`, or a comment in the folder it is about.
- **Work on a branch off latest `main`.** `main` is the only long-lived branch. Never commit straight to it. Commit and push only when the user asks. A request to build an image counts as that ask, through to the merge (# Adding an image).
- **Work in the checked-out folder, not a worktree**, unless the folder has uncommitted work that a checkout would disturb.
- **Push back on tradeoffs; defer to product calls once made.**

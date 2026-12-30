# gha-pin: pinned GitHub Actions with a cooldown

`gha-pin` (this folder of nasmorn/actions; locally `~/dev/actions/gha-pin/gha-pin`) pins the GitHub Actions a repo uses to commit SHAs, moves the pins
forward only after a cooldown, reports what is stale, and audits what the pinned actions
pull in themselves. It is the standalone port of iac-tt's `./cli github-actions pin|update`
(same rules and flags), for any repo. In Roman's repos, Dependabot keeps the pins current
week to week (see "Updates: Dependabot"); gha-pin does the first pinning, the weekly report
and the nested audit, which no update tool does. Python 3
stdlib only, so it runs on any machine and runner with `python3` (≥ 3.8). Tests, from the
repo root: `python3 gha-pin/test_gha_pin.py` (CI: `.github/workflows/gha-pin-test.yml`,
which also runs the action on nasmorn/actions itself).

Files: `gha-pin` (the tool), `action.yml` (the report action), `test_gha_pin.py`,
`templates/dependabot.yml` and `templates/gha-pin-report.yml` (what each repo gets).

## Why pins

Actions have no lockfile. `uses: actions/checkout@v4` runs whatever the tag `v4` points
at when the job starts, and tags can be moved: whoever controls the action's repo (or
steals its maintainer's token) controls what runs in your CI, with your secrets and your
deploy role (the tj-actions/changed-files compromise in 2025 retagged every version). A
40-hex commit SHA cannot be moved. The version stays in a comment, which `update` reads:

    uses: actions/checkout@v4   ->   uses: actions/checkout@11d5960a3267…7262 # v4

## Usage

Run it in the repo (or pass `--repo PATH`). It scans `.github/` (workflows and local
composite actions) and a root `action.yml`; pass files or directories to scan others.

    gha-pin pin                 # pin every third-party ref on a tag or branch; idempotent
    gha-pin check               # = pin --check: list unpinned refs, exit 1 if any, write nothing
    gha-pin update              # dry run: which pins would move (and which are held)
    gha-pin update --force      # write those moves
    gha-pin update --allow-major --action docker/login-action --force   # one action, across majors
    gha-pin report              # Markdown report, changes nothing (the CI action runs this)
    gha-pin audit               # only the nested audit (below); --fail exits 1 on a finding

Common flags: `--min-age-hours N` (cooldown, default 72), `--include-first-party`,
`--owner OWNER`, `--anonymous`. Skipped: local refs (`./…`), `docker://` images, and refs
already at a SHA (`pin` only fills in missing pins; `update` moves them).

### The cooldown rule

`update` lists the action's release tags (semver only: `v4`, `v4.2`, `v4.2.1`; no
pre-releases), keeps the current major unless `--allow-major`, and walks them newest
first. It takes the newest tag whose commit is at least `--min-age-hours` old (committer
date, default 72 h). A newer tag inside the cooldown is reported as **held** and picked up
by a later run. A malicious release is usually spotted and pulled within hours; waiting
three days means you rarely run one. The committer date is set by whoever makes the commit, so a
backdated malicious commit would pass; the cooldown is a second line behind the pins, not
a guarantee. It never downgrades, and writes only when the SHA
changes (a `# v4` pin already on the newest `v4.x` commit stays as it is).

A pin whose label is not semver (a branch, `# main`) follows that ref: it moves to the
branch's current commit once that commit is past the cooldown.

### First-party refs

Refs of the repo's own GitHub owner (in a nasmorn repo: `nasmorn/actions/…@main`) are left
alone by default and listed as first-party: changes to Roman's shared workflows reach every
repo at once, and they are not a third party's tag. `--include-first-party` pins and
updates them too. The owner comes from `origin` (`--owner` overrides).

### GitHub access

The first that applies:

1. `$GH_TOKEN` or `$GITHUB_TOKEN`: REST directly (CI, or an explicit token).
2. `gh api` with `GH_REPO` set to the scanned repo. In an agent session (`AGENTGH_CAP`
   set) it runs agentgh's wrapper, `/usr/local/libexec/agentgh/bin/gh`, by its full path:
   there `gh` is a shell function, which a subprocess never sees, and the plain gh on PATH
   has no login. The wrapper hands out that project's token (an App token for the repo, which can read public
   action repos); for Roman it is his own `gh` login. Without `GH_REPO`, agentgh would ask
   for a token for `actions/checkout`, which no policy grants.
3. `--anonymous` or no `gh`: unauthenticated REST, 60 requests an hour.

A ref it cannot resolve is named with the reason (not found: tag deleted, typo, or a
private repo this token cannot read; 401 bad token; rate limited; an agentgh refusal); the
other refs are still done, and the exit code is 2. Exit 1: `check` or
`report --fail-on-unpinned` found unpinned refs, or bad usage.

### The nested audit

Pinning `owner/action@<sha>` freezes that action's own files, not what it pulls in. The
2025 tj-actions/changed-files compromise came that way: reviewdog/action-setup was
compromised, a tj-actions action used it by tag, and the token leaked there was used to
retag changed-files. Neither Dependabot nor Renovate looks inside the actions you use.

`audit` (and `report`, unless `--no-nested`) reads each action's `action.yml` at the
pinned commit (or the reusable workflow file), recurses through composite actions and
reusable workflows, and reports:

- **nested actions not on a SHA** (`uses: other/action@v1` inside a composite action);
- **Docker images on a tag, not a digest**: `docker://image:tag`, `image:` (including job
  containers and services in reusable workflows), and `FROM` in the action's Dockerfile;
- **run steps that download and run something**, heuristically: curl, wget,
  Invoke-WebRequest, `| sh`, `npx`, `npm install -g`, `pip install`, `go install`,
  `gem install`.

JavaScript actions (`using: node24`) ship their code in the pinned commit; what they
download at run time (setup-* actions fetching tools) is not visible to a static check.
A finding is the action author's to fix: pick another action, pin a fork, or accept it.
`--fail-on-nested` (report) or `--fail` (audit) exit 1 on the first two kinds. Files that
can't be read are listed as "could not audit" and don't change the report's exit code.

Examples found: getsentry/action-release runs `docker://ghcr.io/getsentry/action-release-image:3.9.2`
(a tag), ddev/github-action-setup-ddev downloads and runs `https://ddev.com/install.sh`.

## Updates: Dependabot

Each repo gets `.github/dependabot.yml` from `templates/dependabot.yml` (Dependabot has no
shared or inherited config, so the file lives in each repo): github-actions, weekly
on Mondays, `cooldown: default-days: 3`, minor and patch grouped into one PR, majors ignored
(the report lists them), `nasmorn/*` ignored. Dependabot updates SHA pins and their
`# vX` comments, but never pins a tag ref itself: `gha-pin pin` does the first pinning.

Why Dependabot and not Renovate (checked 2026-12-27 in both codebases): both do pins and a
cooldown; Dependabot needs no App or token with write access to the repos, and its PR runs
get only the Dependabot secrets, not the repo's. Renovate's extra (a shared preset, a
dependency dashboard) is covered by the report. Both date a release by the GitHub Release's
`published_at` when there is one (Renovate: the later of that and the tag date; Dependabot:
that first), else by the tag or commit date, which can be backdated. gha-pin's own
`update` uses the commit date only.

## The report in CI

`nasmorn/actions/gha-pin` is a composite action (`action.yml` here) that runs `gha-pin
report` from this folder. It writes the report to the job summary and changes nothing. Inputs: `min-age-hours` (72), `include-first-party` (false),
`fail-on-unpinned` (false), `nested` (true), `fail-on-nested` (false), `path` (.),
`token` (`github.token`).

A repo calls it from `.github/workflows/gha-pin-report.yml` (template:
`templates/gha-pin-report.yml`): on `workflow_dispatch` and weekly (Mondays 06:23 UTC),
`permissions: contents: read`, checkout without persisted credentials, then

    - uses: nasmorn/actions/gha-pin@<sha> # main

pinned like everything else. nasmorn/actions already lets Roman's repos use its workflows;
the same access setting covers actions. To move that pin, edit the SHA by hand, or run
`gha-pin update --include-first-party --action nasmorn/actions --force` (which also pins the
repo's other `nasmorn/actions` refs).

When you change `gha-pin`: run the tests, bump `VERSION`; repos pick it up when they move
their `nasmorn/actions/gha-pin` pin.

# Actions

This repo contains shared Github actions in `/workflows`

## Templates

- `templates/rails/`: browser specs with Playwright for Rails apps (`test-rails.yml` with `browser: true`); see its README.

## CDK diff

`cdk-diff.yml` posts each stack's AWS changes as a comment on a pull request. It updates the comment on every push, and fails the check when a change would destroy or replace a resource whose type isn't in `ALLOWED_DESTROY_TYPES`. It expects the CDK app in `cdk/` with a `package-lock.json`. Adapted from thrilltech's `aws-thrilltech-deploy`.

The commenting action, `corymhall/cdk-diff-action`, is vendored in `cdk-diff-action/` and checked against upstream (`cdk-diff-action/VENDORED.md`). The workflow's other actions are pinned to commit SHAs.

In the calling repo, `.github/workflows/cdk-diff.yml`:

```yaml
name: CDK diff
on:
  pull_request:
    branches: [main]
jobs:
  diff:
    uses: nasmorn/actions/.github/workflows/cdk-diff.yml@main
    with:
      AWS_REGION: eu-central-1
      # STACK_SELECTOR: 'Imagor*'   # default: all stacks
    permissions:
      contents: read
      packages: read
      pull-requests: write
    secrets: inherit
```

The credentials need read access to CloudFormation and the CDK bootstrap roles. By default the action diffs through a change set, which it creates and then deletes; the change set is never executed.

## CDK deploy on merge

`cdk-deploy-all.yml` deploys every stack of the CDK app in `cdk/` (or those `STACK_SELECTOR` matches). Run it on each push to `main`: stacks without changes are no-ops. Deploys are serialized per repository and never cancelled mid-way. It runs with `--require-approval never`, so review happens on the pull request, through `cdk-diff.yml`.

In the calling repo, `.github/workflows/cdk-deploy.yml`:

```yaml
name: CDK deploy
on:
  push:
    branches: [main]
  workflow_dispatch:
jobs:
  deploy:
    uses: nasmorn/actions/.github/workflows/cdk-deploy-all.yml@main
    with:
      AWS_REGION: eu-central-1
      # STACK_SELECTOR: 'Imagor*'   # default: all stacks
    permissions:
      contents: read
      packages: read
    secrets: inherit
```

The credentials need to assume the CDK bootstrap roles (deploy, file publishing, lookup).

# Actions

This repo contains shared Github actions in `/workflows`

## Templates

- `templates/rails/`: browser specs with Playwright for Rails apps (`test-rails.yml` with `browser: true`); see its README.

## AWS credentials

The AWS workflows (`cdk-diff`, `cdk-deploy-all`, `cdk-deploy`, `cdk-ecr-deploy`, `ecr-push`, `build-rails-push-ecr`) take an IAM role through GitHub's OIDC provider, so the calling repository holds no AWS keys:

```yaml
    with:
      AWS_ROLE_ARN: arn:aws:iam::067362238841:role/<repo>-github-deploy
    permissions:
      id-token: write   # with whatever else the workflow needs, as below
```

infra-cdk's `GithubAccessStack` defines the roles: `<repo>-github-deploy`, which only the repository's deploy branch can assume, and for infra-cdk's pull requests `infra-cdk-github-diff`, with `DIFF_METHOD: template-only` (see below). Without `AWS_ROLE_ARN` they still use the `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` secrets, which are being phased out.

While both work, these workflows have no `permissions` block of their own: a nested job that asks for `id-token: write` fails to start in a caller that doesn't grant it. So the job gets the caller's permissions. Give the calling job only what it needs.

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
      AWS_ROLE_ARN: arn:aws:iam::067362238841:role/infra-cdk-github-diff
      DIFF_METHOD: template-only
      # STACK_SELECTOR: 'Imagor*'   # default: all stacks
    permissions:
      contents: read
      packages: read
      pull-requests: write
      id-token: write
```

By default (`DIFF_METHOD: change-set`) the action diffs through a change set, which it creates and then deletes without executing it. That needs the CDK deploy role, which can also execute change sets, and a pull request runs its branch's code with these credentials before review. So pull requests use `template-only`, which compares the deployed templates. It still flags replacements, so `ALLOWED_DESTROY_TYPES` keeps working.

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
      AWS_ROLE_ARN: arn:aws:iam::067362238841:role/infra-cdk-github-deploy
      # STACK_SELECTOR: 'Imagor*'   # default: all stacks
    permissions:
      contents: read
      packages: read
      id-token: write
```

The role needs to assume the CDK bootstrap roles (deploy, file publishing, lookup). With a role, the credentials last 2 hours, for long deploys (an RDS change).

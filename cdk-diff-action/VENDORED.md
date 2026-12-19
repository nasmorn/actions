# Vendored: corymhall/cdk-diff-action v2.0.9

This is a copy of https://github.com/corymhall/cdk-diff-action at tag v2.0.9, commit
`ad67041313333f7f2bd26b33f18fb134610a971e` (Apache-2.0, see LICENSE). It's kept here so
that `cdk-diff.yml` runs fixed code: no upstream push, re-tag or dependency release can
change it.

Copied unchanged: `action.yml`, `LICENSE`, `db.json.gz` (the bundle reads it from
`dist/../db.json.gz`) and `dist/`, the prebuilt bundle with all its npm dependencies inside.

## Checked when copied (2026-12-19)

- Every file here is byte-identical to the upstream commit.
- The upstream `dist/` was rebuilt from that commit's source and `package-lock.json`
  (`npm ci --ignore-scripts && tsc --build && ncc build --external fsevents --source-map --license licenses.txt`).
  The result was the same, apart from CRLF line endings that upstream's `.gitattributes`
  turns into LF. So the bundle holds nothing beyond the source and its locked dependencies.
- `db.json.gz` is the same file as `@aws-cdk/aws-service-spec/db.json.gz` from the lockfile.

## Updating

1. Clone upstream, check out the new release's commit and read the changes since this one.
2. Repeat the checks above.
3. Replace these files with the new ones, and update the tag and commit here.

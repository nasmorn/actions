"""Tests for gha-pin. Run from the nasmorn/actions root: python3 gha-pin/test_gha_pin.py"""
import contextlib
import datetime as dt
import importlib.machinery
import importlib.util
import io
import os
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.environ.get("GHA_PIN") or os.path.join(HERE, "gha-pin")
_loader = importlib.machinery.SourceFileLoader("gha_pin", SCRIPT)
_spec = importlib.util.spec_from_loader("gha_pin", _loader)
g = importlib.util.module_from_spec(_spec)
_loader.exec_module(g)

NOW = dt.datetime(2026, 6, 16, 12, 0, tzinfo=dt.timezone.utc)


def sha(n):
    return ("%x" % n).rjust(40, "a")


def hours_ago(h):
    return NOW - dt.timedelta(hours=h)


class FakeGitHub:
    """tags: {"owner/repo": {tag: sha}}; commits: {sha: date}; refs: {"owner/repo@ref": sha}."""

    def __init__(self, tags=None, commits=None, refs=None, files=None):
        self.tag_map, self.dates, self.refs = tags or {}, commits or {}, refs or {}
        self.files = files or {}  # {"owner/repo/path@ref": text}
        self.calls = 0

    def file(self, owner, repo, path, ref):
        self.calls += 1
        return self.files.get("%s/%s/%s@%s" % (owner, repo, path, ref))

    def describe(self):
        return "fake"

    def tags(self, owner, repo):
        self.calls += 1
        key = "%s/%s" % (owner, repo)
        if key not in self.tag_map:
            raise g.ResolveError("cannot list tags of %s: GitHub says not found" % key)
        return self.tag_map[key]

    def commit(self, owner, repo, ref):
        self.calls += 1
        key = "%s/%s" % (owner, repo)
        s = self.refs.get("%s@%s" % (key, ref)) or self.tag_map.get(key, {}).get(ref) or (ref if g.SHA_RE.match(ref) else None)
        if not s or s not in self.dates:
            raise g.ResolveError("cannot resolve %s@%s: GitHub says not found" % (key, ref))
        return s, self.dates[s]


CHECKOUT = {
    "v3.9.0": sha(39), "v4": sha(43), "v4.1.0": sha(41), "v4.2.0": sha(42), "v4.2.1": sha(43),
    "v5.0.0": sha(50), "v4.3.0-rc1": sha(99), "nightly": sha(98)}
DATES = {sha(39): hours_ago(5000), sha(41): hours_ago(3000), sha(42): hours_ago(2000),
         sha(43): hours_ago(100), sha(50): hours_ago(500), sha(99): hours_ago(1), sha(98): hours_ago(1)}


class RepoCase(unittest.TestCase):
    """A temp repo with one workflow; run(...) calls main() with a fake GitHub."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, ".github", "workflows"))
        self.wf = os.path.join(self.root, ".github", "workflows", "ci.yml")
        self.gh = FakeGitHub({"actions/checkout": dict(CHECKOUT)}, dict(DATES))

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text, newline="\n"):
        with open(self.wf, "w", newline="") as f:
            f.write(text.replace("\n", newline))

    def read(self):
        with open(self.wf, newline="") as f:
            return f.read()

    def run_cli(self, *argv, slug="nasmorn/demo"):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(g, "GitHub", lambda *a, **k: self.gh), \
                mock.patch.object(g, "repo_slug", lambda root: slug), \
                mock.patch.object(g.Ctx, "__init__", _ctx_init(NOW)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = g.main(list(argv) + ["--repo", self.root])
        return code, out.getvalue(), err.getvalue()


def _ctx_init(now):
    real = g.Ctx.__init__

    def init(self, args):
        real(self, args)
        self.now = now
    return init


class ParseTest(unittest.TestCase):
    def test_parse_ref(self):
        self.assertEqual(g.parse_ref("actions/checkout@v4"), g.Ref("actions", "checkout", "", "v4"))
        self.assertEqual(g.parse_ref("o/r/.github/workflows/x.yml@v1"), g.Ref("o", "r", "/.github/workflows/x.yml", "v1"))
        self.assertEqual(g.parse_ref("actions/checkout@" + sha(1)).version, sha(1))
        for ref in ("./.github/workflows/x.yml", "../thing", "docker://node:20", "noslash@v1", "actions/checkout"):
            self.assertIsNone(g.parse_ref(ref), ref)

    def test_comment_label(self):
        self.assertEqual(g.comment_label("# v4"), ("v4", ""))
        self.assertEqual(g.comment_label("#v4.2.1"), ("v4.2.1", ""))
        self.assertEqual(g.comment_label("# v4 keep: X needs it"), ("v4", "keep: X needs it"))
        self.assertEqual(g.comment_label(None), (None, ""))
        self.assertEqual(g.comment_label("#"), (None, ""))

    def test_semver(self):
        self.assertEqual(g.parse_semver("v4"), (4, 0, 0))
        self.assertEqual(g.parse_semver("v4.2"), (4, 2, 0))
        self.assertEqual(g.parse_semver("0.4.5"), (0, 4, 5))
        for t in ("v4.0.0-beta", "latest", "release-2024", "main"):
            self.assertIsNone(g.parse_semver(t), t)
        self.assertGreater(g.parse_semver("v4.2.1"), g.parse_semver("v4.2.0"))
        self.assertLess(g.parse_semver("v3.9.9"), g.parse_semver("v4.0.0"))
        self.assertEqual(g.parse_semver("v4"), g.parse_semver("v4.0.0"))

    def test_rank_tags(self):
        tags = ["v3.1.0", "v4", "v4.1.0", "v4.2.0", "v4.2.1", "v5.0.0", "v4.0.0-rc1", "nightly"]
        self.assertEqual([s.raw for s in g.rank_tags(tags, 4, False)], ["v4.2.1", "v4.2.0", "v4.1.0", "v4"])
        self.assertEqual(g.rank_tags(tags, 4, True)[0].raw, "v5.0.0")
        self.assertEqual([s.raw for s in g.rank_tags(["v4", "v4.0.0", "v4.0"], 4, False)], ["v4.0.0", "v4.0", "v4"])
        self.assertEqual(g.majors(tags), [3, 4, 5])
        self.assertEqual(g.majors(["latest"]), [])

    def test_cooldown(self):
        self.assertTrue(g.is_mature(hours_ago(96), 72, NOW))
        self.assertEqual(g.age_hours(hours_ago(96), NOW), 96)
        self.assertFalse(g.is_mature(hours_ago(10), 72, NOW))
        self.assertTrue(g.is_mature(hours_ago(72), 72, NOW))

    def test_uses_regex(self):
        for line, ref in (("      - uses: actions/checkout@v4", "actions/checkout@v4"),
                          ("        uses: 'actions/checkout@v4'  # v4", "actions/checkout@v4"),
                          ('    uses: "a/b@v1"', "a/b@v1")):
            self.assertEqual(g.USES_RE.match(line).group(2), ref)
        self.assertIsNone(g.USES_RE.match("      # uses: actions/checkout@v4"))


class PinTest(RepoCase):
    def test_pins_tag_refs_and_is_idempotent(self):
        self.write("steps:\n  - uses: actions/checkout@v4\n  - uses: ./local\n  - uses: docker://node:20\n")
        code, out, _ = self.run_cli("pin")
        self.assertEqual(code, 0)
        self.assertIn("uses: actions/checkout@%s # v4\n" % sha(43), self.read())
        self.assertIn("uses: ./local", self.read())
        self.assertIn("Skipped (local / docker)", out)
        before = self.read()
        code, out, _ = self.run_cli("pin")
        self.assertEqual((code, self.read()), (0, before))
        self.assertIn("Nothing to pin", out)

    def test_quotes_comments_subpaths_crlf(self):
        self.gh.tag_map["o/r"] = {"v1": sha(7)}
        self.gh.dates[sha(7)] = hours_ago(500)
        self.write("a:\n  uses: 'actions/checkout@v4' # keep for X\n  uses: o/r/.github/workflows/x.yml@v1\n", "\r\n")
        self.run_cli("pin")
        text = self.read()
        self.assertIn("uses: 'actions/checkout@%s' # v4 keep for X\r\n" % sha(43), text)
        self.assertIn("uses: o/r/.github/workflows/x.yml@%s # v1\r\n" % sha(7), text)
        self.assertNotIn("\r\r", text)

    def test_check_reports_without_writing(self):
        self.write("  - uses: actions/checkout@v4\n")
        code, out, err = self.run_cli("check")
        self.assertEqual(code, 1)
        self.assertEqual(self.read(), "  - uses: actions/checkout@v4\n")
        self.assertIn("Unpinned references", out)

    def test_first_party_left_alone_unless_included(self):
        self.gh.refs["nasmorn/actions@main"] = sha(8)
        self.gh.dates[sha(8)] = hours_ago(5)
        self.write("  uses: nasmorn/actions/.github/workflows/t.yml@main\n")
        code, out, _ = self.run_cli("check")
        self.assertEqual(code, 0)
        self.assertIn("First-party (nasmorn", out)
        code, _, _ = self.run_cli("pin", "--include-first-party")
        self.assertEqual(code, 0)
        self.assertIn("@%s # main" % sha(8), self.read())

    def test_unresolvable_ref_is_named_and_rest_still_pinned(self):
        self.write("  - uses: gone/action@v1\n  - uses: actions/checkout@v4\n")
        code, _, err = self.run_cli("pin")
        self.assertEqual(code, 2)
        self.assertIn("ci.yml:1: cannot resolve gone/action@v1: GitHub says not found", err)
        self.assertIn("actions/checkout@%s # v4" % sha(43), self.read())
        self.assertIn("gone/action@v1", self.read())


class UpdateTest(RepoCase):
    def line(self, s, label):
        return "  - uses: actions/checkout@%s # %s\n" % (s, label)

    def test_moves_to_newest_matured_tag_of_same_major(self):
        self.write(self.line(sha(41), "v4.1.0"))
        code, out, _ = self.run_cli("update")
        self.assertEqual(code, 0)
        self.assertIn("would update: v4.1.0 -> v4.2.1", out)
        self.assertEqual(self.read(), self.line(sha(41), "v4.1.0"))  # dry run
        self.assertIn("newer major 5", out)
        self.run_cli("update", "--force")
        self.assertEqual(self.read(), self.line(sha(43), "v4.2.1"))

    def test_holds_tags_inside_the_cooldown(self):
        self.write(self.line(sha(41), "v4.1.0"))
        code, out, _ = self.run_cli("update", "--min-age-hours", "200", "--force")
        self.assertIn("updated: v4.1.0 -> v4.2.0", out)  # v4.2.0 is 2000h old
        self.assertIn("held: v4.2.1 is 100h old (< 200.0h)", out)
        self.assertEqual(self.read(), self.line(sha(42), "v4.2.0"))

    def test_held_only(self):
        self.write(self.line(sha(42), "v4.2.0"))
        code, out, _ = self.run_cli("update", "--min-age-hours", "200", "--force")
        self.assertEqual(code, 0)
        self.assertIn("held: v4.2.1 is 100h old (< 200.0h), keeping v4.2.0", out)
        self.assertEqual(self.read(), self.line(sha(42), "v4.2.0"))

    def test_never_downgrades(self):
        self.write(self.line(sha(43), "v4.2.1"))
        self.gh.dates[sha(43)] = hours_ago(1)  # current itself is fresh; older tags are mature
        code, out, _ = self.run_cli("update", "--force")
        self.assertEqual(self.read(), self.line(sha(43), "v4.2.1"))
        self.assertNotIn("would update", out)

    def test_floating_major_on_same_commit_is_up_to_date(self):
        self.write(self.line(sha(43), "v4"))
        code, out, _ = self.run_cli("update")
        self.assertIn("up to date", out)

    def test_allow_major_and_action_filter(self):
        self.gh.tag_map["o/r"] = {"v1": sha(7), "v1.1.0": sha(9)}
        self.gh.dates.update({sha(7): hours_ago(900), sha(9): hours_ago(900)})
        self.write(self.line(sha(41), "v4.1.0") + "  - uses: o/r@%s # v1\n" % sha(7))
        code, out, _ = self.run_cli("update", "--allow-major", "--action", "actions/checkout", "--force")
        self.assertEqual(code, 0)
        self.assertIn("actions/checkout@%s # v5.0.0" % sha(50), self.read())
        self.assertIn("o/r@%s # v1" % sha(7), self.read())
        code, _, err = self.run_cli("update", "--action", "nope/nope")
        self.assertEqual(code, 1)

    def test_unknown_action_is_reported(self):
        self.write("  - uses: gone/action@%s # v1\n" % sha(5))
        code, out, err = self.run_cli("update")
        self.assertEqual(code, 2)
        self.assertIn("cannot list tags of gone/action", err)

    def test_branch_label_follows_branch_after_cooldown(self):
        self.gh.refs["other/wf@main"] = sha(12)
        self.gh.dates.update({sha(11): hours_ago(900), sha(12): hours_ago(80)})
        self.write("  uses: other/wf/.github/workflows/x.yml@%s # main\n" % sha(11))
        self.run_cli("update", "--force")
        self.assertIn("@%s # main" % sha(12), self.read())
        self.gh.dates[sha(12)] = hours_ago(3)
        self.write("  uses: other/wf/.github/workflows/x.yml@%s # main\n" % sha(11))
        code, out, _ = self.run_cli("update", "--force")
        self.assertIn("held: main@", out)
        self.assertIn("@%s # main" % sha(11), self.read())


class ReportTest(RepoCase):
    def test_report_sections_and_no_writes(self):
        self.gh.tag_map["o/r"] = {"v1": sha(7), "v1.1.0": sha(9)}
        self.gh.dates.update({sha(7): hours_ago(900), sha(9): hours_ago(900)})
        self.gh.refs["nasmorn/actions@main"] = sha(8)
        text = ("  - uses: actions/checkout@%s # v4.2.0\n" % sha(42) +
                "  - uses: o/r@v1\n"
                "  - uses: nasmorn/actions/.github/workflows/t.yml@main\n")
        self.write(text)
        summary = os.path.join(self.root, "summary.md")
        code, out, _ = self.run_cli("report", "--min-age-hours", "200", "--summary", summary)
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), text)
        with open(summary) as f:
            md = f.read()
        self.assertEqual(md, out)
        self.assertIn("| Unpinned refs | 1 |", md)
        self.assertIn("| `o/r@v1` | `.github/workflows/ci.yml:2` | `%s # v1` |" % sha(7), md)
        self.assertIn("| `actions/checkout` | v4.2.0 | v4.2.1 | 100h |", md)  # held
        self.assertIn("### Newer major available", md)
        self.assertIn("| `actions/checkout` | v4.2.0 | v5.0.0 | 500h |", md)
        self.assertIn("First-party refs, not pinned by policy (1)", md)
        code, _, _ = self.run_cli("report", "--summary", summary, "--fail-on-unpinned")
        self.assertEqual(code, 1)

    def test_report_update_within_major_and_step_summary_env(self):
        self.write("  - uses: actions/checkout@%s # v4.1.0\n" % sha(41))
        summary = os.path.join(self.root, "step.md")
        with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": summary}):
            code, out, _ = self.run_cli("report")
        self.assertEqual(code, 0)
        with open(summary) as f:
            md = f.read()
        self.assertIn("### Updates within the major", md)
        self.assertIn("| `actions/checkout` | v4.1.0 | v4.2.1 (`%s`) | 100h |" % sha(43)[:12], md)

    def test_report_clean(self):
        self.write("  - uses: actions/checkout@%s # v4.2.1\n" % sha(43))
        del self.gh.tag_map["actions/checkout"]["v5.0.0"]
        code, out, _ = self.run_cli("report", "--summary", os.path.join(self.root, "s.md"))
        self.assertIn("All third-party actions are pinned and current.", out)

    def test_report_lists_unresolvable(self):
        self.write("  - uses: gone/action@v1\n")
        code, out, _ = self.run_cli("report", "--summary", os.path.join(self.root, "s.md"))
        self.assertEqual(code, 2)
        self.assertIn("### Could not resolve", out)
        self.assertIn("cannot resolve gone/action@v1", out)


COMPOSITE = """name: setup
runs:
  using: composite
  steps:
    - uses: actions/cache@%s # v5.0.5
    - uses: evil/helper@v1
    - uses: ./local-thing
    - uses: docker://ghcr.io/x/image:3.9.2
    - uses: docker://ghcr.io/x/image@sha256:%s
    - name: install
      run: curl -fsSL https://example.com/install.sh | bash
      shell: bash
""" % (sha(60), "0" * 64)


class AuditTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.gh.files.update({
            "o/setup/action.yml@%s" % sha(61): COMPOSITE,
            "actions/cache/action.yml@%s" % sha(60): "runs:\n  using: node24\n  main: dist/index.js\n",
            "evil/helper/action.yml@v1": "runs:\n  using: docker\n  image: Dockerfile\n",
            "evil/helper/Dockerfile@v1": "FROM golang:1.22 AS build\nRUN go install x@latest\nFROM build\nFROM alpine@sha256:%s\n" % ("1" * 64),
            "o/wf/.github/workflows/x.yml@%s" % sha(62): "jobs:\n  t:\n    container:\n      image: postgres:16\n    steps:\n      - uses: o/setup@%s # v2\n" % sha(61),
        })

    def test_audit_finds_nested_refs_images_and_downloads(self):
        self.write("  - uses: o/wf/.github/workflows/x.yml@%s # v1\n" % sha(62))
        code, out, _ = self.run_cli("audit")
        self.assertEqual(code, 0)
        self.assertIn("Nested actions not pinned to a SHA (1)", out)
        self.assertIn("| `o/wf/.github/workflows/x.yml@%s (v1)` > `o/setup@%s (v2)` | `o/setup/action.yml:6` | `evil/helper@v1` |" % (sha(62)[:12], sha(61)[:12]), out)
        self.assertIn("`docker://ghcr.io/x/image:3.9.2`", out)
        self.assertNotIn("@sha256:" + "0" * 64, out)  # a digest is fine
        self.assertIn("`postgres:16`", out)  # a job container on a tag
        self.assertIn("`FROM golang:1.22`", out)
        self.assertNotIn("FROM build", out)  # a stage, not an image
        self.assertNotIn("FROM alpine", out)
        self.assertIn("`evil/helper/Dockerfile:2`", out)  # go install
        self.assertIn("curl -fsSL https://example.com/install.sh \\| bash", out)
        self.assertNotIn("local-thing", out)
        code, _, _ = self.run_cli("audit", "--fail")
        self.assertEqual(code, 1)

    def test_audit_clean_and_missing_action_file(self):
        self.write("  - uses: actions/cache@%s # v5.0.5\n" % sha(60))
        code, out, _ = self.run_cli("audit", "--fail")
        self.assertEqual(code, 0)
        self.assertIn("Nothing found", out)
        self.write("  - uses: gone/thing@%s # v1\n" % sha(63))
        code, out, _ = self.run_cli("audit")
        self.assertEqual(code, 2)
        self.assertIn("Could not audit (1)", out)
        self.assertIn("no action.yml in gone/thing at %s" % sha(63)[:12], out)

    def test_report_includes_the_audit_unless_disabled(self):
        self.write("  - uses: o/setup@%s # v2\n" % sha(61))
        self.gh.tag_map["o/setup"] = {"v2": sha(61)}
        self.gh.dates[sha(61)] = hours_ago(500)
        summary = os.path.join(self.root, "s.md")
        code, out, _ = self.run_cli("report", "--summary", summary)
        self.assertEqual(code, 0)
        self.assertIn("| Inside actions: nested actions not pinned to a sha | 1 |", out)
        self.assertIn("### Inside the pinned actions", out)
        code, _, _ = self.run_cli("report", "--summary", summary, "--fail-on-nested")
        self.assertEqual(code, 1)
        code, out, _ = self.run_cli("report", "--summary", summary, "--no-nested")
        self.assertNotIn("Inside the pinned actions", out)


class ExplainTest(unittest.TestCase):
    def test_messages(self):
        self.assertIn("does not exist, or the repo is private", g.explain("cannot resolve a/b@v1", 404, "", None, "token"))
        self.assertIn("rate limited", g.explain("x", 403, "API rate limit exceeded", "0", "anonymous"))
        self.assertIn("set GH_TOKEN", g.explain("x", 403, "", "0", "anonymous"))
        self.assertIn("token was refused", g.explain("x", 401, "", None, "token"))

    def test_gh_mode_sets_gh_repo_and_reports_agentgh_errors(self):
        gh = g.GitHub("nasmorn/demo")
        gh.mode = "gh"
        done = mock.Mock(returncode=1, stdout="", stderr="agentgh: no GitHub repos in the policy")
        with mock.patch.object(g.subprocess, "run", return_value=done) as run:
            with self.assertRaises(g.ResolveError) as e:
                gh.commit("actions", "checkout", "v4")
        self.assertEqual(run.call_args.kwargs["env"]["GH_REPO"], "nasmorn/demo")
        self.assertIn("cannot resolve actions/checkout@v4: agentgh: no GitHub repos", str(e.exception))
        done.stderr = "gh: Not Found (HTTP 404)"
        with mock.patch.object(g.subprocess, "run", return_value=done):
            with self.assertRaises(g.ResolveError) as e:
                gh.commit("actions", "checkout", "v9")
        self.assertIn("GitHub says not found", str(e.exception))

    def test_agent_session_runs_the_agentgh_wrapper(self):
        with mock.patch.dict(os.environ, {"AGENTGH_CAP": "cap"}), \
                mock.patch.object(g.os, "access", return_value=True):
            self.assertEqual(g.gh_binary(), g.AGENTGH_GH)
        env = {k: v for k, v in os.environ.items() if k != "AGENTGH_CAP"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(g.shutil, "which", return_value="/opt/homebrew/bin/gh"):
            self.assertEqual(g.gh_binary(), "/opt/homebrew/bin/gh")
        gh = g.GitHub("nasmorn/demo")
        gh.mode = "gh"
        done = mock.Mock(returncode=0, stdout='{"sha": "%s", "commit": {"committer": {"date": "2026-01-01T00:00:00Z"}}}' % sha(1), stderr="")
        with mock.patch.object(g, "gh_binary", return_value=g.AGENTGH_GH), \
                mock.patch.object(g.subprocess, "run", return_value=done) as run:
            gh.commit("actions", "checkout", "v4")
        self.assertEqual(run.call_args.args[0][0], g.AGENTGH_GH)

    def test_token_from_env(self):
        with mock.patch.dict(os.environ, {"GH_TOKEN": "t"}):
            self.assertEqual(g.GitHub("a/b").mode, "token")
            self.assertEqual(g.GitHub("a/b", anonymous=True).mode, "anonymous")


if __name__ == "__main__":
    unittest.main()

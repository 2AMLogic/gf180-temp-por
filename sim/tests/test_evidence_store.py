"""Fail-closed behaviour of the artifact-store evidence writer and reader (DR-030, #765)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR))

from harness import cliutil, evidence_store as es, report  # noqa: E402
from testutil import fake_klt_get, stored_manifest  # noqa: E402

URI = "artifact:evidence/owner__repo/ab/" + "ab" * 32


BULK_HELP = "--name NAME  --name-prefix PREFIX  --name-root DIR"


def fake_put(fail_on=None, help_text=BULK_HELP):
    """A stand-in for ``klt artifact put`` that names each file the way
    ``--name-prefix``/``--name-root`` do and appends to the --manifest file.
    A ``help_text`` without those flags stands for an older client, which
    rejects them and takes one ``--name`` per file."""
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[-1] == "--help":
            return subprocess.CompletedProcess(cmd, 0, help_text, "")
        files = cmd[cmd.index("--media-type") + 2:]
        if "--name-prefix" in cmd:
            if "--name-prefix" not in help_text:
                return subprocess.CompletedProcess(cmd, 2, "", "unrecognized arguments")
            root = Path(cmd[cmd.index("--name-root") + 1])
            prefix = cmd[cmd.index("--name-prefix") + 1]
            names = [f"{prefix}/{Path(f).relative_to(root).as_posix()}" for f in files]
        else:
            if len(files) != 1:
                return subprocess.CompletedProcess(cmd, 2, "", "--name takes a single file")
            names = [cmd[cmd.index("--name") + 1]]
        if fail_on and any(fail_on in name for name in names):
            return subprocess.CompletedProcess(cmd, 1, "", "broker unreachable")
        path = Path(cmd[cmd.index("--manifest") + 1])
        doc = json.loads(path.read_text()) if path.exists() else {"schema_version": 1, "entries": []}
        for name in names:
            doc["entries"].append({"sha256": "ab" * 32, "size": 1, "name": name, "uri": URI})
        path.write_text(json.dumps(doc, indent=2))
        return subprocess.CompletedProcess(cmd, 0, "stored", "")

    run.calls = calls
    return run


class PreflightTests(unittest.TestCase):
    def test_broker_unset_refuses(self):
        with self.assertRaisesRegex(es.EvidenceStoreError, "KLT_ARTIFACT_BROKER"):
            es.preflight(env={}, run=fake_put())

    def test_klt_without_artifact_put_refuses(self):
        def run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 2, "", "invalid choice")

        with self.assertRaisesRegex(es.EvidenceStoreError, "artifact put"):
            es.preflight(klt=sys.executable, env={es.BROKER_ENV: "x"}, run=run)

    def test_ok(self):
        es.preflight(klt=sys.executable, env={es.BROKER_ENV: "x"}, run=fake_put())

    def test_get_without_a_broker_refuses_with_the_fleet_worker_hint(self):
        with self.assertRaisesRegex(es.EvidenceStoreError, "KLT_ARTIFACT_BROKER.*fleet worker"):
            es.preflight(verb="get", env={}, run=fake_put())

    def test_get_probes_the_get_subcommand(self):
        run = fake_put()
        es.preflight(verb="get", klt=sys.executable, env={es.BROKER_ENV: "x"}, run=run)
        self.assertEqual(run.calls[0][1:], ["artifact", "get", "--help"])

    def test_an_unknown_verb_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            es.preflight(verb="delete", env={es.BROKER_ENV: "x"}, run=fake_put())


class PublishTests(unittest.TestCase):
    def stage(self, tmp):
        root = Path(tmp) / "repo"
        stage = Path(tmp) / "work" / "stage" / "exp" / "rid"
        (stage / "corners").mkdir(parents=True)
        (stage / "corners" / "tt.log").write_text("a")
        (stage / "corners" / "ss.log").write_text("b")
        root.mkdir()
        return root, stage

    def test_installs_manifest_of_artifact_uris(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, stage = self.stage(tmp)
            path = es.publish(stage, root, "exp", "rid", run=fake_put())
            self.assertEqual(path, root / "manifests/artifacts/exp-rid.manifest.json")
            entries = json.loads(path.read_text())["entries"]
            self.assertEqual(len(entries), 2)
            self.assertTrue(all(e["uri"].startswith("artifact:") for e in entries))
            self.assertTrue(entries[0]["name"].startswith("exp/rid/corners/"))

    def test_a_client_without_bulk_naming_gets_one_name_per_file(self):
        """Both client capabilities install the same entry names."""
        with tempfile.TemporaryDirectory() as tmp:
            root, stage = self.stage(tmp)
            run = fake_put(help_text="--name NAME")
            path = es.publish(stage, root, "exp", "rid", run=run)
            puts = [cmd for cmd in run.calls if cmd[-1] != "--help"]
            self.assertEqual(len(puts), 2)
            self.assertEqual([e["name"] for e in json.loads(path.read_text())["entries"]],
                             ["exp/rid/corners/ss.log", "exp/rid/corners/tt.log"])

    def test_a_failed_per_file_put_installs_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, stage = self.stage(tmp)
            run = fake_put(fail_on="tt.log", help_text="--name NAME")
            with self.assertRaisesRegex(es.EvidenceStoreError, "tt.log.*nothing recorded"):
                es.publish(stage, root, "exp", "rid", run=run)
            self.assertFalse((root / "manifests").exists())

    def test_partial_put_installs_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, stage = self.stage(tmp)
            with self.assertRaisesRegex(es.EvidenceStoreError, "nothing recorded"):
                es.publish(stage, root, "exp", "rid", run=fake_put(fail_on="tt.log"))
            self.assertFalse((root / "manifests").exists())

    def test_invalid_manifest_from_klt_is_not_installed(self):
        def with_entries(*entries):
            return {"schema_version": 1, "entries": list(entries)}

        entry = {"sha256": "ab" * 32, "size": 1, "name": "x.log", "uri": URI}
        manifest = with_entries(entry)
        cases = [
            (dict(manifest, schema_version=2), "schema_version"),
            (dict(manifest, schema_version=True), "schema_version"),
            ([], "schema_version"),
            (with_entries(), "entries"),
            (with_entries(entry, None), "not an object"),
            (dict(manifest, source="s3://bucket/key"), "storage location"),
            (dict(manifest, source="arn:aws:s3:::bucket"), "storage location"),
            (with_entries(dict(entry, uri="https://x/y")), "uri"),
            (with_entries(dict(entry, uri="artifact://x/y")), "uri"),
            (with_entries(dict(entry, sha256="ab" * 32 + "\n")), "sha256"),
            (with_entries(dict(entry, size=True)), "size"),
            (with_entries(dict(entry, size=-1)), "size"),
            (with_entries(dict(entry, name="")), "name"),
        ]
        for doc, problem in cases:
            with self.subTest(doc=doc):
                self.assert_manifest_rejected(doc, problem)

    def assert_manifest_rejected(self, doc, problem):
        def run(cmd, **kw):
            if cmd[-1] == "--help":
                return subprocess.CompletedProcess(cmd, 0, BULK_HELP, "")
            Path(cmd[cmd.index("--manifest") + 1]).write_text(json.dumps(doc))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            root, stage = self.stage(tmp)
            with self.assertRaisesRegex(es.EvidenceStoreError, problem):
                es.publish(stage, root, "exp", "rid", run=run)
            self.assertFalse((root / "manifests").exists())

    def test_empty_stage_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "s"
            empty.mkdir()
            with self.assertRaises(es.EvidenceStoreError):
                es.publish(empty, Path(tmp), "exp", "rid", run=fake_put())

    def test_many_files_go_in_bounded_batches_under_one_manifest(self):
        """Each invocation carries at most PUT_BATCH files and pays klt's
        start-up once; every batch merges into the one manifest, and the
        entry names are what one --name per file would have written."""
        with tempfile.TemporaryDirectory() as tmp:
            root, stage = self.stage(tmp)
            for i in range(2 * es.PUT_BATCH + 7):
                (stage / "corners" / f"s{i:05d}.log").write_text("x")
            run = fake_put()
            path = es.publish(stage, root, "exp", "rid", run=run)
            puts = [cmd for cmd in run.calls if cmd[1:3] == ["artifact", "put"] and cmd[-1] != "--help"]
            self.assertEqual([len(cmd[cmd.index("--media-type") + 2:]) for cmd in puts],
                             [es.PUT_BATCH, es.PUT_BATCH, 9])
            self.assertEqual(len({cmd[cmd.index("--manifest") + 1] for cmd in puts}), 1)
            for cmd in puts:
                self.assertEqual(cmd[cmd.index("--name-prefix") + 1], "exp/rid")
                self.assertEqual(Path(cmd[cmd.index("--name-root") + 1]), stage)
                self.assertEqual(cmd[cmd.index("--media-type") + 1], "text/plain")
            entries = json.loads(path.read_text())["entries"]
            self.assertEqual(len(entries), 2 * es.PUT_BATCH + 9)
            self.assertEqual([e["name"] for e in entries[:2]],
                             ["exp/rid/corners/s00000.log", "exp/rid/corners/s00001.log"])
            self.assertEqual([e["name"] for e in entries[-3:]],
                             ["exp/rid/corners/s01006.log", "exp/rid/corners/ss.log",
                              "exp/rid/corners/tt.log"])

    def test_a_failed_batch_installs_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, stage = self.stage(tmp)
            for i in range(es.PUT_BATCH + 1):
                (stage / "corners" / f"s{i:05d}.log").write_text("x")
            run = fake_put(fail_on="s00500.log")
            with self.assertRaisesRegex(es.EvidenceStoreError, "batch of 3 objects.*broker unreachable"):
                es.publish(stage, root, "exp", "rid", run=run)
            self.assertFalse((root / "manifests").exists())


class ProvisionTests(unittest.TestCase):
    def test_broker_unset_leaves_tree_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            experiment = Path(tmp) / "exp"
            (experiment / report.RECORDS_DIR).mkdir(parents=True)
            work = Path(tmp) / "work"
            with mock.patch.dict("os.environ", {}, clear=False) as env:
                env.pop(es.BROKER_ENV, None)
                with self.assertRaises(es.EvidenceStoreError):
                    cliutil.provision_record(
                        SIM_DIR, work, experiment / report.RECORDS_DIR, "exp", False,
                    )
            self.assertFalse((experiment / report.CORNERS_DIR).exists())
            self.assertFalse(work.exists())
            self.assertEqual(list(experiment.rglob("*.md")), [])

    def test_staged_run_reserves_nothing_in_tracked_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            experiment = Path(tmp) / "exp"
            (experiment / report.RECORDS_DIR).mkdir(parents=True)
            work = Path(tmp) / "work"
            with mock.patch.object(es, "preflight"):
                a = cliutil.provision_record(
                    SIM_DIR, work, experiment / report.RECORDS_DIR, "exp", False)
                b = cliutil.provision_record(
                    SIM_DIR, work, experiment / report.RECORDS_DIR, "exp", False)
            self.assertNotEqual(a[0], b[0])
            self.assertTrue(a[2].is_dir() and a[2].name == es.STAGE_CORNERS)
            self.assertTrue(str(a[2]).startswith(str(work)))
            self.assertFalse((experiment / report.CORNERS_DIR).exists())


class FetchLogsTests(unittest.TestCase):
    """#765: a reader fetches a stored record's corner logs into scratch."""

    LOGS = {"tt_27c_3.30v.log": "m_vout = 1.5\n", "ss_-40c_2.97v.log": "m_vout = 1.4\n"}
    PREFIX = "exp/rid/corners/"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        self.work = Path(tmp.name) / "work"
        self.manifest = self.root / es.manifest_relpath("exp", "rid")
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(stored_manifest("exp", "rid", self.LOGS))
        self.objects = {self.PREFIX + name: text for name, text in self.LOGS.items()}
        self.log_dir = es.fetch_dir_for(self.work, "exp", "rid") / es.STAGE_CORNERS

    def fetch(self, run, env=None, klt=sys.executable):
        return es.fetch_logs(
            self.root, self.work, "exp", "rid", klt=klt,
            env={es.BROKER_ENV: "https://broker.invalid"} if env is None else env, run=run,
        )

    @staticmethod
    def fetched(run):
        """The ``get`` commands that fetch an object, without the probe."""
        return [cmd for cmd in run.calls if cmd[-1] != "--help"]

    def test_each_named_log_is_fetched_through_the_manifest_selector(self):
        run = fake_klt_get(self.objects)
        self.assertEqual(self.fetch(run), self.log_dir)
        self.assertEqual(
            {p.name: p.read_text() for p in self.log_dir.iterdir()}, self.LOGS
        )
        self.assertEqual(run.calls[0][2:], ["get", "--help"])
        self.assertEqual(
            [cmd[2:] for cmd in self.fetched(run)],
            [
                ["get", f"{self.manifest}#{name}", "-o",
                 str(self.log_dir / name.rsplit("/", 1)[1]), "--force"]
                for name in self.objects
            ],
        )

    def test_only_the_records_own_top_level_corner_logs_are_fetched(self):
        others = {
            "exp/rid/corners/deep/nested.log": "m_x = 1\n",
            "exp/rid/netlist-snapshots/rid.spice": "* frozen\n",
            "other/rid/corners/tt_27c_3.30v.log": "m_x = 2\n",
            "exp/rid/corners/tt_27c_3.30v.txt": "not a log",
        }
        doc = json.loads(self.manifest.read_text())
        for name, text in others.items():
            doc["entries"].append(self.entry(name, text))
        self.manifest.write_text(json.dumps(doc))
        run = fake_klt_get({**self.objects, **others})
        self.fetch(run)
        self.assertEqual(
            [cmd[3].partition("#")[2] for cmd in self.fetched(run)], list(self.objects)
        )
        self.assertEqual({p.name for p in self.log_dir.iterdir()}, set(self.LOGS))

    @staticmethod
    def entry(name: str, text: str) -> dict:
        digest = hashlib.sha256(text.encode()).hexdigest()
        return {
            "sha256": digest,
            "size": len(text.encode()),
            "name": name,
            "uri": f"artifact:evidence/owner__repo/{digest[:2]}/{digest}",
        }

    def test_a_scratch_copy_that_still_matches_the_manifest_is_not_fetched_again(self):
        self.fetch(fake_klt_get(self.objects))
        again = fake_klt_get(self.objects)
        self.assertEqual(self.fetch(again), self.log_dir)
        self.assertEqual(self.fetched(again), [])

    def test_a_scratch_copy_that_no_longer_matches_is_fetched_again(self):
        self.fetch(fake_klt_get(self.objects))
        (self.log_dir / "ss_-40c_2.97v.log").write_text("m_vout = 9.9\n")
        again = fake_klt_get(self.objects)
        self.fetch(again)
        self.assertEqual(
            [cmd[3].partition("#")[2] for cmd in self.fetched(again)],
            [self.PREFIX + "ss_-40c_2.97v.log"],
        )
        self.assertEqual(
            {p.name: p.read_text() for p in self.log_dir.iterdir()}, self.LOGS
        )

    def test_verified_reader_fetches_only_missing_objects_and_checks_the_download(self):
        local = self.root / "restored"
        local.mkdir()
        first, missing = self.LOGS
        (local / first).write_text(self.LOGS[first])
        _, entries = es.corner_log_manifest(self.root, "exp", "rid")

        def read(run):
            return dict(es.verified_log_bytes(
                self.root, "exp", "rid", entries, local, klt=sys.executable,
                env={es.BROKER_ENV: "https://broker.invalid"}, run=run,
            ))

        bad = fake_klt_get({**self.objects, self.PREFIX + missing: self.LOGS[first]})
        with self.assertRaisesRegex(es.EvidenceStoreError, "fetched log differs"):
            read(bad)
        good = fake_klt_get(self.objects)
        self.assertEqual(read(good), {name: log.encode() for name, log in self.LOGS.items()})
        self.assertEqual([cmd[3] for cmd in self.fetched(good)], [f"{self.manifest}#{self.PREFIX}{missing}"])

    def test_a_failed_get_raises_naming_the_object_and_leaves_it_unfetched(self):
        run = fake_klt_get(self.objects, fail_on="ss_-40c")
        with self.assertRaisesRegex(
            es.EvidenceStoreError, "ss_-40c_2.97v.log.*broker unreachable"
        ):
            self.fetch(run)
        self.assertFalse((self.log_dir / "ss_-40c_2.97v.log").exists())

    def test_no_broker_refuses_with_the_hint_before_klt_is_run(self):
        run = fake_klt_get(self.objects)
        with self.assertRaisesRegex(
            es.EvidenceStoreError,
            "exp-rid.manifest.json: \\$KLT_ARTIFACT_BROKER is not set: .*fleet worker",
        ):
            self.fetch(run, env={})
        self.assertEqual(run.calls, [])
        self.assertFalse(self.work.exists())

    def test_no_klt_refuses_with_the_install_hint(self):
        with self.assertRaisesRegex(
            es.EvidenceStoreError, "no-such-klt.*not found: `klt artifact get` is required"
        ):
            self.fetch(fake_klt_get(self.objects), klt="no-such-klt")

    def test_a_manifest_ci_would_reject_is_refused_before_klt_is_run(self):
        doc = json.loads(self.manifest.read_text())
        doc["entries"][0]["sha256"] = "not-a-digest"
        self.manifest.write_text(json.dumps(doc))
        run = fake_klt_get(self.objects)
        with self.assertRaisesRegex(es.EvidenceStoreError, "sha256 must be 64"):
            self.fetch(run)
        self.assertEqual(run.calls, [])
        self.assertFalse(self.work.exists())

    def test_a_manifest_naming_no_corner_log_is_refused(self):
        self.manifest.write_text(stored_manifest("exp", "rid", {}))
        run = fake_klt_get({})
        with self.assertRaisesRegex(es.EvidenceStoreError, "names no corners/"):
            self.fetch(run)
        self.assertEqual(run.calls, [])
        self.assertFalse(self.work.exists())


class FetchScratchTests(unittest.TestCase):
    def test_the_fetch_scratch_is_git_ignored(self):
        """A fetched log is a stored object's bytes: CI fails if one is
        tracked, so the scratch tree must be ignored."""
        probe = (
            SIM_DIR / ".work" / es.FETCH_DIRNAME / "exp" / "rid" / es.STAGE_CORNERS / "tt.log"
        )
        proc = subprocess.run(
            ["git", "check-ignore", "-q", str(probe)],
            cwd=SIM_DIR.parent, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from docker import e2e_env


def ok(cmd, stdout=""):
    return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")


def build_fixture_sh(test_case, source, revision, dirty=False):
    commands = []

    def fake_sh(*cmd, check=True, capture=True):
        commands.append(cmd)
        if cmd[:2] == ("git", "-C"):
            if "status" in cmd:
                return ok(cmd, " M internal/upstream/miora.go\n" if dirty else "")
            return ok(cmd, revision + "\n")
        if cmd[:2] == ("docker", "run"):
            mount = next(value for value in cmd if value.endswith(":/out"))
            Path(mount.removesuffix(":/out"), "wb2api").write_bytes(b"built")
            return ok(cmd)
        test_case.fail(f"unexpected command in fixture: {cmd}")

    return fake_sh, commands


class HarnessPinningTests(unittest.TestCase):
    def test_newapi_image_is_digest_pinned_and_revision_checked(self):
        self.assertIn("@sha256:", e2e_env.NEWAPI_IMAGE)
        self.assertNotIn("latest", e2e_env.NEWAPI_IMAGE)
        captured = {}

        def fake_sh(*cmd, check=True, capture=True):
            if cmd[:3] == ("docker", "volume", "inspect"):
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
            if cmd[:3] == ("docker", "image", "inspect"):
                return ok(cmd, e2e_env.NEWAPI_REVISION + "\n")
            return ok(cmd, "ok\n")

        def fake_run_container(name, *args):
            captured["image"] = args[-1]

        with mock.patch.object(e2e_env, "sh", side_effect=fake_sh), \
                mock.patch.object(e2e_env, "run_container", side_effect=fake_run_container):
            e2e_env.start_newapi("ca.crt")

        self.assertEqual(e2e_env.NEWAPI_IMAGE, captured["image"])

    def test_newapi_rejects_revision_mismatch_before_container_start(self):
        started = []
        with mock.patch.object(e2e_env, "sh") as run:
            run.side_effect = lambda *cmd, **kw: (
                subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
                if cmd[:3] == ("docker", "volume", "inspect")
                else ok(cmd, "wrong-revision\n")
            )
            with mock.patch.object(e2e_env, "run_container", side_effect=lambda *args: started.append(args)):
                with self.assertRaisesRegex(RuntimeError, "New API image revision mismatch"):
                    e2e_env.start_newapi("ca.crt")
        self.assertEqual([], started)

    def test_build_fixture_rejects_unexpected_non_git_non_docker_commands(self):
        fake_sh, _ = build_fixture_sh(self, Path("source"), e2e_env.PANEL_REVISION)
        with self.assertRaises(AssertionError):
            fake_sh("docker", "ps")
        with self.assertRaises(AssertionError):
            fake_sh("unknown-tool")

    def test_build_output_mount_matches_revision_keyed_binary(self):
        with tempfile.TemporaryDirectory() as workspace:
            workspace_path = Path(workspace)
            source = workspace_path / "synthetic-panel-source"
            (source / "cmd" / "server").mkdir(parents=True)
            (source / "cmd" / "server" / "main.go").write_text("package main\n", encoding="utf-8")
            fake_sh, commands = build_fixture_sh(self, source, e2e_env.PANEL_REVISION)
            binary = workspace_path / "bin" / e2e_env.PANEL_REVISION / "wb2api"
            with mock.patch.object(e2e_env, "WORKSPACE", workspace_path), \
                    mock.patch.object(e2e_env, "PANEL_SOURCE", source), \
                    mock.patch.object(e2e_env, "sh", side_effect=fake_sh):
                result = e2e_env.ensure_binary(workspace_path / "run")

            self.assertEqual(result, binary)
            docker_command = next(cmd for cmd in commands if cmd[:2] == ("docker", "run"))
            out_mount = next(value for value in docker_command if value.endswith(":/out"))
            self.assertEqual(out_mount, f"{binary.parent}:/out")
            self.assertIn(f"{source}:/src:ro", docker_command)
            self.assertIn("go build -trimpath -o /out/wb2api ./cmd/server", " ".join(docker_command))
            commands.clear()
            with mock.patch.object(e2e_env, "WORKSPACE", workspace_path), \
                    mock.patch.object(e2e_env, "PANEL_SOURCE", source), \
                    mock.patch.object(e2e_env, "sh", side_effect=fake_sh):
                e2e_env.ensure_binary(workspace_path / "run")
            self.assertFalse(any(cmd[:2] == ("docker", "run") for cmd in commands))

    def test_source_revision_mismatch_fails_before_docker(self):
        def fake_sh(*cmd, check=True, capture=True):
            if cmd[0] == "docker":
                self.fail("Docker must not run for a source revision mismatch")
            return ok(cmd, "0" * 40 + "\n")

        with mock.patch.object(e2e_env, "sh", side_effect=fake_sh):
            with self.assertRaisesRegex(RuntimeError, "Panel source revision mismatch"):
                e2e_env.ensure_binary(Path("unused"))

    def test_dirty_source_or_unrecorded_cache_is_not_reused(self):
        with tempfile.TemporaryDirectory() as workspace:
            binary = Path(workspace) / "bin" / e2e_env.PANEL_REVISION / "wb2api"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"unverified cache")
            with mock.patch.object(e2e_env, "WORKSPACE", Path(workspace)), \
                    mock.patch.object(e2e_env, "sh") as run:
                def source_cmds(*cmd, **kw):
                    if cmd[:2] == ("git", "-C") and "status" in cmd:
                        return ok(cmd, " M internal/upstream/miora.go\n")
                    if cmd[:2] == ("git", "-C"):
                        return ok(cmd, e2e_env.PANEL_REVISION + "\n")
                    if cmd[:2] == ("docker", "run"):
                        mount = next(v for v in cmd if v.endswith(":/out"))
                        Path(mount.removesuffix(":/out"), "wb2api").write_bytes(b"clean rebuild")
                        return ok(cmd)
                    self.fail(f"unexpected command in dirty-source fixture: {cmd}")
                run.side_effect = source_cmds
                with self.assertRaisesRegex(RuntimeError, "working tree"):
                    e2e_env.ensure_binary(Path(workspace) / "run")

                def clean_but_untrusted_cache(*cmd, **kw):
                    if cmd[:2] == ("git", "-C") and "status" in cmd:
                        return ok(cmd, "")
                    if cmd[:2] == ("git", "-C"):
                        return ok(cmd, e2e_env.PANEL_REVISION + "\n")
                    if cmd[:2] == ("docker", "run"):
                        mount = next(v for v in cmd if v.endswith(":/out"))
                        Path(mount.removesuffix(":/out"), "wb2api").write_bytes(b"clean rebuild")
                        return ok(cmd)
                    self.fail(f"unexpected command in clean-cache fixture: {cmd}")
                run.side_effect = clean_but_untrusted_cache
                result = e2e_env.ensure_binary(Path(workspace) / "run")
                self.assertTrue(Path(str(result) + ".provenance").is_file())

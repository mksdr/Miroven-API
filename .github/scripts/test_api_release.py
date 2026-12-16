"""Exercise draft publication and retry safety without GitHub or Docker."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import api_release
from trivy_ci import CHECKSUMS_NAME, SBOM_NAMES

REPOSITORY = "synthetic/Miroven-API"
TAG = "v0.1.1"
COMMIT = "a" * 40
DIGEST = "sha256:" + "b" * 64
DESCRIPTOR = {
    "schema": 1,
    "image": f"ghcr.io/{REPOSITORY.lower()}@{DIGEST}",
    "commit": COMMIT,
    "tag": TAG,
}
DRAFT = {"draft": True, "prerelease": False, "assets": []}
PUBLISHED = {"draft": False, "prerelease": False, "assets": [{"name": "deployment.json"}]}
SBOM_FILES = [Path(name) for name in (*SBOM_NAMES, CHECKSUMS_NAME)]
CHECKSUM = "c" * 64


class ApiReleaseTests(unittest.TestCase):
    def setUp(self):
        self.real_promote = api_release.promote_image
        self.verify_sboms = self.enterContext(
            patch.object(api_release, "verify_sboms", return_value=SBOM_FILES)
        )
        self.promote_image = self.enterContext(patch.object(api_release, "promote_image"))

    @staticmethod
    def publish(output):
        api_release.publish(REPOSITORY, TAG, COMMIT, DIGEST, output, Path("sboms"), CHECKSUM)

    @patch.object(api_release, "gh")
    def test_older_delayed_release_does_not_replace_latest(self, gh):
        gh.return_value = json.dumps({"tag_name": "v0.2.0"})
        self.assertEqual(api_release.latest_flag(REPOSITORY, TAG), "--latest=false")
        gh.return_value = json.dumps({"tag_name": "v0.1.0"})
        self.assertEqual(api_release.latest_flag(REPOSITORY, TAG), "--latest")
        gh.side_effect = subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 404")
        self.assertEqual(api_release.latest_flag(REPOSITORY, TAG), "--latest")

    def test_descriptor_rejects_wrong_identity(self):
        api_release.validate_descriptor(DESCRIPTOR, REPOSITORY, TAG, COMMIT)
        for key, value in [
            ("schema", 2),
            ("tag", "v0.1.2"),
            ("commit", "c" * 40),
            ("image", "ghcr.io/other/api@" + DIGEST),
            ("image", "ghcr.io/example/api:latest"),
        ]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                api_release.validate_descriptor({**DESCRIPTOR, key: value}, REPOSITORY, TAG, COMMIT)

    @patch.object(api_release, "gh")
    def test_draft_upload_precedes_publication_and_keeps_notes(self, gh):
        gh.return_value = json.dumps({"tag_name": "v0.1.0"})
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "deployment.json"
            with patch.object(api_release, "get_release", return_value=DRAFT):
                self.publish(output)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), DESCRIPTOR)
        self.assertEqual(
            [call.args[:2] for call in gh.call_args_list if call.args[0] == "release"],
            [("release", "upload"), ("release", "edit")],
        )
        release_calls = [call for call in gh.call_args_list if call.args[0] == "release"]
        self.assertIn("--clobber", release_calls[0].args)
        for artifact in SBOM_FILES:
            self.assertIn(str(artifact), release_calls[0].args)
        self.assertNotIn("--notes", release_calls[1].args)
        self.verify_sboms.assert_called_once_with(Path("sboms"), DESCRIPTOR["image"], CHECKSUM)
        self.promote_image.assert_called_once_with(DESCRIPTOR["image"], TAG, COMMIT)

    @patch.object(api_release, "gh")
    def test_failed_upload_leaves_release_draft(self, gh):
        gh.side_effect = subprocess.CalledProcessError(1, ["gh"])
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(api_release, "get_release", return_value=DRAFT),
                patch.object(api_release, "latest_flag", return_value="--latest"),
            ):
                with self.assertRaises(subprocess.CalledProcessError):
                    self.publish(Path(directory) / "d.json")
        self.assertEqual(len(gh.call_args_list), 1)
        self.assertEqual(gh.call_args.args[:2], ("release", "upload"))

    @patch.object(api_release, "gh")
    def test_published_rerun_does_not_write_or_publish(self, gh):
        gh.return_value = json.dumps(DESCRIPTOR)
        with patch.object(api_release, "get_release", return_value=PUBLISHED):
            self.publish(Path("must-not-be-created.json"))
        self.assertEqual(len(gh.call_args_list), 1)
        self.assertEqual(gh.call_args.args[:2], ("release", "download"))
        self.verify_sboms.assert_not_called()
        self.promote_image.assert_not_called()

    @patch.object(api_release, "gh")
    def test_incomplete_public_release_is_not_repaired_in_place(self, gh):
        for assets in [[], [*PUBLISHED["assets"], {"name": SBOM_NAMES[0]}]]:
            with patch.object(
                api_release, "get_release", return_value={**PUBLISHED, "assets": assets}
            ):
                with self.assertRaises(ValueError):
                    api_release.already_published(REPOSITORY, TAG, COMMIT)
        gh.assert_not_called()

    @patch.object(api_release, "gh")
    def test_manual_tag_creates_draft_before_asset(self, gh):
        gh.return_value = json.dumps({"tag_name": "v0.1.0"})
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(api_release, "get_release", return_value=None),
                patch.object(api_release, "pending_release", return_value=None),
            ):
                self.publish(Path(directory) / "d.json")
        self.assertEqual(
            [call.args[:2] for call in gh.call_args_list if call.args[0] == "release"],
            [("release", "create"), ("release", "upload"), ("release", "edit")],
        )
        release_calls = [call for call in gh.call_args_list if call.args[0] == "release"]
        self.assertIn("--draft", release_calls[0].args)

    @patch.object(api_release, "gh")
    def test_existing_draft_by_pending_tag_is_retained(self, gh):
        gh.side_effect = [json.dumps({"tag_name": "v0.1.0"}), json.dumps(DRAFT), "", ""]
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(api_release, "get_release", return_value=None),
        ):
            self.publish(Path(directory) / "deployment.json")
        self.assertEqual(
            [call.args[:2] for call in gh.call_args_list if call.args[0] == "release"],
            [("release", "view"), ("release", "upload"), ("release", "edit")],
        )

    @patch.object(api_release, "gh")
    def test_mismatched_scan_bundle_never_promotes_or_publishes(self, gh):
        self.verify_sboms.side_effect = ValueError("SBOM check failed")
        with patch.object(api_release, "get_release", return_value=DRAFT):
            with self.assertRaises(ValueError):
                self.publish(Path("must-not-be-created.json"))
        self.promote_image.assert_not_called()
        gh.assert_not_called()

    @patch.object(api_release.subprocess, "check_output")
    @patch.object(api_release.subprocess, "run")
    def test_promoted_tags_must_both_resolve_to_the_scanned_index(self, run, check_output):
        check_output.side_effect = [DIGEST + "\n", "sha256:" + "c" * 64]
        with self.assertRaises(ValueError):
            self.real_promote(DESCRIPTOR["image"], TAG, COMMIT)
        self.assertEqual(run.call_args.args[0][-1], DESCRIPTOR["image"])
        self.assertEqual(check_output.call_count, 2)

    @patch.object(api_release, "gh")
    def test_daily_image_uses_published_descriptor_and_tag_commit(self, gh):
        gh.side_effect = [
            json.dumps({**PUBLISHED, "tag_name": TAG}),
            COMMIT,
            json.dumps(DESCRIPTOR),
        ]
        self.assertEqual(api_release.latest_image(REPOSITORY), DESCRIPTOR["image"])
        self.assertIn(f"repos/{REPOSITORY}/commits/{TAG}", gh.call_args_list[1].args)

    @patch.object(api_release, "release_api")
    def test_daily_image_distinguishes_legacy_from_missing_descriptor(self, release_api):
        release_api.return_value = {**PUBLISHED, "tag_name": "v0.1.0", "assets": []}
        self.assertIsNone(api_release.latest_image(REPOSITORY))
        release_api.return_value["tag_name"] = TAG
        with self.assertRaises(ValueError):
            api_release.latest_image(REPOSITORY)

    @patch.object(api_release, "gh")
    def test_only_not_found_is_treated_as_missing(self, gh):
        gh.side_effect = subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 404")
        self.assertIsNone(api_release.get_release(REPOSITORY, TAG))
        gh.side_effect = subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 403")
        with self.assertRaises(subprocess.CalledProcessError):
            api_release.get_release(REPOSITORY, TAG)


if __name__ == "__main__":
    unittest.main()

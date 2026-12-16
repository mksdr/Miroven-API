"""Exercise policy, redaction and artifact integrity with synthetic scan data."""

import hashlib
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import trivy_ci

IMAGE = "ghcr.io/synthetic/api"
INDEX = IMAGE + "@sha256:" + "a" * 64
DIGESTS = {"amd64": "sha256:" + "b" * 64, "arm64": "sha256:" + "c" * 64}


def vulnerability(identifier, severity, fixed=""):
    return {
        "VulnerabilityID": identifier,
        "PkgName": "example-dependency",
        "InstalledVersion": "1.0",
        "Severity": severity,
        "FixedVersion": fixed,
    }


class TrivyTests(unittest.TestCase):
    def test_scan_keeps_full_reports_and_filters_only_uploaded_sarif(self):
        vulnerabilities = [
            vulnerability("critical-unfixed", "CRITICAL"),
            vulnerability("high-fixed", "HIGH", "1.1"),
            vulnerability("high-unfixed", "HIGH"),
            vulnerability("medium-fixed", "MEDIUM", "1.2"),
        ]
        for included, expected in (
            (vulnerabilities, vulnerabilities[:2]),
            (vulnerabilities[2:], []),
        ):
            report = {
                "SchemaVersion": 2,
                "Results": [
                    {"Target": "uv.lock", "Packages": [{}], "Vulnerabilities": included},
                    {"Target": "package-lock.json", "Packages": [{}]},
                ],
            }
            if expected:
                report["Results"].append(
                    {
                        "Target": "Dockerfile",
                        "Secrets": [{"RuleID": "secret", "Match": "synthetic-value"}],
                        "Misconfigurations": [{"Title": "Example check"}],
                    }
                )

            def fake_trivy(_work, *args, scan_report=report):
                output = Path(args[args.index("--output") + 1])
                if args[0] == "fs":
                    output.write_text(json.dumps(scan_report), encoding="utf-8")
                else:
                    # Capture the input to Trivy's SARIF converter.
                    output.write_bytes(Path(args[-1]).read_bytes())

            with (
                self.subTest(vulnerabilities=len(included)),
                tempfile.TemporaryDirectory() as directory,
                patch.object(trivy_ci, "run_trivy", side_effect=fake_trivy),
            ):
                reports = Path(directory)
                exceptions = {("filesystem", "critical-unfixed", "example-dependency", "1.0")}
                self.assertEqual(
                    trivy_ci.scan("filesystem", ".", reports, exceptions), not expected
                )
                full_json = json.loads((reports / "trivy-filesystem.json").read_bytes())
                full_sarif = json.loads((reports / "trivy-filesystem.sarif").read_bytes())
                uploaded = json.loads(
                    (reports / "code-scanning" / "trivy-filesystem.sarif").read_bytes()
                )
                self.assertEqual(full_json, full_sarif)
                self.assertEqual(full_json["Results"][0]["Vulnerabilities"], included)
                self.assertEqual(uploaded["Results"][1:], full_json["Results"][1:])
                self.assertEqual(uploaded["Results"][0]["Vulnerabilities"], expected)
                self.assertNotIn("synthetic-value", json.dumps(uploaded))

    def test_blocking_and_reporting_include_unfixed_and_excepted_findings(self):
        vulnerabilities = [
            vulnerability("critical-unfixed", "CRITICAL"),
            vulnerability("high-fixed", "HIGH", "1.1"),
            vulnerability("high-unfixed", "HIGH"),
            vulnerability("medium-fixed", "MEDIUM", "1.2"),
            vulnerability("excepted", "CRITICAL"),
        ]
        report = {
            "SchemaVersion": 2,
            "Results": [
                {"Target": "uv.lock", "Packages": [{}], "Vulnerabilities": vulnerabilities},
                {"Target": "package-lock.json", "Packages": [{}]},
            ],
        }
        exceptions = {("filesystem", "excepted", "example-dependency", "1.0")}
        self.assertEqual(trivy_ci.prepare_report(report, "filesystem", exceptions), (2, 1))
        self.assertEqual(report["Results"][0]["Vulnerabilities"], vulnerabilities)

    def test_report_preserves_locations_without_source_lines(self):
        finding = {
            "Target": "Dockerfile",
            "Secrets": [
                {"RuleID": "synthetic", "StartLine": 7, "Match": "test-value", "Code": "test-value"}
            ],
            "Misconfigurations": [
                {
                    "Title": "Example check",
                    "Message": "test-value",
                    "Trace": ["test-value"],
                    "CauseMetadata": {"StartLine": 7, "EndLine": 8, "Code": "test-value"},
                }
            ],
        }
        report = {
            "SchemaVersion": 2,
            "Results": [
                {"Target": "uv.lock", "Packages": [{}]},
                {"Target": "package-lock.json", "Packages": [{}]},
                finding,
            ],
        }
        self.assertEqual(trivy_ci.prepare_report(report, "filesystem", set()), (0, 0))
        self.assertNotIn("test-value", json.dumps(report))
        self.assertEqual(finding["Secrets"][0]["StartLine"], 7)
        self.assertEqual(
            finding["Misconfigurations"][0]["CauseMetadata"], {"StartLine": 7, "EndLine": 8}
        )

    def test_missing_inventory_cannot_pass_as_clean(self):
        for scope in ("filesystem", "ci-image", "linux/arm64"):
            with self.subTest(scope=scope), self.assertRaises(ValueError):
                trivy_ci.prepare_report({"SchemaVersion": 2}, scope, set())

    def test_image_report_omits_runtime_environment_and_build_commands(self):
        report = {
            "SchemaVersion": 2,
            "Metadata": {
                "ImageConfig": {
                    "os": "linux",
                    "architecture": "arm64",
                    "config": {"Env": ["EXAMPLE=test-value"]},
                    "history": [{"created_by": "test-value"}],
                }
            },
            "Results": [
                {"Class": "os-pkgs", "Packages": [{}]},
                {"Class": "lang-pkgs", "Packages": [{}]},
            ],
        }
        self.assertEqual(trivy_ci.prepare_report(report, "linux/arm64", set()), (0, 0))
        self.assertNotIn("test-value", json.dumps(report))
        self.assertEqual(report["Metadata"]["ImageConfig"]["architecture"], "arm64")
        with self.assertRaisesRegex(ValueError, "expected platform"):
            trivy_ci.prepare_report(report, "linux/amd64", set())

    def test_exception_expires_and_requires_reason(self):
        entry = {
            "scope": "linux/arm64",
            "id": "example-finding",
            "package": "example-dependency",
            "installed_version": "1.0",
            "reason": "Synthetic mitigation",
            "expires_on": "2026-01-03",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "exceptions.json"
            path.write_text(json.dumps([entry]), encoding="utf-8")
            self.assertEqual(
                trivy_ci.active_exceptions(path, date(2026, 1, 2)),
                {("linux/arm64", "example-finding", "example-dependency", "1.0")},
            )
            self.assertEqual(trivy_ci.active_exceptions(path, date(2026, 1, 3)), set())
            path.write_text(json.dumps([{**entry, "reason": " "}]), encoding="utf-8")
            with self.assertRaises(ValueError):
                trivy_ci.active_exceptions(path, date(2026, 1, 2))

    def test_index_requires_one_manifest_per_platform_and_recognizes_attestations(self):
        manifests = [
            {
                "platform": {"os": "linux", "architecture": arch},
                "digest": digest,
                "mediaType": "application/vnd.oci.image.manifest.v1+json",
            }
            for arch, digest in DIGESTS.items()
        ]
        attestation = {
            "platform": {"os": "unknown", "architecture": "unknown"},
            "annotations": {"vnd.docker.reference.type": "attestation-manifest"},
        }
        self.assertEqual(
            trivy_ci.platform_digests({"manifests": [*manifests, attestation]}), DIGESTS
        )
        for invalid in (manifests[:1], [*manifests, manifests[0]], [*manifests, {"platform": {}}]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                trivy_ci.platform_digests({"manifests": invalid})

    @patch.object(trivy_ci, "image_manifests", return_value=DIGESTS)
    def test_sbom_verification_rejects_changed_payload_and_mismatched_platform_digest(
        self, manifests
    ):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for arch, name in zip(trivy_ci.ARCHITECTURES, trivy_ci.SBOM_NAMES, strict=True):
                (directory / name).write_text(
                    json.dumps(
                        {
                            "bomFormat": "CycloneDX",
                            "components": [{"name": "example-dependency"}],
                            "metadata": {
                                "component": {
                                    "properties": [
                                        {
                                            "name": "miroven:image",
                                            "value": f"{IMAGE}@{DIGESTS[arch]}",
                                        },
                                        {"name": "miroven:platform", "value": f"linux/{arch}"},
                                    ]
                                }
                            },
                        }
                    ),
                    encoding="utf-8",
                )
            payload = trivy_ci.checksum_lines(directory).encode("utf-8")
            (directory / trivy_ci.CHECKSUMS_NAME).write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            self.assertEqual(len(trivy_ci.verify_sboms(directory, INDEX, digest)), 3)
            manifests.return_value = {**DIGESTS, "arm64": "sha256:" + "d" * 64}
            with self.assertRaisesRegex(ValueError, "linux/arm64"):
                trivy_ci.verify_sboms(directory, INDEX, digest)
            (directory / trivy_ci.SBOM_NAMES[0]).write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "checksums"):
                trivy_ci.verify_sboms(directory, INDEX, digest)

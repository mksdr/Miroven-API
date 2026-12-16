"""Run Trivy once per target and derive CI policy, SARIF and release SBOMs."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

ARCHITECTURES = ("amd64", "arm64")
SCOPES = ("filesystem", "ci-image", *(f"linux/{arch}" for arch in ARCHITECTURES))
SBOM_NAMES = tuple(f"sbom-linux-{arch}.cdx.json" for arch in ARCHITECTURES)
CHECKSUMS_NAME = "sbom-sha256.txt"
DIGEST = r"sha256:[0-9a-f]{64}"
IMAGE_MANIFEST_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}
EXCEPTION_FIELDS = {"scope", "id", "package", "installed_version", "reason", "expires_on"}
EXCEPTIONS_PATH = Path(__file__).resolve().parents[1] / "trivy-exceptions.json"


def active_exceptions(path: Path, today: date) -> set[tuple[str, str, str, str]]:
    entries = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError("Trivy exceptions must be a JSON array")
    seen = set()
    active = set()
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or entry.keys() != EXCEPTION_FIELDS
            or not all(isinstance(value, str) and value.strip() for value in entry.values())
            or entry["scope"] not in SCOPES
            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry["expires_on"])
        ):
            raise ValueError("Trivy exceptions require a valid scope, identity, reason and expiry")
        identity = (entry["scope"], entry["id"], entry["package"], entry["installed_version"])
        if identity in seen:
            raise ValueError("Duplicate Trivy exception")
        seen.add(identity)
        if today < date.fromisoformat(entry["expires_on"]):
            active.add(identity)
    return active


def blocks(vulnerability: dict) -> bool:
    severity = vulnerability["Severity"]
    return severity == "CRITICAL" or (
        severity == "HIGH" and bool(vulnerability.get("FixedVersion", "").strip())
    )


def prepare_report(
    report: dict, scope: str, exceptions: set[tuple[str, str, str, str]]
) -> tuple[int, int]:
    """Return policy counts and remove original source context before exporting anything."""
    results = report.get("Results") or []
    if report.get("SchemaVersion") != 2 or not isinstance(results, list):
        raise ValueError("Invalid Trivy JSON report")
    if scope == "filesystem":
        targets = {Path(result["Target"]).name for result in results if result.get("Packages")}
        if not {"uv.lock", "package-lock.json"} <= targets:
            raise ValueError("Trivy did not inventory both dependency lockfiles")
    else:
        classes = {result["Class"] for result in results if result.get("Packages")}
        if not {"os-pkgs", "lang-pkgs"} <= classes:
            raise ValueError("Trivy did not inventory both OS and application packages")
        image_config = report.get("Metadata", {}).get("ImageConfig", {})
        if scope.startswith("linux/") and scope != (
            f"{image_config.get('os')}/{image_config.get('architecture')}"
        ):
            raise ValueError("Scanned image configuration does not match the expected platform")
        image_config.pop("config", None)  # It can contain environment variables and labels.
        image_config.pop("history", None)  # It can contain raw Dockerfile instructions.

    blocking = excepted = 0
    for result in results:
        for vulnerability in result.get("Vulnerabilities", []):
            if not blocks(vulnerability):
                continue
            identity = (
                scope,
                vulnerability["VulnerabilityID"],
                vulnerability["PkgName"],
                vulnerability["InstalledVersion"],
            )
            if identity in exceptions:
                excepted += 1
            else:
                blocking += 1
        for secret in result.get("Secrets", []):
            for field in ("Match", "Code"):
                secret.pop(field, None)
        for misconfiguration in result.get("Misconfigurations", []):
            cause = misconfiguration.get("CauseMetadata") or {}
            misconfiguration["CauseMetadata"] = {
                key: cause[key] for key in ("StartLine", "EndLine") if key in cause
            }
            misconfiguration.pop("Trace", None)
            misconfiguration["Message"] = misconfiguration.get("Title", "")
    return blocking, excepted


def run_trivy(work: Path, *arguments: str) -> None:
    # Do not log Trivy output. Filesystem scan errors may contain source context.
    cmd = [
        "trivy",
        "--quiet",
        "--cache-dir",
        str(Path(os.environ["RUNNER_TEMP"]) / "trivy-cache"),
        *arguments,
    ]
    result = subprocess.run(cmd, cwd=work, capture_output=True, check=False)
    if result.returncode:
        raise RuntimeError(f"Trivy {arguments[0]} failed (exit {result.returncode})")


def scan(
    scope: str,
    target: str,
    reports: Path,
    exceptions: set[tuple[str, str, str, str]],
    sbom: Path | None = None,
) -> bool:
    reports.mkdir(parents=True, exist_ok=True)
    name = scope.replace("/", "-")
    report_path = reports / f"trivy-{name}.json"
    with TemporaryDirectory() as directory:
        work = Path(directory)
        raw = work / "trivy.json"
        options = ["image", "--scanners", "vuln", "--image-src", "remote"]
        if scope == "filesystem":
            options = [
                "fs",
                "--scanners",
                "vuln,secret,misconfig",
                "--misconfig-scanners",
                "dockerfile",
                "--include-dev-deps",
                "--skip-dirs",
                ".git",
            ]
        elif scope == "ci-image":
            options[-1] = "docker"
        # The temporary working directory prevents implicit repo config and ignore files.
        run_trivy(
            work,
            *options,
            "--exit-code",
            "0",
            "--list-all-pkgs",
            "--format",
            "json",
            "--output",
            str(raw),
            target,
        )
        report = json.loads(raw.read_text(encoding="utf-8"))
        blocking, excepted = prepare_report(report, scope, exceptions)
        report_path.write_text(json.dumps(report) + "\n", encoding="utf-8", newline="\n")
        run_trivy(
            work,
            "convert",
            "--format",
            "sarif",
            "--output",
            str(reports / f"trivy-{name}.sarif"),
            str(report_path),
        )
        if sbom is not None:
            run_trivy(
                work, "convert", "--format", "cyclonedx", "--output", str(sbom), str(report_path)
            )
            document = json.loads(sbom.read_text(encoding="utf-8"))
            properties = document["metadata"]["component"].setdefault("properties", [])
            properties.extend(
                [
                    {"name": "miroven:image", "value": target},
                    {"name": "miroven:platform", "value": scope},
                ]
            )
            sbom.write_text(json.dumps(document) + "\n", encoding="utf-8", newline="\n")

        # The full redacted reports and the release SBOM use the unfiltered scan.
        for result in report["Results"]:
            if "Vulnerabilities" in result:
                result["Vulnerabilities"] = [
                    finding for finding in result["Vulnerabilities"] if blocks(finding)
                ]
        upload_input = work / "code-scanning.json"
        upload_input.write_text(json.dumps(report) + "\n", encoding="utf-8", newline="\n")
        upload_sarif = work / f"trivy-{name}.sarif"
        run_trivy(
            work, "convert", "--format", "sarif", "--output", str(upload_sarif), str(upload_input)
        )
        upload_directory = reports / "code-scanning"
        upload_directory.mkdir(exist_ok=True)
        (upload_directory / upload_sarif.name).write_bytes(upload_sarif.read_bytes())
    summary = f"Trivy {scope}: {blocking} blocking vulnerabilities, {excepted} active exceptions."
    print(summary)
    if summary_path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary_path).open("a", encoding="utf-8") as stream:
            stream.write(f"- {summary}\n")
    return blocking == 0


def image_manifests(image: str) -> dict[str, str]:
    if not re.fullmatch(rf"ghcr\.io/[a-z0-9_.-]+/[a-z0-9_.-]+@{DIGEST}", image):
        raise ValueError("Expected an immutable GHCR image index reference")
    output = subprocess.check_output(
        ["docker", "buildx", "imagetools", "inspect", "--raw", image], encoding="utf-8"
    )
    return platform_digests(json.loads(output))


def platform_digests(index: dict) -> dict[str, str]:
    manifests = index.get("manifests")
    if not isinstance(manifests, list):
        raise ValueError("Expected a multi-platform image index")
    digests = {}
    for manifest in manifests:
        platform = manifest.get("platform", {})
        arch = platform.get("architecture")
        os_name = platform.get("os")
        if (
            arch == os_name == "unknown"
            and manifest.get("annotations", {}).get("vnd.docker.reference.type")
            == "attestation-manifest"
        ):
            continue
        digest = manifest.get("digest", "")
        if (
            os_name != "linux"
            or arch not in ARCHITECTURES
            or arch in digests
            or manifest.get("mediaType") not in IMAGE_MANIFEST_TYPES
            or not re.fullmatch(DIGEST, digest)
        ):
            raise ValueError("Unexpected, invalid or duplicate platform in deployment index")
        digests[arch] = digest
    if digests.keys() != set(ARCHITECTURES) or len(set(digests.values())) != len(ARCHITECTURES):
        raise ValueError("Deployment index requires distinct linux/amd64 and linux/arm64 images")
    return digests


def checksum_lines(directory: Path) -> str:
    return "".join(
        f"{hashlib.sha256((directory / name).read_bytes()).hexdigest()}  {name}\n"
        for name in SBOM_NAMES
    )


def verify_sboms(directory: Path, image: str, expected_checksum: str) -> list[Path]:
    checksums = directory / CHECKSUMS_NAME
    payload = checksums.read_bytes()
    if hashlib.sha256(payload).hexdigest() != expected_checksum or payload != checksum_lines(
        directory
    ).encode("utf-8"):
        raise ValueError("Release SBOM checksums do not match the scan job")
    digests = image_manifests(image)
    repository = image.split("@", 1)[0]
    paths = [directory / name for name in SBOM_NAMES]
    for arch, path in zip(ARCHITECTURES, paths, strict=True):
        document = json.loads(path.read_text(encoding="utf-8"))
        properties = document["metadata"]["component"]["properties"]
        if (
            document.get("bomFormat") != "CycloneDX"
            or not document.get("components")
            or {p["value"] for p in properties if p["name"] == "miroven:image"}
            != {f"{repository}@{digests[arch]}"}
            or {p["value"] for p in properties if p["name"] == "miroven:platform"}
            != {f"linux/{arch}"}
        ):
            raise ValueError(f"CycloneDX SBOM does not match the reviewed linux/{arch} image")
    return [*paths, checksums]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["filesystem", "ci-image", "index"])
    parser.add_argument("target")
    parser.add_argument("reports", type=Path)
    parser.add_argument("--sboms", type=Path)
    args = parser.parse_args()
    if args.sboms and args.mode != "index":
        parser.error("--sboms requires index mode")
    reports = args.reports.resolve()
    exceptions = active_exceptions(EXCEPTIONS_PATH, datetime.now(UTC).date())
    if args.mode != "index":
        target = str(Path(args.target).resolve()) if args.mode == "filesystem" else args.target
        raise SystemExit(0 if scan(args.mode, target, reports, exceptions) else 1)

    digests = image_manifests(args.target)
    repository = args.target.split("@", 1)[0]
    sboms = args.sboms.resolve() if args.sboms else None
    if sboms:
        sboms.mkdir(parents=True, exist_ok=True)
    results = []
    for arch, name in zip(ARCHITECTURES, SBOM_NAMES, strict=True):
        results.append(
            scan(
                f"linux/{arch}",
                f"{repository}@{digests[arch]}",
                reports,
                exceptions,
                sboms / name if sboms else None,
            )
        )
    if not all(results):
        raise SystemExit(1)
    if sboms:
        payload = checksum_lines(sboms).encode("utf-8")
        (sboms / CHECKSUMS_NAME).write_bytes(payload)
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"checksums_sha256={hashlib.sha256(payload).hexdigest()}\n")


if __name__ == "__main__":
    main()

"""Complete a tested API tag's draft release without replacing published artifacts."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from release_policy import STABLE_VERSION, collect_versions, validate_versions
from trivy_ci import CHECKSUMS_NAME, DIGEST, SBOM_NAMES, verify_sboms


def gh(*arguments: str) -> str:
    return subprocess.run(
        ["gh", *arguments], check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def release_api(repository: str, endpoint: str) -> dict | None:
    try:
        return json.loads(gh("api", f"repos/{repository}/releases/{endpoint}"))
    except subprocess.CalledProcessError as error:
        if "HTTP 404" in (error.stderr or ""):
            return None
        raise


def get_release(repository: str, tag: str) -> dict | None:
    return release_api(repository, f"tags/{tag}")


def pending_release(repository: str, tag: str) -> dict | None:
    # The REST lookup by tag covers published releases. The CLI also finds pending tags.
    try:
        return json.loads(
            gh(
                "release",
                "view",
                tag,
                "--repo",
                repository,
                "--json",
                "isDraft,isPrerelease",
                "--jq",
                "{draft: .isDraft, prerelease: .isPrerelease}",
            )
        )
    except subprocess.CalledProcessError as error:
        if (error.stderr or "").strip().lower() == "release not found":
            return None
        raise


def stable_tag(tag: str) -> bool:
    return tag.startswith("v") and bool(STABLE_VERSION.fullmatch(tag[1:]))


def latest_flag(repository: str, tag: str) -> str:
    latest = release_api(repository, "latest")
    if latest is None:
        return "--latest"
    previous = latest["tag_name"]
    if not stable_tag(previous):
        raise ValueError("Latest release is not a stable version; review it before publishing")
    previous_version = tuple(map(int, previous[1:].split(".")))
    new_version = tuple(map(int, tag[1:].split(".")))
    return "--latest=false" if previous_version > new_version else "--latest"


def validate_descriptor(descriptor: dict, repository: str, tag: str, commit: str) -> None:
    image_pattern = re.escape(f"ghcr.io/{repository.lower()}@") + DIGEST
    if (
        descriptor.get("schema") != 1
        or descriptor.get("tag") != tag
        or descriptor.get("commit") != commit
        or not re.fullmatch(r"[0-9a-f]{40}", commit)
        or not re.fullmatch(image_pattern, descriptor.get("image", ""))
    ):
        raise ValueError("Deployment descriptor does not match the tested tag, commit and image")


def get_descriptor(repository: str, tag: str) -> dict:
    return json.loads(
        gh(
            "release",
            "download",
            tag,
            "--repo",
            repository,
            "--pattern",
            "deployment.json",
            "--output",
            "-",
        )
    )


def already_published(repository: str, tag: str, commit: str) -> bool:
    release = get_release(repository, tag)
    if release is None or release["draft"]:
        return False
    names = {asset["name"] for asset in release["assets"]}
    sbom_names = {*SBOM_NAMES, CHECKSUMS_NAME}
    if (
        release["prerelease"]
        or "deployment.json" not in names
        or (names & sbom_names and not sbom_names <= names)
    ):
        raise ValueError("Published stable release is incomplete; refusing to overwrite it")
    validate_descriptor(get_descriptor(repository, tag), repository, tag, commit)
    return True


def latest_image(repository: str) -> str | None:
    release = release_api(repository, "latest")
    if release is None:
        return None
    tag = release["tag_name"]
    if release["draft"] or release["prerelease"] or not stable_tag(tag):
        raise ValueError("Latest release is not a published stable version")
    if not any(asset["name"] == "deployment.json" for asset in release["assets"]):
        if tag == "v0.1.0":  # Baseline before automated image publication.
            return None
        raise ValueError("Latest stable release lacks its deployment descriptor")
    commit = gh("api", f"repos/{repository}/commits/{tag}", "--jq", ".sha").strip()
    descriptor = get_descriptor(repository, tag)
    validate_descriptor(descriptor, repository, tag, commit)
    return descriptor["image"]


def promote_image(image: str, tag: str, commit: str) -> None:
    repository, digest = image.split("@", 1)
    tags = [f"{repository}:{tag}", f"{repository}:sha-{commit}"]
    command = ["docker", "buildx", "imagetools"]
    subprocess.run([*command, "create", "--tag", tags[0], "--tag", tags[1], image], check=True)
    for ref in tags:
        actual = subprocess.check_output(
            [*command, "inspect", "--format", "{{.Manifest.Digest}}", ref], encoding="utf-8"
        ).strip()
        if actual != digest:
            raise ValueError("Published registry tag does not point to the scanned index")


def publish(
    repository: str,
    tag: str,
    commit: str,
    digest: str,
    output: Path,
    sbom_dir: Path,
    checksums_sha256: str,
) -> None:
    # A successful rerun must not rebuild/rewrite the immutable public descriptor.
    if already_published(repository, tag, commit):
        return
    descriptor = {
        "schema": 1,
        "image": f"ghcr.io/{repository.lower()}@{digest}",
        "commit": commit,
        "tag": tag,
    }
    validate_descriptor(descriptor, repository, tag, commit)
    sboms = verify_sboms(sbom_dir, descriptor["image"], checksums_sha256)
    latest = latest_flag(repository, tag)
    release = get_release(repository, tag) or pending_release(repository, tag)
    if release is None:
        # Retain support for manually pushed, verified stable tags.
        gh(
            "release",
            "create",
            tag,
            "--repo",
            repository,
            "--verify-tag",
            "--draft",
            "--generate-notes",
        )
    elif not release["draft"] or release["prerelease"]:
        raise ValueError("Stable deployment requires a stable draft before publication")
    promote_image(descriptor["image"], tag, commit)
    output.write_text(json.dumps(descriptor, indent=2) + "\n", encoding="utf-8", newline="\n")
    # Only a draft can reach here; retain Release Please's generated release notes.
    gh("release", "upload", tag, str(output), *map(str, sboms), "--repo", repository, "--clobber")
    # Publishing is the last operation: TrueNAS must never see a release without its asset.
    gh("release", "edit", tag, "--repo", repository, "--draft=false", latest)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["inspect", "publish", "latest-image"])
    args = parser.parse_args()
    repository = os.environ["GITHUB_REPOSITORY"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Invalid repository")
    if args.operation == "latest-image":
        print(latest_image(repository) or "")
        return
    tag = os.environ["RELEASE_TAG"]
    commit = os.environ["GITHUB_SHA"]
    if not stable_tag(tag):
        raise ValueError("Only stable vX.Y.Z tags are publishable")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Expected the full tested commit SHA")
    validate_versions(collect_versions(Path(__file__).resolve().parents[2]), tag)
    if args.operation == "inspect":
        published = already_published(repository, tag, commit)
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"published={str(published).lower()}\n")
    else:
        publish(
            repository,
            tag,
            commit,
            os.environ["IMAGE_DIGEST"],
            Path("deployment.json"),
            Path(os.environ["SBOM_DIR"]),
            os.environ["SBOM_CHECKSUMS_SHA256"],
        )


if __name__ == "__main__":
    main()

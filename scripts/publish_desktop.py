"""Attach verified native installers to an existing GitHub prerelease. Run via workflow_dispatch."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

PLATFORMS = {"mac arm64": "dmg", "mac x64": "dmg", "win x64": "exe"}
SMOKE = {"Frozen demo with no Python on PATH", "Real model download and offline frozen speech"}
SUMS = "SHA256SUMS"
STAGED = "SHA256SUMS.pending"
PREVIOUS = "SHA256SUMS.previous"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def gh(*args, **kwargs):
    return subprocess.run(["gh", *args], check=True, **kwargs)


def api(path, *args):
    return json.loads(
        gh("api", f"repos/{os.environ['GH_REPO']}/{path}", *args, stdout=subprocess.PIPE).stdout
    )


def download(path, destination, *headers):
    with destination.open("wb") as output:
        gh(
            "api",
            f"repos/{os.environ['GH_REPO']}/{path}",
            *headers,
            stdout=output,
        )


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def indexed(items):
    result = {item["name"]: item for item in items}
    require(len(result) == len(items), "Duplicate job or asset names")
    return result


def verify_run(tag, run_id):
    run = api(f"actions/runs/{run_id}")
    ref = api(f"git/ref/tags/{tag}")["object"]
    while ref["type"] == "tag":
        ref = api(f"git/tags/{ref['sha']}")["object"]
    require(ref["type"] == "commit" and run["head_sha"] == ref["sha"], "Tag commit does not match the run")
    require(
        run["path"] == ".github/workflows/desktop.yml" and run["head_branch"] == tag, "Wrong workflow or tag"
    )
    require(run["status"] == "completed" and run["conclusion"] == "success", "Desktop run did not pass")
    for key in ("repository", "head_repository"):
        require(run[key]["full_name"] == os.environ["GH_REPO"], "Desktop run is from a different repository")
    jobs = indexed(api(f"actions/runs/{run_id}/jobs?filter=latest&per_page=100")["jobs"])
    for name in PLATFORMS:
        job = jobs[name]
        passed = {step["name"] for step in job["steps"] if step["conclusion"] == "success"}
        installed = (
            "Install and test Windows application"
            if name.startswith("win")
            else "Verify mounted macOS application"
        )
        expected = SMOKE | {installed}
        require(
            job["conclusion"] == "success" and expected <= passed, f"Missing native smoke checks for {name}"
        )
    return indexed(api(f"actions/runs/{run_id}/artifacts?per_page=100")["artifacts"])


def installers(tag, artifacts, directory):
    hashes = {}
    archive = directory / "artifact.zip"
    for platform, extension in PLATFORMS.items():
        architecture = platform.replace(" ", "-")
        artifact = artifacts[f"mdeverything-{architecture}"]
        require(not artifact["expired"], f"Expired artifact for {platform}")
        download(f"actions/artifacts/{artifact['id']}/zip", archive)
        require(artifact["digest"] == f"sha256:{digest(archive)}", f"Archive digest mismatch for {platform}")
        name = f"mdeverything-{tag[1:]}-{architecture}.{extension}"
        with zipfile.ZipFile(archive) as zipped:
            names = zipped.namelist()
            require(
                names.count(name) == 1 and set(names) <= {name, name + ".blockmap"},
                f"Unexpected files for {platform}",
            )
            with zipped.open(name) as source, (directory / name).open("wb") as output:
                shutil.copyfileobj(source, output)
        archive.unlink()
        hashes[name] = digest(directory / name)
    return hashes


def read_manifest(path):
    entries = {}
    for line in path.read_text(encoding="ascii").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9._-]+)", line)
        require(match and match[2] not in entries, "Malformed or duplicate checksum entry")
        entries[match[2]] = match[1]
    return entries


def release_assets(tag):
    release = api(f"releases/tags/{tag}")
    require(
        release["tag_name"] == tag and release["prerelease"] and not release["draft"],
        "Expected a published prerelease",
    )
    require(not release.get("immutable"), "Release is immutable")
    return indexed(release["assets"])


def verified_download(asset, path):
    download(f"releases/assets/{asset['id']}", path, "-H", "Accept: application/octet-stream")
    checksum = digest(path)
    require(asset["digest"] == f"sha256:{checksum}", f"Release asset digest mismatch for {path.name}")
    return checksum


def attach(tag, directory, native):
    source = {f"mdeverything-{tag[1:]}{suffix}" for suffix in (".tar.gz", "-py3-none-any.whl")}
    assets = release_assets(tag)
    require(assets.keys() <= source | native.keys() | {SUMS, STAGED, PREVIOUS}, "Unexpected release assets")
    hashes = {name: verified_download(assets[name], directory / name) for name in sorted(source)} | native
    # A previous run may have been interrupted between checksum asset renames.
    manifests = [name for name in (SUMS, PREVIOUS) if name in assets]
    require(manifests, "Missing published Python checksums")
    for name in manifests:
        path = directory / name
        verified_download(assets[name], path)
        entries = read_manifest(path)
        require(source <= entries.keys() <= hashes.keys(), "Unexpected checksum inventory")
        require(
            all(hashes[n] == h and n in assets for n, h in entries.items()), "Existing checksums disagree"
        )
    for name, checksum in native.items():
        if name in assets:
            require(assets[name]["digest"] == f"sha256:{checksum}", f"Conflicting existing installer: {name}")
    manifest = directory / STAGED
    manifest.write_text("".join(f"{hashes[name]}  {name}\n" for name in sorted(hashes)), encoding="ascii")
    expected = "sha256:" + digest(manifest)
    if STAGED in assets:
        require(assets[STAGED]["digest"] == expected, "Conflicting staged checksums")
    for name in native.keys() - assets.keys():
        gh("release", "upload", tag, str(directory / name))
    current = release_assets(tag)
    for name, checksum in hashes.items():
        require(current[name]["digest"] == f"sha256:{checksum}", f"Uploaded digest mismatch for {name}")
    for name in (SUMS, PREVIOUS, STAGED):
        before, after = assets.get(name, {}), current.get(name, {})
        require(
            (before.get("id"), before.get("digest")) == (after.get("id"), after.get("digest")),
            "Release checksums changed during upload",
        )
    if current.get(SUMS, {}).get("digest") != expected:
        if STAGED not in current:
            gh("release", "upload", tag, str(manifest))
        staged = release_assets(tag)[STAGED]
        require(staged["digest"] == expected, "Staged manifest digest mismatch")
        if SUMS in current:
            require(PREVIOUS not in current, "Previous checksum backup already exists")
            api(f"releases/assets/{current[SUMS]['id']}", "-X", "PATCH", "-f", f"name={PREVIOUS}")
        api(f"releases/assets/{staged['id']}", "-X", "PATCH", "-f", f"name={SUMS}")
    final = release_assets(tag)
    require(final[SUMS]["digest"] == expected, "Final manifest digest mismatch")
    for name in (PREVIOUS, STAGED):
        if name in final:
            original = assets.get(name, assets.get(SUMS))
            require(
                original and final[name]["id"] == original["id"], "Unexpected checksum asset during cleanup"
            )
            gh("api", f"repos/{os.environ['GH_REPO']}/releases/assets/{original['id']}", "-X", "DELETE")
    print(manifest.read_text(), end="")


def main():
    tag, run_id = os.environ["RELEASE_TAG"], os.environ["DESKTOP_RUN_ID"]
    require(
        re.fullmatch(r"v\d+\.\d+\.\d+", tag) and re.fullmatch(r"[1-9]\d*", run_id), "Invalid tag or run ID"
    )
    artifacts = verify_run(tag, run_id)
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        attach(tag, directory, installers(tag, artifacts, directory))


if __name__ == "__main__":
    main()

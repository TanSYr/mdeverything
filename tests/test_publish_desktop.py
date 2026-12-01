"""Exercise release attachment retries and trust checks without publishing anything."""

import hashlib
from pathlib import Path

import pytest


@pytest.fixture
def publish(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    monkeypatch.setenv("GH_REPO", "owner/repo")
    import publish_desktop

    return publish_desktop


@pytest.fixture
def prerelease(publish, monkeypatch, tmp_path):
    content = {}
    names = {}
    mutations = []

    def add(name, data):
        assert name not in names.values()
        key = len(content) + 1
        content[key], names[key] = data, name

    def assets(tag):
        return {
            name: {"id": key, "digest": "sha256:" + hashlib.sha256(content[key]).hexdigest()}
            for key, name in names.items()
        }

    def download(path, destination, *headers):
        destination.write_bytes(content[int(path.split("/")[-1])])

    def gh(*args):
        mutations.append(args)
        if args[:2] == ("release", "upload"):
            path = Path(args[-1])
            add(path.name, path.read_bytes())
        else:
            assert args[-1] == "DELETE"
            del names[int(args[1].split("/")[-1])]

    def patch(path, *args):
        assert args[:3] == ("-X", "PATCH", "-f")
        new = args[-1].removeprefix("name=")
        assert new not in names.values()
        names[int(path.split("/")[-1])] = new
        mutations.append(("rename", new))

    monkeypatch.setattr(publish, "release_assets", assets)
    monkeypatch.setattr(publish, "download", download)
    monkeypatch.setattr(publish, "api", patch)
    monkeypatch.setattr(publish, "gh", gh)
    sources = ["mdeverything-1.2.3-py3-none-any.whl", "mdeverything-1.2.3.tar.gz"]
    for name in sources:
        add(name, name.encode())
    hashes = assets(None)
    add(publish.SUMS, "".join(f"{hashes[n]['digest'][7:]}  {n}\n" for n in sources).encode())
    native = {}
    for platform, extension in publish.PLATFORMS.items():
        path = tmp_path / f"mdeverything-1.2.3-{platform.replace(' ', '-')}.{extension}"
        path.write_bytes(path.name.encode())
        native[path.name] = publish.digest(path)
    return native, add, mutations


@pytest.mark.parametrize("interrupt", [False, True])
def test_verified_release_is_retryable(publish, prerelease, tmp_path, monkeypatch, interrupt):
    native, _, mutations = prerelease
    if interrupt:
        patch = publish.api

        def interrupted(path, *args):
            if args[-1] == f"name={publish.SUMS}":
                raise OSError("interrupted")
            return patch(path, *args)

        with monkeypatch.context() as context:
            context.setattr(publish, "api", interrupted)
            with pytest.raises(OSError, match="interrupted"):
                publish.attach("v1.2.3", tmp_path, native)
    publish.attach("v1.2.3", tmp_path, native)
    assets = publish.release_assets(None)
    assert len(assets) == 6 and publish.SUMS in assets
    assert all(assets[name]["digest"] == "sha256:" + sha for name, sha in native.items())
    mutations.clear()
    publish.attach("v1.2.3", tmp_path, native)
    assert not mutations


def test_conflicting_installer_stops_before_upload(publish, prerelease, tmp_path):
    native, add, mutations = prerelease
    add(next(iter(native)), b"different release")
    with pytest.raises(ValueError, match="Conflicting existing installer"):
        publish.attach("v1.2.3", tmp_path, native)
    assert not mutations


def test_verify_run_requires_installed_app_smoke(publish, monkeypatch):
    repository = {"full_name": "owner/repo"}
    run = dict(
        head_sha="c",
        path=".github/workflows/desktop.yml",
        head_branch="v1.2.3",
        status="completed",
        conclusion="success",
        repository=repository,
        head_repository=repository,
    )
    response = {
        "actions/runs/42": run,
        "git/ref/tags/v1.2.3": {"object": {"type": "tag", "sha": "t"}},
        "git/tags/t": {"object": {"type": "commit", "sha": "c"}},
        "actions/runs/42/jobs?filter=latest&per_page=100": {"jobs": []},
        "actions/runs/42/artifacts?per_page=100": {"artifacts": []},
    }
    jobs = response["actions/runs/42/jobs?filter=latest&per_page=100"]["jobs"]
    for name in publish.PLATFORMS:
        installed = (
            "Install and test Windows application"
            if name.startswith("win")
            else "Verify mounted macOS application"
        )
        steps = [{"name": n, "conclusion": "success"} for n in [*publish.SMOKE, installed]]
        jobs.append({"name": name, "conclusion": "success", "steps": steps})
    monkeypatch.setattr(publish, "api", response.__getitem__)
    assert publish.verify_run("v1.2.3", "42") == {}
    jobs[0]["steps"][-1]["conclusion"] = "skipped"
    with pytest.raises(ValueError, match="Missing native smoke checks"):
        publish.verify_run("v1.2.3", "42")
    run["head_sha"] = "other"
    with pytest.raises(ValueError, match="Tag commit"):
        publish.verify_run("v1.2.3", "42")

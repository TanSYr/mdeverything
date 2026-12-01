from concurrent.futures import ThreadPoolExecutor
from threading import Event

from mdeverything import cli
from mdeverything.models import Document


def caption(path, text="a source"):
    path.write_text(f"WEBVTT\n\n00:00.000 --> 00:01.000\n{text}\n", encoding="utf-8")


def test_repeat_mixed_batch_after_failure(tmp_path, capsys):
    first, missing = tmp_path / "first.vtt", tmp_path / "second.vtt"
    caption(first)
    batch = tmp_path / "inputs.txt"
    batch.write_text(f"{first}\n{missing}\n")
    out = tmp_path / "out"
    command = ["convert", "--batch", str(batch), "-o", str(out), "--resume"]
    assert cli.main(command) == 1
    capsys.readouterr()

    caption(missing)
    assert cli.main(command) == 0
    result = capsys.readouterr()
    assert result.err.count("Reusing verified export.") == 1
    assert result.out.splitlines() == [str(out / name / "document.md") for name in ("first", "second")]
    # An ordinary conversion still creates a new output folder.
    assert cli.main(["convert", str(first), "-o", str(out)]) == 0
    assert (out / "first-2" / "document.md").exists()


def test_input_options_and_edited_results_invalidate_receipt(tmp_path):
    path = tmp_path / "a.vtt"
    caption(path)
    out = tmp_path / "out"
    command = ["convert", str(path), "-o", str(out), "--resume"]
    assert cli.main(command) == 0
    (out / "a/document.md").write_text("My corrected transcript")
    assert cli.main(command) == 0
    assert (out / "a/document.md").read_text() == "My corrected transcript"
    (out / "a-2/document.srt").unlink()
    assert cli.main(command) == 0
    assert (out / "a-3/document.srt").exists()
    caption(path, "same path, new words")
    assert cli.main(command) == 0
    assert "new words" in (out / "a-4/document.md").read_text()
    assert cli.main(command + ["--language", "en"]) == 0
    assert (out / "a-5/document.md").exists()


def test_articles_cookie_changes_and_private_index(tmp_path, monkeypatch):
    url = "https://example.com/public?token=example-sensitive-fixture"
    jar = tmp_path / "cookies.txt"
    jar.write_text("example-private-cookie")
    calls = []

    def converted(source, **options):
        calls.append(1)
        return Document("article", source, "en", "article", [], body_markdown="A paragraph.")

    monkeypatch.setattr(cli, "convert", converted)
    out = tmp_path / "out"
    command = ["convert", url, "-o", str(out), "--cookies", str(jar), "--resume"]
    assert cli.main(command) == cli.main(command) == 0
    assert len(calls) == 1
    for receipt in (out / ".mde-resume").glob("*.json"):
        contents = receipt.read_text()
        assert url not in contents and jar.read_text() not in contents
    jar.write_text("different account")
    assert cli.main(command) == 0
    assert len(calls) == 2
    assert not list(out.rglob("*.srt"))


def test_concurrent_identical_inputs_convert_once(tmp_path, monkeypatch):
    path = tmp_path / "clip.vtt"
    caption(path)
    command = ["convert", str(path), "-o", str(tmp_path / "out"), "--resume"]
    started, release = Event(), Event()
    convert = cli.convert
    calls = []

    def slow(source, **options):
        calls.append(source)
        started.set()
        assert release.wait(5)
        return convert(source, **options)

    monkeypatch.setattr(cli, "convert", slow)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(cli.main, command)
        assert started.wait(5)
        second = pool.submit(cli.main, command)
        release.set()
        assert first.result() == second.result() == 0
    assert calls == [str(path)]


def test_requested_but_missing_notes_are_retried(tmp_path, monkeypatch):
    from mdeverything import notes

    path = tmp_path / "clip.vtt"
    caption(path)
    out = tmp_path / "out"
    command = ["convert", str(path), "--notes", "--resume", "-o", str(out)]

    def unavailable(doc):
        raise ConnectionError("offline")

    monkeypatch.setattr(notes, "generate_notes", unavailable)
    assert cli.main(command) == 0
    assert not list((out / ".mde-resume").glob("*.json"))
    monkeypatch.setattr(notes, "generate_notes", lambda _: "A study note")
    assert cli.main(command) == cli.main(command) == 0
    assert "A study note" in (out / "clip-2/document.md").read_text()
    assert not (out / "clip-3").exists()


def test_source_changed_during_conversion_is_not_checkpointed(tmp_path, monkeypatch):
    path = tmp_path / "moving.vtt"
    caption(path)
    convert = cli.convert

    def changed(source, **options):
        doc = convert(source, **options)
        caption(path, "edited during conversion")
        return doc

    monkeypatch.setattr(cli, "convert", changed)
    out = tmp_path / "out"
    assert cli.main(["convert", str(path), "--resume", "-o", str(out)]) == 1
    assert not list((out / ".mde-resume").glob("*.json"))

"""What the ULID check does with the documents the scope excludes: it reads them only
to resolve a reference nothing in scope answers, and one it cannot read is not a
crash. The rules that fit a conformance case are in `conformance/ulids.yaml`; these are
the ones a case cannot hold (a file that is not UTF-8) or that are about cost."""

from pathlib import Path

import pytest

from docsys.checks import ulids
from docsys.config import load_config
from docsys.yaml_frontmatter import Frontmatter, load

CONFIG = "version: 1\nscope:\n  exclude:\n    old/: predates docsys; awaiting review\n"
NOT_UTF8 = b"---\nid: 01K0000000000000000000000B\n---\n\xff\xfe caf\xe9\n"


def workspace(root: Path, files: dict[str, str | bytes]) -> Path:
    root.mkdir()
    (root / "docsys.yaml").write_text(CONFIG, encoding="utf-8")
    for path, content in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return root


def run(root: Path) -> list[str]:
    return [str(finding) for finding in ulids.check(root, load_config(root))]


def test_an_excluded_file_that_is_not_utf8_is_not_read_when_no_reference_needs_it(tmp_path: Path) -> None:
    root = workspace(tmp_path / "w", {"a.md": "---\ntitle: a\n---\n", "old/b.md": NOT_UTF8})
    assert run(root) == []


def test_a_reference_to_an_excluded_record_still_resolves(tmp_path: Path) -> None:
    root = workspace(
        tmp_path / "w",
        {
            "a.md": "---\nsuperseded-by: 01K0000000000000000000000B\n---\n",
            "old/b.md": "---\nid: 01K0000000000000000000000B\n---\n",
            "old/c.md": NOT_UTF8,
        },
    )
    assert run(root) == []


def test_a_dangling_reference_names_the_excluded_files_that_could_not_be_read(tmp_path: Path) -> None:
    root = workspace(tmp_path / "w", {"a.md": "---\nsupersedes: nowhere\n---\n", "old/b.md": NOT_UTF8})
    [finding] = run(root)
    assert "a.md:2: ulids/resolve:" in finding
    assert "old/b.md" in finding


def test_a_dangling_reference_names_no_file_when_every_excluded_file_was_read(tmp_path: Path) -> None:
    root = workspace(tmp_path / "w", {"a.md": "---\nsupersedes: nowhere\n---\n", "old/b.md": "text\n"})
    [finding] = run(root)
    assert "could not be read" not in finding


@pytest.mark.parametrize(
    ("scoped", "opened"),
    [
        ("---\nsupersedes: b\n---\n", []),  # b is in scope
        ("---\nsupersedes: elsewhere\n---\n", ["old/c.md"]),  # nothing in scope answers it
    ],
)
def test_the_excluded_folder_is_opened_only_for_a_reference_left_unresolved(
    scoped: str, opened: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = workspace(
        tmp_path / "w",
        {"a.md": scoped, "b.md": "---\nsuperseded-by: a\n---\n", "old/c.md": "text\n"},
    )
    seen: list[str] = []

    def counting(path: str | Path) -> Frontmatter | None:
        seen.append(Path(path).relative_to(root).as_posix())
        return load(path)

    monkeypatch.setattr(ulids, "load", counting)
    run(root)
    assert [path for path in seen if path.startswith("old/")] == opened

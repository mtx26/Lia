"""The software model (``docs/model/``) against the code, so that it cannot drift: in a block
marked ``%% sync: classes`` the classes and members drawn exist; in ``%% sync: calls`` every
``name(`` and ``lia/…`` mark exists; ``%% sync: sqlite`` is the database's schema, both ways.
Every diagram renders (with Docker; skipped without it)."""

import ast
import os
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from lia.store import Store

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "docs" / "model"
MERMAID = (
    "minlag/mermaid-cli:11.4.2"
    "@sha256:99c983b3ab4e14033f2880bc1b9de17e5090b4515dabd63fe9cf8c0ae6130956"
)
CODE = [
    *sorted((ROOT / "lia" / "src" / "lia").glob("*.py")),
    *sorted((ROOT / "custom_components" / "lia").glob("*.py")),
    ROOT / "lia" / "tests" / "fake_tempo.py",  # Tempo's tools, as Lia's tests know them
]


def blocks(kind: str) -> list[tuple[str, str]]:
    """The Mermaid blocks marked ``%% sync: <kind>``, with their file."""
    return [
        (path.name, block)
        for path in sorted(MODEL.glob("*.md"))
        for block in re.findall(r"```mermaid\n(.*?)```", path.read_text(), re.S)
        if f"%% sync: {kind}\n" in block
    ]


def code() -> tuple[dict[str, set[str]], set[str]]:
    """Each class with its members (methods, fields, ``self.`` attributes), and every function
    name and string literal of the code."""
    classes: dict[str, set[str]] = {}
    names: set[str] = set()
    for path in CODE:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ClassDef):
                members = classes.setdefault(node.name, set())
                for item in ast.walk(node):
                    if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                        members.add(item.name)
                    elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                        members.add(item.target.id)
                    elif isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Store):
                        members.add(item.attr)
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                names.add(node.name)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                names.add(node.value)
    return classes, names


CLASSES, NAMES = code()


@pytest.mark.parametrize(("file", "block"), blocks("classes"))
def test_the_classes_drawn_exist_with_their_members(file: str, block: str) -> None:
    owner = None
    for line in block.splitlines():
        line = re.sub(r"<<.*?>>|«.*?»|\".*?\"", "", line).strip()
        if line.startswith("class "):
            owner = line.split()[1]
            assert owner in CLASSES, f"class {owner} of {file} is not in the code"
            owner = owner if line.endswith("{") else None
        elif line == "}":
            owner = None
        elif owner and (member := re.match(r"[-+#~]?(\w+)", line)):
            name = member[1]
            known = CLASSES[owner]
            assert name in known or f"_{name}" in known, f"{owner}.{name} of {file}: not in code"
        else:
            for name in re.findall(r"\b[A-Z][A-Za-z]+\b", line.split(":")[0]):
                assert name in CLASSES, f"class {name} of {file} is not in the code"


@pytest.mark.parametrize(("file", "block"), blocks("calls") + blocks("classes"))
def test_the_calls_and_marks_drawn_exist(file: str, block: str) -> None:
    for name in re.findall(r"(\w+)\(", block) + re.findall(r"lia/\w+", block):
        assert name in NAMES, f"{name} of {file} is neither a function nor a name of the code"


def test_the_tables_drawn_are_the_database_s(tmp_path: Path) -> None:
    ((file, block),) = blocks("sqlite")
    drawn: dict[str, set[str]] = {}
    for table, column in re.findall(r"^\s*(\w+) : (\w+)", block, re.M):
        drawn.setdefault(table, set()).add(column)
    Store(tmp_path / "lia.sqlite3")
    with sqlite3.connect(tmp_path / "lia.sqlite3") as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        real = {t: {c[1] for c in db.execute(f"PRAGMA table_info({t})")} for t in tables}
    assert drawn == real, f"{file}: the tables drawn differ from store.py's schema"


@pytest.mark.skipif(shutil.which("docker") is None, reason="renders with Docker")
def test_every_diagram_renders(tmp_path: Path) -> None:
    for path in sorted(MODEL.glob("*.md")):
        if "```mermaid" not in path.read_text():
            continue
        shutil.copy(path, tmp_path / path.name)
        user = f"{os.getuid()}:{os.getgid()}"
        run = ["docker", "run", "--rm", "--user", user, "-v", f"{tmp_path}:/data", MERMAID]
        done = subprocess.run(  # noqa: S603 (fixed command)
            [*run, "-q", "-i", f"/data/{path.name}", "-o", f"/data/out-{path.name}"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, f"{path.name} does not render: {done.stderr[-500:]}"

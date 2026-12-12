"""The package imports the standard library only and names no server, tool, asset or path of any project."""
import ast
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
FORBIDDEN_WORDS = ("hydraulic", "assetops", "causal", "iot", "couchdb", "episode.json", "/Users/", "seed0")


def sources():
    return sorted(p for p in PACKAGE.glob("*.py"))


def test_imports_are_standard_library_or_the_package():
    for path in sources():
        tree = ast.parse(path.read_text(), str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    assert node.level == 1, (path.name, node.lineno)  # within the package only
                    continue
                names = [node.module.split(".")[0]]
            else:
                continue
            for name in names:
                assert name in sys.stdlib_module_names, (path.name, node.lineno, name)


def test_the_package_names_nothing_of_a_project():
    for path in sources():
        text = path.read_text().lower()
        for word in FORBIDDEN_WORDS:
            assert word.lower() not in text, (path.name, word)


def test_the_worker_imports_no_process_file_or_network_module():
    tree = ast.parse((PACKAGE / "worker.py").read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert imported == {"json", "resource", "sys"}

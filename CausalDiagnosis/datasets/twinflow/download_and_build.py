"""Fetch the pinned pilot and verify every file against source.json."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen


MANIFEST = Path(__file__).with_name("source.json")


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(root):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        path = Path(root) / entry.get("local_path", entry["path"])
        if not path.is_file() or digest(path) != entry["sha256"]:
            raise ValueError(f"missing or changed pinned input: {entry['path']}; run the download command")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).with_name("data"))
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args(argv)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if args.download:
        for entry in manifest["files"]:
            path = args.root / entry.get("local_path", entry["path"])
            if path.is_file() and digest(path) == entry["sha256"]:
                continue
            url = f"https://raw.githubusercontent.com/imb-hsu/twinflow/{manifest['revision']}/{entry['path']}"
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(path.suffix + ".part")
            try:
                with urlopen(url, timeout=120) as response, temporary.open("wb") as output:
                    while chunk := response.read(1024 * 1024):
                        output.write(chunk)
                if digest(temporary) != entry["sha256"]:
                    raise ValueError(f"SHA-256 mismatch: {entry['path']}")
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
    verify(args.root)
    print(f"Verified {len(manifest['files'])} pinned files at {args.root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

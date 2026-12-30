"""Build portable downloads from one clean Git commit using the standard library."""

import argparse
import hashlib
import io
import re
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.0.0"
PREFIX = f"instant-compression-{VERSION}"
HTML = "instant-compression.html"
WHEEL = f"instant_compression-{VERSION}-py3-none-any.whl"
ENTRY = b"from instant_compression.__main__ import main\nraise SystemExit(main())\n"
MODULES = {
    f"instant_compression/{name}.py"
    for name in (
        "__init__",
        "__main__",
        "instant",
        "hermes",
        "profile",
        "check_hermes",
        "archive",
    )
}
ROOT_FILES = {
    ".gitattributes",
    ".gitignore",
    "LICENSE",
    "SECURITY.md",
    "README.md",
    "pyproject.toml",
    "tools/build_release.py",
    HTML,
}
EXTRAS = re.compile(
    r"(?:assets/[\w-]+\.svg|docs/[\w-]+\.md|tests/test_[\w-]+\.py"
    r"|examples/[\w-]+\.(?:json|txt|py))",
    re.ASCII,
)


def snapshot():
    """Read only ordinary blobs from a single commit. Ignore untracked files."""

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)

    if git("rev-parse", "--show-prefix").strip():
        raise ValueError("Run this builder in its own Git repository")
    commit = git("rev-parse", "--verify", "HEAD").strip().decode()
    if git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Commit or set aside tracked edits before building")

    files = {}
    for record in git("ls-tree", "-rz", commit).split(b"\0"):
        if not record:
            continue
        meta, path = record.split(b"\t", 1)
        mode, kind, oid = meta.split()
        name = path.decode("utf-8")
        if mode not in (b"100644", b"100755") or kind != b"blob":
            raise ValueError("Links and submodules cannot be shipped")
        if name not in MODULES | ROOT_FILES and not EXTRAS.fullmatch(name):
            raise ValueError(f"Review unexpected release path {name!r}")
        files[name] = git("cat-file", "blob", oid.decode())

    missing = (MODULES | {HTML, "README.md", "pyproject.toml"}) - files.keys()
    if missing:
        raise ValueError(f"Missing required files {sorted(missing)}")
    return files


def archive(files):
    """Fixed order, epoch and permissions. No paths or dates from the build host."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, files[name])
    return out.getvalue()


def build(out):
    files = snapshot()
    package = {name: files[name] for name in MODULES}
    downloads = {
        HTML: files[HTML],
        "instant-compression.pyz": archive({"__main__.py": ENTRY, **package}),
        f"{PREFIX}.zip": archive(
            {f"{PREFIX}/{key}": value for key, value in files.items()}
        ),
    }
    out.mkdir(parents=True, exist_ok=True)
    if out == ROOT or any(
        (out / key).is_symlink() for key in (*downloads, WHEEL, "SHA256SUMS.txt")
    ):
        raise ValueError("Use a separate output directory with ordinary files")
    wheel = out / WHEEL
    if wheel.is_file():
        with zipfile.ZipFile(wheel) as z:
            contents = {
                k: z.read(k)
                for k in z.namelist()
                if k.startswith("instant_compression/")
            }
            if contents != package:
                raise ValueError("Wheel package differs from this commit")
    for name, data in downloads.items():
        (out / name).write_bytes(data)
    if wheel.is_file():
        downloads[WHEEL] = wheel.read_bytes()
    checksums = "".join(
        f"{hashlib.sha256(downloads[name]).hexdigest()}  {name}\n"
        for name in sorted(downloads)
    )
    (out / "SHA256SUMS.txt").write_text(checksums, encoding="ascii", newline="\n")
    print(checksums, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", required=True, type=Path, help="Dedicated release directory"
    )
    try:
        build(parser.parse_args().out.resolve())
    except (
        OSError,
        ValueError,
        subprocess.CalledProcessError,
        zipfile.BadZipFile,
    ) as exc:
        parser.error(str(exc))

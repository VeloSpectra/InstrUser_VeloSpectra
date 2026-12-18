# SPDX-License-Identifier: GPL-3.0-only
"""Stage a clean Windows release from PyInstaller output, never from a live app."""
from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
from pathlib import Path
import platform
import shutil
import sys
import zipfile

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))
from velo.product import APP_NAME as APP, VERSION
from tools.frontend_files import frontend_files

TAG = f"{APP}-{VERSION}"
STAGE = BACKEND / "build" / TAG
PAYLOAD = STAGE / "payload" / APP
DIST = BACKEND / "dist"
PORTABLE = DIST / f"{TAG}-Windows.zip"
SOURCE = DIST / f"{TAG}-source.zip"
SETUP = DIST / f"{APP}-Setup-{VERSION}.exe"
EXAMPLES = [ROOT / "examples" / f"{TAG}-Examples-{language}.json" for language in ("zh-CN","en-US")]
MANUALS = [ROOT / f"{APP} {title}.docx" for title in ("使用说明书","User Guide")]
NOTES = ROOT / "docs" / f"{TAG}.md"
SKILL = ROOT / "create-instruser-velospectra-project"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_plugins(directory):
    forbidden = [p for p in directory.rglob("*") if p.is_file() and
                 p.suffix.lower() in (".dll", ".exe", ".pyd") and
                 ("ffmpeg" in p.name.lower() or p.name.lower().startswith(
                     ("avcodec-", "avformat-", "avutil-", "swscale-", "swresample-")))]
    require(not forbidden, f"Unexpected video components: {forbidden}")


def write_zip(path, sources, base):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for f in sorted(sources):
            require(f.is_file() and not f.is_symlink(), f"Missing or linked file: {f}")
            archive.write(f, f.relative_to(base).as_posix())
    with zipfile.ZipFile(path) as archive:
        require(archive.testzip() is None, f"Corrupt archive: {path}")
        print(path.name, len(archive.namelist()), "files", path.stat().st_size, flush=True)


def project_files():
    # Include editable sources, tests, build inputs and public examples only.
    files = {ROOT / f for f in ("README.md", "LICENSE", "THIRD_PARTY_NOTICES.md",
             ".gitignore", ".gitattributes", "package.json", "package-lock.json",
             "virtual instruments/README.md", "backend/README.md", "backend/main.py",
             "backend/requirements.txt", "backend/requirements-build.txt",
             "backend/build.ps1", "backend/build_objects.ps1", "backend/test_phase1.ps1",
             "backend/installer.iss", "backend/ChineseSimplified.isl",
             "backend/version_info.txt", f"backend/{APP}.spec", f"backend/{APP}.ico")}
    files.update([NOTES, *EXAMPLES, *MANUALS, *(doc.with_suffix(".md") for doc in MANUALS)])
    files.update(ROOT / path for path in ("README.zh-CN.md","backend/README.zh-CN.md",
        "virtual instruments/README.zh-CN.md","THIRD_PARTY_NOTICES.zh-CN.md"))
    files.update(frontend_files(ROOT))
    for pattern in ("backend/velo/*.py", "backend/tools/*.py", "backend/tests/*.py",
                    "backend/tests/*.cjs", "docs/zh-CN/img/*.png", "docs/en-US/img/*.png", "virtual instruments/src/*.py",
                    "virtual instruments/src/build.ps1"):
        files.update(ROOT.glob(pattern))
    tests = BACKEND / "tests"
    files.update(tests / f"{name}_config.json" for name in ("contour", "curve", "demo", "monitor"))
    fixtures = tests / "fixtures"
    files.update(fixtures / "frames" / f"{key}.png" for key in "SBCM")
    files.update(fixtures / "fivelab" / name for name in
                 ("Berr.png", "Bend.png", "Send.png", "Mend.png", "Cend.png", "Fend.png",
                  "instruments.json", "cover.json"))
    files.update(SKILL / name for name in ("SKILL.md", "agents/openai.yaml",
                                          "assets/magnet.json", "assets/spectrometer.json"))
    files.update(SKILL.glob("references/**/*.md"))
    files.update(SKILL.glob("Guide.*.md"))
    files.update(SKILL.glob("assets/*.en-US.json"))
    files.update(SKILL.glob("scripts/*.py"))
    for path in files:
        require(path.is_file() and path.resolve() == path.absolute(), f"Missing or linked source: {path}")
    return files


def source_archive():
    DIST.mkdir(exist_ok=True)
    write_zip(SOURCE, project_files(), ROOT)


def collect_licenses(app):
    from PyInstaller.archive.readers import CArchiveReader

    dest = app / "licenses"
    def copy(src, rel):
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
    copy(ROOT / "frontend/lib/Drawflow-LICENSE.txt", "Drawflow/LICENSE.txt")
    copy(Path(sys.base_prefix) / "LICENSE.txt", "Python/LICENSE.txt")
    archive = CArchiveReader(str(app / (APP + ".exe")))
    modules = {k.split(".")[0] for k in archive.open_embedded_archive("PYZ.pyz").toc}
    included = {v for k, vs in metadata.packages_distributions().items() if k in modules for v in vs}
    included.update(("pywin32", "opencv-python-headless", "pyinstaller", "pywebview",
                     "rapidocr", "onnxruntime", "numpy", "shapely"))
    rows = ["Component\tVersion\tUpstream", f"Python\t{platform.python_version()}\thttps://www.python.org/",
            "Drawflow\tvendored\thttps://github.com/jerosoler/Drawflow"]
    for name in sorted(included, key=str.casefold):
        d = metadata.distribution(name)
        rows.append(f"{name}\t{d.version}\thttps://pypi.org/project/{name}/{d.version}/")
        for f in d.files or ():
            if not any(part.lower().endswith(".dist-info") for part in f.parts):
                continue
            if len(f.parts) < 2 or ".." in f.parts:
                continue
            if f.parts[1].lower() == "licenses" or f.name.lower().startswith(
                    ("license", "licence", "copying", "notice", "copyright", "thirdparty")):
                rel = f.parts[2:] if f.parts[1].lower() == "licenses" else f.parts[1:]
                copy(d.locate_file(f), Path(name, *rel))
    for name, folder, filenames in [
        ("opencv-python-headless", "cv2", ("LICENSE.txt", "LICENSE-3RD-PARTY.txt")),
        ("onnxruntime", "onnxruntime", ("LICENSE", "ThirdPartyNotices.txt"))]:
        for fn in filenames:
            copy(metadata.distribution(name).locate_file(folder + "/" + fn), Path(name) / fn)
    extra = {
        "pyinstaller": "PyInstaller bootloader exception\nhttps://pyinstaller.org/en/stable/license.html\nhttps://github.com/pyinstaller/pyinstaller/blob/develop/COPYING.txt\n",
        "proxy_tools": "Package metadata: MIT. Original source header follows.\n" +
            metadata.distribution("proxy_tools").locate_file("proxy_tools/__init__.py").read_text(
                encoding="utf8").split('"""')[1] + "\nhttps://github.com/jtushman/proxy_tools\n",
    }
    for name, msg in extra.items():
        (dest / name).mkdir(exist_ok=True)
        (dest / name / "NOTICE.txt").write_text(msg, encoding="utf8")
    for name in included:
        require((dest / name).is_dir(), f"Missing license materials: {name}")
    for name in ("MODEL_LICENSES.md", "LICENSE_GEOS", "ThirdPartyNotices.txt"):
        require(any(dest.rglob(name)), f"Missing license: {name}")
    (dest / "components.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8-sig")
    print("Collected license materials for", len(included), "Python distributions", flush=True)


def prepare():
    require((PAYLOAD / (APP + ".exe")).is_file(), "Compile the application first")
    check_plugins(PAYLOAD)
    for src, label in (("LICENSE", "LICENSE.txt"), ("THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.txt"), ("THIRD_PARTY_NOTICES.zh-CN.md","THIRD_PARTY_NOTICES.zh-CN.txt")):
        require((ROOT / src).read_bytes() == (PAYLOAD / "_internal/frontend/legal" / label).read_bytes(),
                f"Out-of-date UI: {src}")
        shutil.copyfile(ROOT / src, PAYLOAD / label)
    collect_licenses(PAYLOAD)
    source_archive()
    (PAYLOAD / "source").mkdir(exist_ok=True)
    shutil.copyfile(SOURCE, PAYLOAD / "source" / SOURCE.name)
    for f in (*EXAMPLES, *MANUALS, NOTES):
        shutil.copyfile(f, PAYLOAD / f.name)
    for example in EXAMPLES:
        shutil.copyfile(example, DIST / example.name)
    require(not any((PAYLOAD / n).exists() for n in ("logs", "webview")), "Use clean staging")
    check_plugins(PAYLOAD)
    write_zip(PORTABLE, (p for p in PAYLOAD.rglob("*") if p.is_file()), PAYLOAD.parent)
    standalone = DIST / VERSION / APP
    if standalone.exists():
        print("Keeping existing unpacked copy. Unzip the new Windows ZIP to a fresh directory.")
    else:
        shutil.copytree(PAYLOAD, standalone)


def checksums(setup):
    files = [SOURCE, PORTABLE, *(DIST / example.name for example in EXAMPLES)] + ([SETUP] if setup else [])
    lines = []
    for file in files:
        with file.open("rb") as stream:
            lines.append(hashlib.file_digest(stream, "sha256").hexdigest() + "  " + file.name)
    (DIST / (TAG + "-SHA256.txt")).write_text("\n".join(lines) + "\n", encoding="ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["source", "prepare", "checksums"])
    parser.add_argument("--setup", action="store_true")
    opts = parser.parse_args()
    if opts.step == "source":
        source_archive()
    elif opts.step == "prepare":
        prepare()
    else:
        checksums(opts.setup)

# Switch 2 Connect Slim - in-app updater.
# Copyright (C) 2026 GainzGoblin69. Part of a modified version of Switch 2 Connect
# by TommyWabg. Licensed under the GNU General Public License v3 or later.
#
# The newest version number is the VERSION file on the repo's main branch. An update
# downloads main's source zip from GitHub and copies it over the app folder, keeping the
# user's settings (config.yaml) and Python environment (.venv). A file that can't
# be replaced while the app runs (a loaded driver DLL) is saved next to it as
# "<name>.slim-new" and swapped in by apply_pending_updates() on the next start,
# before anything loads it.

import hashlib
import logging
import os
import shutil
import ssl
import tempfile
import urllib.request
import zipfile

logger = logging.getLogger("slim.updater")

REPO = "GainzGoblin69/Switch2Connect-Slim"
REPO_URL = f"https://github.com/{REPO}"
BRANCH = "main"
VERSION_URL = f"https://api.github.com/repos/{REPO}/contents/VERSION?ref={BRANCH}"
ZIP_URL = "https://api.github.com/repos/{repo}/zipball/{ref}"

# Never overwritten by an update: the user's own settings and environment.
KEEP_FILES = {"config.yaml"}
KEEP_DIRS = {".venv", ".git", "dist", "build"}
PENDING_SUFFIX = ".slim-new"


def parse_version(text):
    """'v1.2.3' or '1.2' -> (1, 2, 3) / (1, 2, 0); anything else -> None."""
    text = str(text or "").strip().lstrip("vV")
    parts = text.split(".")
    if not 1 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        return None
    nums = [int(p) for p in parts] + [0] * (3 - len(parts))
    return tuple(nums)


def _open(url, timeout, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Switch2Connect-Slim-Updater",
        "Accept": accept,
    })
    return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())


def latest_release(timeout=10):
    """Return (ref, version_tuple) for the newest version on GitHub, or None."""
    with _open(VERSION_URL, timeout, accept="application/vnd.github.raw") as resp:
        text = resp.read().decode("utf-8", errors="replace").strip()
    version = parse_version(text.splitlines()[0] if text else "")
    if version is None:
        return None
    return (BRANCH, version)


def _file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_target(app_root, rel):
    """Resolve a path from the zip inside app_root, or None if it would escape it."""
    rel = rel.replace("\\", "/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts) or ":" in parts[0]:
        return None
    if parts[0] in KEEP_DIRS or (len(parts) == 1 and parts[0] in KEEP_FILES):
        return None
    target = os.path.realpath(os.path.join(app_root, *parts))
    root = os.path.realpath(app_root)
    if os.path.commonpath([root, target]) != root:
        return None
    return target


def download_and_install(ref, app_root, timeout=60):
    """Download the source at `ref` (a branch) and copy it over app_root.

    Returns a dict: {"updated": n, "pending": n, "requirements_changed": bool}.
    """
    req_path = os.path.join(app_root, "requirements-slim.txt")
    old_req = _file_hash(req_path) if os.path.isfile(req_path) else None

    tmp_dir = tempfile.mkdtemp(prefix="s2c_slim_update_")
    try:
        zip_path = os.path.join(tmp_dir, "update.zip")
        with _open(ZIP_URL.format(repo=REPO, ref=ref), timeout) as resp, open(zip_path, "wb") as out:
            shutil.copyfileobj(resp, out)

        updated = pending = 0
        with zipfile.ZipFile(zip_path) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            if not names:
                raise RuntimeError("The update download was empty.")
            # GitHub zips put everything in one top folder: Owner-Repo-<sha>/...
            top = names[0].split("/", 1)[0] + "/"
            if not all(n.startswith(top) for n in names):
                raise RuntimeError("The update download has an unexpected layout.")
            if top + "src/slim.py" not in names:
                raise RuntimeError("The update download doesn't contain the slim app.")
            for name in names:
                target = _safe_target(app_root, name[len(top):])
                if target is None:
                    continue
                data = zf.read(name)
                if os.path.isfile(target):
                    with open(target, "rb") as f:
                        if f.read() == data:
                            continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                staged = target + PENDING_SUFFIX
                with open(staged, "wb") as f:
                    f.write(data)
                try:
                    os.replace(staged, target)
                    updated += 1
                except OSError:
                    # In use (e.g. a loaded DLL): swapped in on the next start.
                    pending += 1
                    logger.info("Update for %s will be applied on restart", target)

        new_req = _file_hash(req_path) if os.path.isfile(req_path) else None
        return {"updated": updated, "pending": pending,
                "requirements_changed": new_req != old_req}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def apply_pending_updates(app_root):
    """Swap in files an earlier update couldn't replace. Call before importing the app."""
    count = 0
    for dirpath, dirnames, filenames in os.walk(app_root):
        dirnames[:] = [d for d in dirnames if d not in KEEP_DIRS and d != "__pycache__"]
        for fn in filenames:
            if fn.endswith(PENDING_SUFFIX):
                staged = os.path.join(dirpath, fn)
                try:
                    os.replace(staged, staged[: -len(PENDING_SUFFIX)])
                    count += 1
                except OSError:
                    logger.warning("Could not apply pending update %s", staged)
    return count


def wait_for_process_exit(pid, timeout_ms=20000):
    """Wait for the old copy of the app to close, so the two never share the chip."""
    try:
        import ctypes
        SYNCHRONIZE = 0x00100000
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if handle:
            kernel32.WaitForSingleObject(handle, int(timeout_ms))
            kernel32.CloseHandle(handle)
    except Exception:
        pass

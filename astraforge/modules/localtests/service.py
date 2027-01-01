# SPDX-License-Identifier: AGPL-3.0-only
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from ... import access, sandbox
from ...errors import AppError, Conflict, NotFound, ServiceError
from ...history import log
from ...quality import read_junit

LONGEST = 900
RESULT = "astraforge-results.xml"
LEFT_OUT = (
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".env",
    ".env.*",
    "*.pem",
    "*.pfx",
    "*.key",
    "id_rsa*",
    "id_ed25519*",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".aws",
    ".ssh",
)  # nothing here needs a key
MOST_FILES, MOST_BYTES = 200_000, 2_000_000_000
NO_PLACE = "This needs a place that is cut off from the rest of the computer. On Linux AstraForge makes one by itself. On Windows and macOS install Docker Desktop and start it."
LINE = re.compile(
    r"^(\w+) \(([\w.<>]+)\)(?:\n[^\n]*?)? \.\.\. (ok|FAIL|ERROR|skipped|expected failure|unexpected success)", re.M
)  # python -m unittest -v
WORD = {"ok": "passed", "expected failure": "passed", "skipped": "skipped"}


def guess(folder: Path) -> tuple[str, str]:
    """A command and a container image that fit most projects of this kind."""
    has = lambda *names: any((folder / n).is_file() for n in names)
    if has("package.json"):
        return "npm test", "node:22"
    if has("go.mod"):
        return "go test ./...", "golang:1"
    if has("Cargo.toml"):
        return "cargo test --offline", "rust:1"
    if (
        has("pytest.ini", "conftest.py", "tests/conftest.py")
        or has("pyproject.toml")
        and "pytest" in (folder / "pyproject.toml").read_text(encoding="utf-8", errors="replace")
    ):
        return f"python3 -m pytest -q --junitxml={RESULT}", "python:3.12"
    return "python3 -m unittest discover -v", "python:3.12"


def copy(folder: Path, to: Path) -> None:
    """Without version history and without files that usually hold keys. A link that leads out of the folder is left out."""
    skip, count = shutil.ignore_patterns(*LEFT_OUT), [0, 0]

    def ignore(place: str, names: list[str]) -> set[str]:
        out = set(skip(place, names))
        for name in set(names) - out:
            path = Path(place) / name
            if path.is_symlink():
                if not path.resolve().is_relative_to(folder):
                    out.add(name)
            elif path.is_file():
                count[0], count[1] = count[0] + 1, count[1] + path.stat().st_size
            elif not path.is_dir():
                out.add(name)  # a pipe or a device
        if count[0] > MOST_FILES or count[1] > MOST_BYTES:
            raise AppError("This folder is too large. Choose the folder of one project.")
        return out

    shutil.copytree(folder, to, symlinks=True, ignore=ignore, dirs_exist_ok=True)


def container(command: list[str], folder: Path, image: str, seconds: int) -> tuple[int, str]:
    """The same with Docker or Podman. The image has to be there already, because nothing is loaded from the network here."""
    program = shutil.which("docker") or shutil.which("podman")
    if not program:
        raise ServiceError(NO_PLACE, 400)
    name = "astraforge-test-" + uuid.uuid4().hex[:12]
    work = subprocess.Popen(
        [
            program,
            "run",
            "--rm",
            "--name",
            name,
            "--pull",
            "never",
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            "1000",
            "--memory",
            "4g",
            "--env",
            "HOME=/tmp",
            "--volume",
            f"{folder}:/work",
            "--workdir",
            "/work",
            "--entrypoint",
            command[0],
            image,
            *command[1:],
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
    )
    code, text = sandbox.collect(
        work,
        seconds,
        lambda: subprocess.run(
            [program, "kill", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30
        ),
    )
    if code == 125:  # the container never started
        raise ServiceError(
            f"Docker did not start it. Is it running, and is the image there? In a terminal: docker pull {image}. It said: {text[-300:]}",
            400,
        )
    return code, text


def results(folder: Path, since: float) -> list[dict]:
    """From every JUnit file that the tests wrote. What they left behind is not trusted: no link is followed, and the size has a limit."""
    found: list[dict] = []
    for place, folders, names in os.walk(folder):
        folders[:] = [f for f in folders if f not in ("node_modules", ".venv", "venv", "vendor")]
        for name in names:
            path = Path(place) / name
            if (
                name.endswith(".xml")
                and not path.is_symlink()
                and path.is_file()
                and path.stat().st_mtime >= since - 2
                and path.stat().st_size < 20_000_000
                and len(found) < 50_000
            ):
                try:
                    found += read_junit(path.read_text(encoding="utf-8", errors="replace"))
                except AppError:
                    continue  # another kind of file
    return found


def run_tests(folder: Path, command: str, image: str, hide: tuple = (), seconds: int = LONGEST) -> dict:
    words = split(command)
    with tempfile.TemporaryDirectory(prefix="astraforge-tests-", ignore_cleanup_errors=True) as place:
        work, began = Path(place) / "work", time.time()
        copy(folder, work)
        if sandbox.available():
            where, (code, text) = "a closed part of this computer", sandbox.run(words, work, seconds, hide=hide)
        else:
            where, (code, text) = "a container", container(words, work, image, seconds)
        cases = results(work, began)
    if not cases:
        cases = [
            {
                "name": m[1],
                "suite": m[2],
                "result": WORD.get(m[3], "failed"),
                "message": "",
                "codes": codes(f"{m[1]} {m[2]}"),
            }
            for m in LINE.finditer(text)
        ]
    listed = bool(cases)
    if (
        not listed or code and not any(c["result"] == "failed" for c in cases)
    ):  # what the command says in the end counts, also when no single test failed
        cases.append(
            {
                "name": command[:300],
                "suite": "The whole command",
                "result": "failed" if code else "passed",
                "message": "" if not code else f"It ended with {code}",
                "codes": set(),
            }
        )
    return {"code": code, "text": text[-20000:], "cases": cases, "where": where}


def codes(text: str) -> set:
    from ...quality import _codes

    return set(_codes(text))


def split(command: str) -> list[str]:
    """Words and no shell, so a sign such as & or > has no meaning."""
    try:
        words = shlex.split(str(command or ""))
    except ValueError:
        words = []
    if not words or len(command) > 1000:
        raise AppError("Enter the command that runs the tests, such as python3 -m unittest discover -v.")
    return words


class LocalTests:
    def __init__(self, app):
        self.app, self.db = app, app.db
        app.jobs.handlers["localtests.run"] = self._run

    def _project(self, project: str) -> dict:
        if self.db.shared:
            raise AppError(
                "Only the personal edition runs tests on its own computer. Here your pipeline sends the results."
            )
        row = self.db.one("SELECT id,name,team_id FROM projects WHERE id=?", project)
        access.reach(row and row["team_id"], "work.read", ("work",), "That project no longer exists.")
        return row

    def _folder(self, given) -> Path:
        """A folder of a project, and never one that holds the data of this app."""
        text = str(given or "").strip().strip('"')
        folder = Path(text).expanduser()
        if not text or not folder.is_absolute() or not folder.is_dir():
            raise AppError("Enter the whole path of a folder on this computer.")
        folder, data = folder.resolve(), self.db.folder.resolve()
        if (
            folder == Path(folder.anchor)
            or folder == Path.home().resolve()
            or folder.is_relative_to(data)
            or data.is_relative_to(folder)
        ):
            raise AppError(
                "Choose the folder of one project, not a whole disk, your home folder or the data of AstraForge."
            )
        return folder

    def show(self, project: str) -> dict:
        self._project(project)
        row = self.db.one(
            "SELECT folder,command,image,state,text,run_id,updated FROM local_tests WHERE project_id=?", project
        )
        if row and row["state"] == "running" and row["updated"] < time.time() - LONGEST - 300:
            row = {**row, "state": "stopped"}  # the app was closed in between
        return {
            "set": row,
            "able": "linux"
            if sandbox.available()
            else "container"
            if shutil.which("docker") or shutil.which("podman")
            else "",
            "note": NO_PLACE,
        }

    def save(self, project: str, data: dict) -> dict:
        row, folder = self._project(project), self._folder(data.get("folder"))
        command, image = guess(folder)
        command, image = str(data.get("command") or command).strip(), str(data.get("image") or image).strip()
        split(command)
        if not re.fullmatch(r"[a-z0-9][\w.:/@-]{0,200}", image):
            raise AppError("Enter the name of a container image, such as python:3.12.")
        with self.db.write() as db:
            db.execute(
                "INSERT INTO local_tests(project_id,folder,command,image,updated) VALUES(?,?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET folder=excluded.folder,command=excluded.command,image=excluded.image,updated=excluded.updated",
                (project, str(folder), command, image, time.time()),
            )
            log(
                db, "localtests.saved", row["name"], team=row["team_id"], item=project, after={"command": command[:200]}
            )
        return {"folder": str(folder), "command": command, "image": image}

    def start(self, project: str) -> dict:
        row, now = self._project(project), self.show(project)
        if not now["set"]:
            raise AppError("Choose the folder first.")
        if not now["able"]:
            raise AppError(NO_PLACE)
        if now["set"]["state"] == "running":
            raise Conflict("The tests run already.")
        with self.db.write() as db:
            db.execute(
                "UPDATE local_tests SET state='running',text='',updated=? WHERE project_id=?", (time.time(), project)
            )
            log(db, "localtests.started", row["name"], team=row["team_id"], item=project)
            job = self.app.jobs.add("localtests.run", {"project": project}, db=db)
        return {"job": job}

    def _run(self, payload: dict, job: str) -> dict:
        project = payload["project"]
        row, now = (
            self._project(project),
            self.db.one("SELECT folder,command,image FROM local_tests WHERE project_id=?", project),
        )
        if not now:
            raise NotFound("That project no longer exists.")
        state, text, run = "stopped", "", ""
        try:
            done = run_tests(self._folder(now["folder"]), now["command"], now["image"], (self.db.folder,))
            # without a commit, because the folder can hold changes that are in no commit. So it never counts as proof for a release
            run = self.app.quality._store(
                row["team_id"], Path(now["folder"]).name, "", "", "Local tests", done["cases"]
            )["id"]
            state, text = (
                "failed" if any(c["result"] == "failed" for c in done["cases"]) else "passed",
                f"Ran in {done['where']}.\n\n{done['text']}",
            )
        except (AppError, OSError, RuntimeError) as exc:
            text = str(exc)
        with self.db.write() as db:
            db.execute(
                "UPDATE local_tests SET state=?,text=?,run_id=?,updated=? WHERE project_id=?",
                (state, text, run, time.time(), project),
            )
        return {"state": state}


def run_folder(folder: Path) -> int:
    folder = folder.expanduser().resolve()
    if not folder.is_dir():
        print(f"{folder} is not a folder.", file=sys.stderr)
        return 2
    command, image = guess(folder)
    print(f"{command}\nin a copy of {folder}, without a network")
    try:
        done = run_tests(folder, command, image)
    except (AppError, RuntimeError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2
    count = {r: sum(c["result"] == r for c in done["cases"]) for r in ("passed", "failed", "skipped")}
    print(
        done["text"],
        f"\n{count['passed']} passed, {count['failed']} failed, {count['skipped']} skipped. Ran in {done['where']}.",
    )
    return 1 if count["failed"] else 0

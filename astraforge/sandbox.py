# SPDX-License-Identifier: AGPL-3.0-only
"""Runs a command on Linux without a network, without the keys of this computer, and with a time limit.

It uses the kernel's own namespaces through `unshare`. The command starts only after a check that no network is left.
This keeps mistakes and simple attacks inside. It is not a virtual machine: run code that you do not trust on a computer
that holds nothing else.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
from contextlib import suppress
from pathlib import Path

MOST = 20_000_000  # letters of output
HIDDEN = ("/home", "/run", "/mnt", "/media", "/srv")
OUTSIDE = (("1.1.1.1", 443), ("8.8.8.8", 53))
SETUP = "This needs Linux with `unshare`. Or start a container with --network none, see lab/README.md."


def available() -> bool:
    program = shutil.which("unshare")
    return (
        bool(program)
        and subprocess.run([program, "-rnmpf", "true"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        == 0
    )


def outside() -> str:
    """Why this process is not cut off, or an empty text when it is."""
    others = [name for _, name in socket.if_nameindex() if name != "lo" and not _down(name)]
    if others:
        return "There is a network device: " + ", ".join(others)
    for address in OUTSIDE:
        with socket.socket() as link:
            link.settimeout(2)
            try:
                link.connect(address)
                return f"{address[0]} answers."
            except OSError:
                pass
    return ""


def _down(name: str) -> bool:
    """A new network namespace can hold tunnel devices that are switched off."""
    import fcntl

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as link:
        return not struct.unpack("16xh", fcntl.ioctl(link, 0x8913, struct.pack("16s2x", name.encode()))[:18])[0] & 1


def _inside(folder: str, command: list[str]) -> None:
    """Runs as the first process in the new namespaces."""
    import fcntl

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as link:  # turns on the address of this computer itself
        fcntl.ioctl(link, 0x8914, struct.pack("16sh", b"lo", 0x1 | 0x40))
    mount = lambda *words, must=True: subprocess.run(
        ["mount", *words], check=must, stderr=None if must else subprocess.DEVNULL
    )
    home, keep = (
        os.environ["HOME"],
        dict.fromkeys(
            str(Path(p).resolve())
            for p in (
                folder,
                sys.prefix,
                sys.base_prefix,
                *filter(None, os.environ.pop("READABLE", "").split(os.pathsep)),
            )
        ),
    )
    mount(
        "--bind", home, home
    )  # this and the folder stay open to write. The rest of the disk does not, where the kernel lets us close it
    held = {}  # what has to stay is held in another place, so that everything around it can be hidden
    for n, path in enumerate(keep):
        held[path] = os.path.join(home, f".held{n}")
        os.mkdir(held[path])
        mount("--bind", path, held[path])
        if path != str(Path(folder).resolve()):
            mount("-o", "remount,bind,ro", held[path], must=False)
    mount("--bind", folder, folder)
    mount("-o", "remount,bind,ro", "/", must=False)
    for place in (*HIDDEN, os.environ["REAL_HOME"], *filter(None, os.environ.pop("HIDE", "").split(os.pathsep))):
        real = Path(place).resolve()
        if not real.is_dir() or real == Path("/") or str(real) in keep or Path(home).is_relative_to(real):
            continue
        mount("-t", "tmpfs", "none", str(real))
        for path in keep:
            if Path(path).is_relative_to(real):
                os.makedirs(path, exist_ok=True)
                mount("--bind", held[path], path)
    subprocess.run(["mount", "-t", "proc", "proc", "/proc"], check=False)
    why = outside()
    if why:
        raise SystemExit("Not started, because the network is not cut off. " + why)
    os.environ.pop("REAL_HOME")
    os.chdir(folder)
    os.execvp(command[0], command)


def run(
    command: list[str],
    folder: Path,
    seconds: int = 900,
    environment: dict | None = None,
    readable: tuple = (),
    hide: tuple = (),
) -> tuple[int, str]:
    """The exit code and the output. The folder is the only place that the command is meant to write to."""
    if not available():
        raise RuntimeError(SETUP)
    with tempfile.TemporaryDirectory() as home:
        env = {
            "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "HOME": home,
            "TMPDIR": home,
            "HIDE": os.pathsep.join(map(str, hide)),
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "REAL_HOME": str(Path.home()),
            "READABLE": os.pathsep.join(map(str, readable)),
            **(environment or {}),
        }
        work = subprocess.Popen(
            [
                "unshare",
                "-rnmpf",
                "--kill-child",
                sys.executable,
                "-I",
                str(Path(__file__).resolve()),
                str(folder),
                *command,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        )
        return collect(work, seconds, lambda: os.killpg(work.pid, signal.SIGKILL))


def collect(work: subprocess.Popen, seconds: int, stop) -> tuple[int, str]:
    """What a command says until it ends. One that runs too long or says too much is stopped, so that it fills neither time nor memory."""
    why: list[str] = []

    def end(text: str) -> None:
        if not why and work.poll() is None:
            why.append(text)
            with suppress(OSError):
                stop()

    clock = threading.Timer(seconds, end, (f"Stopped after {seconds} seconds.",))
    clock.start()
    text = bytearray()
    while part := work.stdout.read1(65536):
        text += part
        if len(text) > MOST:
            end("Stopped, because it writes too much.")
            del text[MOST:]
    work.wait()
    clock.cancel()
    return work.returncode, "\n".join([text.decode("utf-8", "replace"), *why])


if __name__ == "__main__":
    _inside(sys.argv[1], sys.argv[2:])

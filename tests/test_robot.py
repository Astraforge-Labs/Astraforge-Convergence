# SPDX-License-Identifier: AGPL-3.0-only
"""The robot of the home page: its 3D library is the one that was looked at, and it comes only when it is needed."""

import hashlib
import re
import unittest
from pathlib import Path

from astraforge import web

WEB = Path(web.WEB)
LIBRARY = "/vendor/three-0.188.0.js"


class RobotTests(unittest.TestCase):
    def test_the_library_is_the_one_that_was_checked(self):
        """A new version needs a new name, a look at its changes, and its checksum here. See tools/robot/README.md."""
        self.assertEqual(
            [p.name for p in sorted((WEB / "vendor").iterdir())], ["three-0.188.0.js", "three-LICENSE.txt"]
        )
        self.assertEqual(
            hashlib.sha256((WEB / LIBRARY.lstrip("/")).read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
            "461d68dc414cdae762ccf0d4376b1c612a9d8d92ff20fdd611ccc7bfc1523394",
        )

    def test_every_part_that_is_used_is_in_the_library(self):
        used = set(re.findall(r"\bthree\.(\w+)", (WEB / "js/robot/parts.js").read_text(encoding="utf-8")))
        given = (WEB / LIBRARY.lstrip("/")).read_text(encoding="utf-8")
        given = set(re.findall(r"(?:as )?(\w+)[,}]", given[given.rindex("export{") :]))
        self.assertGreater(len(used), 20)
        self.assertLessEqual(used, given)

    def test_it_loads_only_when_it_is_shown(self):
        for path in (WEB / "js").glob("*.js"):
            self.assertNotRegex(path.read_text(encoding="utf-8"), r'from "\./robot/|vendor/', path.name)
        self.assertIn('await import("./robot/body.js")', (WEB / "js/robot.js").read_text(encoding="utf-8"))

    def test_a_browser_keeps_the_library_and_nothing_else(self):
        self.assertIn("immutable", web.static(LIBRARY).all_headers()["Cache-Control"])
        self.assertIn("private", web.static(LIBRARY).all_headers()["Cache-Control"])
        for path in ("/", "/js/robot.js", "/js/robot/body.js", "/app.css"):
            self.assertEqual(web.static(path).all_headers()["Cache-Control"], "no-store", path)

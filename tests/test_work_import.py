# SPDX-License-Identifier: AGPL-3.0-only
"""Phoenix: deterministic checklist ingestion; no model is needed to enumerate rows."""
import unittest

from astraforge import work_import
from astraforge.errors import AppError


class TableTests(unittest.TestCase):
    def test_extracted_excel_rows_preserve_source_and_ignore_hidden_sheets(self):
        text = """## Sheet: Checklist

1:  | Must checks still open | 2
5: No. | What to do | What should happen | Result | Level | Area | What you saw
6: 1 | Verify login | Login succeeds | To do | Must | Identity
7: 2 | Check audit | Event appears | Works | Must | Audit
8: 3 | Inspect files | No leak | Problem | Good to have | Files
## Sheet: Dropdown options (hidden)
1: Title | Status
2: Ignore this | Open
"""
        rows = work_import.read_xlsx(text)
        self.assertEqual([r["title"] for r in rows], ["Verify login", "Inspect files"])
        self.assertEqual([r["source"] for r in rows], ["Checklist row 6", "Checklist row 8"])
        self.assertEqual(rows[0]["priority"], 3)
        self.assertIn("Login succeeds", rows[0]["description"])

    def test_csv_quoted_columns_and_invalid_table(self):
        rows = work_import.read_csv('Title,Description,Status,Priority\n"Test, verify","Expected, result",Open,High\n')
        self.assertEqual(rows[0]["title"], "Test, verify")
        self.assertIn("Expected, result", rows[0]["description"])
        with self.assertRaises(AppError):
            work_import.read_csv("Name,Thing\nAlpha,Beta\n")

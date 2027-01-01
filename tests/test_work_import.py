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
        rows = work_import.read_xlsx(text).rows
        self.assertEqual([r["title"] for r in rows], ["Verify login", "Inspect files"])
        self.assertEqual([r["source"] for r in rows], ["Checklist row 6", "Checklist row 8"])
        self.assertEqual(rows[0]["priority"], 3)
        self.assertIn("Login succeeds", rows[0]["description"])

    def test_csv_quoted_columns_and_invalid_table(self):
        rows = work_import.read_csv(
            'Title,Description,Status,Priority\n"Test, verify","Expected, result",Open,High\n'
        ).rows
        self.assertEqual(rows[0]["title"], "Test, verify")
        self.assertIn("Expected, result", rows[0]["description"])
        with self.assertRaises(AppError):
            work_import.read_csv("Name,Thing\nAlpha,Beta\n").rows

    def test_dates_are_normalized_without_losing_rows(self):
        rows = work_import.read_csv(
            "Title,Due date\nUK,31/12/2026\nUS,12/31/2026\nAmbiguous,01/02/2027\nInvalid,not a date\n"
        ).rows
        self.assertEqual([r["due"] for r in rows], ["2026-12-31", "2026-12-31", "2027-02-01", None])
        self.assertIn("ambiguous", rows[2]["description"].lower())
        self.assertIn("2027-01-02", rows[2]["description"])
        self.assertIn("not a date", rows[3]["description"])
        rows = work_import.read_xlsx("## Sheet: Plan\n1: Title | Due date\n2: Serial | 46387").rows
        self.assertEqual(rows[0]["due"], "2026-12-31")

    def read(self, text):
        found = work_import.read_csv(text)
        return {r["title"]: r for r in found.rows}, " ".join(found.notes)

    def test_a_project_plan_keeps_owner_date_state_and_structure(self):
        rows, notes = self.read(
            "WBS,Task Name,Duration,Start,Finish,Predecessors,Resource Names,% Complete\n"
            "1,Discovery,5 days,2031-01-05,2031-01-09,,Ben Cole,50%\n"
            "1.1,Interviews,2 days,2031-01-05,2031-01-06,,Ben Cole,0%\n"
            "1.2,Kick-off,1 day,2031-01-05,2031-01-05,,Ben Cole,100%\n"
            "2,Build,20 days,2031-01-12,2031-02-06,1,Asha Rao,0%\n"
        )
        self.assertEqual(list(rows), ["Discovery", "Interviews", "Build"])
        self.assertEqual((rows["Discovery"]["state"], rows["Discovery"]["due"]), ("in progress", "2031-01-09"))
        self.assertEqual(rows["Build"]["owner"], "Asha Rao")
        self.assertIn("1 row is done already and was left out.", notes)
        self.assertIn("These columns were not taken over: Duration, Start, Predecessors.", notes)
        top = work_import.tree(list(rows.values()))
        self.assertEqual([t["title"] for t in top], ["Discovery", "Build"])
        self.assertEqual([t["title"] for t in top[0]["tickets"]], ["Interviews"])

    def test_phases_become_parents(self):
        rows, _ = self.read("Phase,Task,Owner\nDesign,Draw,Ben\nBuild,Code,Asha\nDesign,Review,Ben\n")
        top = work_import.tree(list(rows.values()))
        self.assertEqual(
            {t["title"]: [x["title"] for x in t["tickets"]] for t in top},
            {"Design": ["Draw", "Review"], "Build": ["Code"]},
        )

    def test_one_odd_row_never_stops_a_file(self):
        rows, notes = self.read("Title;Status;Comment\nFirst;Open;a\n;Open;b\nSecond;In Progress;\n;;Total 2\n")
        self.assertEqual(list(rows), ["First", "Second"])
        self.assertIn("Without a title, so left out: CSV row 3, CSV row 5.", notes)

    def test_exports_of_other_tools(self):
        jira, _ = self.read(
            "Summary,Issue key,Status,Assignee,Sprint,Sprint\nFix login,AB-1,In Progress,Ben Cole,1,2\n"
        )
        self.assertEqual((jira["Fix login"]["owner"], jira["Fix login"]["state"]), ("Ben Cole", "in progress"))
        board, _ = self.read("Name\tDue Date\nPaint\t2031-02-03\n")
        self.assertEqual(board["Paint"]["due"], "2031-02-03")

    def test_a_file_without_open_rows_says_why(self):
        with self.assertRaisesRegex(AppError, "1 row is done already"):
            self.read("Title,Status\nOld,Done\n")

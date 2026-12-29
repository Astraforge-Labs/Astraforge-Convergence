# SPDX-License-Identifier: AGPL-3.0-only
"""Row rules for PostgreSQL. Each transaction names its person and teams, and the database shows only what fits."""

TEAM = "(current_setting('app.teams', true)='*' OR team_id = ANY(string_to_array(current_setting('app.teams', true), ',')))"
PERSON = "(current_setting('app.person', true)='system' OR person_id = current_setting('app.person', true))"
PROJECT = "EXISTS(SELECT 1 FROM projects p WHERE p.id=project_id)"  # the rule of the project applies inside


def rule(table: str, condition: str) -> str:
    return f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY; CREATE POLICY own ON {table} USING ({condition}) WITH CHECK ({condition});"

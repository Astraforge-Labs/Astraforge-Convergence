# SPDX-License-Identifier: AGPL-3.0-only
"""Row rules for PostgreSQL. Each transaction names its person and teams, and the database shows only what fits."""

TEAM = "(current_setting('app.teams', true)='*' OR team_id = ANY(string_to_array(current_setting('app.teams', true), ',')))"
PERSON = "(current_setting('app.person', true)='system' OR person_id = current_setting('app.person', true))"
# The areas of a team. Someone who holds no right of an area gets no row of it, also when a check in the app is forgotten
AREAS = {
    "work": ("work.", "change.", "goal."), "scan": ("scan.", "risk."), "pipeline": ("pipeline.", "release.", "change.", "evidence."),
    "connection": ("connection.",), "application": ("application.",), "model": ("model.",), "history": ("history.", "evidence.", "access."),
}


def area(name: str) -> str:
    """The version before this one names only the teams. During an update without a pause it still answers beside the new one."""
    place = f"coalesce(current_setting('app.{name}', true), current_setting('app.teams', true))"
    return f"({place}='*' OR team_id = ANY(string_to_array({place}, ',')))"


def places(rights: dict, everywhere: str) -> dict[str, str]:
    """For each area the teams of a person, as the session of the database names them."""
    found = {}
    for name, starts in AREAS.items():
        teams = [t for t, permissions in rights.items() if any(p.startswith(starts) for p in permissions)]
        found[name] = "*" if everywhere in teams else ",".join(teams)
    return found


PROJECT = "EXISTS(SELECT 1 FROM projects p WHERE p.id=project_id)"  # the rule of the project applies inside


def rule(table: str, condition: str) -> str:
    return f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY; CREATE POLICY own ON {table} USING ({condition}) WITH CHECK ({condition});"


def renew(table: str, condition: str, check: str = "") -> str:
    """Another rule in place of the one that a table has."""
    return f"DROP POLICY own ON {table}; CREATE POLICY own ON {table} USING ({condition}) WITH CHECK ({check or condition});"


# Two questions that the rules ask about confidential items. They run as the owner of the tables, because the answer lies in rows
# that this person may not see. The second one is asked once for a whole query and not for each row.
FUNCTIONS = """
CREATE FUNCTION may_open(kind TEXT, item TEXT) RETURNS BOOLEAN LANGUAGE sql STABLE SECURITY DEFINER SET search_path=public, pg_temp AS
$$ SELECT current_setting('app.person', true)='system' OR EXISTS(SELECT 1 FROM named n WHERE n.kind=$1 AND n.item_id=$2 AND n.person_id=current_setting('app.person', true)) $$;
CREATE FUNCTION hidden_items() RETURNS SETOF TEXT LANGUAGE sql STABLE SECURITY DEFINER SET search_path=public, pg_temp AS
$$ SELECT n.item_id FROM named n WHERE current_setting('app.person', true)<>'system' GROUP BY n.kind, n.item_id HAVING NOT bool_or(n.person_id=current_setting('app.person', true))
   UNION SELECT t.id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE p.closed=1 AND NOT may_open('project', p.id) $$;
"""


def shown(column: str) -> str:
    return f"{column} NOT IN (SELECT hidden_items())"

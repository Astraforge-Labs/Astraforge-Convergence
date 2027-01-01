# SPDX-License-Identifier: AGPL-3.0-only
"""Row rules for PostgreSQL. Each transaction names its person and teams, and the database shows only what fits."""

TEAM = "(current_setting('app.teams', true)='*' OR team_id = ANY(string_to_array(current_setting('app.teams', true), ',')))"
PERSON = "(current_setting('app.person', true)='system' OR person_id = current_setting('app.person', true))"
# The areas of a team. Someone who holds no right of an area gets no row of it, also when a check in the app is forgotten
AREAS = {
    "work": ("work.", "change.", "goal."),
    "scan": ("scan.", "risk."),
    "pipeline": ("pipeline.", "release.", "change.", "evidence."),
    "connection": ("connection.",),
    "wiring": ("connection.manage",),
    "identity": ("connection.identity",),
    "application": ("application.",),
    "model": ("model.",),
    "history": ("history.", "evidence.", "access."),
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


# A connection with a list of people. The app asks the same in connection_access.py, and the database shows no row where it forgets to.
_OWN = "(personal=0 OR owner_id=current_setting('app.person', true) OR current_setting('app.person', true)='system')"
CONNECTIONS = """
CREATE FUNCTION is_listed(connection TEXT, team TEXT) RETURNS BOOLEAN LANGUAGE sql STABLE SECURITY DEFINER SET search_path=public, pg_temp AS
$$ SELECT EXISTS(SELECT 1 FROM connection_access a WHERE a.connection_id=$1 AND (a.ends IS NULL OR a.ends>extract(epoch FROM now())) AND (a.kind='person' AND a.who=current_setting('app.person', true)
     OR a.kind='role' AND EXISTS(SELECT 1 FROM memberships m WHERE m.person_id=current_setting('app.person', true) AND m.role_id=a.who AND (m.ends IS NULL OR m.ends>extract(epoch FROM now()))
       AND m.team_id IN ($2, '*', (SELECT t.division_id FROM teams t WHERE t.id=$2))))) $$;
""" + renew(
    "connections",
    f"{area('connection')} AND {_OWN} AND (guard=0 OR personal=1 OR guard=1 AND {area('wiring')} OR guard=2 AND {area('identity')} OR is_listed(id, team_id))",
    f"{area('connection')} AND {_OWN}",
)


# Legal hold. The database keeps the copies itself, so no request, no job and no forgotten place in the app can delete something for good.
# A copy is made before the row goes, because what belongs to it goes right after it, when nobody can say any more whose it was.
WATCHED = {  # table: the columns that hold content. A change of another one, such as when it was opened, keeps nothing
    "conversations": "title",
    "messages": "content",
    "files": "name,text",
    "made": "title,content",
    "made_versions": "",
    "folders": "name,instructions",
    "todos": "text,note",
    "events": "title,starts,ends,place,people",
    "memories": "text",
    "projects": "name",
    "tasks": "title,description,fields",
    "comments": "text",
    "attachments": "name",
    "bin": "",
}
HOLDS = """
CREATE FUNCTION on_hold(who TEXT, team TEXT, project TEXT) RETURNS BOOLEAN LANGUAGE sql STABLE SECURITY DEFINER SET search_path=public, pg_temp AS
$$ SELECT EXISTS(SELECT 1 FROM holds h WHERE h.ended IS NULL AND (h.kind='person' AND h.target=$1 AND $1<>'' OR h.kind='team' AND h.target=$2 AND $2<>'' OR h.kind='project' AND h.target=$3 AND $3<>''
   OR h.kind='team' AND $1<>'' AND (EXISTS(SELECT 1 FROM memberships m WHERE m.person_id=$1 AND m.team_id=h.target) OR EXISTS(SELECT 1 FROM hold_people p WHERE p.hold_id=h.id AND p.person_id=$1)))) $$;
CREATE FUNCTION copy_held(tab TEXT, why TEXT, who TEXT, team TEXT, project TEXT, o JSONB) RETURNS VOID LANGUAGE sql SECURITY DEFINER SET search_path=public, pg_temp AS
$$ INSERT INTO held_copies(kind,record,why,person_id,team_id,project_id,stored_id,data,time)
   VALUES($1, coalesce(o->>'id', (o->>'made_id') || ':' || (o->>'version')), $2, $3, $4, $5, coalesce(o->>'stored_id', ''), o::text, extract(epoch FROM clock_timestamp())) $$;
CREATE FUNCTION keep_held() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
DECLARE o JSONB; n JSONB; r RECORD; who TEXT := ''; team TEXT := ''; project TEXT := '';
BEGIN
  IF NOT EXISTS(SELECT 1 FROM holds WHERE ended IS NULL) THEN RETURN CASE WHEN TG_OP='DELETE' THEN OLD ELSE NEW END; END IF;
  o := to_jsonb(OLD);
  IF TG_OP='UPDATE' THEN
    n := to_jsonb(NEW);
    IF NOT EXISTS(SELECT 1 FROM unnest(string_to_array(TG_ARGV[0], ',')) c WHERE o->c IS DISTINCT FROM n->c) THEN RETURN NEW; END IF;
  END IF;
  IF TG_TABLE_NAME='messages' THEN SELECT person_id INTO who FROM conversations WHERE id=o->>'conversation_id';
  ELSIF TG_TABLE_NAME='made_versions' THEN SELECT person_id, team_id INTO who, team FROM made WHERE id=o->>'made_id';
  ELSE who := coalesce(o->>'person_id', ''); team := coalesce(o->>'team_id', ''); project := coalesce(o->>'project_id', '');
  END IF;
  IF who IS NULL THEN RETURN OLD; END IF;  -- what it belonged to is gone, and that copied it already
  IF TG_TABLE_NAME='projects' THEN project := o->>'id';
  ELSIF project<>'' THEN
    SELECT p.team_id INTO team FROM projects p WHERE p.id=project;
    IF team IS NULL THEN RETURN OLD; END IF;
  END IF;
  IF on_hold(who, coalesce(team, ''), project) THEN
    PERFORM copy_held(TG_TABLE_NAME, lower(TG_OP), who, coalesce(team, ''), project, o);
    IF TG_OP='DELETE' AND TG_TABLE_NAME='conversations' THEN
      FOR r IN SELECT to_jsonb(m) AS x FROM messages m WHERE m.conversation_id=o->>'id' LOOP PERFORM copy_held('messages', 'delete', who, '', '', r.x); END LOOP;
    ELSIF TG_OP='DELETE' AND TG_TABLE_NAME='made' THEN
      FOR r IN SELECT to_jsonb(v) AS x FROM made_versions v WHERE v.made_id=o->>'id' LOOP PERFORM copy_held('made_versions', 'delete', who, coalesce(team, ''), '', r.x); END LOOP;
    END IF;
  END IF;
  IF TG_OP='DELETE' AND TG_TABLE_NAME='projects' THEN  -- also what one person wrote in it, when only that person is on hold
    FOR r IN SELECT 'tasks' AS tab, '' AS person, to_jsonb(t) AS x FROM tasks t WHERE t.project_id=project UNION ALL SELECT 'comments', c.person_id, to_jsonb(c) FROM comments c WHERE c.project_id=project
        UNION ALL SELECT 'attachments', '', to_jsonb(a) FROM attachments a WHERE a.project_id=project UNION ALL SELECT 'bin', b.person_id, to_jsonb(b) FROM bin b WHERE b.project_id=project LOOP
      IF on_hold(r.person, coalesce(team, ''), project) THEN PERFORM copy_held(r.tab, 'delete', r.person, coalesce(team, ''), project, r.x); END IF;
    END LOOP;
  END IF;
  RETURN CASE WHEN TG_OP='DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE FUNCTION keep_content() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS
$$ BEGIN IF EXISTS(SELECT 1 FROM held_copies h WHERE h.stored_id=OLD.id) THEN RETURN NULL; END IF; RETURN OLD; END $$;
CREATE TRIGGER held_content BEFORE DELETE ON stored FOR EACH ROW EXECUTE FUNCTION keep_content();
""" + "".join(
    f"CREATE TRIGGER held BEFORE {'DELETE OR UPDATE' if columns else 'DELETE'} ON {table} FOR EACH ROW EXECUTE FUNCTION keep_held('{columns}');\n"
    for table, columns in WATCHED.items()
)
SHELVES = "".join(
    f"CREATE TRIGGER held BEFORE {'DELETE OR UPDATE' if columns else 'DELETE'} ON {table} FOR EACH ROW EXECUTE FUNCTION keep_held('{columns}');\n"
    for table, columns in (("shelf_items", "name,text,stored_id"), ("shelf_versions", ""))
)

# Astra Talk. Someone sees a conversation that they are in, and one about a ticket, a release or an issue exactly as long as they see that item.
TALK = (
    """
CREATE FUNCTION in_talk(talk TEXT) RETURNS BOOLEAN LANGUAGE sql STABLE SECURITY DEFINER SET search_path=public, pg_temp AS
$$ SELECT current_setting('app.person', true)='system' OR EXISTS(SELECT 1 FROM talk_members m WHERE m.talk_id=$1 AND m.gone IS NULL AND m.person_id=current_setting('app.person', true)) $$;
CREATE FUNCTION keep_talk() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS $$
DECLARE who TEXT; o JSONB := to_jsonb(OLD); same BOOLEAN := FALSE;
BEGIN
  IF TG_OP='UPDATE' THEN same := o->'text' IS NOT DISTINCT FROM to_jsonb(NEW)->'text'; END IF;
  IF NOT same AND EXISTS(SELECT 1 FROM holds WHERE ended IS NULL) THEN  -- who wrote it, or anyone who could read it
    SELECT p INTO who FROM (SELECT OLD.person_id AS p, 0 AS n UNION ALL SELECT m.person_id, 1 FROM talk_members m WHERE m.talk_id=OLD.talk_id) x WHERE on_hold(p, '', '') ORDER BY n LIMIT 1;
    IF who IS NOT NULL THEN
      PERFORM copy_held(TG_TABLE_NAME, lower(TG_OP), who, '', '', o || jsonb_build_object('names', (SELECT string_agg(m.name, ', ' ORDER BY m.name) FROM talk_members m WHERE m.talk_id=OLD.talk_id)));
    END IF;
  END IF;
  IF TG_OP='DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION keep_talk_all() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=public, pg_temp AS
$$ BEGIN DELETE FROM talk_messages WHERE talk_id=OLD.id; RETURN OLD; END $$;
CREATE TRIGGER held BEFORE DELETE OR UPDATE ON talk_messages FOR EACH ROW EXECUTE FUNCTION keep_talk();
CREATE TRIGGER held BEFORE DELETE ON talk_files FOR EACH ROW EXECUTE FUNCTION keep_talk();
CREATE TRIGGER held BEFORE DELETE ON talks FOR EACH ROW EXECUTE FUNCTION keep_talk_all();
"""
    + rule(
        "talks",
        "in_talk(id) OR about_kind='ticket' AND EXISTS(SELECT 1 FROM tasks t WHERE t.id=about_id) OR about_kind='release' AND EXISTS(SELECT 1 FROM releases r WHERE r.id=about_id) OR about_kind='issue' AND EXISTS(SELECT 1 FROM issues i WHERE i.id=about_id)",
    )
    + "".join(
        rule(t, "EXISTS(SELECT 1 FROM talks k WHERE k.id=talk_id)")
        for t in ("talk_members", "talk_messages", "talk_files")
    )
)

# Someone with a role for one project is not in its team. The session does not name the team, so every other row of it stays hidden by itself.
GUESTS = """
CREATE FUNCTION guest_projects() RETURNS SETOF TEXT LANGUAGE sql STABLE SECURITY DEFINER SET search_path=public, pg_temp AS
$$ SELECT g.project_id FROM guests g WHERE g.person_id=current_setting('app.person', true) AND (g.ends IS NULL OR g.ends>extract(epoch FROM now())) $$;
""" + renew(
    "projects",
    f"({area('work')} OR id IN (SELECT guest_projects())) AND (closed=0 OR may_open('project', id))",
    f"{area('work')} OR id IN (SELECT guest_projects())",
)

# The search in the own chats. The rule for each row would stand in the way of an index, so this asks as the owner of the tables and only ever
# looks at chats of the person in the session. Without pg_trgm, which some servers do not offer, it reads all of these chats instead.
SEARCH = """
CREATE FUNCTION said_in(words TEXT) RETURNS TABLE(conversation TEXT, place BIGINT) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=public, pg_temp AS $$
DECLARE w TEXT; q TEXT := 'SELECT m.conversation_id, min(m.id) FROM messages m JOIN conversations c ON c.id=m.conversation_id WHERE c.person_id=current_setting(''app.person'', true)';
BEGIN
  FOREACH w IN ARRAY string_to_array(words, E'\\n') LOOP q := q || format(' AND lower(m.content) LIKE %L', w); END LOOP;
  RETURN QUERY EXECUTE q || ' GROUP BY m.conversation_id';
END $$;
DO $$ BEGIN
  CREATE EXTENSION IF NOT EXISTS pg_trgm;
  CREATE INDEX messages_by_word ON messages USING gin (lower(content) gin_trgm_ops);
EXCEPTION WHEN insufficient_privilege OR undefined_file OR feature_not_supported OR undefined_object THEN RAISE NOTICE 'pg_trgm is not here, so the search in chats is slower';
END $$;
"""

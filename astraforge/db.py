# SPDX-License-Identifier: AGPL-3.0-only
"""Storage. One SQLite file here, or PostgreSQL in postgres.py. Forward-only migrations, short transactions.

SQL must run on both. Lock the parent record with `lock` before reading rows that decide what to write.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from .errors import AppError

MIGRATIONS = [
    """
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE secrets(ref TEXT PRIMARY KEY, blob BLOB NOT NULL);
CREATE TABLE models(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, provider TEXT NOT NULL, base_url TEXT NOT NULL,
  model TEXT NOT NULL, context INTEGER NOT NULL, max_output INTEGER NOT NULL,
  temperature REAL, secret_ref TEXT, token_factor REAL NOT NULL DEFAULT 1.0, created REAL NOT NULL);
CREATE TABLE conversations(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, model_id TEXT, created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE messages(
  id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK(role IN('user','assistant')), content TEXT NOT NULL,
  finish TEXT NOT NULL DEFAULT 'complete', model TEXT, created REAL NOT NULL);
CREATE INDEX messages_by_conversation ON messages(conversation_id, id);
CREATE TABLE projects(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, sprint TEXT NOT NULL DEFAULT '', starts TEXT, ends TEXT,
  capacity INTEGER NOT NULL DEFAULT 0, next_number INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL);
CREATE TABLE tasks(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  number INTEGER NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  owner TEXT NOT NULL DEFAULT '', priority INTEGER NOT NULL DEFAULT 2 CHECK(priority BETWEEN 1 AND 4),
  points INTEGER NOT NULL DEFAULT 0, due TEXT, stage INTEGER NOT NULL DEFAULT 0 CHECK(stage BETWEEN 0 AND 3),
  position REAL NOT NULL, source_url TEXT, version INTEGER NOT NULL DEFAULT 1,
  created REAL NOT NULL, updated REAL NOT NULL);
CREATE INDEX tasks_by_project ON tasks(project_id, stage, position);
CREATE UNIQUE INDEX tasks_by_source ON tasks(project_id, source_url) WHERE source_url IS NOT NULL;
CREATE TABLE task_links(
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, label TEXT NOT NULL, target TEXT NOT NULL);
CREATE TABLE connections(
  id TEXT PRIMARY KEY, connector TEXT NOT NULL, name TEXT NOT NULL, config TEXT NOT NULL,
  secret_ref TEXT, status TEXT NOT NULL DEFAULT 'untested', checked REAL, created REAL NOT NULL);
CREATE TABLE drafts(
  id TEXT PRIMARY KEY, connection_id TEXT NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
  repo TEXT NOT NULL, branch TEXT NOT NULL, path TEXT NOT NULL, base_commit TEXT NOT NULL,
  original TEXT, content TEXT NOT NULL, updated REAL NOT NULL, UNIQUE(connection_id, repo, branch, path));
CREATE TABLE scans(
  id TEXT PRIMARY KEY, repo TEXT NOT NULL, branch TEXT NOT NULL, commit_id TEXT NOT NULL,
  checks TEXT NOT NULL, status TEXT NOT NULL, problems TEXT NOT NULL DEFAULT '[]',
  paths TEXT NOT NULL DEFAULT '[]', created REAL NOT NULL);
CREATE TABLE findings(
  id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
  fingerprint TEXT NOT NULL, rule TEXT NOT NULL, type TEXT NOT NULL, severity INTEGER NOT NULL,
  title TEXT NOT NULL, advice TEXT NOT NULL, path TEXT NOT NULL, line INTEGER NOT NULL,
  context TEXT NOT NULL, suppressed INTEGER NOT NULL DEFAULT 0);
CREATE INDEX findings_by_scan ON findings(scan_id);
CREATE TABLE approvals(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, summary TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'waiting', expires REAL NOT NULL, created REAL NOT NULL);
CREATE TABLE activity(
  id INTEGER PRIMARY KEY, time REAL NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL, result TEXT NOT NULL);
CREATE TRIGGER activity_no_update BEFORE UPDATE ON activity BEGIN SELECT RAISE(ABORT,'activity is append-only'); END;
CREATE TRIGGER activity_no_delete BEFORE DELETE ON activity BEGIN SELECT RAISE(ABORT,'activity is append-only'); END;
""",
    """
CREATE TABLE jobs(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, person_id TEXT NOT NULL, once TEXT UNIQUE,
  status TEXT NOT NULL DEFAULT 'waiting' CHECK(status IN('waiting','running','done','dead')), attempts INTEGER NOT NULL DEFAULT 0,
  run_after REAL NOT NULL, holder TEXT, held_until REAL, result TEXT, error TEXT, created REAL NOT NULL, finished REAL);
CREATE INDEX jobs_to_run ON jobs(status, run_after);
""",
    """
CREATE TABLE divisions(id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, created REAL NOT NULL);
CREATE TABLE teams(id TEXT PRIMARY KEY, division_id TEXT REFERENCES divisions(id), name TEXT NOT NULL UNIQUE, created REAL NOT NULL);
CREATE TABLE people(
  id TEXT PRIMARY KEY, external_id TEXT UNIQUE, name TEXT NOT NULL, email TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN('active','disabled')), created REAL NOT NULL);
CREATE TABLE roles(id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, permissions TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE memberships(
  person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE, team_id TEXT NOT NULL, role_id TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'manual', ends REAL, created REAL NOT NULL, PRIMARY KEY(person_id, team_id, role_id));
CREATE INDEX memberships_by_team ON memberships(team_id);
CREATE TABLE invitations(
  id TEXT PRIMARY KEY, secret_hash TEXT NOT NULL UNIQUE, name TEXT NOT NULL, email TEXT NOT NULL, team_id TEXT NOT NULL, role_id TEXT NOT NULL,
  invited_by TEXT NOT NULL, expires REAL NOT NULL, used REAL, created REAL NOT NULL);
ALTER TABLE projects ADD COLUMN team_id TEXT NOT NULL DEFAULT 'personal';
ALTER TABLE models ADD COLUMN team_id TEXT NOT NULL DEFAULT 'personal';
ALTER TABLE connections ADD COLUMN team_id TEXT NOT NULL DEFAULT 'personal';
ALTER TABLE scans ADD COLUMN team_id TEXT NOT NULL DEFAULT 'personal';
ALTER TABLE approvals ADD COLUMN team_id TEXT NOT NULL DEFAULT 'personal';
ALTER TABLE approvals ADD COLUMN person_id TEXT NOT NULL DEFAULT 'local';
ALTER TABLE conversations ADD COLUMN person_id TEXT NOT NULL DEFAULT 'local';
ALTER TABLE activity ADD COLUMN team_id TEXT NOT NULL DEFAULT '';
ALTER TABLE activity ADD COLUMN person_id TEXT NOT NULL DEFAULT 'local';
ALTER TABLE jobs ADD COLUMN needed TEXT NOT NULL DEFAULT '';
CREATE INDEX projects_by_team ON projects(team_id);
CREATE INDEX scans_by_team ON scans(team_id, repo, branch, created);
CREATE INDEX conversations_by_person ON conversations(person_id, updated);
CREATE TABLE new_drafts(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, connection_id TEXT NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
  repo TEXT NOT NULL, branch TEXT NOT NULL, path TEXT NOT NULL, base_commit TEXT NOT NULL,
  original TEXT, content TEXT NOT NULL, updated REAL NOT NULL, UNIQUE(person_id, connection_id, repo, branch, path));
INSERT INTO new_drafts SELECT id,'local',connection_id,repo,branch,path,base_commit,original,content,updated FROM drafts;
DROP TABLE drafts;
ALTER TABLE new_drafts RENAME TO drafts;
""",
    """
CREATE TABLE credentials(
  person_id TEXT PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE, login TEXT NOT NULL UNIQUE, password TEXT NOT NULL,
  totp_ref TEXT NOT NULL, totp_last INTEGER NOT NULL DEFAULT 0, changed REAL NOT NULL);
CREATE TABLE recovery_codes(person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE, code_hash TEXT NOT NULL, used REAL, PRIMARY KEY(person_id, code_hash));
CREATE TABLE sessions(
  token_hash TEXT PRIMARY KEY, person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE, created REAL NOT NULL, seen REAL NOT NULL, expires REAL NOT NULL);
CREATE INDEX sessions_by_person ON sessions(person_id);
CREATE TABLE attempts(login TEXT NOT NULL, client TEXT NOT NULL, time REAL NOT NULL);
CREATE INDEX attempts_by_time ON attempts(time);
CREATE TABLE resets(secret_hash TEXT PRIMARY KEY, person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE, expires REAL NOT NULL);
CREATE TABLE enrolments(ticket_hash TEXT PRIMARY KEY, expires REAL NOT NULL);
""",
    """
ALTER TABLE activity ADD COLUMN event TEXT NOT NULL DEFAULT '';
ALTER TABLE activity ADD COLUMN person TEXT NOT NULL DEFAULT '';
ALTER TABLE activity ADD COLUMN item TEXT NOT NULL DEFAULT '';
ALTER TABLE activity ADD COLUMN old_values TEXT;
ALTER TABLE activity ADD COLUMN new_values TEXT;
CREATE INDEX activity_by_team ON activity(team_id, id);
CREATE TABLE seals(number BIGINT NOT NULL UNIQUE, activity_id BIGINT NOT NULL UNIQUE, hash TEXT NOT NULL);
CREATE TRIGGER seals_no_update BEFORE UPDATE ON seals BEGIN SELECT RAISE(ABORT,'seals is append-only'); END;
CREATE TRIGGER seals_no_delete BEFORE DELETE ON seals BEGIN SELECT RAISE(ABORT,'seals is append-only'); END;
CREATE TABLE locks(id TEXT PRIMARY KEY);
INSERT INTO locks VALUES('history');
""",
    """
CREATE TABLE applications(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL, owner TEXT NOT NULL, importance INTEGER NOT NULL,
  sensitivity TEXT NOT NULL, stage TEXT NOT NULL, environments TEXT NOT NULL, reviewers TEXT NOT NULL, links TEXT NOT NULL, created REAL NOT NULL);
CREATE UNIQUE INDEX application_names ON applications(team_id, lower(name));
CREATE TABLE application_repos(
  application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE, team_id TEXT NOT NULL, repo TEXT NOT NULL, PRIMARY KEY(application_id, repo));
CREATE UNIQUE INDEX application_repo_owner ON application_repos(team_id, lower(repo));
CREATE TABLE pull_requests(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, application_id TEXT, person_id TEXT NOT NULL, repo TEXT NOT NULL, number INTEGER NOT NULL,
  title TEXT NOT NULL, branch TEXT NOT NULL, base TEXT NOT NULL, url TEXT NOT NULL, created REAL NOT NULL);
ALTER TABLE scans ADD COLUMN application_id TEXT;
ALTER TABLE projects ADD COLUMN application_id TEXT;
CREATE INDEX scans_by_application ON scans(application_id);
CREATE INDEX pulls_by_application ON pull_requests(application_id);
""",
    """
CREATE TABLE identity_providers(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, issuer TEXT NOT NULL, client_id TEXT NOT NULL, claim TEXT NOT NULL, match_claim TEXT NOT NULL,
  add_people INTEGER NOT NULL, enabled INTEGER NOT NULL, secret_ref TEXT, created REAL NOT NULL);
CREATE TABLE identities(
  provider_id TEXT NOT NULL REFERENCES identity_providers(id) ON DELETE CASCADE, subject TEXT NOT NULL,
  person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE, PRIMARY KEY(provider_id, subject));
CREATE TABLE role_mappings(
  provider_id TEXT NOT NULL REFERENCES identity_providers(id) ON DELETE CASCADE, value TEXT NOT NULL, team_id TEXT NOT NULL,
  role_id TEXT NOT NULL REFERENCES roles(id) ON DELETE CASCADE, PRIMARY KEY(provider_id, value, team_id, role_id));
CREATE TABLE sso_attempts(
  state_hash TEXT PRIMARY KEY, provider_id TEXT NOT NULL REFERENCES identity_providers(id) ON DELETE CASCADE, browser_hash TEXT NOT NULL, expires REAL NOT NULL);
ALTER TABLE sessions ADD COLUMN provider_id TEXT;
""",
    """
CREATE TABLE scim_clients(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, provider_id TEXT REFERENCES identity_providers(id) ON DELETE CASCADE, everyone INTEGER NOT NULL,
  token_hash TEXT NOT NULL UNIQUE, secret_hash TEXT NOT NULL, paused REAL, trusted REAL, used REAL, created REAL NOT NULL);
CREATE TABLE scim_tokens(token_hash TEXT PRIMARY KEY, client_id TEXT NOT NULL REFERENCES scim_clients(id) ON DELETE CASCADE, expires REAL NOT NULL);
CREATE TABLE scim_users(
  person_id TEXT PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE, client_id TEXT NOT NULL, user_name TEXT NOT NULL, data TEXT NOT NULL,
  version INTEGER NOT NULL, updated REAL NOT NULL, deleted INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX scim_user_names ON scim_users(lower(user_name));
CREATE TABLE scim_groups(
  id TEXT PRIMARY KEY, client_id TEXT NOT NULL REFERENCES scim_clients(id) ON DELETE CASCADE, name TEXT NOT NULL, external_id TEXT, version INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE scim_members(
  group_id TEXT NOT NULL REFERENCES scim_groups(id) ON DELETE CASCADE, person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE, PRIMARY KEY(group_id, person_id));
CREATE TABLE scim_removals(client_id TEXT NOT NULL, time REAL NOT NULL, count INTEGER NOT NULL);
""",
    """
CREATE TABLE api_tokens(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE, name TEXT NOT NULL, kind TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
  scopes TEXT NOT NULL, expires REAL NOT NULL, used REAL, created REAL NOT NULL);
CREATE TABLE api_clients(id TEXT PRIMARY KEY, name TEXT NOT NULL, person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE, secret_hash TEXT NOT NULL, scopes TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE device_codes(
  code_hash TEXT PRIMARY KEY, short_hash TEXT NOT NULL UNIQUE, name TEXT NOT NULL, scopes TEXT NOT NULL, person_id TEXT, asked REAL, expires REAL NOT NULL);
""",
    """
ALTER TABLE models ADD COLUMN max_sensitivity TEXT NOT NULL DEFAULT 'restricted';
ALTER TABLE models ADD COLUMN price_in REAL;
ALTER TABLE models ADD COLUMN price_out REAL;
ALTER TABLE models ADD COLUMN teams TEXT;
CREATE TABLE ai_limits(team_id TEXT PRIMARY KEY, tokens BIGINT, cost REAL);
CREATE TABLE ai_usage(
  id TEXT PRIMARY KEY, time REAL NOT NULL, team_id TEXT NOT NULL, person_id TEXT NOT NULL, model_id TEXT NOT NULL, model_name TEXT NOT NULL,
  purpose TEXT NOT NULL, tokens_in BIGINT NOT NULL, tokens_out BIGINT NOT NULL, cost REAL NOT NULL);
CREATE INDEX ai_usage_by_team ON ai_usage(team_id, time);
""",
    """
CREATE TABLE servers(id TEXT PRIMARY KEY, name TEXT NOT NULL, version TEXT NOT NULL, started REAL NOT NULL, seen REAL NOT NULL);
ALTER TABLE jobs ADD COLUMN trace TEXT NOT NULL DEFAULT '';
""",
    """
ALTER TABLE projects ADD COLUMN design TEXT;
ALTER TABLE tasks ADD COLUMN type TEXT NOT NULL DEFAULT 'task';
ALTER TABLE tasks ADD COLUMN parent_id TEXT;
ALTER TABLE tasks ADD COLUMN state TEXT NOT NULL DEFAULT '';
ALTER TABLE tasks ADD COLUMN fields TEXT NOT NULL DEFAULT '{}';
CREATE TABLE task_moves(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, task_id TEXT NOT NULL, time REAL NOT NULL,
  person_id TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL, from_category INTEGER, to_category INTEGER NOT NULL, points INTEGER NOT NULL);
CREATE INDEX task_moves_by_project ON task_moves(project_id, time);
CREATE TABLE project_views(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, person_id TEXT, name TEXT NOT NULL, settings TEXT NOT NULL, created REAL NOT NULL);
""",
    """
ALTER TABLE projects ADD COLUMN code TEXT NOT NULL DEFAULT '';
ALTER TABLE tasks ADD COLUMN owner_id TEXT;
CREATE TABLE comments(
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, project_id TEXT NOT NULL, person_id TEXT NOT NULL, author TEXT NOT NULL,
  text TEXT NOT NULL, created REAL NOT NULL, edited REAL);
CREATE INDEX comments_by_task ON comments(task_id, created);
CREATE TABLE watchers(task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, project_id TEXT NOT NULL, person_id TEXT NOT NULL, PRIMARY KEY(task_id, person_id));
CREATE TABLE attachments(
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, project_id TEXT NOT NULL, name TEXT NOT NULL, type TEXT NOT NULL,
  size INTEGER NOT NULL, data BLOB NOT NULL, person_id TEXT NOT NULL, author TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX attachments_by_task ON attachments(task_id);
CREATE INDEX attachments_by_project ON attachments(project_id);
CREATE TABLE linked_work(
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, project_id TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL,
  target TEXT NOT NULL, status TEXT NOT NULL, time REAL NOT NULL, UNIQUE(task_id, kind, target));
CREATE TABLE notifications(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, team_id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, note TEXT NOT NULL, by_person TEXT NOT NULL,
  place TEXT NOT NULL, created REAL NOT NULL, seen REAL, mailed INTEGER NOT NULL DEFAULT 0, once TEXT UNIQUE);
CREATE INDEX notifications_by_person ON notifications(person_id, created);
CREATE TABLE notice_settings(person_id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE project_channels(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL UNIQUE REFERENCES projects(id) ON DELETE CASCADE, kind TEXT NOT NULL, secret_ref TEXT NOT NULL, events TEXT NOT NULL, titles INTEGER NOT NULL);
""",
    """
ALTER TABLE projects ADD COLUMN shares TEXT NOT NULL DEFAULT 'nothing';
ALTER TABLE tasks ADD COLUMN sprint_id TEXT;
ALTER TABLE tasks ADD COLUMN rank REAL NOT NULL DEFAULT 0;
CREATE TABLE sprints(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, name TEXT NOT NULL, goal TEXT NOT NULL DEFAULT '', starts TEXT, ends TEXT,
  people TEXT NOT NULL DEFAULT '{}', state TEXT NOT NULL, start_report TEXT, end_report TEXT, created REAL NOT NULL);
INSERT INTO sprints(id,project_id,name,starts,ends,people,state,created)
  SELECT id,id,sprint,starts,ends,CASE WHEN capacity>0 THEN '{"Team": ' || capacity || '}' ELSE '{}' END,'active',created FROM projects WHERE sprint<>'';
UPDATE tasks SET rank=number*1024, sprint_id=(SELECT s.id FROM sprints s WHERE s.project_id=tasks.project_id);
CREATE TABLE task_needs(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  other_project TEXT NOT NULL, other_task TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, created REAL NOT NULL, UNIQUE(task_id, other_task));
CREATE INDEX task_needs_other ON task_needs(other_task);
""",
    """
CREATE TABLE repo_branches(team_id TEXT NOT NULL, repo TEXT NOT NULL, branch TEXT NOT NULL, chosen INTEGER NOT NULL, PRIMARY KEY(team_id, repo));
CREATE TABLE issues(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, repo TEXT NOT NULL, mark TEXT NOT NULL, fingerprint TEXT NOT NULL, tool TEXT NOT NULL, rule TEXT NOT NULL, type TEXT NOT NULL,
  severity INTEGER NOT NULL, title TEXT NOT NULL, advice TEXT NOT NULL, path TEXT NOT NULL, line INTEGER NOT NULL, numbers TEXT NOT NULL, package TEXT NOT NULL,
  state TEXT NOT NULL, first_seen REAL NOT NULL, last_seen REAL NOT NULL, due TEXT NOT NULL, fixed_at REAL, fixed_by TEXT, note TEXT NOT NULL DEFAULT '',
  application_id TEXT, joined_to TEXT, why TEXT NOT NULL DEFAULT '', apart INTEGER NOT NULL DEFAULT 0, task_id TEXT, UNIQUE(team_id, repo, mark));
CREATE INDEX issues_open ON issues(team_id, state, due);
CREATE TABLE issue_deadlines(team_id TEXT PRIMARY KEY, days TEXT NOT NULL);
CREATE TABLE exceptions(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, issue_id TEXT NOT NULL REFERENCES issues(id) ON DELETE CASCADE, reason TEXT NOT NULL, until TEXT NOT NULL, state TEXT NOT NULL,
  asked_by TEXT NOT NULL, asked_name TEXT NOT NULL, decided_by TEXT, decided_name TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', reminded INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, decided REAL);
CREATE INDEX exceptions_by_state ON exceptions(state, until);
CREATE TABLE proofs(id TEXT PRIMARY KEY, team_id TEXT NOT NULL, repo TEXT NOT NULL, content TEXT NOT NULL, signature TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE changes(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, kind TEXT NOT NULL, repo TEXT NOT NULL, branch TEXT NOT NULL, commit_id TEXT NOT NULL, title TEXT NOT NULL, note TEXT NOT NULL, plan TEXT NOT NULL, planned REAL NOT NULL,
  state TEXT NOT NULL, reviewers TEXT NOT NULL, application_id TEXT, asked_by TEXT NOT NULL, asked_name TEXT NOT NULL, decided_by TEXT, decided_name TEXT NOT NULL DEFAULT '', decision TEXT NOT NULL DEFAULT '', created REAL NOT NULL, decided REAL);
CREATE INDEX changes_by_commit ON changes(team_id, repo, commit_id);
CREATE TABLE test_runs(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, repo TEXT NOT NULL, commit_id TEXT NOT NULL, branch TEXT NOT NULL, name TEXT NOT NULL, passed INTEGER NOT NULL, failed INTEGER NOT NULL, skipped INTEGER NOT NULL, created REAL NOT NULL);
CREATE INDEX test_runs_by_commit ON test_runs(team_id, repo, commit_id);
CREATE TABLE test_cases(
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES test_runs(id) ON DELETE CASCADE, team_id TEXT NOT NULL, name TEXT NOT NULL, suite TEXT NOT NULL, result TEXT NOT NULL, message TEXT NOT NULL);
CREATE INDEX test_cases_by_run ON test_cases(run_id);
CREATE TABLE task_tests(task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, case_id TEXT NOT NULL REFERENCES test_cases(id) ON DELETE CASCADE, team_id TEXT NOT NULL, PRIMARY KEY(task_id, case_id));
CREATE INDEX task_tests_by_case ON task_tests(case_id);
CREATE TABLE environments(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, name TEXT NOT NULL, repo TEXT NOT NULL, position INTEGER NOT NULL, approvals INTEGER NOT NULL, needs_tests INTEGER NOT NULL,
  connection_id TEXT, workflow BIGINT, branch TEXT NOT NULL, locked TEXT NOT NULL DEFAULT '', locked_by TEXT NOT NULL DEFAULT '');
CREATE TABLE freezes(id TEXT PRIMARY KEY, team_id TEXT NOT NULL, environment_id TEXT REFERENCES environments(id) ON DELETE CASCADE, name TEXT NOT NULL, starts REAL NOT NULL, ends REAL NOT NULL, person TEXT NOT NULL);
CREATE TABLE releases(
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL, environment_id TEXT NOT NULL, repo TEXT NOT NULL, commit_id TEXT NOT NULL, version TEXT NOT NULL, state TEXT NOT NULL, emergency INTEGER NOT NULL, reason TEXT NOT NULL,
  problems TEXT NOT NULL, approved TEXT NOT NULL, asked_by TEXT NOT NULL, asked_name TEXT NOT NULL, created REAL NOT NULL, started REAL, finished REAL, url TEXT NOT NULL DEFAULT '',
  reviewed_by TEXT, reviewed_name TEXT NOT NULL DEFAULT '', review TEXT NOT NULL DEFAULT '');
CREATE INDEX releases_by_place ON releases(environment_id, created);
""",
    """
ALTER TABLE environments ADD COLUMN needs_change INTEGER NOT NULL DEFAULT 0;
CREATE TABLE grant_attempts(state_hash TEXT PRIMARY KEY, person_id TEXT NOT NULL, secret_ref TEXT NOT NULL, expires REAL NOT NULL);
""",
    """
CREATE INDEX task_moves_by_task ON task_moves(task_id, time);
CREATE TABLE feedback(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, author TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL, version TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'new', answer TEXT NOT NULL DEFAULT '', hidden INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE TABLE feedback_votes(feedback_id TEXT NOT NULL REFERENCES feedback(id) ON DELETE CASCADE, person_id TEXT NOT NULL, PRIMARY KEY(feedback_id, person_id));
CREATE TABLE app_errors(
  type TEXT NOT NULL, place TEXT NOT NULL, version TEXT NOT NULL, side TEXT NOT NULL, role TEXT NOT NULL, hour INTEGER NOT NULL, count INTEGER NOT NULL, last REAL NOT NULL, PRIMARY KEY(type, place, version, side, role, hour));
CREATE TABLE team_groups(team_id TEXT PRIMARY KEY REFERENCES teams(id) ON DELETE CASCADE, name TEXT NOT NULL);
CREATE TABLE feature_rules(feature TEXT PRIMARY KEY, stage TEXT NOT NULL, before_stage TEXT NOT NULL, since REAL NOT NULL, stopped TEXT NOT NULL);
""",
    """
-- its two tables belong to the module "improve" now
""",
    """
CREATE INDEX task_moves_by_time ON task_moves(time);
""",
    """
CREATE TABLE module_versions(module TEXT NOT NULL, number INTEGER NOT NULL, applied REAL NOT NULL, PRIMARY KEY(module, number));
""",
    """
ALTER TABLE environments ADD COLUMN checks TEXT NOT NULL DEFAULT '[]';
""",
    """
ALTER TABLE messages ADD COLUMN work TEXT NOT NULL DEFAULT '';
""",
    """
CREATE TABLE todos(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, text TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', due TEXT, kind TEXT NOT NULL DEFAULT '', record TEXT NOT NULL DEFAULT '',
  mark TEXT NOT NULL DEFAULT '', done REAL, created REAL NOT NULL);
CREATE INDEX todos_by_person ON todos(person_id, done);
CREATE TABLE todo_refused(person_id TEXT NOT NULL, mark TEXT NOT NULL, time REAL NOT NULL, PRIMARY KEY(person_id, mark));
CREATE TABLE memories(id TEXT PRIMARY KEY, person_id TEXT NOT NULL, text TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX memories_by_person ON memories(person_id, created);
CREATE TABLE person_settings(person_id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE made(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, author TEXT NOT NULL, team_id TEXT NOT NULL DEFAULT '', shared INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL,
  conversation_id TEXT, pinned INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1, opened REAL NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
CREATE INDEX made_by_person ON made(person_id, updated);
CREATE TABLE events(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, source TEXT NOT NULL DEFAULT '', outside_id TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, starts REAL NOT NULL, ends REAL NOT NULL, all_day INTEGER NOT NULL DEFAULT 0,
  place TEXT NOT NULL DEFAULT '', people TEXT NOT NULL DEFAULT '[]', answered REAL, ask_after REAL NOT NULL DEFAULT 0, told INTEGER NOT NULL DEFAULT 0, UNIQUE(person_id, source, outside_id));
CREATE INDEX events_by_time ON events(person_id, starts);
CREATE TABLE leavers(person_id TEXT PRIMARY KEY, since REAL NOT NULL);
""",
    """
CREATE TABLE plans(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, conversation_id TEXT, title TEXT NOT NULL, label TEXT NOT NULL, undo TEXT NOT NULL, steps TEXT NOT NULL, status TEXT NOT NULL,
  slow INTEGER NOT NULL DEFAULT 0, stop INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT '', created REAL NOT NULL, expires REAL NOT NULL, finished REAL);
CREATE INDEX plans_by_person ON plans(person_id, status);
""",
    """
CREATE TABLE bin(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL DEFAULT '', team_id TEXT NOT NULL DEFAULT '', project_id TEXT REFERENCES projects(id) ON DELETE CASCADE, by_id TEXT NOT NULL, by_name TEXT NOT NULL,
  kind TEXT NOT NULL, record TEXT NOT NULL, title TEXT NOT NULL, data TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX bin_by_person ON bin(person_id, created);
CREATE INDEX bin_by_team ON bin(team_id, created);
ALTER TABLE events ADD COLUMN sent INTEGER NOT NULL DEFAULT 0;
ALTER TABLE plans ADD COLUMN why TEXT NOT NULL DEFAULT '';
ALTER TABLE plans ADD COLUMN direct INTEGER NOT NULL DEFAULT 0;
""",
    """
CREATE TABLE seconds(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, team_id TEXT NOT NULL, item TEXT NOT NULL, title TEXT NOT NULL, lines TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL,
  asked_by TEXT NOT NULL, asked_name TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL, decided_by TEXT, decided_name TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', decided REAL);
CREATE INDEX seconds_waiting ON seconds(state, team_id);
ALTER TABLE environments ADD COLUMN days INTEGER NOT NULL DEFAULT 7;
ALTER TABLE environments ADD COLUMN alone INTEGER NOT NULL DEFAULT 0;
ALTER TABLE environments ADD COLUMN locked_person TEXT NOT NULL DEFAULT '';
ALTER TABLE freezes ADD COLUMN person_id TEXT NOT NULL DEFAULT '';
ALTER TABLE releases ADD COLUMN needs INTEGER NOT NULL DEFAULT 0;
ALTER TABLE releases ADD COLUMN target TEXT NOT NULL DEFAULT '';
ALTER TABLE api_clients ADD COLUMN owner_id TEXT NOT NULL DEFAULT '';
ALTER TABLE api_clients ADD COLUMN owner TEXT NOT NULL DEFAULT '';
ALTER TABLE api_clients ADD COLUMN ends REAL;
ALTER TABLE connections ADD COLUMN allowed TEXT NOT NULL DEFAULT '[]';
ALTER TABLE connections ADD COLUMN read_only INTEGER NOT NULL DEFAULT 0;
ALTER TABLE connections ADD COLUMN owner_id TEXT NOT NULL DEFAULT '';
ALTER TABLE connections ADD COLUMN owner TEXT NOT NULL DEFAULT '';
ALTER TABLE connections ADD COLUMN keyed REAL;
UPDATE roles SET permissions=replace(permissions, '"work.manage"', '"work.manage", "work.remove"') WHERE permissions LIKE '%"work.manage"%';
UPDATE api_tokens SET scopes=replace(scopes, '"work.manage"', '"work.manage", "work.remove"') WHERE scopes LIKE '%"work.manage"%';
UPDATE api_clients SET scopes=replace(scopes, '"work.manage"', '"work.manage", "work.remove"') WHERE scopes LIKE '%"work.manage"%';
UPDATE roles SET permissions=replace(permissions, '"report.read"', '"report.read", "report.release", "report.security"') WHERE permissions LIKE '%"report.read"%';
UPDATE api_tokens SET scopes=replace(scopes, '"report.read"', '"report.read", "report.release", "report.security"') WHERE scopes LIKE '%"report.read"%';
UPDATE api_clients SET scopes=replace(scopes, '"report.read"', '"report.read", "report.release", "report.security"') WHERE scopes LIKE '%"report.read"%';
""",
    """
-- Rights that did many things became several. Own roles, tokens and service accounts keep everything that they could do.
UPDATE roles SET permissions=replace(permissions, '"work.edit"', '"work.edit", "goal.run", "release.ask", "work.comment", "work.delete"') WHERE permissions LIKE '%"work.edit"%';
UPDATE api_tokens SET scopes=replace(scopes, '"work.edit"', '"work.edit", "goal.run", "release.ask", "work.comment", "work.delete"') WHERE scopes LIKE '%"work.edit"%';
UPDATE api_clients SET scopes=replace(scopes, '"work.edit"', '"work.edit", "goal.run", "release.ask", "work.comment", "work.delete"') WHERE scopes LIKE '%"work.edit"%';
UPDATE roles SET permissions=replace(permissions, '"work.manage"', '"work.manage", "work.plan"') WHERE permissions LIKE '%"work.manage"%';
UPDATE api_tokens SET scopes=replace(scopes, '"work.manage"', '"work.manage", "work.plan"') WHERE scopes LIKE '%"work.manage"%';
UPDATE api_clients SET scopes=replace(scopes, '"work.manage"', '"work.manage", "work.plan"') WHERE scopes LIKE '%"work.manage"%';
UPDATE roles SET permissions=replace(permissions, '"model.use"', '"model.use", "ai.change"') WHERE permissions LIKE '%"model.use"%';
UPDATE api_tokens SET scopes=replace(scopes, '"model.use"', '"model.use", "ai.change"') WHERE scopes LIKE '%"model.use"%';
UPDATE api_clients SET scopes=replace(scopes, '"model.use"', '"model.use", "ai.change"') WHERE scopes LIKE '%"model.use"%';
UPDATE roles SET permissions=replace(permissions, '"history.read"', '"history.read", "evidence.export", "evidence.read", "history.export"') WHERE permissions LIKE '%"history.read"%';
UPDATE api_tokens SET scopes=replace(scopes, '"history.read"', '"history.read", "evidence.export", "evidence.read", "history.export"') WHERE scopes LIKE '%"history.read"%';
UPDATE api_clients SET scopes=replace(scopes, '"history.read"', '"history.read", "evidence.export", "evidence.read", "history.export"') WHERE scopes LIKE '%"history.read"%';
UPDATE roles SET permissions=replace(permissions, '"team.manage"', '"team.manage", "access.review"') WHERE permissions LIKE '%"team.manage"%';
UPDATE api_tokens SET scopes=replace(scopes, '"team.manage"', '"team.manage", "access.review"') WHERE scopes LIKE '%"team.manage"%';
UPDATE api_clients SET scopes=replace(scopes, '"team.manage"', '"team.manage", "access.review"') WHERE scopes LIKE '%"team.manage"%';
UPDATE roles SET permissions=replace(permissions, '"org.manage"', '"org.manage", "org.roles", "org.signin"') WHERE permissions LIKE '%"org.manage"%';
UPDATE api_tokens SET scopes=replace(scopes, '"org.manage"', '"org.manage", "org.roles", "org.signin"') WHERE scopes LIKE '%"org.manage"%';
UPDATE api_clients SET scopes=replace(scopes, '"org.manage"', '"org.manage", "org.roles", "org.signin"') WHERE scopes LIKE '%"org.manage"%';
UPDATE roles SET permissions=replace(permissions, '"app.manage"', '"app.manage", "app.ai", "app.system"') WHERE permissions LIKE '%"app.manage"%';
UPDATE api_tokens SET scopes=replace(scopes, '"app.manage"', '"app.manage", "app.ai", "app.system"') WHERE scopes LIKE '%"app.manage"%';
UPDATE api_clients SET scopes=replace(scopes, '"app.manage"', '"app.manage", "app.ai", "app.system"') WHERE scopes LIKE '%"app.manage"%';
ALTER TABLE ai_limits ADD COLUMN person_tokens INTEGER;
""",
    """
CREATE TABLE named(kind TEXT NOT NULL, item_id TEXT NOT NULL, person_id TEXT NOT NULL, added REAL NOT NULL, PRIMARY KEY(kind, item_id, person_id));
CREATE INDEX named_by_person ON named(person_id);
ALTER TABLE projects ADD COLUMN closed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE tasks ADD COLUMN closed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE issues ADD COLUMN closed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE findings ADD COLUMN closed TEXT NOT NULL DEFAULT '';
ALTER TABLE bin ADD COLUMN closed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE connections ADD COLUMN personal INTEGER NOT NULL DEFAULT 0;
CREATE INDEX activity_by_item ON activity(item, id);
""",
    """
-- Files. `stored` holds the content, or says in which place it lies. Nobody reads it directly, see store.py.
CREATE TABLE stored(id TEXT PRIMARY KEY, place TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL, data BLOB, created REAL NOT NULL);
CREATE TABLE files(
  id TEXT PRIMARY KEY, person_id TEXT NOT NULL, conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL, name TEXT NOT NULL, type TEXT NOT NULL, size INTEGER NOT NULL,
  stored_id TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', pages INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE INDEX files_by_person ON files(person_id, created);
CREATE INDEX files_by_conversation ON files(conversation_id);
CREATE INDEX files_by_content ON files(stored_id);
ALTER TABLE messages ADD COLUMN files TEXT NOT NULL DEFAULT '';
ALTER TABLE attachments ADD COLUMN stored_id TEXT NOT NULL DEFAULT '';
CREATE INDEX attachments_by_content ON attachments(stored_id);
ALTER TABLE models ADD COLUMN sees INTEGER NOT NULL DEFAULT 0;
UPDATE models SET sees=1 WHERE provider IN ('openai','chatgpt','anthropic','gemini','azure-openai');
""",
    """
-- What a document, a table or a view looked like before each change.
CREATE TABLE made_versions(made_id TEXT NOT NULL REFERENCES made(id) ON DELETE CASCADE, version INTEGER NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(made_id, version));
""",
    """
-- Folders for conversations, with what the AI should know in each of them.
CREATE TABLE folders(id TEXT PRIMARY KEY, person_id TEXT NOT NULL, name TEXT NOT NULL, instructions TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE INDEX folders_by_person ON folders(person_id);
ALTER TABLE conversations ADD COLUMN folder_id TEXT REFERENCES folders(id) ON DELETE SET NULL;
ALTER TABLE conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0;
ALTER TABLE files ADD COLUMN folder_id TEXT REFERENCES folders(id) ON DELETE SET NULL;
CREATE INDEX conversations_by_folder ON conversations(folder_id);
CREATE INDEX files_by_folder ON files(folder_id);
""",
    """
-- An environment can refuse a release while any critical issue is open. An idea knows the ticket or goal that came out of it.
ALTER TABLE environments ADD COLUMN strict INTEGER NOT NULL DEFAULT 0;
ALTER TABLE feedback ADD COLUMN place TEXT NOT NULL DEFAULT '';
ALTER TABLE feedback ADD COLUMN task_id TEXT NOT NULL DEFAULT '';
CREATE INDEX feedback_by_task ON feedback(task_id);
""",
    """
-- Legal hold. While one counts, the database itself keeps a copy of everything of it that is deleted or changed, see postgres.py.
CREATE TABLE holds(
  id TEXT PRIMARY KEY, number INTEGER NOT NULL, kind TEXT NOT NULL, target TEXT NOT NULL, name TEXT NOT NULL, reason TEXT NOT NULL, state TEXT NOT NULL, tell INTEGER NOT NULL DEFAULT 0,
  by_id TEXT NOT NULL, by_name TEXT NOT NULL, second TEXT NOT NULL DEFAULT '', created REAL NOT NULL, ended REAL, ended_by TEXT NOT NULL DEFAULT '');
CREATE TABLE hold_people(hold_id TEXT NOT NULL REFERENCES holds(id) ON DELETE CASCADE, person_id TEXT NOT NULL, PRIMARY KEY(hold_id, person_id));
CREATE TABLE held_copies(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, record TEXT NOT NULL, why TEXT NOT NULL, person_id TEXT NOT NULL, team_id TEXT NOT NULL, project_id TEXT NOT NULL, stored_id TEXT NOT NULL DEFAULT '', data TEXT NOT NULL, time REAL NOT NULL);
CREATE INDEX held_copies_by_person ON held_copies(person_id, kind);
CREATE INDEX held_copies_by_content ON held_copies(stored_id);
""",
    """
-- The key of a file that lies outside the database, wrapped with the master key. A ? in front means that its content is being replaced.
ALTER TABLE stored ADD COLUMN sealed TEXT NOT NULL DEFAULT '';
""",
    """
-- Folders of a team. These stand here and not in the module, because the daily job has to know what content is still needed, also when the module is left out.
CREATE TABLE shelves(id TEXT PRIMARY KEY, team_id TEXT NOT NULL, name TEXT NOT NULL, person_id TEXT NOT NULL, author TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX shelves_by_team ON shelves(team_id);
CREATE TABLE shelf_items(
  id TEXT PRIMARY KEY, shelf_id TEXT NOT NULL REFERENCES shelves(id), team_id TEXT NOT NULL, name TEXT NOT NULL, type TEXT NOT NULL, size INTEGER NOT NULL, stored_id TEXT NOT NULL, text TEXT NOT NULL, note TEXT NOT NULL, pages INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1, person_id TEXT NOT NULL, author TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, removed REAL, removed_by TEXT NOT NULL DEFAULT '');
CREATE INDEX shelf_items_by_shelf ON shelf_items(shelf_id, removed);
CREATE INDEX shelf_items_by_content ON shelf_items(stored_id);
CREATE TABLE shelf_versions(
  id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES shelf_items(id) ON DELETE CASCADE, team_id TEXT NOT NULL, version INTEGER NOT NULL, name TEXT NOT NULL, type TEXT NOT NULL, size INTEGER NOT NULL, stored_id TEXT NOT NULL,
  person_id TEXT NOT NULL, author TEXT NOT NULL, created REAL NOT NULL, UNIQUE(item_id, version));
CREATE INDEX shelf_versions_by_content ON shelf_versions(stored_id);
""",
    """
-- So that a person can tell the devices apart where they are signed in, and end one of them.
ALTER TABLE sessions ADD COLUMN id TEXT NOT NULL DEFAULT '';
ALTER TABLE sessions ADD COLUMN device TEXT NOT NULL DEFAULT '';
""",
    """
-- Astra Talk: messages between people. The tables stand here for the same reason as those of team folders.
CREATE TABLE talks(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', pair TEXT UNIQUE, about_kind TEXT NOT NULL DEFAULT '', about_id TEXT NOT NULL DEFAULT '', person_id TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
CREATE UNIQUE INDEX talks_by_item ON talks(about_kind, about_id) WHERE about_id<>'';
CREATE TABLE talk_members(
  talk_id TEXT NOT NULL REFERENCES talks(id) ON DELETE CASCADE, person_id TEXT NOT NULL, name TEXT NOT NULL, since REAL NOT NULL, seen REAL NOT NULL, muted INTEGER NOT NULL DEFAULT 0, gone REAL, PRIMARY KEY(talk_id, person_id));
CREATE INDEX talk_members_by_person ON talk_members(person_id);
CREATE TABLE talk_messages(
  id TEXT PRIMARY KEY, talk_id TEXT NOT NULL REFERENCES talks(id) ON DELETE CASCADE, person_id TEXT NOT NULL, author TEXT NOT NULL, text TEXT NOT NULL, ai TEXT NOT NULL DEFAULT '', created REAL NOT NULL, edited REAL, removed REAL);
CREATE INDEX talk_messages_by_talk ON talk_messages(talk_id, created);
CREATE INDEX talk_messages_by_time ON talk_messages(created);
CREATE TABLE talk_files(
  id TEXT PRIMARY KEY, message_id TEXT NOT NULL REFERENCES talk_messages(id) ON DELETE CASCADE, talk_id TEXT NOT NULL, person_id TEXT NOT NULL, name TEXT NOT NULL, type TEXT NOT NULL, size INTEGER NOT NULL, stored_id TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX talk_files_by_message ON talk_files(message_id);
CREATE INDEX talk_files_by_content ON talk_files(stored_id);
""",
    """
CREATE TABLE guests(
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, team_id TEXT NOT NULL, person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  level TEXT NOT NULL, ends REAL, added_by TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(project_id, person_id));
CREATE INDEX guests_by_person ON guests(person_id);
ALTER TABLE invitations ADD COLUMN project_id TEXT NOT NULL DEFAULT '';
ALTER TABLE invitations ADD COLUMN level TEXT NOT NULL DEFAULT '';
ALTER TABLE teams ADD COLUMN totals_only INTEGER NOT NULL DEFAULT 0;
""",
    """
-- Private source identity for imports. Kept with the project, not the expiring plan.
CREATE TABLE checklist_imports(
  person_id TEXT NOT NULL, team_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  PRIMARY KEY(person_id, team_id, fingerprint));
CREATE INDEX checklist_imports_by_project ON checklist_imports(project_id);
""",
    """
CREATE TABLE objectives(
  id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  person_id TEXT NOT NULL, request TEXT NOT NULL, items TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open',
  note TEXT NOT NULL DEFAULT '', retry_at REAL, created REAL NOT NULL, updated REAL NOT NULL);
CREATE INDEX objectives_by_conversation ON objectives(person_id, conversation_id, created);
ALTER TABLE plans ADD COLUMN objective_id TEXT REFERENCES objectives(id) ON DELETE SET NULL;
CREATE INDEX plans_by_objective ON plans(objective_id);
""",
    """
-- Which kind of provider it is, and when a test of its sign-in has passed. Those that are in use already have shown that they work.
ALTER TABLE identity_providers ADD COLUMN kind TEXT NOT NULL DEFAULT 'other';
ALTER TABLE identity_providers ADD COLUMN tested REAL;
UPDATE identity_providers SET kind='entra' WHERE issuer LIKE 'https://login.microsoftonline.com/%';
UPDATE identity_providers SET kind='okta' WHERE issuer LIKE 'https://%.okta.com%';
UPDATE identity_providers SET tested=created WHERE enabled=1;
""",
    """
-- Who may use a connection of a team. 0: everyone with a fitting role, 1: only the list, 2: the list and the IAM administrators.
ALTER TABLE connections ADD COLUMN guard INTEGER NOT NULL DEFAULT 0;
UPDATE connections SET guard=2 WHERE personal=0 AND connector IN ('auth0','cyberark-pam','entra-id','okta','sailpoint-isc');
CREATE TABLE connection_access(
  id TEXT PRIMARY KEY, connection_id TEXT NOT NULL REFERENCES connections(id) ON DELETE CASCADE, team_id TEXT NOT NULL, kind TEXT NOT NULL, who TEXT NOT NULL,
  level TEXT NOT NULL, ends REAL, by_id TEXT NOT NULL, created REAL NOT NULL, UNIQUE(connection_id, kind, who));
CREATE INDEX connection_access_by_who ON connection_access(who);
""",
    """
ALTER TABLE models ADD COLUMN autonomy TEXT NOT NULL DEFAULT '';
""",
]


def checked(values) -> tuple:
    """Lists and objects from a request are never a value for the database."""
    for value in values:
        if isinstance(value, (list, dict, set)):
            raise AppError("Something in that request has the wrong form.")
        if isinstance(value, str) and "\x00" in value:
            raise AppError("This text contains a character that cannot be stored.")
    return tuple(values)


class Connection(sqlite3.Connection):
    def execute(self, query: str, values=()):
        return super().execute(query, checked(values))

    def executemany(self, query: str, rows):
        return super().executemany(query, [checked(r) for r in rows])


def new_id() -> str:
    return uuid.uuid4().hex


def default_folder() -> Path:
    override = os.environ.get("ASTRAFORGE_DATA")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "Astraforge"
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "astraforge"


class Database:
    changed_history: tuple = (sqlite3.IntegrityError,)
    skip_locked = ""  # added to a SELECT that several workers run at the same time
    shared = False  # True when several people and servers use the same data

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            folder.chmod(0o700)
        self.path = folder / "astraforge.sqlite3"
        self._migrate()

    @classmethod
    def open_default(cls) -> Database:
        if os.environ.get("ASTRAFORGE_DATABASE"):
            from .postgres import PostgresDatabase

            return PostgresDatabase.from_environment()
        return cls(default_folder())

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None, factory=Connection)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def _migrate(self) -> None:
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise SystemExit("This data was made by a newer version of AstraForge. Update the app first.")
            for number, script in enumerate(MIGRATIONS[version:], version + 1):
                db.executescript(f"BEGIN IMMEDIATE;{script};PRAGMA user_version={number};COMMIT;")
            for name, number, change in self._module_steps(db):
                db.executescript(
                    f"BEGIN IMMEDIATE;{change.script};INSERT INTO module_versions VALUES('{name}',{number},{time.time()});COMMIT;"
                )
        if sys.platform != "win32":
            self.path.chmod(0o600)

    @staticmethod
    def _module_steps(db) -> list[tuple]:
        """What the modules of this copy still have to do. Tables of a module that was left out stay as they are."""
        from .modules import active

        done, steps = (
            {
                r["module"]: r["n"]
                for r in db.execute("SELECT module,max(number) AS n FROM module_versions GROUP BY module").fetchall()
            },
            [],
        )
        for m in active():
            if done.get(m.id, 0) > len(m.changes):
                raise SystemExit(f"This data was made by a newer version of the module {m.id}. Update it first.")
            steps += [
                (m.id, number, change) for number, change in enumerate(m.changes, 1) if number > done.get(m.id, 0)
            ]
        return steps

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with closing(self._connect()) as db:
            yield db

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    @contextmanager
    def everything(self, db) -> Iterator[None]:
        """For a short part of a write that has to count or change what this person may not see, such as a check that holds back a release.

        PostgreSQL shows each person only their rows. Nothing that is read inside may leave as more than a number or a yes or no.
        """
        yield

    def lock(self, db, table: str, record: str) -> None:
        """Holds a record until the end of the write. SQLite allows one writer at a time, so nothing is needed."""

    def close(self) -> None:
        """Releases connections. SQLite opens one for each use."""

    def rows(self, sql: str, *args) -> list[dict]:
        with self.read() as db:
            return [dict(r) for r in db.execute(sql, args)]

    def one(self, sql: str, *args) -> dict | None:
        rows = self.rows(sql, *args)
        return rows[0] if rows else None

    def setting(self, key: str, default: str = "") -> str:
        row = self.one("SELECT value FROM settings WHERE key=?", key)
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.write() as db:
            db.execute(
                "INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value)
            )

    @staticmethod
    def restore(source: Path, folder: Path) -> Path:
        """Puts a copy of the personal edition into a data folder that holds no work yet, after a check of the file."""
        target = folder / "astraforge.sqlite3"
        if target.exists():
            raise SystemExit(f"{folder} holds data already, and nothing was changed. Move that folder away first.")
        if not source.is_file():
            raise SystemExit(f"{source} was not found.")
        try:
            with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as db:
                sound = db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
                known = db.execute("SELECT 1 FROM sqlite_master WHERE name='settings'").fetchone()
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if not sound or not known or not version:
                    raise SystemExit(f"{source} is damaged, or no copy of AstraForge.")
                if version > len(MIGRATIONS):
                    raise SystemExit("This copy was made by a newer version of AstraForge. Update the app first.")
                folder.mkdir(parents=True, exist_ok=True)
                if sys.platform != "win32":
                    folder.chmod(0o700)
                unfinished = target.with_name(target.name + ".part")
                unfinished.unlink(missing_ok=True)
                os.close(os.open(unfinished, os.O_WRONLY | os.O_CREAT, 0o600))
                with closing(sqlite3.connect(unfinished)) as copy:
                    db.backup(copy)
                unfinished.replace(target)
        except sqlite3.DatabaseError:
            raise SystemExit(f"{source} is damaged, or no copy of AstraForge.") from None
        return target

    def backup(self, destination: Path) -> None:
        if destination.exists():
            raise SystemExit(f"{destination} already exists. Choose a new file name.")
        with self.read() as source, closing(sqlite3.connect(destination)) as target:
            source.backup(target)

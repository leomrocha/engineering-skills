-- Tables of a work database. harness/workspace.py replaces {0} with the schema of the profile and runs this file one time.
-- One table, record, serves the work state of each project and the board of each workspace. session_user is the login role.
-- The owner of the tables passes each row rule, so a member has another role.
CREATE TABLE {0}.workspace(
  id text PRIMARY KEY CHECK (id ~ '^[A-Za-z0-9][A-Za-z0-9_.-]{{0,79}}$'), title text,
  created_by text NOT NULL DEFAULT session_user, created_at timestamptz NOT NULL DEFAULT now());
COMMENT ON TABLE {0}.workspace IS 'engineering-skills work state, version 1';

-- One row for each right of a member. Without ends_at the right has no end. A right that ended stays as history.
CREATE TABLE {0}.member(
  workspace text NOT NULL REFERENCES {0}.workspace, member text NOT NULL,
  permission text NOT NULL CHECK (permission IN ('read', 'contribute', 'assign', 'publish', 'administer')),
  starts_at timestamptz NOT NULL DEFAULT now(), ends_at timestamptz, granted_by text NOT NULL DEFAULT session_user,
  PRIMARY KEY (workspace, member, permission, starts_at), CHECK (ends_at >= starts_at));

-- origin: the project of the member. version: a board record gets a new version for each new text, and a record of the work state has 1.
-- body has the type json: jsonb changes the form of a number, and a decision record has a digest of its text.
CREATE TABLE {0}.record(
  workspace text NOT NULL REFERENCES {0}.workspace, member text NOT NULL DEFAULT session_user, origin text NOT NULL,
  kind text NOT NULL, id text NOT NULL, version integer NOT NULL DEFAULT 1,
  board boolean NOT NULL GENERATED ALWAYS AS (kind IN ('task', 'decision', 'handoff')) STORED,
  body json NOT NULL, digest text NOT NULL, operation text,
  created_at timestamptz NOT NULL DEFAULT now(), changed_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace, member, origin, kind, id, version), UNIQUE (workspace, member, operation),
  CHECK (kind NOT IN ('task', 'decision', 'handoff') OR operation IS NOT NULL));
CREATE INDEX record_board ON {0}.record(workspace, kind, id) WHERE board;

CREATE TABLE {0}.message(
  workspace text NOT NULL REFERENCES {0}.workspace, id text NOT NULL, sender text NOT NULL DEFAULT session_user, origin text NOT NULL,
  body json NOT NULL, digest text NOT NULL, operation text NOT NULL, sent_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace, id), UNIQUE (workspace, sender, operation));

CREATE TABLE {0}.attachment(
  workspace text NOT NULL, message text NOT NULL, name text NOT NULL, media_type text, digest text NOT NULL, content bytea NOT NULL,
  PRIMARY KEY (workspace, message, name), FOREIGN KEY (workspace, message) REFERENCES {0}.message);

-- number has the order of the commits for the board events of one workspace: the function in_order gives this order.
CREATE TABLE {0}.event(
  number bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, workspace text NOT NULL REFERENCES {0}.workspace,
  member text NOT NULL DEFAULT session_user, at timestamptz NOT NULL DEFAULT now(),
  origin text, action text NOT NULL, kind text NOT NULL, id text NOT NULL, digest text, operation text,
  board boolean NOT NULL GENERATED ALWAYS AS (kind IN ('task', 'decision', 'handoff', 'message', 'member')) STORED);
CREATE INDEX event_origin ON {0}.event(workspace, member, origin, number);
CREATE INDEX event_board ON {0}.event(workspace, number) WHERE board;

-- The last event that one project of a member read.
CREATE TABLE {0}.cursor(
  workspace text NOT NULL REFERENCES {0}.workspace, member text NOT NULL DEFAULT session_user, origin text NOT NULL,
  number bigint NOT NULL, changed_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (workspace, member, origin));

-- The function reads member with the right of its owner, so a row rule of member can call it.
CREATE FUNCTION {0}.has_right(wanted_workspace text, wanted text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM {0}.member m WHERE m.workspace = wanted_workspace AND m.member = session_user AND m.permission = wanted
    AND m.starts_at <= now() AND (m.ends_at IS NULL OR m.ends_at > now())) $$;

-- The right that sends a record of a kind.
CREATE FUNCTION {0}.sends(kind text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE kind WHEN 'decision' THEN 'publish' WHEN 'handoff' THEN 'assign' ELSE 'contribute' END $$;

-- The last version of a board record, for a member who sends the next one. The row rules hide the versions of others without the right read.
CREATE FUNCTION {0}.last_version(wanted_workspace text, wanted_kind text, wanted_id text) RETURNS integer
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(max(r.version), 0) FROM {0}.record r WHERE r.board AND r.workspace = wanted_workspace AND r.kind = wanted_kind AND r.id = wanted_id
    AND ({0}.has_right(wanted_workspace, 'read') OR {0}.has_right(wanted_workspace, {0}.sends(wanted_kind))) $$;

CREATE FUNCTION {0}.first_member() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO {0}.member(workspace, member, permission)
    SELECT NEW.id, NEW.created_by, unnest(ARRAY['read', 'contribute', 'assign', 'publish', 'administer']);
  RETURN NULL;
END $$;
CREATE TRIGGER first_member AFTER INSERT ON {0}.workspace FOR EACH ROW EXECUTE FUNCTION {0}.first_member();

-- One transaction at a time writes the board events of a workspace, so a reader of the last number misses no event that commits later.
-- WriteSession of kb/postgres_writer.py takes the same lock for each command of the board, and this function covers another program.
CREATE FUNCTION {0}.in_order(changed_workspace text) RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT pg_advisory_xact_lock(hashtextextended((SELECT nspname FROM pg_namespace WHERE oid = '{0}'::regnamespace) || ' workspace ' || changed_workspace, 0)) $$;

-- Each change adds one event in the same transaction. The triggers work with the rights of the role that writes.
CREATE FUNCTION {0}.note_record() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE line {0}.record := CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
BEGIN
  IF line.board THEN
    PERFORM {0}.in_order(line.workspace);
  END IF;
  INSERT INTO {0}.event(workspace, origin, action, kind, id, digest, operation) VALUES (line.workspace, line.origin,
    CASE TG_OP WHEN 'INSERT' THEN 'added' WHEN 'UPDATE' THEN 'changed' ELSE 'removed' END, line.kind, line.id, line.digest, line.operation);
  RETURN NULL;
END $$;
CREATE FUNCTION {0}.note_message() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM {0}.in_order(NEW.workspace);
  INSERT INTO {0}.event(workspace, origin, action, kind, id, digest, operation)
    VALUES (NEW.workspace, NEW.origin, 'added', 'message', NEW.id, NEW.digest, NEW.operation);
  RETURN NULL;
END $$;
CREATE FUNCTION {0}.note_member() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM {0}.in_order(NEW.workspace);
  INSERT INTO {0}.event(workspace, action, kind, id)
    VALUES (NEW.workspace, CASE TG_OP WHEN 'INSERT' THEN 'added' ELSE 'changed' END, 'member', NEW.member || ' ' || NEW.permission);
  RETURN NULL;
END $$;
CREATE TRIGGER note AFTER INSERT OR UPDATE OR DELETE ON {0}.record FOR EACH ROW EXECUTE FUNCTION {0}.note_record();
CREATE TRIGGER note AFTER INSERT ON {0}.message FOR EACH ROW EXECUTE FUNCTION {0}.note_message();
CREATE TRIGGER note AFTER INSERT OR UPDATE ON {0}.member FOR EACH ROW EXECUTE FUNCTION {0}.note_member();

-- The history takes no change, also from the owner of the tables.
CREATE FUNCTION {0}.keep() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'an event stays as it is';
END $$;
CREATE TRIGGER keep BEFORE UPDATE OR DELETE OR TRUNCATE ON {0}.event FOR EACH STATEMENT EXECUTE FUNCTION {0}.keep();

ALTER TABLE {0}.workspace ENABLE ROW LEVEL SECURITY;
ALTER TABLE {0}.member ENABLE ROW LEVEL SECURITY;
ALTER TABLE {0}.record ENABLE ROW LEVEL SECURITY;
ALTER TABLE {0}.message ENABLE ROW LEVEL SECURITY;
ALTER TABLE {0}.attachment ENABLE ROW LEVEL SECURITY;
ALTER TABLE {0}.event ENABLE ROW LEVEL SECURITY;
ALTER TABLE {0}.cursor ENABLE ROW LEVEL SECURITY;

CREATE POLICY seen ON {0}.workspace FOR SELECT USING (created_by = session_user OR {0}.has_right(id, 'read'));
CREATE POLICY made ON {0}.workspace FOR INSERT WITH CHECK (created_by = session_user);
CREATE POLICY renamed ON {0}.workspace FOR UPDATE USING ({0}.has_right(id, 'administer'));
-- A member reads its own rights after their end too: its program then removes the shared rows of the cache.
CREATE POLICY seen ON {0}.member FOR SELECT USING (member = session_user OR {0}.has_right(workspace, 'read') OR {0}.has_right(workspace, 'administer'));
CREATE POLICY given ON {0}.member FOR INSERT WITH CHECK ({0}.has_right(workspace, 'administer'));
CREATE POLICY ended ON {0}.member FOR UPDATE USING ({0}.has_right(workspace, 'administer'));

-- A member reads its own board records with the right that sends them, so it can repeat an operation ID.
CREATE POLICY seen ON {0}.record FOR SELECT USING ((member = session_user AND (NOT board OR {0}.has_right(workspace, {0}.sends(kind))))
  OR (board AND {0}.has_right(workspace, 'read')));
CREATE POLICY added ON {0}.record FOR INSERT WITH CHECK (member = session_user AND {0}.has_right(workspace, {0}.sends(kind)));
CREATE POLICY changed ON {0}.record FOR UPDATE USING (member = session_user AND NOT board AND {0}.has_right(workspace, 'contribute'));
CREATE POLICY removed ON {0}.record FOR DELETE USING (member = session_user AND NOT board AND {0}.has_right(workspace, 'contribute'));

CREATE POLICY seen ON {0}.message FOR SELECT USING ({0}.has_right(workspace, 'read') OR (sender = session_user AND {0}.has_right(workspace, 'contribute')));
CREATE POLICY added ON {0}.message FOR INSERT WITH CHECK (sender = session_user AND {0}.has_right(workspace, 'contribute'));
CREATE POLICY seen ON {0}.attachment FOR SELECT USING ({0}.has_right(workspace, 'read'));
CREATE POLICY added ON {0}.attachment FOR INSERT WITH CHECK (EXISTS (SELECT 1 FROM {0}.message m
  WHERE m.workspace = attachment.workspace AND m.id = attachment.message AND m.sender = session_user) AND {0}.has_right(workspace, 'contribute'));

CREATE POLICY seen ON {0}.event FOR SELECT USING ((member = session_user AND NOT board) OR (board AND {0}.has_right(workspace, 'read')));
CREATE POLICY added ON {0}.event FOR INSERT WITH CHECK (member = session_user AND ({0}.has_right(workspace, 'contribute')
  OR {0}.has_right(workspace, 'assign') OR {0}.has_right(workspace, 'publish') OR {0}.has_right(workspace, 'administer')));
CREATE POLICY own ON {0}.cursor USING (member = session_user) WITH CHECK (member = session_user AND {0}.has_right(workspace, 'read'));

-- Each role that can connect and use the schema gets these rights, and the row rules decide on each row. No statement names a
-- column that the server fills: member, sender, granted_by, created_by and the times.
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA {0} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {0}.has_right(text, text), {0}.in_order(text), {0}.sends(text), {0}.last_version(text, text, text) TO PUBLIC;
GRANT SELECT ON {0}.workspace, {0}.member, {0}.record, {0}.message, {0}.attachment, {0}.event, {0}.cursor TO PUBLIC;
GRANT INSERT (id, title), UPDATE (title) ON {0}.workspace TO PUBLIC;
GRANT INSERT (workspace, member, permission, starts_at, ends_at), UPDATE (ends_at) ON {0}.member TO PUBLIC;
GRANT INSERT (workspace, origin, kind, id, version, body, digest, operation), UPDATE (body, digest, changed_at), DELETE ON {0}.record TO PUBLIC;
GRANT INSERT (workspace, id, origin, body, digest, operation) ON {0}.message TO PUBLIC;
GRANT INSERT ON {0}.attachment TO PUBLIC;
GRANT INSERT (workspace, origin, action, kind, id, digest, operation) ON {0}.event TO PUBLIC;
GRANT INSERT (workspace, origin, number), UPDATE (number, changed_at) ON {0}.cursor TO PUBLIC;

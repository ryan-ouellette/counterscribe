"""The ledger's tables in PostgreSQL, who may do what with them, and whether they still are what this version expects (docs/plans/platform.md, 3.1 and 3.2).

    make_roles(conn, passwords)      cs_owner, cs_app, cs_read, cs_trail and cs_backup, once for a whole server. passwords: only for the roles somebody signs in as
    make_tables(conn)                the tables, their triggers and the rights, in an empty database
    shape(conn)                      what is there now, read from PostgreSQL itself: any role may ask
    differences(conn)                in plain words, what isn't as it should be, in the tables and in the ledger's own columns. Empty: nothing

    cs_owner   owns the tables. No program of ours has a password for it
    cs_app     reads and adds. The web app connects as this one. To the audit trail it only adds
    cs_read    reads the ledger and the signed definitions, never the proofs or the audit trail
    cs_trail   reads the audit trail, and nothing else
    cs_backup  reads all of it, for a backup (backups.py). The app never has its password

PostgreSQL refuses a change or a removal by itself: cs_app has no right to it, and a trigger refuses it for everybody, the owner included. Another trigger lets a
line in only when it follows the newest one. Two lines can never follow the same one, because prev and hash are unique. What none of this stops: the owner or the
server's administrator can take the triggers off, and the owner can remove old lines of the audit trail (remove_old_lines). differences() then says so, and the hashes, the proofs and an outside anchor are what show a changed line.

Opens no connection: postgres_store.py does, and hands it over.
"""

from __future__ import annotations

from psycopg import Connection, sql

from .ledger import GENESIS

SCHEMA = "counterscribe"
OWNER, APP, READ, TRAIL, BACKUP = "cs_owner", "cs_app", "cs_read", "cs_trail", "cs_backup"
ROLES = (OWNER, APP, READ, TRAIL, BACKUP)

TABLES = """
CREATE SCHEMA counterscribe;

CREATE TABLE counterscribe.ledger (
    seq bigint CONSTRAINT ledger_seq PRIMARY KEY,
    raw text NOT NULL,
    hash text NOT NULL CONSTRAINT ledger_hash UNIQUE,
    prev text NOT NULL CONSTRAINT ledger_prev UNIQUE,
    written_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE counterscribe.signed_definitions (
    name text CONSTRAINT definitions_name PRIMARY KEY,
    body bytea NOT NULL,
    written_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT definitions_match CHECK (name = encode(sha256(body), 'hex'))
);

CREATE TABLE counterscribe.proofs (
    name text CONSTRAINT proofs_name PRIMARY KEY,
    body bytea NOT NULL,
    written_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT proofs_match CHECK (name = encode(sha256(body), 'hex'))
);

CREATE TABLE counterscribe.audit (
    id bigint GENERATED ALWAYS AS IDENTITY CONSTRAINT audit_id PRIMARY KEY,
    at text COLLATE "C" NOT NULL,
    what text NOT NULL,
    line text NOT NULL,
    written_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT audit_match CHECK (at = (line::json ->> 'at') AND what = (line::json ->> 'what'))
);

CREATE FUNCTION counterscribe.follows() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    newest record;
BEGIN
    SELECT seq, hash INTO newest FROM counterscribe.ledger ORDER BY seq DESC LIMIT 1;
    IF NEW.seq <> coalesce(newest.seq, 0) + 1 THEN
        RAISE EXCEPTION 'this line is not the next one';
    ELSIF NEW.prev <> coalesce(newest.hash, 'GENESIS') OR (NEW.raw::json ->> 'prev') IS DISTINCT FROM NEW.prev THEN
        RAISE EXCEPTION 'this line does not follow the newest one';
    ELSIF NEW.hash <> 'sha256:' || encode(sha256(convert_to(NEW.raw, 'UTF8')), 'hex') THEN
        RAISE EXCEPTION 'the hash is not the one of this text';
    ELSIF NEW.raw ~ '[\\n\\r]' THEN
        RAISE EXCEPTION 'more than one line';
    END IF;
    NEW.written_at := now();
    RETURN NEW;
END $$;

CREATE FUNCTION counterscribe.never() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    RAISE EXCEPTION 'what is signed is never changed or removed';
END $$;

CREATE TRIGGER follows BEFORE INSERT ON counterscribe.ledger FOR EACH ROW EXECUTE FUNCTION counterscribe.follows();
CREATE TRIGGER never BEFORE UPDATE OR DELETE OR TRUNCATE ON counterscribe.ledger FOR EACH STATEMENT EXECUTE FUNCTION counterscribe.never();
CREATE TRIGGER never BEFORE UPDATE OR DELETE OR TRUNCATE ON counterscribe.signed_definitions FOR EACH STATEMENT EXECUTE FUNCTION counterscribe.never();
CREATE TRIGGER never BEFORE UPDATE OR DELETE OR TRUNCATE ON counterscribe.proofs FOR EACH STATEMENT EXECUTE FUNCTION counterscribe.never();
CREATE TRIGGER never BEFORE UPDATE OR TRUNCATE ON counterscribe.audit FOR EACH STATEMENT EXECUTE FUNCTION counterscribe.never();
ALTER TABLE counterscribe.ledger ENABLE ALWAYS TRIGGER follows;
ALTER TABLE counterscribe.ledger ENABLE ALWAYS TRIGGER never;
ALTER TABLE counterscribe.signed_definitions ENABLE ALWAYS TRIGGER never;
ALTER TABLE counterscribe.proofs ENABLE ALWAYS TRIGGER never;
ALTER TABLE counterscribe.audit ENABLE ALWAYS TRIGGER never;

REVOKE ALL ON FUNCTION counterscribe.follows(), counterscribe.never() FROM PUBLIC;
GRANT USAGE ON SCHEMA counterscribe TO cs_app, cs_read, cs_trail, cs_backup;
GRANT SELECT, INSERT ON counterscribe.ledger, counterscribe.signed_definitions, counterscribe.proofs TO cs_app;
GRANT SELECT ON counterscribe.ledger, counterscribe.signed_definitions TO cs_read;
GRANT INSERT ON counterscribe.audit TO cs_app;
GRANT SELECT ON counterscribe.audit TO cs_trail;
GRANT SELECT ON ALL TABLES IN SCHEMA counterscribe TO cs_backup;
GRANT SELECT ON SEQUENCE counterscribe.audit_id_seq TO cs_backup;
""".replace("GENESIS", GENESIS)


def make_roles(conn: Connection, passwords: dict[str, str]) -> None:
    """conn: the server's administrator's. A password goes over as its SCRAM hash, so no statement, log or error of the server's can hold it."""
    for role in ROLES:
        conn.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(sql.Identifier(role)))
        if password := passwords.get(role):
            set_password(conn, role, password)


def set_password(conn: Connection, role: str, password: str) -> None:
    hashed = conn.pgconn.encrypt_password(password.encode(), role.encode(), b"scram-sha-256").decode()
    conn.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(role), sql.Literal(hashed)))


def make_tables(conn: Connection) -> None:
    """conn: the administrator's, in an empty database. Everything is made as cs_owner, who then owns it."""
    hand_over(conn)
    conn.execute("SET ROLE cs_owner")
    try:
        conn.execute(TABLES)
    finally:
        conn.execute("RESET ROLE")


def hand_over(conn: Connection) -> None:
    """The database itself becomes cs_owner's, with who may connect to it. The tables' own rights come with the tables."""
    name = sql.Identifier(conn.info.dbname)
    for one in ("ALTER DATABASE {} OWNER TO cs_owner", *RIGHTS_ON_DATABASE):
        conn.execute(sql.SQL(one).format(name))


def make_database(conn: Connection, name: str) -> bool:
    """conn: the administrator's. False when there is one of that name already, which stays as it is."""
    if conn.execute("SELECT count(*) FROM pg_catalog.pg_database WHERE datname = %s", [name]).fetchone()[0]:
        return False
    conn.execute(sql.SQL("CREATE DATABASE {} OWNER cs_owner TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
    return True


def drop_database(conn: Connection, name: str) -> None:
    conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def is_empty(conn: Connection) -> bool:
    """Whether nobody ever made anything in this database."""
    return conn.execute("SELECT (SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')) + (SELECT count(*) FROM pg_catalog.pg_namespace "
                        "WHERE nspname NOT IN ('public', 'information_schema') AND nspname NOT LIKE 'pg\\_%')").fetchone()[0] == 0


RIGHTS_ON_DATABASE = ("REVOKE ALL ON DATABASE {} FROM PUBLIC", "GRANT CONNECT ON DATABASE {} TO cs_app, cs_read, cs_trail, cs_backup")          # a copy of a database doesn't take these along


def remove_old_lines(conn: Connection, before: str) -> int:
    """conn: the owner's, or the administrator's. Lines of the audit trail from before that time. No role of the app has the right to it."""
    return conn.execute("DELETE FROM counterscribe.audit WHERE at < %s", [before]).rowcount


def only_the_trail(different: list[str]) -> bool:
    """Whether nothing but the audit trail isn't as it should be."""
    return bool(different) and all("audit" in d for d in different)


# ---------------------------------------------------------------- what is there, from PostgreSQL's own catalog

_SHAPE = """
WITH own AS (SELECT oid, relname, relkind, relowner, relacl, relrowsecurity, relhasrules, relpersistence FROM pg_catalog.pg_class
             WHERE relnamespace = 'counterscribe'::regnamespace AND relkind NOT IN ('i', 'I')),
rights(who, what, may) AS (
    SELECT a.grantee, 'table ' || c.relname, a.privilege_type || CASE WHEN a.is_grantable AND a.grantee <> c.relowner THEN ' and pass it on' ELSE '' END
      FROM own c, aclexplode(coalesce(c.relacl, acldefault('r', c.relowner))) a
    UNION ALL SELECT a.grantee, 'column ' || c.relname || '.' || k.attname, a.privilege_type FROM own c JOIN pg_catalog.pg_attribute k ON k.attrelid = c.oid, aclexplode(k.attacl) a
    UNION ALL SELECT a.grantee, 'the schema', a.privilege_type FROM pg_catalog.pg_namespace n, aclexplode(coalesce(n.nspacl, acldefault('n', n.nspowner))) a WHERE n.nspname = 'counterscribe'
    UNION ALL SELECT a.grantee, 'the database', a.privilege_type FROM pg_catalog.pg_database d, aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a WHERE d.datname = current_database()
    UNION ALL SELECT a.grantee, 'function ' || p.proname, a.privilege_type FROM pg_catalog.pg_proc p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
      WHERE p.pronamespace = 'counterscribe'::regnamespace)
SELECT 'table ' || relname, 'owned by ' || pg_get_userbyid(relowner) || CASE WHEN relkind <> 'r' OR relpersistence <> 'p' THEN ', not an ordinary table' ELSE '' END
       || CASE WHEN relrowsecurity THEN ', hides rows' ELSE '' END || CASE WHEN relhasrules THEN ', rewrites commands' ELSE '' END FROM own
UNION ALL SELECT 'column ' || c.relname || '.' || k.attname, format_type(k.atttypid, k.atttypmod) || CASE WHEN k.attnotnull THEN ', never empty' ELSE '' END
       || coalesce(', otherwise ' || pg_get_expr(d.adbin, d.adrelid), '')
  FROM own c JOIN pg_catalog.pg_attribute k ON k.attrelid = c.oid AND k.attnum > 0 AND NOT k.attisdropped
  LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid = c.oid AND d.adnum = k.attnum
UNION ALL SELECT 'rule ' || o.conname || ' on ' || c.relname, pg_get_constraintdef(o.oid) || CASE WHEN o.convalidated THEN '' ELSE ', not checked' END
  FROM own c JOIN pg_catalog.pg_constraint o ON o.conrelid = c.oid WHERE o.contype <> 'n'
UNION ALL SELECT 'trigger ' || t.tgname || ' on ' || c.relname, pg_get_triggerdef(t.oid) || CASE t.tgenabled WHEN 'A' THEN '' WHEN 'D' THEN ', switched off' ELSE ', not always on' END
  FROM own c JOIN pg_catalog.pg_trigger t ON t.tgrelid = c.oid WHERE NOT t.tgisinternal
UNION ALL SELECT 'function ' || p.proname, 'owned by ' || pg_get_userbyid(p.proowner) || ', text ' || left(encode(sha256(convert_to(pg_get_functiondef(p.oid), 'UTF8')), 'hex'), 16)
  FROM pg_catalog.pg_proc p WHERE p.pronamespace = 'counterscribe'::regnamespace
UNION ALL SELECT 'the schema', 'owned by ' || pg_get_userbyid(nspowner) FROM pg_catalog.pg_namespace WHERE nspname = 'counterscribe'
UNION ALL SELECT 'the database', 'owned by ' || pg_get_userbyid(datdba) || ', ' || pg_encoding_to_char(encoding) FROM pg_catalog.pg_database WHERE datname = current_database()
UNION ALL SELECT 'role ' || r.rolname, concat_ws(', ', CASE WHEN r.rolsuper THEN 'may do everything' END, CASE WHEN r.rolcreaterole THEN 'makes roles' END,
       CASE WHEN r.rolcreatedb THEN 'makes databases' END, CASE WHEN r.rolreplication THEN 'copies the server' END, CASE WHEN r.rolbypassrls THEN 'sees hidden rows' END,
       coalesce((SELECT 'has the rights of ' || string_agg(pg_get_userbyid(m.roleid), ' and ' ORDER BY 1) FROM pg_catalog.pg_auth_members m WHERE m.member = r.oid), 'has no other role'))
  FROM pg_catalog.pg_roles r WHERE r.rolname IN ('cs_owner', 'cs_app', 'cs_read', 'cs_trail', 'cs_backup')
UNION ALL SELECT 'rights of ' || CASE who WHEN 0 THEN 'everybody' ELSE pg_get_userbyid(who) END || ' on ' || what, string_agg(may, ', ' ORDER BY may) FROM rights GROUP BY who, what
"""

_ALL = "DELETE, INSERT, MAINTAIN, REFERENCES, SELECT, TRIGGER, TRUNCATE, UPDATE"
_CHANGES = "CREATE TRIGGER never BEFORE DELETE OR UPDATE OR TRUNCATE ON counterscribe.{} FOR EACH STATEMENT EXECUTE FUNCTION counterscribe.never()"


def _two(table: str, short: str) -> dict[str, str]:
    return {f"column {table}.name": "text, never empty", f"column {table}.body": "bytea, never empty",
            f"rule {short}_name on {table}": "PRIMARY KEY (name)", f"rule {short}_match on {table}": "CHECK ((name = encode(sha256(body), 'hex'::text)))"}


EXPECTED = {
    "the schema": "owned by cs_owner", "the database": "owned by cs_owner, UTF8",
    **{f"role {r}": "has no other role" for r in ROLES},
    **{f"table {t}": "owned by cs_owner" for t in ("ledger", "signed_definitions", "proofs")},
    **{f"column {t}.written_at": "timestamp with time zone, never empty, otherwise now()" for t in ("ledger", "signed_definitions", "proofs")},
    **{f"trigger never on {t}": _CHANGES.format(t) for t in ("ledger", "signed_definitions", "proofs")},
    "column ledger.seq": "bigint, never empty", **{f"column ledger.{c}": "text, never empty" for c in ("raw", "hash", "prev")},
    "rule ledger_seq on ledger": "PRIMARY KEY (seq)", "rule ledger_hash on ledger": "UNIQUE (hash)", "rule ledger_prev on ledger": "UNIQUE (prev)",
    **_two("signed_definitions", "definitions"), **_two("proofs", "proofs"),
    "trigger follows on ledger": "CREATE TRIGGER follows BEFORE INSERT ON counterscribe.ledger FOR EACH ROW EXECUTE FUNCTION counterscribe.follows()",
    "function follows": "owned by cs_owner, text 52e17b4068423a02", "function never": "owned by cs_owner, text c7a496956898f2c2",
    **{f"rights of cs_owner on table {t}": _ALL for t in ("ledger", "signed_definitions", "proofs")},
    **{f"rights of cs_owner on function {f}": "EXECUTE" for f in ("follows", "never")},
    "rights of cs_owner on the schema": "CREATE, USAGE", "rights of cs_owner on the database": "CONNECT, CREATE, TEMPORARY",
    **{f"rights of {r} on the schema": "USAGE" for r in ROLES[1:]}, **{f"rights of {r} on the database": "CONNECT" for r in ROLES[1:]},
    **{f"rights of cs_app on table {t}": "INSERT, SELECT" for t in ("ledger", "signed_definitions", "proofs")},
    **{f"rights of cs_read on table {t}": "SELECT" for t in ("ledger", "signed_definitions")},
    # the audit trail: cs_app only adds, cs_trail only reads, and only the owner can remove a line. Its numbers come from a sequence of its own
    "table audit": "owned by cs_owner", "table audit_id_seq": "owned by cs_owner, not an ordinary table",
    "column audit.id": "bigint, never empty", **{f"column audit.{c}": "text, never empty" for c in ("at", "what", "line")},
    "column audit.written_at": "timestamp with time zone, never empty, otherwise now()",
    "column audit_id_seq.last_value": "bigint, never empty", "column audit_id_seq.log_cnt": "bigint, never empty", "column audit_id_seq.is_called": "boolean, never empty",
    "rule audit_id on audit": "PRIMARY KEY (id)",
    "rule audit_match on audit": "CHECK (((at = ((line)::json ->> 'at'::text)) AND (what = ((line)::json ->> 'what'::text))))",
    "trigger never on audit": "CREATE TRIGGER never BEFORE UPDATE OR TRUNCATE ON counterscribe.audit FOR EACH STATEMENT EXECUTE FUNCTION counterscribe.never()",
    "rights of cs_owner on table audit": _ALL, "rights of cs_owner on table audit_id_seq": "SELECT, UPDATE, USAGE",
    "rights of cs_app on table audit": "INSERT", "rights of cs_trail on table audit": "SELECT",
    **{f"rights of cs_backup on table {t}": "SELECT" for t in ("ledger", "signed_definitions", "proofs", "audit", "audit_id_seq")},
}

_COLUMNS = """
SELECT count(*) FROM (SELECT seq, raw, hash, prev, lag(seq, 1, 0::bigint) OVER w AS before_seq, lag(hash, 1, %s) OVER w AS before FROM counterscribe.ledger WINDOW w AS (ORDER BY seq)) l
WHERE seq <> before_seq + 1 OR prev <> before OR hash <> 'sha256:' || encode(sha256(convert_to(raw, 'UTF8')), 'hex')
"""


def shape(conn: Connection) -> dict[str, str]:
    return dict(conn.execute(_SHAPE).fetchall())


def differences(conn: Connection) -> list[str]:
    if conn.execute("SELECT to_regnamespace('counterscribe') IS NULL OR to_regclass('counterscribe.ledger') IS NULL").fetchone()[0]:
        return ["the ledger's tables aren't there"]
    now, out = shape(conn), []
    for what in sorted(EXPECTED.keys() | now.keys()):
        should, there = EXPECTED.get(what), now.get(what)
        if there == should:
            continue
        if there is None:
            out.append(f"{what} is missing")
        elif should is None:
            out.append(f"{what}: {there}, and there should be none")
        elif what.startswith("function"):
            out.append(f"{what} isn't this version's")
        else:
            out.append(f"{what}: {there}, instead of {should}")
    if has := conn.execute(_COLUMNS, [GENESIS]).fetchone()[0]:
        out.append(f"{has} line{'s' * (has != 1)} of the ledger with a number or a hash that doesn't fit its text or the line before it")
    return out

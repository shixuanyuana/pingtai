"""场景创建结果按环境、账号及资源隔离，删除时原子占用。"""
import uuid


def scope(env_id, env, auth):
    return (env_id, env["base_url"].rstrip("/"), auth["username"])


def prepare(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS ordinary_targets (
        version TEXT PRIMARY KEY, env INTEGER, base TEXT, account TEXT,
        kind TEXT, resource_id INTEGER, name TEXT, cloud INTEGER, state TEXT)""")


def remember(db, owner, kind, resource_id, name, cloud=1):
    if type(resource_id) is not int or resource_id <= 0:
        return
    with db() as conn:
        prepare(conn)
        conn.execute("INSERT INTO ordinary_targets VALUES (?,?,?,?,?,?,?,?,'ready')",
                     (uuid.uuid4().hex, *owner, kind, resource_id, name, cloud))


def available(db, owner, kind, cloud):
    with db() as conn:
        prepare(conn)
        rows = conn.execute("""SELECT resource_id AS id,name,version FROM ordinary_targets
            WHERE env=? AND base=? AND account=? AND kind=? AND cloud=? AND state='ready'
            ORDER BY rowid DESC""", (*owner, kind, cloud)).fetchall()
    return [dict(row) for row in rows]


def move(db, version, old, new):
    with db() as conn:
        return conn.execute("UPDATE ordinary_targets SET state=? WHERE version=? AND state=?",
                            (new, version, old)).rowcount == 1


def pending_clip(db, owner, recording, tag, name, confirmed_id=None):
    with db() as conn:
        prepare(conn)
        conn.execute("""CREATE TABLE IF NOT EXISTS pending_clips (
            env INTEGER, base TEXT, account TEXT, recording TEXT, tag INTEGER, name TEXT,
            PRIMARY KEY(env,base,account,recording,tag,name))""")
        values = (*owner, recording, tag, name)
        if confirmed_id is None:
            conn.execute("INSERT OR IGNORE INTO pending_clips VALUES (?,?,?,?,?,?)", values)
        elif conn.execute("""DELETE FROM pending_clips WHERE env=? AND base=? AND account=?
                          AND recording=? AND tag=? AND name=?""", values).rowcount:
            conn.execute("INSERT INTO ordinary_targets VALUES (?,?,?,?,?,?,?,1,'ready')",
                         (uuid.uuid4().hex, *owner, "delete-highlight", confirmed_id, name))

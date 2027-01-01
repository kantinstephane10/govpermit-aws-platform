"""SQLite for development, PostgreSQL for a shared service."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

BASE = Path(__file__).resolve().parents[1]
SCHEMA = """
CREATE TABLE IF NOT EXISTS people(
 email TEXT PRIMARY KEY, name TEXT NOT NULL, password TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('Resident','Reviewer')), contact TEXT);
CREATE TABLE IF NOT EXISTS sessions(
 digest TEXT PRIMARY KEY, email TEXT REFERENCES people, expires BIGINT, portal TEXT);
CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires);
CREATE TABLE IF NOT EXISTS cases(
 id TEXT PRIMARY KEY, owner TEXT REFERENCES people, category TEXT NOT NULL,
 title TEXT NOT NULL, address TEXT NOT NULL, description TEXT NOT NULL,
 status TEXT CHECK(status IN ('Submitted','In review','Approved','Rejected')),
 created TEXT, updated TEXT, filename TEXT, excerpt TEXT, document BLOB,
 fingerprint TEXT, UNIQUE(owner,fingerprint));
CREATE INDEX IF NOT EXISTS owner_cases ON cases(owner,created);
CREATE INDEX IF NOT EXISTS recent_cases ON cases(created);
CREATE TABLE IF NOT EXISTS document_parts(
 case_id TEXT REFERENCES cases ON DELETE CASCADE, part INTEGER, payload BLOB NOT NULL,
 PRIMARY KEY(case_id,part));
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, case_id TEXT REFERENCES cases, actor TEXT REFERENCES people,
 status TEXT, note TEXT, stamp TEXT, seen INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS events_case ON events(case_id);
CREATE TABLE IF NOT EXISTS attempts(ip TEXT, stamp BIGINT);
CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY, case_id TEXT REFERENCES cases, kind TEXT, state TEXT,
 available BIGINT, attempts INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS pending_jobs ON jobs(state,available);
CREATE TABLE IF NOT EXISTS challenges(
 state TEXT PRIMARY KEY, verifier TEXT, nonce TEXT, expires BIGINT, portal TEXT);
"""
CONFLICT = (sqlite3.IntegrityError, psycopg.errors.UniqueViolation)


def managed():
    mode = os.getenv("GOV_MODE", "local")
    if mode not in {"local", "managed"}:
        raise ValueError("GOV_MODE must be local or managed")
    return mode == "managed"


class Postgres:
    def __init__(self, con):
        self.con = con

    def execute(self, sql, args=()):
        return self.con.execute(sql.replace("?", "%s"), args)


@contextmanager
def database():
    if managed() or os.getenv("GOV_DSN"):
        options = (
            dict(sslmode="verify-full", sslrootcert=os.environ["GOV_CA"])
            if managed()
            else {}
        )
        with psycopg.connect(
            os.environ["GOV_DSN"], row_factory=dict_row, connect_timeout=5, **options
        ) as con:
            yield Postgres(con)
    else:
        path = Path(os.getenv("GOV_DB", str(BASE / "data" / "permits.sqlite")))
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        con = sqlite3.connect(path, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        try:
            with con:
                yield con
        finally:
            con.close()


def initialize():
    with database() as db:
        if isinstance(db, Postgres):
            db.execute("SELECT pg_advisory_xact_lock(731204)")
            for stmt in (
                SCHEMA.replace("BLOB", "BYTEA")
                .replace("id INTEGER PRIMARY KEY", "id BIGSERIAL PRIMARY KEY")
                .split(";")
            ):
                if stmt.strip():
                    db.execute(stmt)
        else:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)


if __name__ == "__main__":
    initialize()


CHUNK = 4 * 1024**2


def parts(ref):
    # StreamingResponse may resume on a different thread after each yield.
    # Release the connection before yielding to keep SQLite thread affinity.
    if managed() or os.getenv("GOV_DSN"):
        # A server-side cursor streams a consistent snapshot on one connection.
        with database() as db, db.con.cursor(name="document_stream") as cursor:
            cursor.itersize = 1
            cursor.execute(
                "SELECT payload FROM document_parts WHERE case_id=%s ORDER BY part",
                (ref,),
            )
            found = False
            for row in cursor:
                found = True
                yield row["payload"]
            if not found:
                raise RuntimeError("Missing document parts")
        return
    index = 0
    while True:
        with database() as db:
            row = db.execute(
                "SELECT payload FROM document_parts WHERE case_id=? AND part=?",
                (ref, index),
            ).fetchone()
        if row is None:
            if index == 0:
                raise RuntimeError("Missing document parts")
            return
        yield row["payload"]
        index += 1

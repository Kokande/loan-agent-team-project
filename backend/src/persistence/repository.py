"""Короткие транзакции. Все записи событий сериализуются строкой сессии."""

import hashlib
from importlib.resources import files
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


class StoreError(Exception):
    def __init__(self, status: int, code: str):
        self.status, self.code = status, code
        super().__init__(code)


class Repository:
    def __init__(self, settings):
        self.settings = settings

    def connect(self):
        return psycopg.connect(
            self.settings.database_url, row_factory=dict_row, connect_timeout=5,
            options="-c statement_timeout=10000 -c lock_timeout=5000",
        )

    def initialize(self):
        migration = files("src.persistence").joinpath("migrations/001_initial.sql").read_text(
            encoding="utf-8",
        )
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(783416291)")
            conn.execute(migration)

    def ready(self):
        with self.connect() as conn:
            version = conn.execute(
                "SELECT max(version) AS version FROM app.schema_version",
            ).fetchone()
            if version["version"] != 1:
                raise RuntimeError("Нужна совместимая миграция схемы app")

    @staticmethod
    def event(conn, session_id, payload):
        row = conn.execute(
            "UPDATE app.sessions SET event_seq=event_seq+1 WHERE id=%s RETURNING event_seq",
            (session_id,),
        ).fetchone()
        payload = {**payload, "event_id": row["event_seq"]}
        conn.execute(
            "INSERT INTO app.events(session_id,event_id,payload) VALUES (%s,%s,%s)",
            (session_id, row["event_seq"], Jsonb(payload)),
        )

    def clients(self):
        with self.connect() as conn:
            return conn.execute("""
                SELECT c.client_id, c.name, c.industry, c.region,
                       (SELECT count(*) FROM bank.credit_products p
                        WHERE p.client_id=c.client_id) AS loans,
                       (SELECT a.status FROM bank.applications a WHERE a.client_id=c.client_id
                        ORDER BY application_date DESC, application_id DESC LIMIT 1) AS status
                FROM bank.clients c ORDER BY c.client_id
            """).fetchall()

    def invoke(self, principal, request):
        digest = hashlib.sha256(request.text.encode()).hexdigest()
        with self.connect() as conn:
            if principal.startswith("sandbox:") and not conn.execute(
                "SELECT 1 FROM bank.clients WHERE client_id=%s", (request.client_id,),
            ).fetchone():
                raise StoreError(404, "client_not_found")
            if request.session_id is None:
                conn.execute("""
                    INSERT INTO app.sessions(id,principal_id,client_chat_id) VALUES (%s,%s,%s)
                    ON CONFLICT (principal_id,client_chat_id) DO NOTHING
                """, (uuid4(), principal, request.client_chat_id))
                session = conn.execute("""
                    SELECT * FROM app.sessions WHERE principal_id=%s AND client_chat_id=%s
                    FOR UPDATE
                """, (principal, request.client_chat_id)).fetchone()
            else:
                session = conn.execute("""
                    SELECT * FROM app.sessions WHERE id=%s AND principal_id=%s FOR UPDATE
                """, (request.session_id, principal)).fetchone()
            if not session:
                raise StoreError(404, "session_not_found")
            sid = session["id"]
            if session["client_chat_id"] != request.client_chat_id:
                raise StoreError(409, "chat_id_conflict")
            duplicate = conn.execute("""
                SELECT m.id,m.payload_hash,r.id AS run_id,r.status
                FROM app.messages m LEFT JOIN app.runs r ON r.message_id=m.id
                WHERE m.session_id=%s AND m.client_message_id=%s
            """, (sid, request.client_message_id)).fetchone()
            if duplicate:
                if duplicate["payload_hash"] != digest:
                    raise StoreError(409, "idempotency_conflict")
                return {"session_id": sid, "message_id": duplicate["id"],
                        "run_id": duplicate["run_id"],
                        "status": duplicate["status"] or "awaiting_operator"}
            if session["state"] == "closed":
                raise StoreError(409, "session_closed")
            pending = conn.execute("""
                SELECT count(*) AS n FROM app.messages m LEFT JOIN app.runs r ON r.message_id=m.id
                WHERE m.session_id=%s AND (r.id IS NULL OR r.status IN ('queued','running'))
            """, (sid,)).fetchone()["n"]
            if pending >= self.settings.queue_limit:
                raise StoreError(429, "queue_full")
            seq = session["input_seq"] + 1
            conn.execute("UPDATE app.sessions SET input_seq=%s WHERE id=%s", (seq, sid))
            mid, rid = uuid4(), uuid4() if session["state"] == "active" else None
            conn.execute("""
                INSERT INTO app.messages
                (id,session_id,input_seq,client_message_id,payload_hash,text)
                VALUES (%s,%s,%s,%s,%s,%s)
            """, (mid, sid, seq, request.client_message_id, digest, request.text))
            if rid:
                conn.execute("""
                    INSERT INTO app.runs(id,session_id,message_id,input_seq) VALUES (%s,%s,%s,%s)
                """, (rid, sid, mid, seq))
            response = {"session_id": str(sid), "message_id": str(mid),
                        "run_id": str(rid) if rid else None,
                        "status": "queued" if rid else "awaiting_operator"}
            self.event(conn, sid, {"type": "message.accepted", **response})
            return response

    def chats(self, principal, history_id, offset=0, limit=30):
        with self.connect() as conn:
            rows = conn.execute("""
                SELECT s.id AS session_id, s.client_chat_id, s.state AS session_state,
                       left(first_msg.text, 100) AS title, latest.created_at AS updated_at
                FROM app.sessions s
                JOIN app.messages first_msg ON first_msg.session_id=s.id AND first_msg.input_seq=1
                JOIN app.messages latest ON latest.session_id=s.id AND latest.input_seq=s.input_seq
                WHERE s.principal_id=%s AND starts_with(s.client_chat_id, %s)
                ORDER BY latest.created_at DESC, s.id DESC LIMIT %s OFFSET %s
            """, (principal, f"{history_id}.", limit + 1, offset)).fetchall()
            return {"chats": rows[:limit], "has_more": len(rows) > limit}

    def get(self, principal, session_id, after=0, limit=100, *, history_id=None):
        with self.connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            session = conn.execute(
                "SELECT * FROM app.sessions WHERE id=%s AND principal_id=%s",
                (session_id, principal),
            ).fetchone()
            if not session or (
                history_id is not None
                and not session["client_chat_id"].startswith(f"{history_id}.")
            ):
                raise StoreError(404, "session_not_found")
            if after > session["event_seq"]:
                raise StoreError(422, "cursor_ahead")
            rows = conn.execute("""
                SELECT payload FROM app.events WHERE session_id=%s AND event_id>%s
                ORDER BY event_id LIMIT %s
            """, (session_id, after, limit + 1)).fetchall()
            events = [row["payload"] for row in rows[:limit]]
            if history_id is not None:
                # Дополняем только текущую страницу, не копируя тексты в журнал событий.
                accepted = {e["message_id"]: e for e in events if e["type"] == "message.accepted"}
                if accepted:
                    messages = conn.execute("""
                        SELECT id, client_message_id, text FROM app.messages
                        WHERE session_id=%s AND id=ANY(%s::uuid[])
                    """, (session_id, list(accepted))).fetchall()
                    for message in messages:
                        event = accepted[str(message["id"])]
                        event.update(
                            client_message_id=message["client_message_id"], text=message["text"],
                        )
            runs = conn.execute("""
                SELECT id,status FROM app.runs WHERE session_id=%s
                AND status IN ('queued','running') ORDER BY input_seq
            """, (session_id,)).fetchall()
            handoff = conn.execute("""
                SELECT id,status,ticket_id FROM app.handoffs WHERE session_id=%s
                ORDER BY created_at DESC LIMIT 1
            """, (session_id,)).fetchone()
            held = conn.execute("""
                SELECT count(*) AS n FROM app.messages m LEFT JOIN app.runs r ON r.message_id=m.id
                WHERE m.session_id=%s AND r.id IS NULL
            """, (session_id,)).fetchone()["n"]
            return {
                "session_id": session_id, "session_state": session["state"],
                "events": events, "next_event_id": events[-1]["event_id"] if events else after,
                "has_more": len(rows) > limit,
                "active_run_id": next((r["id"] for r in runs if r["status"] == "running"), None),
                "queued_count": sum(r["status"] == "queued" for r in runs),
                "awaiting_operator_count": held, "handoff": handoff,
            }

    def claim(self, owner):
        with self.connect() as conn:
            session = conn.execute("""
                SELECT s.* FROM app.sessions s
                JOIN LATERAL (
                    SELECT available_at FROM app.runs WHERE session_id=s.id
                    AND status IN ('queued','running') ORDER BY input_seq LIMIT 1
                ) first_run ON first_run.available_at<=now()
                WHERE s.state='active' AND (s.lease_until IS NULL OR s.lease_until<now())
                ORDER BY first_run.available_at,s.created_at
                FOR UPDATE OF s SKIP LOCKED LIMIT 1
            """).fetchone()
            if not session:
                return None
            sid = session["id"]
            run = conn.execute("""
                SELECT r.*,m.text FROM app.runs r JOIN app.messages m ON m.id=r.message_id
                WHERE r.session_id=%s AND r.status IN ('queued','running')
                ORDER BY r.input_seq LIMIT 1
            """, (sid,)).fetchone()
            if run["attempt"] >= self.settings.max_attempts:
                conn.execute("""
                    UPDATE app.runs SET status='failed',error_code='attempts_exhausted',
                    finished_at=now() WHERE id=%s
                """, (run["id"],))
                conn.execute(
                    "UPDATE app.sessions SET lease_owner=NULL,lease_until=NULL WHERE id=%s", (sid,),
                )
                self.event(conn, sid, {"type": "run.failed", "run_id": str(run["id"]),
                                      "error_code": "attempts_exhausted", "retryable": False})
                return None
            generation = session["generation"] + 1
            conn.execute("""
                UPDATE app.sessions SET lease_owner=%s,lease_until=now()+(%s*interval '1 second'),
                generation=%s WHERE id=%s
            """, (owner, self.settings.lease_seconds, generation, sid))
            conn.execute(
                "UPDATE app.runs SET status='running',attempt=attempt+1 WHERE id=%s", (run["id"],),
            )
            self.event(conn, sid, {"type": "run.started", "run_id": str(run["id"]),
                                  "attempt": run["attempt"] + 1})
            return {**run, "principal_id": session["principal_id"],
                    "generation": generation, "owner": owner,
                    "attempt": run["attempt"] + 1}

    def heartbeat(self, job):
        with self.connect() as conn:
            return conn.execute("""
                UPDATE app.sessions SET lease_until=now()+(%s*interval '1 second')
                WHERE id=%s AND lease_owner=%s AND generation=%s AND lease_until>now()
                RETURNING id
            """, (self.settings.lease_seconds, job["session_id"],
                  job["owner"], job["generation"])).fetchone() is not None

    @staticmethod
    def owned(conn, job):
        return conn.execute("""
            SELECT id FROM app.sessions WHERE id=%s AND lease_owner=%s
            AND generation=%s AND lease_until>now() FOR UPDATE
        """, (job["session_id"], job["owner"], job["generation"])).fetchone() is not None

    def context(self, job):
        with self.connect() as conn:
            rows = conn.execute("""
                SELECT m.text,r.result FROM app.runs r JOIN app.messages m ON m.id=r.message_id
                WHERE r.session_id=%s AND r.input_seq<%s AND r.status='completed'
                ORDER BY r.input_seq DESC LIMIT %s
            """, (job["session_id"], job["input_seq"], self.settings.context_turns)).fetchall()
            return [{"user": row["text"], "assistant": row["result"]["text"],
                     **({"dialog": row["result"]["dialog"]} if row["result"].get("dialog") else {})}
                    for row in reversed(rows)]

    def complete(self, job, result):
        with self.connect() as conn:
            if not self.owned(conn, job):
                return False
            changed = conn.execute("""
                UPDATE app.runs SET status='completed',result=%s,finished_at=now(),error_code=NULL
                WHERE id=%s AND status='running' RETURNING id
            """, (Jsonb(result.model_dump(mode="json")), job["id"])).fetchone()
            if not changed:
                return False
            sid = job["session_id"]
            public = result.model_dump(exclude={"evidence", "reason", "checks", "dialog"})
            self.event(conn, sid, {"type": "assistant.message", "run_id": str(job["id"]),
                                  "reply_to_message_id": str(job["message_id"]), **public})
            if result.outcome == "handoff_requested":
                hid = uuid4()
                status = "pending" if self.settings.handoff_url else "unavailable"
                payload = {"handoff_id": str(hid), "session_id": str(sid),
                           "reason": result.reason, "question": job["text"],
                           "citations": result.citations}
                conn.execute("""
                    INSERT INTO app.handoffs(id,session_id,run_id,reason,payload,status)
                    VALUES (%s,%s,%s,%s,%s,%s)
                """, (hid, sid, job["id"], result.reason or "needs_operator",
                      Jsonb(payload), status))
                conn.execute("UPDATE app.sessions SET state='human_pending' WHERE id=%s", (sid,))
                self.event(conn, sid, {"type": "handoff.updated", "handoff_id": str(hid),
                                      "status": status, "ticket_id": None})
            conn.execute(
                "UPDATE app.sessions SET lease_owner=NULL,lease_until=NULL WHERE id=%s", (sid,),
            )
            return True

    def fail(self, job, code, retryable):
        with self.connect() as conn:
            if not self.owned(conn, job):
                return False
            retry = retryable and job["attempt"] < self.settings.max_attempts
            stats = {"usage": job["usage"].model_dump()} if "usage" in job else {}
            conn.execute("""
                UPDATE app.runs SET status=%s,error_code=%s,result=%s,
                available_at=now()+(%s*interval '1 second'),
                finished_at=CASE WHEN %s THEN NULL ELSE now() END WHERE id=%s
            """, ("queued" if retry else "failed", code, Jsonb(stats) if stats else None,
                  2 ** job["attempt"], retry, job["id"]))
            self.event(conn, job["session_id"], {
                "type": "run.retrying" if retry else "run.failed", "run_id": str(job["id"]),
                "error_code": code, "retryable": retry,
                **stats,
            })
            conn.execute(
                "UPDATE app.sessions SET lease_owner=NULL,lease_until=NULL WHERE id=%s",
                (job["session_id"],),
            )
            return True

    def claim_handoff(self, owner):
        with self.connect() as conn:
            row = conn.execute("""
                SELECT * FROM app.handoffs WHERE
                (status='pending' AND available_at<=now()) OR
                (status='sending' AND lease_until<now())
                ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1
            """).fetchone()
            if not row:
                return None
            conn.execute("""
                UPDATE app.handoffs SET status='sending',lease_owner=%s,
                lease_until=now()+interval '60 seconds',attempt=attempt+1 WHERE id=%s
            """, (owner, row["id"]))
            return {**row, "owner": owner, "attempt": row["attempt"] + 1}

    def close_session(self, session_id):
        with self.connect() as conn:
            session = conn.execute(
                "SELECT state FROM app.sessions WHERE id=%s FOR UPDATE", (session_id,),
            ).fetchone()
            if not session:
                raise StoreError(404, "session_not_found")
            if session["state"] == "closed":
                return
            conn.execute("""
                UPDATE app.sessions SET state='closed',generation=generation+1,
                lease_owner=NULL,lease_until=NULL WHERE id=%s
            """, (session_id,))
            conn.execute("""
                UPDATE app.runs SET status='failed',error_code='session_closed',finished_at=now()
                WHERE session_id=%s AND status IN ('queued','running')
            """, (session_id,))
            cancelled = conn.execute("""
                UPDATE app.handoffs SET status='cancelled',lease_owner=NULL,lease_until=NULL
                WHERE session_id=%s AND status IN ('pending','sending','failed','unavailable')
                RETURNING id
            """, (session_id,)).fetchall()
            for row in cancelled:
                self.event(conn, session_id, {"type": "handoff.updated",
                    "handoff_id": str(row["id"]), "status": "cancelled", "ticket_id": None})
            self.event(conn, session_id, {"type": "session.closed"})

    def finish_handoff(self, job, ticket_id=None, retryable=False):
        with self.connect() as conn:
            # Единый порядок блокировок: сессия, затем outbox.
            conn.execute("SELECT id FROM app.sessions WHERE id=%s FOR UPDATE", (job["session_id"],))
            status = "delivered" if ticket_id else (
                "pending" if retryable and job["attempt"] < self.settings.max_attempts else "failed"
            )
            row = conn.execute("""
                UPDATE app.handoffs SET status=%s,ticket_id=%s,lease_owner=NULL,lease_until=NULL,
                available_at=now()+interval '10 seconds'
                WHERE id=%s AND status='sending' AND lease_owner=%s AND attempt=%s
                AND lease_until>now() RETURNING id
            """, (status, ticket_id, job["id"], job["owner"], job["attempt"])).fetchone()
            if row:
                self.event(conn, job["session_id"], {"type": "handoff.updated",
                    "handoff_id": str(job["id"]), "status": status, "ticket_id": ticket_id})
            return bool(row)

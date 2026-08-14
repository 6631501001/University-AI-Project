import os
import uuid
import json
import time
from typing import Any, Dict, List, Optional
import psycopg2
from psycopg2.extras import RealDictCursor, Json

POSTGRES_HOST = os.getenv("POSTGRES_HOST", "postgres")
POSTGRES_DB = os.getenv("POSTGRES_DB", "university_db")
POSTGRES_USER = os.getenv("POSTGRES_USER", "university_user")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "university_pass")
POSTGRES_PORT = os.getenv("POSTGRES_PORT", "5432")

DOCUMENT_COLUMNS_PUBLIC = """
    id, filename, uploaded_by, summary, conclusion_table, extraction_method, detected_language,
    source_type, storage_target, cloned_agent_name, structured_data, mongo_object_id, created_at
"""
ADVISOR_DOCUMENT_COLUMNS_PUBLIC = """
    id, advisor_id, subject_code, subject_name, filename, uploaded_by, summary, conclusion_table,
    extraction_method, detected_language, source_type, storage_target, cloned_agent_name,
    structured_data, mongo_object_id, created_at
"""


def get_connection():
    return psycopg2.connect(
        host=POSTGRES_HOST,
        database=POSTGRES_DB,
        user=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
        port=POSTGRES_PORT,
        cursor_factory=RealDictCursor,
    )


def init_postgres_tables() -> None:
    conn = None
    last_error = None
    for _ in range(30):
        try:
            conn = get_connection()
            break
        except Exception as error:
            last_error = error
            time.sleep(1)
    if conn is None:
        raise last_error

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    id SERIAL PRIMARY KEY,
                    session_id UUID UNIQUE NOT NULL,
                    user_role VARCHAR(30) NOT NULL,
                    user_identifier VARCHAR(80),
                    title VARCHAR(255),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS chat_messages (
                    id SERIAL PRIMARY KEY,
                    session_id UUID NOT NULL REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
                    role VARCHAR(30) NOT NULL,
                    content TEXT NOT NULL,
                    metadata JSONB DEFAULT '{}'::jsonb,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_chat_sessions_user_updated
                    ON chat_sessions(user_role, user_identifier, updated_at DESC);

                CREATE INDEX IF NOT EXISTS idx_chat_messages_session_created
                    ON chat_messages(session_id, created_at, id);

                CREATE TABLE IF NOT EXISTS admin_documents (
                    id SERIAL PRIMARY KEY,
                    filename VARCHAR(255) NOT NULL,
                    uploaded_by VARCHAR(80) DEFAULT 'ADMIN',
                    summary TEXT NOT NULL,
                    conclusion_table JSONB DEFAULT '{}'::jsonb,
                    text_preview TEXT,
                    full_text TEXT,
                    extraction_method VARCHAR(80),
                    detected_language VARCHAR(30),
                    source_type VARCHAR(30) DEFAULT 'pdf',
                    storage_target VARCHAR(30) DEFAULT 'postgres',
                    cloned_agent_name VARCHAR(80),
                    structured_data JSONB DEFAULT '{}'::jsonb,
                    mongo_object_id VARCHAR(80),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                ALTER TABLE admin_documents
                    ADD COLUMN IF NOT EXISTS extraction_method VARCHAR(80);
                ALTER TABLE admin_documents
                    ADD COLUMN IF NOT EXISTS detected_language VARCHAR(30);
                ALTER TABLE admin_documents
                    ADD COLUMN IF NOT EXISTS source_type VARCHAR(30) DEFAULT 'pdf';
                ALTER TABLE admin_documents
                    ADD COLUMN IF NOT EXISTS storage_target VARCHAR(30) DEFAULT 'postgres';
                ALTER TABLE admin_documents
                    ADD COLUMN IF NOT EXISTS cloned_agent_name VARCHAR(80);
                ALTER TABLE admin_documents
                    ADD COLUMN IF NOT EXISTS structured_data JSONB DEFAULT '{}'::jsonb;
                ALTER TABLE admin_documents
                    ADD COLUMN IF NOT EXISTS mongo_object_id VARCHAR(80);

                CREATE TABLE IF NOT EXISTS advisor_subjects (
                    id SERIAL PRIMARY KEY,
                    advisor_id VARCHAR(20) NOT NULL,
                    subject_code VARCHAR(50) NOT NULL,
                    subject_name VARCHAR(255) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(advisor_id, subject_code)
                );

                CREATE TABLE IF NOT EXISTS student_subjects (
                    id SERIAL PRIMARY KEY,
                    student_id VARCHAR(20) NOT NULL,
                    advisor_id VARCHAR(20) NOT NULL,
                    subject_code VARCHAR(50) NOT NULL,
                    subject_name VARCHAR(255) NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(student_id, advisor_id, subject_code)
                );

                CREATE TABLE IF NOT EXISTS advisor_documents (
                    id SERIAL PRIMARY KEY,
                    advisor_id VARCHAR(20) NOT NULL,
                    subject_code VARCHAR(50) NOT NULL,
                    subject_name VARCHAR(255) NOT NULL,
                    filename VARCHAR(255) NOT NULL,
                    uploaded_by VARCHAR(80) DEFAULT 'ADVISOR',
                    summary TEXT NOT NULL,
                    conclusion_table JSONB DEFAULT '{}'::jsonb,
                    text_preview TEXT,
                    full_text TEXT,
                    extraction_method VARCHAR(80),
                    detected_language VARCHAR(30),
                    source_type VARCHAR(30) DEFAULT 'pdf',
                    storage_target VARCHAR(30) DEFAULT 'postgres',
                    cloned_agent_name VARCHAR(80),
                    structured_data JSONB DEFAULT '{}'::jsonb,
                    mongo_object_id VARCHAR(80),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                ALTER TABLE advisor_documents
                    ADD COLUMN IF NOT EXISTS extraction_method VARCHAR(80);
                ALTER TABLE advisor_documents
                    ADD COLUMN IF NOT EXISTS detected_language VARCHAR(30);
                ALTER TABLE advisor_documents
                    ADD COLUMN IF NOT EXISTS source_type VARCHAR(30) DEFAULT 'pdf';
                ALTER TABLE advisor_documents
                    ADD COLUMN IF NOT EXISTS storage_target VARCHAR(30) DEFAULT 'postgres';
                ALTER TABLE advisor_documents
                    ADD COLUMN IF NOT EXISTS cloned_agent_name VARCHAR(80);
                ALTER TABLE advisor_documents
                    ADD COLUMN IF NOT EXISTS structured_data JSONB DEFAULT '{}'::jsonb;
                ALTER TABLE advisor_documents
                    ADD COLUMN IF NOT EXISTS mongo_object_id VARCHAR(80);

                CREATE INDEX IF NOT EXISTS idx_admin_documents_source_target
                    ON admin_documents(source_type, storage_target, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_advisor_documents_owner_subject
                    ON advisor_documents(advisor_id, subject_code, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_advisor_documents_source_target
                    ON advisor_documents(source_type, storage_target, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_student_subjects_student_subject
                    ON student_subjects(student_id, advisor_id, subject_code);


                CREATE TABLE IF NOT EXISTS ai_learning_memories (
                    id SERIAL PRIMARY KEY,
                    user_role VARCHAR(30) NOT NULL,
                    user_identifier VARCHAR(80) NOT NULL,
                    session_id UUID,
                    original_question TEXT NOT NULL,
                    correction_message TEXT NOT NULL,
                    wrong_answer_excerpt TEXT,
                    learned_domain VARCHAR(80) NOT NULL,
                    negative_domain VARCHAR(80),
                    corrected_question TEXT,
                    confidence NUMERIC DEFAULT 0.9,
                    metadata JSONB DEFAULT '{}'::jsonb,
                    use_count INTEGER DEFAULT 0,
                    is_active BOOLEAN DEFAULT TRUE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_ai_learning_memories_lookup
                    ON ai_learning_memories(user_role, user_identifier, is_active, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_ai_learning_memories_domain
                    ON ai_learning_memories(learned_domain, is_active, updated_at DESC);

                CREATE TABLE IF NOT EXISTS campus_locations (
                    id SERIAL PRIMARY KEY,
                    name VARCHAR(255) UNIQUE NOT NULL,
                    category VARCHAR(100) NOT NULL,
                    building VARCHAR(255),
                    floor VARCHAR(50),
                    location TEXT,
                    opening_hours VARCHAR(255),
                    notes TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                INSERT INTO campus_locations (name, category, building, floor, location, opening_hours, notes) VALUES
                    ('Main Cafeteria', 'Food / Cafeteria', 'Student Center Building', '1st floor', 'Near the main entrance of the Student Center Building', '08:00-17:00 on class days', 'Sample campus data. Replace this with the real university location data.'),
                    ('Library', 'Library', 'Academic Resources Building', '1st-3rd floor', 'Opposite the Student Center Building', '08:30-18:00 on class days', 'Sample campus data. Replace this with real details.')
                ON CONFLICT (name) DO NOTHING;

                INSERT INTO advisor_subjects (advisor_id, subject_code, subject_name) VALUES
                    ('A001', 'PFUND', 'Programming Fundamentals'),
                    ('A001', 'BENGL', 'Business English'),
                    ('A001', 'AWRITE', 'Academic Writing'),
                    ('A002', 'CALC', 'Calculus'),
                    ('A002', 'IPOL', 'International Politics'),
                    ('A003', 'MKT', 'Marketing')
                ON CONFLICT (advisor_id, subject_code) DO NOTHING;

                INSERT INTO student_subjects (student_id, advisor_id, subject_code, subject_name) VALUES
                    ('S001', 'A001', 'PFUND', 'Programming Fundamentals'),
                    ('S001', 'A002', 'CALC', 'Calculus'),
                    ('S002', 'A001', 'BENGL', 'Business English'),
                    ('S002', 'A003', 'MKT', 'Marketing'),
                    ('S003', 'A002', 'IPOL', 'International Politics'),
                    ('S003', 'A001', 'AWRITE', 'Academic Writing')
                ON CONFLICT (student_id, advisor_id, subject_code) DO NOTHING;
                """
            )
            conn.commit()
    finally:
        conn.close()


def _user_identifier(user_role: str, student_id: Optional[str], advisor_id: Optional[str]) -> str:
    role = (user_role or "student").lower()
    if role == "student":
        return student_id or "unknown_student"
    if role == "advisor":
        return advisor_id or "unknown_advisor"
    if role == "admin":
        return "ADMIN"
    return "unknown"


def create_chat_session(
    user_role: str,
    requester_student_id: Optional[str] = None,
    requester_advisor_id: Optional[str] = None,
    title: Optional[str] = None,
) -> str:
    conn = get_connection()
    role = (user_role or "student").lower()
    identifier = _user_identifier(role, requester_student_id, requester_advisor_id)
    new_session_id = str(uuid.uuid4())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO chat_sessions (session_id, user_role, user_identifier, title)
                VALUES (%s, %s, %s, %s)
                """,
                (new_session_id, role, identifier, title or "New chat"),
            )
            conn.commit()
            return new_session_id
    finally:
        conn.close()


def get_or_create_session(
    session_id: Optional[str],
    user_role: str,
    requester_student_id: Optional[str] = None,
    requester_advisor_id: Optional[str] = None,
) -> str:
    role = (user_role or "student").lower()
    identifier = _user_identifier(role, requester_student_id, requester_advisor_id)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if session_id:
                cur.execute(
                    """
                    SELECT session_id
                    FROM chat_sessions
                    WHERE session_id = %s AND user_role = %s AND user_identifier = %s
                    """,
                    (session_id, role, identifier),
                )
                row = cur.fetchone()
                if row:
                    return str(row["session_id"])

            cur.execute(
                """
                SELECT session_id
                FROM chat_sessions
                WHERE user_role = %s AND user_identifier = %s
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (role, identifier),
            )
            row = cur.fetchone()
            if row:
                return str(row["session_id"])
    finally:
        conn.close()

    return create_chat_session(role, requester_student_id, requester_advisor_id)


def list_chat_sessions(
    user_role: str,
    requester_student_id: Optional[str] = None,
    requester_advisor_id: Optional[str] = None,
    limit: int = 30,
) -> List[Dict[str, Any]]:
    role = (user_role or "student").lower()
    identifier = _user_identifier(role, requester_student_id, requester_advisor_id)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    cs.session_id,
                    COALESCE(NULLIF(cs.title, ''), 'New chat') AS title,
                    cs.created_at,
                    cs.updated_at,
                    (
                        SELECT cm.content
                        FROM chat_messages cm
                        WHERE cm.session_id = cs.session_id
                        ORDER BY cm.created_at DESC, cm.id DESC
                        LIMIT 1
                    ) AS last_message
                FROM chat_sessions cs
                WHERE cs.user_role = %s AND cs.user_identifier = %s
                ORDER BY cs.updated_at DESC
                LIMIT %s
                """,
                (role, identifier, limit),
            )
            rows = cur.fetchall()
            return [
                {
                    "session_id": str(row["session_id"]),
                    "title": row.get("title") or "New chat",
                    "last_message": row.get("last_message") or "No messages yet",
                    "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
                    "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
                }
                for row in rows
            ]
    finally:
        conn.close()


def save_chat_message(
    session_id: str,
    role: str,
    content: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO chat_messages (session_id, role, content, metadata)
                VALUES (%s, %s, %s, %s)
                """,
                (session_id, role, content, Json(metadata or {})),
            )

            if role == "user" and content.strip():
                title = content.strip().replace("\n", " ")[:60]
                cur.execute(
                    """
                    UPDATE chat_sessions
                    SET updated_at = CURRENT_TIMESTAMP,
                        title = CASE WHEN title IS NULL OR title = 'New chat' OR title LIKE '%% chat'
                                     THEN %s ELSE title END
                    WHERE session_id = %s
                    """,
                    (title, session_id),
                )
            else:
                cur.execute(
                    "UPDATE chat_sessions SET updated_at = CURRENT_TIMESTAMP WHERE session_id = %s",
                    (session_id,),
                )
            conn.commit()
    finally:
        conn.close()


def get_chat_history(session_id: str, limit: int = 80) -> List[Dict[str, Any]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT role, content, created_at
                FROM chat_messages
                WHERE session_id = %s
                ORDER BY created_at DESC, id DESC
                LIMIT %s
                """,
                (session_id, limit),
            )
            rows = cur.fetchall()
            rows.reverse()
            return [
                {
                    "role": row["role"],
                    "content": row["content"],
                    "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
                }
                for row in rows
            ]
    finally:
        conn.close()




def delete_chat_session(
    session_id: str,
    user_role: str,
    requester_student_id: Optional[str] = None,
    requester_advisor_id: Optional[str] = None,
) -> bool:
    """Delete one chat session only if it belongs to the current logged-in identity."""
    role = (user_role or "student").lower()
    identifier = _user_identifier(role, requester_student_id, requester_advisor_id)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM chat_sessions
                WHERE session_id = %s AND user_role = %s AND user_identifier = %s
                RETURNING session_id
                """,
                (session_id, role, identifier),
            )
            row = cur.fetchone()
            conn.commit()
            return bool(row)
    finally:
        conn.close()

def save_admin_document(
    filename: str,
    uploaded_by: str,
    summary: str,
    conclusion_table: Dict[str, Any],
    text_preview: str,
    full_text: str,
    extraction_method: str = "unknown",
    detected_language: str = "mixed",
    source_type: str = "pdf",
    storage_target: str = "postgres",
    cloned_agent_name: Optional[str] = None,
    structured_data: Optional[Dict[str, Any]] = None,
    mongo_object_id: Optional[str] = None,
) -> Dict[str, Any]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO admin_documents
                    (filename, uploaded_by, summary, conclusion_table, text_preview, full_text,
                     extraction_method, detected_language, source_type, storage_target,
                     cloned_agent_name, structured_data, mongo_object_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, filename, uploaded_by, summary, conclusion_table, extraction_method,
                          detected_language, source_type, storage_target, cloned_agent_name,
                          structured_data, mongo_object_id, created_at
                """,
                (
                    filename,
                    uploaded_by,
                    summary,
                    Json(conclusion_table),
                    text_preview,
                    full_text,
                    extraction_method,
                    detected_language,
                    source_type,
                    storage_target,
                    cloned_agent_name,
                    Json(structured_data or {}),
                    mongo_object_id,
                ),
            )
            row = cur.fetchone()
            conn.commit()
            return _iso_row(row)
    finally:
        conn.close()


def list_admin_documents(limit: int = 20) -> List[Dict[str, Any]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {DOCUMENT_COLUMNS_PUBLIC}
                FROM admin_documents
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            return [_iso_row(row) for row in cur.fetchall()]
    finally:
        conn.close()


def get_admin_document(document_id: int) -> Optional[Dict[str, Any]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {DOCUMENT_COLUMNS_PUBLIC}, text_preview, full_text
                FROM admin_documents
                WHERE id = %s
                """,
                (document_id,),
            )
            row = cur.fetchone()
            return _iso_row(row) if row else None
    finally:
        conn.close()


def delete_admin_document(document_id: int) -> bool:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM admin_documents
                WHERE id = %s
                RETURNING id
                """,
                (document_id,),
            )
            row = cur.fetchone()
            conn.commit()
            return bool(row)
    finally:
        conn.close()



# ---------- Advisor-owned subject PDF knowledge base ----------

def _iso_row(row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not row:
        return {}
    row = dict(row)
    if row.get("created_at"):
        row["created_at"] = row["created_at"].isoformat()
    return row


def advisor_teaches_subject(advisor_id: str, subject_code: str) -> Optional[Dict[str, Any]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT advisor_id, subject_code, subject_name
                FROM advisor_subjects
                WHERE advisor_id = %s AND subject_code = %s
                """,
                (advisor_id, subject_code),
            )
            row = cur.fetchone()
            return dict(row) if row else None
    finally:
        conn.close()


def list_advisor_subjects(advisor_id: str) -> List[Dict[str, Any]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT advisor_id, subject_code, subject_name
                FROM advisor_subjects
                WHERE advisor_id = %s
                ORDER BY subject_name
                """,
                (advisor_id,),
            )
            return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()


def list_student_subjects(student_id: str) -> List[Dict[str, Any]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT student_id, advisor_id, subject_code, subject_name
                FROM student_subjects
                WHERE student_id = %s
                ORDER BY subject_name
                """,
                (student_id,),
            )
            return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()


def save_advisor_document(
    advisor_id: str,
    subject_code: str,
    subject_name: str,
    filename: str,
    uploaded_by: str,
    summary: str,
    conclusion_table: Dict[str, Any],
    text_preview: str,
    full_text: str,
    extraction_method: str = "unknown",
    detected_language: str = "mixed",
    source_type: str = "pdf",
    storage_target: str = "postgres",
    cloned_agent_name: Optional[str] = None,
    structured_data: Optional[Dict[str, Any]] = None,
    mongo_object_id: Optional[str] = None,
) -> Dict[str, Any]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO advisor_documents
                    (advisor_id, subject_code, subject_name, filename, uploaded_by, summary,
                     conclusion_table, text_preview, full_text, extraction_method, detected_language,
                     source_type, storage_target, cloned_agent_name, structured_data, mongo_object_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, advisor_id, subject_code, subject_name, filename, uploaded_by,
                          summary, conclusion_table, extraction_method, detected_language,
                          source_type, storage_target, cloned_agent_name, structured_data,
                          mongo_object_id, created_at
                """,
                (
                    advisor_id,
                    subject_code,
                    subject_name,
                    filename,
                    uploaded_by,
                    summary,
                    Json(conclusion_table),
                    text_preview,
                    full_text,
                    extraction_method,
                    detected_language,
                    source_type,
                    storage_target,
                    cloned_agent_name,
                    Json(structured_data or {}),
                    mongo_object_id,
                ),
            )
            row = cur.fetchone()
            conn.commit()
            return _iso_row(row)
    finally:
        conn.close()


def list_advisor_documents_for_advisor(advisor_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {ADVISOR_DOCUMENT_COLUMNS_PUBLIC}
                FROM advisor_documents
                WHERE advisor_id = %s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (advisor_id, limit),
            )
            return [_iso_row(row) for row in cur.fetchall()]
    finally:
        conn.close()


def list_student_accessible_documents(student_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT d.id, d.advisor_id, d.subject_code, d.subject_name, d.filename, d.uploaded_by,
                       d.summary, d.conclusion_table, d.extraction_method, d.detected_language,
                       d.source_type, d.storage_target, d.cloned_agent_name, d.structured_data,
                       d.mongo_object_id, d.created_at
                FROM advisor_documents d
                JOIN student_subjects ss
                  ON ss.student_id = %s
                 AND ss.advisor_id = d.advisor_id
                 AND ss.subject_code = d.subject_code
                ORDER BY d.created_at DESC
                LIMIT %s
                """,
                (student_id, limit),
            )
            return [_iso_row(row) for row in cur.fetchall()]
    finally:
        conn.close()


def get_advisor_document_for_advisor(document_id: int, advisor_id: str) -> Optional[Dict[str, Any]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {ADVISOR_DOCUMENT_COLUMNS_PUBLIC}, text_preview, full_text
                FROM advisor_documents
                WHERE id = %s AND advisor_id = %s
                """,
                (document_id, advisor_id),
            )
            row = cur.fetchone()
            return _iso_row(row) if row else None
    finally:
        conn.close()


def get_student_accessible_document(document_id: int, student_id: str) -> Optional[Dict[str, Any]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT d.id, d.advisor_id, d.subject_code, d.subject_name, d.filename, d.uploaded_by,
                       d.summary, d.conclusion_table, d.text_preview, d.full_text,
                       d.extraction_method, d.detected_language, d.source_type, d.storage_target,
                       d.cloned_agent_name, d.structured_data, d.mongo_object_id, d.created_at
                FROM advisor_documents d
                JOIN student_subjects ss
                  ON ss.student_id = %s
                 AND ss.advisor_id = d.advisor_id
                 AND ss.subject_code = d.subject_code
                WHERE d.id = %s
                """,
                (student_id, document_id),
            )
            row = cur.fetchone()
            return _iso_row(row) if row else None
    finally:
        conn.close()

def delete_advisor_document_for_advisor(document_id: int, advisor_id: str) -> bool:
    """Advisor can delete only their own subject PDF document."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM advisor_documents
                WHERE id = %s AND advisor_id = %s
                RETURNING id
                """,
                (document_id, advisor_id),
            )
            row = cur.fetchone()
            conn.commit()
            return bool(row)
    finally:
        conn.close()



# ---------- Admin all-knowledge document helpers ----------

def _tag_document_scope(row: Dict[str, Any], scope: str) -> Dict[str, Any]:
    row = _iso_row(row)
    row["document_scope"] = scope
    # Stable UI key because admin_documents and advisor_documents may have the same numeric id.
    row["global_id"] = f"{scope}:{row.get('id')}"
    if scope == "admin":
        row.setdefault("subject_name", "Admin/global")
    return row


def list_all_documents_for_admin(limit: int = 100) -> List[Dict[str, Any]]:
    """Admin can inspect both global PDF/Excel files and advisor subject PDF/Excel files in one panel."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, filename, uploaded_by, summary, conclusion_table, extraction_method, detected_language,
                       source_type, storage_target, cloned_agent_name, structured_data, mongo_object_id, created_at
                FROM admin_documents
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            admin_rows = [_tag_document_scope(row, "admin") for row in cur.fetchall()]

            cur.execute(
                """
                SELECT id, advisor_id, subject_code, subject_name, filename, uploaded_by,
                       summary, conclusion_table, extraction_method, detected_language, source_type,
                       storage_target, cloned_agent_name, structured_data, mongo_object_id, created_at
                FROM advisor_documents
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            advisor_rows = [_tag_document_scope(row, "advisor") for row in cur.fetchall()]

            combined = admin_rows + advisor_rows
            combined.sort(key=lambda r: r.get("created_at") or "", reverse=True)
            return combined[:limit]
    finally:
        conn.close()


def get_any_document_for_admin(document_scope: str, document_id: int) -> Optional[Dict[str, Any]]:
    scope = (document_scope or "").lower().strip()
    if scope in {"admin", "global", "admin_documents"}:
        doc = get_admin_document(document_id)
        return _tag_document_scope(doc, "admin") if doc else None
    if scope in {"advisor", "advisor_documents", "subject"}:
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, advisor_id, subject_code, subject_name, filename, uploaded_by,
                           summary, conclusion_table, text_preview, full_text, extraction_method, detected_language,
                           source_type, storage_target, cloned_agent_name, structured_data, mongo_object_id, created_at
                    FROM advisor_documents
                    WHERE id = %s
                    """,
                    (document_id,),
                )
                row = cur.fetchone()
                return _tag_document_scope(row, "advisor") if row else None
        finally:
            conn.close()
    return None


def delete_any_document_for_admin(document_scope: str, document_id: int) -> bool:
    scope = (document_scope or "").lower().strip()
    if scope in {"admin", "global", "admin_documents"}:
        return delete_admin_document(document_id)
    if scope in {"advisor", "advisor_documents", "subject"}:
        conn = get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM advisor_documents
                    WHERE id = %s
                    RETURNING id
                    """,
                    (document_id,),
                )
                row = cur.fetchone()
                conn.commit()
                return bool(row)
        finally:
            conn.close()
    return False


# ---------- AI learning memory / mistake correction ----------

def save_ai_learning_memory(
    user_role: str,
    user_identifier: str,
    session_id: Optional[str],
    original_question: str,
    correction_message: str,
    wrong_answer_excerpt: str,
    learned_domain: str,
    negative_domain: Optional[str] = None,
    corrected_question: Optional[str] = None,
    confidence: float = 0.9,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Persist a routing lesson learned from a user correction."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ai_learning_memories
                    (user_role, user_identifier, session_id, original_question, correction_message,
                     wrong_answer_excerpt, learned_domain, negative_domain, corrected_question,
                     confidence, metadata, use_count)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0)
                RETURNING id, user_role, user_identifier, session_id, original_question,
                          correction_message, wrong_answer_excerpt, learned_domain, negative_domain,
                          corrected_question, confidence, metadata, use_count, created_at, updated_at
                """,
                (
                    user_role,
                    user_identifier,
                    session_id,
                    original_question,
                    correction_message,
                    wrong_answer_excerpt,
                    learned_domain,
                    negative_domain,
                    corrected_question,
                    confidence,
                    Json(metadata or {}),
                ),
            )
            row = cur.fetchone()
            conn.commit()
            return _iso_row(row)
    finally:
        conn.close()


def search_ai_learning_memories(
    user_role: str,
    user_identifier: str,
    query: str = "",
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """Return correction memories for this role/identity plus admin-shared rules."""
    # Admin memories can be global; student/advisor memories are identity-bound.
    role = (user_role or "student").lower()
    identifier = user_identifier or "unknown"
    like = f"%{(query or '').lower()[:160]}%"
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            # Pull a small candidate set. Python scoring in learning_memory.py decides which one applies.
            cur.execute(
                """
                SELECT id, user_role, user_identifier, session_id, original_question,
                       correction_message, wrong_answer_excerpt, learned_domain, negative_domain,
                       corrected_question, confidence, metadata, use_count, created_at, updated_at
                FROM ai_learning_memories
                WHERE
                    (
                        (user_role = %s AND user_identifier = %s)
                        OR (user_role = 'admin' AND user_identifier = 'ADMIN')
                    )
                    AND is_active = TRUE
                    AND (
                        %s = '%%'
                        OR LOWER(original_question) LIKE %s
                        OR LOWER(corrected_question) LIKE %s
                        OR LOWER(correction_message) LIKE %s
                        OR LOWER(learned_domain) LIKE %s
                    )
                ORDER BY confidence DESC, updated_at DESC, id DESC
                LIMIT %s
                """,
                (role, identifier, like, like, like, like, like, limit),
            )
            rows = [_iso_row(row) for row in cur.fetchall()]

            # If strict LIKE found nothing, return recent high-confidence memories for Python fuzzy scoring.
            if not rows:
                cur.execute(
                    """
                    SELECT id, user_role, user_identifier, session_id, original_question,
                           correction_message, wrong_answer_excerpt, learned_domain, negative_domain,
                           corrected_question, confidence, metadata, use_count, created_at, updated_at
                    FROM ai_learning_memories
                    WHERE
                        (
                            (user_role = %s AND user_identifier = %s)
                            OR (user_role = 'admin' AND user_identifier = 'ADMIN')
                        )
                        AND is_active = TRUE
                    ORDER BY confidence DESC, updated_at DESC, id DESC
                    LIMIT %s
                    """,
                    (role, identifier, limit),
                )
                rows = [_iso_row(row) for row in cur.fetchall()]
            return rows
    finally:
        conn.close()


def mark_ai_learning_memory_used(memory_id: Optional[int]) -> None:
    if not memory_id:
        return
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE ai_learning_memories
                SET use_count = COALESCE(use_count, 0) + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                """,
                (memory_id,),
            )
            conn.commit()
    finally:
        conn.close()


def list_ai_learning_memories(
    user_role: str = "admin",
    user_identifier: str = "ADMIN",
    limit: int = 50,
) -> List[Dict[str, Any]]:
    role = (user_role or "admin").lower()
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if role == "admin":
                cur.execute(
                    """
                    SELECT id, user_role, user_identifier, session_id, original_question,
                           correction_message, wrong_answer_excerpt, learned_domain, negative_domain,
                           corrected_question, confidence, metadata, use_count, is_active, created_at, updated_at
                    FROM ai_learning_memories
                    ORDER BY updated_at DESC, id DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
            else:
                cur.execute(
                    """
                    SELECT id, user_role, user_identifier, session_id, original_question,
                           correction_message, wrong_answer_excerpt, learned_domain, negative_domain,
                           corrected_question, confidence, metadata, use_count, is_active, created_at, updated_at
                    FROM ai_learning_memories
                    WHERE user_role = %s AND user_identifier = %s
                    ORDER BY updated_at DESC, id DESC
                    LIMIT %s
                    """,
                    (role, user_identifier, limit),
                )
            return [_iso_row(row) for row in cur.fetchall()]
    finally:
        conn.close()


def deactivate_ai_learning_memory(memory_id: int, user_role: str = "admin", user_identifier: str = "ADMIN") -> bool:
    role = (user_role or "admin").lower()
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            if role == "admin":
                cur.execute(
                    """
                    UPDATE ai_learning_memories
                    SET is_active = FALSE, updated_at = CURRENT_TIMESTAMP
                    WHERE id = %s
                    RETURNING id
                    """,
                    (memory_id,),
                )
            else:
                cur.execute(
                    """
                    UPDATE ai_learning_memories
                    SET is_active = FALSE, updated_at = CURRENT_TIMESTAMP
                    WHERE id = %s AND user_role = %s AND user_identifier = %s
                    RETURNING id
                    """,
                    (memory_id, role, user_identifier),
                )
            row = cur.fetchone()
            conn.commit()
            return bool(row)
    finally:
        conn.close()

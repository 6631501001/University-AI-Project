import os
import re
from difflib import SequenceMatcher
from typing import Dict, Any, List, Tuple
import psycopg2
from psycopg2.extras import RealDictCursor


def get_connection():
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "postgres"),
        database=os.getenv("POSTGRES_DB", "university_db"),
        user=os.getenv("POSTGRES_USER", "university_user"),
        password=os.getenv("POSTGRES_PASSWORD", "university_pass"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        cursor_factory=RealDictCursor,
    )


COMMON_DOC_TERMS = [
    "policy", "announcement", "guideline", "rule", "regulation", "document", "pdf", "excel", "xlsx", "xls", "csv", "spreadsheet", "sheet", "dataset", "upload", "uploaded", "stored", "table", "rows", "columns", "conclusion",
    "book", "books", "funding", "grant", "manual", "summary", "conclusion",
    "lesson", "lecture", "homework", "assignment", "material", "materials", "syllabus", "subject", "course",
    "calculus", "programming", "business", "english", "marketing", "writing", "report", "essay", "article", "chapter", "notes", "worksheet", "politics",
    "ประกาศ", "นโยบาย", "หลักเกณฑ์", "ระเบียบ", "ข้อบังคับ", "เอกสาร", "ไฟล์",
    "ตำรา", "หนังสือ", "ทุน", "สนับสนุน", "มหาวิทยาลัย", "ศูนย์ตำรา", "จ่าย", "เบิก", "จำหน่าย", "ขาย", "ขอรับ",
    "บทเรียน", "การบ้าน", "งาน", "วิชา", "แคลคูลัส", "เขียน", "การตลาด", "excel", "เอ็กเซล", "ตาราง", "ชีต", "ข้อมูล",
]




TYPO_SEARCH_REPLACEMENTS = {
    "wht": "what",
    "wat": "what",
    "gade": "grade",
    "grde": "grade",
    "gard": "grade",
    "subjet": "subject",
    "subjct": "subject",
    "re prot": "report",
    "re port": "report",
    "repo rt": "report",
    "repot": "report",
    "reprot": "report",
    "rport": "report",
    "writting": "writing",
    "writng": "writing",
    "wrting": "writing",
    "pdf beside": "uploaded pdfs",
    "pdf besides": "uploaded pdfs",
}

STOPWORDS = {
    "what", "which", "please", "tell", "about", "give", "show", "already", "upload", "uploads", "uploaded", "advisor", "teacher",
    "student", "subject", "from", "this", "that", "then", "with", "there", "their", "your", "what's", "whats",
    "คือ", "อะไร", "ขอ", "ช่วย", "หน่อย", "เกี่ยวกับ"
}


def _normalize_query_text(keyword: str) -> str:
    text = (keyword or "").lower().strip()
    text = text.replace("_", " ").replace("-", " ")
    for wrong, right in TYPO_SEARCH_REPLACEMENTS.items():
        text = text.replace(wrong, right)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _similarity(a: str, b: str) -> float:
    a = re.sub(r"[^a-z0-9\u0E00-\u0E7F]+", " ", (a or "").lower()).strip()
    b = re.sub(r"[^a-z0-9\u0E00-\u0E7F]+", " ", (b or "").lower()).strip()
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _expand_fuzzy_terms(tokens: List[str]) -> List[str]:
    expanded: List[str] = []
    common = [t for t in COMMON_DOC_TERMS if re.match(r"^[a-z0-9]{4,}$", t)]
    for token in tokens:
        expanded.append(token)
        if len(token) < 4:
            continue
        for term in common:
            ratio = _similarity(token, term)
            if ratio >= 0.78 and term not in expanded:
                expanded.append(term)
                break
    return expanded


def _extract_search_terms(keyword: str) -> List[str]:
    text = _normalize_query_text(keyword)
    terms: List[str] = []
    raw_tokens = [t for t in re.findall(r"[a-z0-9฀-๿]{2,}", text) if t not in STOPWORDS]
    # Try to repair split words such as "re prot" -> "report" before scoring documents.
    joined_windows: List[str] = []
    for i in range(len(raw_tokens) - 1):
        joined_windows.append(raw_tokens[i] + raw_tokens[i + 1])
    tokens = raw_tokens + joined_windows
    for t in _expand_fuzzy_terms(tokens):
        if len(t) >= 3 and t not in terms:
            terms.append(t)
    for t in COMMON_DOC_TERMS:
        if t.lower() in text and t not in terms:
            terms.append(t)
    if text and text not in terms and len(text) <= 120:
        terms.append(text)
    return terms[:16]


def _row_created_iso(row: Dict[str, Any]) -> Dict[str, Any]:
    row = dict(row)
    if row.get("created_at"):
        row["created_at"] = row["created_at"].isoformat()
    return row


def _build_relevant_text_excerpt(full_text: str, terms: List[str], max_total: int = 30000, window: int = 2200) -> str:
    """Return relevant snippets from the full document, not only the first page.

    The old version gave the final AI only full_text[:14000]. If the answer was later
    in the PDF, the ranking could find the document but the response AI could not see
    the matched paragraph. This keeps later matches visible.
    """
    text = str(full_text or "")
    if not text:
        return ""
    clean_terms = [t.lower() for t in (terms or []) if isinstance(t, str) and len(t.strip()) >= 3]
    lowered = text.lower()
    snippets: List[str] = []
    used_ranges: List[tuple[int, int]] = []
    for term in clean_terms:
        pos = lowered.find(term)
        if pos < 0:
            continue
        start = max(0, pos - window)
        end = min(len(text), pos + window)
        # Avoid nearly duplicate windows.
        if any(not (end < a or start > b) for a, b in used_ranges):
            continue
        used_ranges.append((start, end))
        snippets.append(text[start:end].strip())
        if sum(len(s) for s in snippets) >= max_total:
            break
    if snippets:
        return "\n\n--- Relevant document snippet ---\n\n".join(snippets)[:max_total]
    return text[:max_total]


def _rank_documents(rows: List[Dict[str, Any]], keyword: str) -> List[Dict[str, Any]]:
    normalized_keyword = _normalize_query_text(keyword)
    terms = _extract_search_terms(keyword)
    ranked = []
    for row in rows:
        haystack = " ".join(str(row.get(k) or "") for k in [
            "filename", "summary", "text_preview", "full_text", "detected_language", "extraction_method",
            "source_type", "storage_target", "cloned_agent_name", "structured_data",
            "subject_code", "subject_name", "advisor_id", "uploaded_by",
        ]).lower()
        table = row.get("conclusion_table") or {}
        structured = row.get("structured_data") or {}
        haystack += " " + str(table).lower() + " " + str(structured).lower()
        score = 0
        matched_terms: List[str] = []
        for term in terms:
            term_l = term.lower()
            if term_l and term_l in haystack:
                score += 3 if term_l in COMMON_DOC_TERMS else 2
                matched_terms.append(term_l)
        filename = str(row.get("filename") or "").lower()
        subject = str(row.get("subject_name") or "").lower()
        searchable_title = _normalize_query_text(filename.rsplit('.', 1)[0])
        for term in terms:
            term_l = term.lower()
            if term_l in filename:
                score += 5
                if term_l not in matched_terms:
                    matched_terms.append(term_l)
            if term_l in subject:
                score += 6
                if term_l not in matched_terms:
                    matched_terms.append(term_l)
        # Fuzzy title matching helps with titles typed as "writing re prot" for Writing_a_report.pdf.
        if normalized_keyword:
            title_ratio = _similarity(normalized_keyword, searchable_title)
            subject_ratio = _similarity(normalized_keyword, subject)
            if title_ratio >= 0.55:
                score += int(title_ratio * 10)
            if subject_ratio >= 0.55:
                score += int(subject_ratio * 8)
            if title_ratio >= 0.7:
                matched_terms.append("title≈" + searchable_title)
        row = _row_created_iso(row)
        row["match_score"] = score
        row["matched_terms"] = sorted(set(matched_terms))[:10]
        row["normalized_query"] = normalized_keyword
        full_text = row.pop("full_text", "") or ""
        row["text_excerpt"] = _build_relevant_text_excerpt(full_text, terms, max_total=30000)
        structured = row.get("structured_data") or {}
        if isinstance(structured, dict):
            preview = {
                "source_type": structured.get("source_type"),
                "storage_mode": structured.get("storage_mode"),
                "sheet_count": structured.get("sheet_count"),
                "total_rows": structured.get("total_rows"),
                "total_pages": structured.get("total_pages"),
                "sample_rows": structured.get("sample_rows", [])[:8],
                "page_summaries": structured.get("page_summaries", [])[:20],
                "sheets": [
                    {
                        "sheet_name": sheet.get("sheet_name"),
                        "row_count": sheet.get("row_count"),
                        "stored_row_count": sheet.get("stored_row_count"),
                        "columns": sheet.get("columns", [])[:40],
                        "sample_rows": sheet.get("sample_rows", [])[:5],
                        "numeric_summary": sheet.get("numeric_summary", {}),
                    }
                    for sheet in (structured.get("sheets") or [])[:5]
                    if isinstance(sheet, dict)
                ],
            }
            # For PDF->Excel storage, include matched extraction rows so the final AI
            # can answer from later pages, not only the first text excerpt.
            if structured.get("source_type") == "pdf":
                rows = structured.get("rows") or []
                matched_rows = []
                term_l = [t.lower() for t in terms if len(t) >= 3]
                for item in rows:
                    text_value = str(item.get("Extracted text") or "")
                    low_text = text_value.lower()
                    if term_l and any(t in low_text for t in term_l):
                        matched_rows.append(item)
                    if len(matched_rows) >= 12:
                        break
                preview["matched_rows"] = matched_rows or rows[:8]
            row["structured_preview"] = preview
        ranked.append(row)
    if terms:
        ranked.sort(key=lambda r: (r.get("match_score", 0), r.get("created_at") or ""), reverse=True)
    return ranked


def _select_ranked(rows: List[Dict[str, Any]], keyword: str, operation: str) -> Dict[str, Any]:
    ranked = _rank_documents(rows, keyword)
    if operation == "list_documents":
        cleaned = []
        for row in ranked[:30]:
            row = dict(row)
            row.pop("full_text", None)
            row["text_excerpt"] = (row.pop("text_preview", "") or row.get("text_excerpt") or "")[:1000]
            cleaned.append(row)
        return {"success": True, "operation": operation, "data": cleaned}

    if keyword:
        matched = [r for r in ranked if r.get("match_score", 0) > 0]
        selected = matched[:8] if matched else ranked[:8]
        note = "matched_uploaded_documents" if matched else "no_exact_match_returning_recent_documents"
    else:
        selected = ranked[:8]
        note = "recent_uploaded_documents"
    return {"success": True, "operation": operation, "search_terms": _extract_search_terms(keyword), "normalized_query": _normalize_query_text(keyword), "note": note, "data": selected}


def _fetch_admin_documents(cur) -> List[Dict[str, Any]]:
    cur.execute(
        """
        SELECT id, filename, uploaded_by, summary, conclusion_table,
               text_preview, full_text, extraction_method, detected_language,
               source_type, storage_target, cloned_agent_name, structured_data, mongo_object_id, created_at
        FROM admin_documents
        ORDER BY created_at DESC
        LIMIT 50;
        """
    )
    return cur.fetchall()


def _fetch_advisor_documents_for_role(cur, user_role: str, requester_student_id: str | None, requester_advisor_id: str | None) -> Tuple[List[Dict[str, Any]], str | None]:
    """Return only advisor PDF rows the current role may know."""
    if user_role == "student":
        if not requester_student_id:
            return [], "Student document search requires logged-in student ID."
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
            ORDER BY d.created_at DESC
            LIMIT 80;
            """,
            (requester_student_id,),
        )
        return cur.fetchall(), None

    if user_role == "advisor":
        if not requester_advisor_id:
            return [], "Advisor document search requires logged-in advisor ID."
        cur.execute(
            """
            SELECT id, advisor_id, subject_code, subject_name, filename, uploaded_by,
                   summary, conclusion_table, text_preview, full_text,
                   extraction_method, detected_language, source_type, storage_target,
                   cloned_agent_name, structured_data, mongo_object_id, created_at
            FROM advisor_documents
            WHERE advisor_id = %s
            ORDER BY created_at DESC
            LIMIT 80;
            """,
            (requester_advisor_id,),
        )
        return cur.fetchall(), None

    if user_role == "admin":
        cur.execute(
            """
            SELECT id, advisor_id, subject_code, subject_name, filename, uploaded_by,
                   summary, conclusion_table, text_preview, full_text,
                   extraction_method, detected_language, source_type, storage_target,
                   cloned_agent_name, structured_data, mongo_object_id, created_at
            FROM advisor_documents
            ORDER BY created_at DESC
            LIMIT 80;
            """
        )
        return cur.fetchall(), None

    return [], "Unknown role. Access denied."


def _fetch_all_documents_for_admin(cur) -> List[Dict[str, Any]]:
    """Return both admin/global PDF/Excel files and advisor subject PDF/Excel files for admin."""
    cur.execute(
        """
        SELECT id, filename, uploaded_by, summary, conclusion_table,
               text_preview, full_text, extraction_method, detected_language,
               source_type, storage_target, cloned_agent_name, structured_data, mongo_object_id, created_at,
               'admin' AS document_scope, NULL::VARCHAR AS advisor_id, NULL::VARCHAR AS subject_code,
               'Admin/global' AS subject_name
        FROM admin_documents
        ORDER BY created_at DESC
        LIMIT 80;
        """
    )
    admin_rows = cur.fetchall()

    cur.execute(
        """
        SELECT id, advisor_id, subject_code, subject_name, filename, uploaded_by,
               summary, conclusion_table, text_preview, full_text,
               extraction_method, detected_language, source_type, storage_target,
               cloned_agent_name, structured_data, mongo_object_id, created_at,
               'advisor' AS document_scope
        FROM advisor_documents
        ORDER BY created_at DESC
        LIMIT 120;
        """
    )
    advisor_rows = cur.fetchall()
    rows = list(admin_rows) + list(advisor_rows)
    rows.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return rows[:160]



def _database_map(cur) -> Dict[str, Any]:
    """Return a compact admin-readable PostgreSQL map: tables, columns, and row counts."""
    cur.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
        ORDER BY table_name;
        """
    )
    table_rows = cur.fetchall()
    tables: List[Dict[str, Any]] = []
    for row in table_rows:
        table_name = row.get("table_name")
        cur.execute(
            """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s
            ORDER BY ordinal_position;
            """,
            (table_name,),
        )
        columns = cur.fetchall()
        # table_name comes from information_schema, so it is safe to quote.
        cur.execute(f'SELECT COUNT(*) AS count FROM "{table_name}";')
        count = cur.fetchone().get("count")
        tables.append({"table_name": table_name, "row_count": count, "columns": columns})
    return {
        "type": "postgres_database_map",
        "database": os.getenv("POSTGRES_DB", "university_db"),
        "tables": tables,
        "admin_note": "This is a read-only schema/data map. It helps the Admin AI understand where to pull information from.",
    }


def _fetch_campus_info(cur, keyword: str) -> Dict[str, Any]:
    """Search optional campus/facility data if the project has it.

    If the table has not been added yet, return a clear missing-data payload instead
    of letting the AI guess.
    """
    cur.execute(
        """
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = 'campus_locations'
        ) AS exists;
        """
    )
    exists = bool(cur.fetchone().get("exists"))
    if not exists:
        return {
            "success": True,
            "data": {
                "type": "missing_campus_info_source",
                "rows": [],
                "message": "No campus_locations table exists yet. Add campus/building/facility data to answer location questions.",
                "needed_table": "campus_locations",
                "suggested_fields": ["name", "category", "building", "floor", "location", "opening_hours", "notes"],
            },
        }

    like = f"%{keyword}%" if keyword else "%"
    cur.execute(
        """
        SELECT name, category, building, floor, location, opening_hours, notes
        FROM campus_locations
        WHERE name ILIKE %s
           OR category ILIKE %s
           OR building ILIKE %s
           OR location ILIKE %s
           OR notes ILIKE %s
        ORDER BY name
        LIMIT 20;
        """,
        (like, like, like, like, like),
    )
    rows = cur.fetchall()
    return {"success": True, "data": {"type": "campus_info", "rows": rows, "keyword": keyword}}


def postgres_university_tool(arguments: Dict[str, Any]) -> Dict[str, Any]:
    query_type = arguments.get("query_type", "programs")
    keyword = (arguments.get("keyword") or "").strip()
    operation = arguments.get("operation") or "search"
    user_role = (arguments.get("_user_role") or "").lower()
    requester_student_id = arguments.get("_requester_student_id")
    requester_advisor_id = arguments.get("_requester_advisor_id")

    conn = None
    try:
        conn = get_connection()
        with conn.cursor() as cur:
            if query_type == "tables":
                cur.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                    ORDER BY table_name;
                    """
                )
                return {"success": True, "data": cur.fetchall()}

            if query_type == "database_map":
                if user_role != "admin":
                    return {"success": False, "error": "Only admin can inspect the database map."}
                return {"success": True, "data": _database_map(cur)}

            if query_type == "campus_info":
                return _fetch_campus_info(cur, keyword)

            if query_type == "programs":
                if keyword:
                    like = f"%{keyword}%"
                    cur.execute(
                        """
                        SELECT program_name, faculty, admission_requirement, tuition_fee, language
                        FROM programs
                        WHERE program_name ILIKE %s
                           OR faculty ILIKE %s
                           OR admission_requirement ILIKE %s
                           OR language ILIKE %s
                        ORDER BY program_name
                        LIMIT 20;
                        """,
                        (like, like, like, like),
                    )
                else:
                    cur.execute(
                        """
                        SELECT program_name, faculty, admission_requirement, tuition_fee, language
                        FROM programs
                        ORDER BY program_name
                        LIMIT 20;
                        """
                    )
                rows = cur.fetchall()
                if not rows:
                    cur.execute(
                        """
                        SELECT program_name, faculty, admission_requirement, tuition_fee, language
                        FROM programs
                        ORDER BY program_name
                        LIMIT 20;
                        """
                    )
                    rows = cur.fetchall()
                return {"success": True, "data": rows}

            if query_type == "all_documents":
                # Admin universal knowledge base: admin/global PDF/Excel files + all advisor subject PDF/Excel files.
                if user_role != "admin":
                    return {"success": False, "error": "Only admin can access all document stores."}
                rows = _fetch_all_documents_for_admin(cur)
                preferred = (arguments.get("preferred_source_type") or "").lower().strip()
                if preferred in {"pdf", "excel"}:
                    rows = [r for r in rows if str(r.get("source_type") or "pdf").lower() == preferred] or rows
                result = _select_ranked(rows, keyword, "list_documents" if operation == "list_documents" else "document_search")
                result["document_scope"] = "admin_and_advisor_documents"
                result["preferred_source_type"] = preferred or None
                return result

            if query_type == "documents":
                # Admin/global PDF knowledge base only.
                if user_role != "admin":
                    return {"success": False, "error": "Only admin can access admin/global document summaries."}
                rows = _fetch_admin_documents(cur)
                preferred = (arguments.get("preferred_source_type") or "").lower().strip()
                if preferred in {"pdf", "excel"}:
                    rows = [r for r in rows if str(r.get("source_type") or "pdf").lower() == preferred] or rows
                return _select_ranked(rows, keyword, operation)

            if query_type == "advisor_documents":
                # Advisor-owned PDF knowledge base. Tool-level filtering is strict:
                # - student: only documents for subjects that student studies with that advisor
                # - advisor: only their own uploaded subject documents
                # - admin: may audit all advisor documents
                rows, error = _fetch_advisor_documents_for_role(cur, user_role, requester_student_id, requester_advisor_id)
                if error:
                    return {"success": False, "error": error}
                preferred = (arguments.get("preferred_source_type") or "").lower().strip()
                if preferred in {"pdf", "excel"}:
                    rows = [r for r in rows if str(r.get("source_type") or "pdf").lower() == preferred] or rows
                result = _select_ranked(rows, keyword, "list_documents" if operation == "list_documents" else "document_search")
                result["document_scope"] = "advisor_subject_documents"
                result["preferred_source_type"] = preferred or None
                return result

            if query_type == "advisor_subjects":
                if user_role == "advisor":
                    cur.execute(
                        """
                        SELECT advisor_id, subject_code, subject_name
                        FROM advisor_subjects
                        WHERE advisor_id = %s
                        ORDER BY subject_name;
                        """,
                        (requester_advisor_id,),
                    )
                elif user_role == "student":
                    cur.execute(
                        """
                        SELECT student_id, advisor_id, subject_code, subject_name
                        FROM student_subjects
                        WHERE student_id = %s
                        ORDER BY subject_name;
                        """,
                        (requester_student_id,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT advisor_id, subject_code, subject_name
                        FROM advisor_subjects
                        ORDER BY advisor_id, subject_name;
                        """
                    )
                return {"success": True, "data": cur.fetchall()}

            if query_type == "query":
                sql = arguments.get("sql", "")
                if user_role != "admin":
                    return {"success": False, "error": "Only admin can run SQL select queries."}
                if not sql.strip().lower().startswith("select"):
                    return {"success": False, "error": "Only SELECT queries are allowed."}
                cur.execute(sql)
                return {"success": True, "data": cur.fetchall()}

            return {"success": False, "error": f"Unknown query_type: {query_type}"}
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        if conn is not None:
            conn.close()

from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from typing import Optional, Tuple, Dict, Any, List
import re
import os
import json
import requests
from io import BytesIO

import pandas as pd
from pymongo import MongoClient

from pypdf import PdfReader
import fitz  # PyMuPDF
from PIL import Image, ImageOps, ImageFilter
import pytesseract

from app.reports.document_pdf_viewer import create_document_table_pdf

from app.models.schemas import ChatRequest, ChatResponse
from app.agent.role_router import route_to_role_agent
from app.agent.database_brain import build_database_brain_plan, repair_plan_if_result_mismatch
from app.agent.learning_memory import learn_from_user_correction, apply_relevant_learning_memory
from app.agent.response_generator import generate_final_answer
from app.agent.ai_client import ai_generate_text
from app.agent.natural_query import normalize_typos, looks_like_self_data_request, looks_like_document_request, document_list_request, friendly_clean_query, has_any, DOCUMENT_WORDS, GRADE_WORDS, PROFILE_WORDS
from app.client.mcp_client import call_mcp_server
from app.reports.pdf_generator import REPORT_DIR, create_pdf_report
from app.auth import router as auth_router
from app.db.postgres import (
    init_postgres_tables,
    get_or_create_session,
    create_chat_session,
    list_chat_sessions,
    save_chat_message,
    get_chat_history,
    delete_chat_session,
    save_admin_document,
    list_admin_documents,
    get_admin_document,
    delete_admin_document,
    advisor_teaches_subject,
    list_advisor_subjects,
    list_student_subjects,
    save_advisor_document,
    list_advisor_documents_for_advisor,
    list_student_accessible_documents,
    get_advisor_document_for_advisor,
    get_student_accessible_document,
    delete_advisor_document_for_advisor,
    list_all_documents_for_admin,
    get_any_document_for_admin,
    delete_any_document_for_admin,
    mark_ai_learning_memory_used,
    list_ai_learning_memories,
    deactivate_ai_learning_memory,
)

app = FastAPI(title="MCP Client Backend")

PDF_VIEW_DIR = "generated_document_views"
os.makedirs(PDF_VIEW_DIR, exist_ok=True)

SUPPORTED_KNOWLEDGE_EXTENSIONS = {".pdf", ".xlsx", ".xls", ".csv"}
ALLOWED_STORAGE_TARGETS = {"postgres", "mongodb", "excel"}
MONGO_URI = os.getenv("MONGO_URI", "mongodb://mongo:27017")
MONGO_DB_NAME = os.getenv("MONGO_DB", "university_mongo")

app.mount("/document-views", StaticFiles(directory=PDF_VIEW_DIR), name="document_views")

os.makedirs(REPORT_DIR, exist_ok=True)
app.mount("/reports", StaticFiles(directory=REPORT_DIR), name="reports")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)


@app.on_event("startup")
def startup_event():
    init_postgres_tables()


@app.get("/")
def root():
    return {"service": "MCP Backend Client", "status": "running"}


@app.get("/health")
def health():
    return {"status": "healthy"}

@app.post("/admin/documents/{document_id}/pdf-view")
def generate_document_pdf_view(document_id: int, user_role: str = "admin"):
    if user_role.lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admin can generate document PDF views.")

    doc = get_admin_document(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    table = doc.get("conclusion_table") or {}

    if isinstance(table, str):
        try:
            table = json.loads(table)
        except Exception:
            table = {}

    rows = table.get("rows") or []
    columns = table.get("columns")

    if not rows:
        rows = [
            {
                "Section": "Summary",
                "Information": doc.get("summary") or "No table data found for this document."
            }
        ]
        columns = ["Section", "Information"]

    result = create_document_table_pdf(
        title=f"Document Table View - {doc.get('filename') or document_id}",
        rows=rows,
        columns=columns,
    )

    public_backend_url = os.getenv("PUBLIC_BACKEND_URL", "http://localhost:8000").rstrip("/")

    return {
        "success": True,
        "pdf_url": f"{public_backend_url}{result['url']}",
        "filename": result["filename"],
    }

@app.get("/ai/status")
def ai_status():
    provider = (os.getenv("AI_PROVIDER") or "gemini").lower()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash") if provider == "gemini" else os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    has_key = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")) if provider == "gemini" else bool(os.getenv("OPENAI_API_KEY"))
    if not has_key:
        return {
            "provider": provider,
            "connected": False,
            "model": model,
            "message": "GEMINI_API_KEY is missing inside the backend container." if provider == "gemini" else "OPENAI_API_KEY is missing inside the backend container.",
        }
    try:
        text = ai_generate_text(
            prompt="Reply with only: ok",
            timeout_env="GEMINI_STATUS_TIMEOUT",
            default_timeout=15,
            temperature=0.0,
            max_output_tokens=10,
        )
        return {
            "provider": provider,
            "connected": bool(text),
            "model": model,
            "reply": text,
        }
    except Exception as e:
        return {
            "provider": provider,
            "connected": False,
            "model": model,
            "error": str(e),
        }


def _message_with_history_context(message: str, history: List[Dict[str, Any]]) -> str:
    """Add lightweight conversational context before planning.

    This helps the planner understand short follow-ups like "really",
    "what about that", "subject upload yet", or typo document questions without
    giving the model permission to bypass database/PDPA rules. The final answer still
    uses only tool data returned after permission filtering.
    """
    raw = message or ""
    low = raw.lower().strip()
    normalized_low = normalize_typos(raw)

    # Strong guard: explicit questions should NOT inherit old chat context.
    # Example bug fixed: after asking for a student profile, "what PDFs are uploaded?"
    # was routed back to the old student because the previous S002 context was appended.
    # If the latest message is clearly about PDFs/documents, keep it raw.
    if has_any(raw, DOCUMENT_WORDS) or document_list_request(raw):
        return raw

    # If the latest message is clearly about student data, keep it raw too.
    # The policy layer must see the exact student ID and decide whether that ID is allowed.
    if re.search(r"\bS\d{3}\b", raw, flags=re.IGNORECASE):
        return raw
    if looks_like_self_data_request(raw) or has_any(raw, GRADE_WORDS) or has_any(raw, PROFILE_WORDS):
        return raw

    recent_user_messages = [
        str(item.get("content", ""))
        for item in history[-14:]
        if str(item.get("role", "")).lower() == "user" and str(item.get("content", "")).strip()
    ]
    recent_assistant_messages = [
        str(item.get("content", ""))
        for item in history[-14:]
        if str(item.get("role", "")).lower() == "assistant" and str(item.get("content", "")).strip()
    ]
    previous_user = recent_user_messages[-1] if recent_user_messages else ""
    previous_assistant = recent_assistant_messages[-1] if recent_assistant_messages else ""
    joined = "\n".join(str(item.get("content", "")) for item in history[-12:])

    # User expands a previous question to all/everyone.
    followup_all_words = ["everyone", "everybody", "all", "everyonew", "everyonw", "ทั้งหมด", "ทุกคน"]
    if previous_user and any(w in low for w in followup_all_words):
        return (
            f"{raw}\n\n"
            f"[Follow-up context: The user is correcting/expanding the previous question. "
            f"Previous user question: {previous_user}. Interpret this new message as asking for all/every student where allowed.]"
        )

    # Very short replies usually depend on the previous turn. Keep both previous user
    # and assistant text so the planner can choose the same data source again.
    vague_followup_words = {
        "really", "seriously", "why", "how", "then", "so", "again", "more", "detail",
        "details", "explain", "this", "that", "it", "beside", "besides", "what about",
        "แล้ว", "จริงหรอ", "จริงดิ", "ทำไม", "อันนี้", "อันนั้น", "ต่อ", "เพิ่ม"
    }
    document_followup_signals = [
        "pdf", "document", "file", "upload", "uploaded", "stored", "table", "summary",
        "subject upload", "subject uploads", "เอกสาร", "ไฟล์", "อัปโหลด", "ตาราง", "สรุป"
    ]
    is_short = len(normalized_low.split()) <= 5
    is_vague = is_short and (normalized_low in vague_followup_words or any(w in normalized_low for w in vague_followup_words))
    asks_upload_status = any(w in normalized_low for w in document_followup_signals) or document_list_request(raw)
    if previous_user and (is_vague or asks_upload_status):
        return (
            f"{raw}\n\n"
            f"[Recent conversation context for routing only:\n"
            f"Previous user: {previous_user[:500]}\n"
            f"Previous assistant: {previous_assistant[:700]}\n"
            f"If the latest message is a follow-up, answer the same topic naturally using fresh allowed database results.]"
        )

    # Follow-ups about recently mentioned student IDs.
    matches = re.findall(r"\bS\d{3}\b", joined, flags=re.IGNORECASE)
    if matches and any(w in low for w in ["his", "her", "that", "above", "gpa", "grade", "grades", "name", "score", "subject", "subjects", "เขา", "คนนี้", "ด้านบน"]):
        return f"{raw}\n\n[Conversation context: the most recently discussed student ID was {matches[-1].upper()}]"

    return raw


def _admin_should_collect_extra_context(message: str, plan: Dict[str, Any]) -> bool:
    """Admin may ask broad university questions that need more than one tool."""
    text = normalize_typos(message)
    broad_words = [
        "everything", "all data", "all information", "all info", "overview", "summary",
        "whole university", "all place", "all places", "university system", "what can you access",
        "database map", "database structure", "schema", "tables", "columns", "what data",
        "ทุกอย่าง", "ทั้งหมด", "ภาพรวม", "ข้อมูลทั้งหมด", "ทั้งระบบ", "ฐานข้อมูล", "โครงสร้าง", "ตาราง"
    ]
    if any(w in text for w in broad_words):
        return True
    # If planner is unsure/out-of-scope but the message says university, let admin inspect safe high-level context.
    if plan.get("tool_name") == "none" and any(w in text for w in ["university", "student", "advisor", "program", "pdf", "document", "มหาวิทยาลัย", "นักศึกษา", "อาจารย์"]):
        return True
    return False


def _admin_context_plan(tool_name: str, arguments: Dict[str, Any], language: str) -> Dict[str, Any]:
    return {
        "selected_agent": "admin_agent",
        "role_prompt_name": "ADMIN_SUPER_AGENT_PROMPT",
        "tool_name": tool_name,
        "arguments": arguments,
        "user_role": "admin",
        "requester_student_id": None,
        "requester_advisor_id": None,
        "language": language,
    }


def _collect_admin_university_context(language: str, include_full_students: bool = False) -> Dict[str, Any]:
    """Collect multiple MCP tool results for broad admin questions.

    This does not bypass policy. Every sub-call still goes through MCP + PDPA guard,
    but admin is allowed to audit all university data stores.
    """
    student_args = {
        "student_id": "ALL",
        "operation": "read_students" if include_full_students else "list_names",
        "requested_fields": [
            "student_id", "name", "program", "gpa", "academic_status", "subject_grades",
            "email", "phone", "national_id", "passport_id", "address", "advisor_note"
        ] if include_full_students else ["student_id", "name"],
    }
    calls = {
        "postgres_database_map": _admin_context_plan("postgres_university_tool", {"query_type": "database_map", "keyword": ""}, language),
        "student_schema": _admin_context_plan("mongodb_student_tool", {"student_id": "ALL", "operation": "schema_overview", "requested_fields": []}, language),
        "advisor_schema": _admin_context_plan("mongodb_advisor_tool", {"advisor_id": "ALL", "operation": "schema_overview"}, language),
        "student_count": _admin_context_plan("mongodb_student_tool", {"student_id": "ALL", "operation": "count", "requested_fields": ["student_id"]}, language),
        "students": _admin_context_plan("mongodb_student_tool", student_args, language),
        "advisors": _admin_context_plan("mongodb_advisor_tool", {"advisor_id": "ALL", "operation": "list_advisors"}, language),
        "programs": _admin_context_plan("postgres_university_tool", {"query_type": "programs", "keyword": ""}, language),
        "advisor_subjects": _admin_context_plan("postgres_university_tool", {"query_type": "advisor_subjects", "keyword": ""}, language),
        "documents": _admin_context_plan("postgres_university_tool", {"query_type": "all_documents", "operation": "list_documents", "keyword": ""}, language),
    }
    bundle: Dict[str, Any] = {"type": "admin_university_context_bundle"}
    for key, subplan in calls.items():
        bundle[key] = call_mcp_server(subplan)
    return bundle


MAX_CHAT_ROWS = 20


def _rows_from_tool_result(tool_result: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract list rows from common MCP result shapes."""
    data = tool_result.get("data") if isinstance(tool_result, dict) else None
    if isinstance(data, dict) and data.get("success") is True and "data" in data:
        data = data.get("data")

    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]

    if isinstance(data, dict):
        for key in ["students", "advisors", "documents", "rows", "data"]:
            value = data.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]

    return []


def _report_title_for_plan(plan: Dict[str, Any]) -> str:
    tool = plan.get("tool_name")
    args = plan.get("arguments") or {}
    if tool == "mongodb_student_tool":
        op = args.get("operation")
        if op == "grade_summary":
            return "Student Grade Summary Report"
        if op == "list_names":
            return "Student Directory Report"
        return "Student Records Report"
    if tool == "mongodb_advisor_tool":
        return "Advisor Records Report"
    if tool == "postgres_university_tool":
        qtype = args.get("query_type") or "University Data"
        return f"{str(qtype).replace('_', ' ').title()} Report"
    return "University Database Report"


def _report_columns_for_plan(plan: Dict[str, Any], rows: List[Dict[str, Any]]) -> List[str]:
    args = plan.get("arguments") or {}
    requested = args.get("requested_fields") or []
    if requested:
        return requested
    tool = plan.get("tool_name")
    if tool == "mongodb_student_tool":
        return ["student_id", "name", "program", "gpa", "academic_status", "email", "phone", "subject_grades"]
    if tool == "mongodb_advisor_tool":
        return ["advisor_id", "name", "department", "email", "phone"]
    return list(rows[0].keys())[:10] if rows else []


def _maybe_create_large_admin_report(request: ChatRequest, plan: Dict[str, Any], tool_result: Dict[str, Any]) -> Dict[str, Any]:
    """For admin large read results, keep chat short and create a PDF report.

    Chat should not print 1,000 database rows. It should show first 20 and link a report.
    """
    if (request.user_role or "").lower() != "admin":
        return tool_result
    if not isinstance(tool_result, dict) or not tool_result.get("success"):
        return tool_result
    if plan.get("tool_name") not in {"mongodb_student_tool", "mongodb_advisor_tool", "postgres_university_tool"}:
        return tool_result

    rows = _rows_from_tool_result(tool_result)
    total = len(rows)
    args = plan.get("arguments") or {}
    try:
        report_threshold = int(args.get("create_report_if_over") or MAX_CHAT_ROWS)
    except Exception:
        report_threshold = MAX_CHAT_ROWS
    try:
        preview_limit = int(args.get("display_limit") or MAX_CHAT_ROWS)
    except Exception:
        preview_limit = MAX_CHAT_ROWS
    preview_limit = max(1, min(preview_limit, MAX_CHAT_ROWS))
    if total <= report_threshold:
        return tool_result

    report = create_pdf_report(
        title=_report_title_for_plan(plan),
        subtitle=f"Generated from admin request: {request.message}",
        rows=rows,
        columns=_report_columns_for_plan(plan, rows),
    )
    public_base_url = os.getenv("PUBLIC_BACKEND_URL", "http://localhost:8000").rstrip("/")
    report["download_url"] = f"{public_base_url}{report['url']}"
    preview = rows[:preview_limit]
    return {
        **tool_result,
        "data": {
            "type": "large_result_with_report",
            "total_records": total,
            "preview_limit": preview_limit,
            "preview_rows": preview,
            "report": report,
            "original_data_type": type(tool_result.get("data")).__name__,
        },
        "large_result_note": f"Only the first {preview_limit} records are included in chat. Full result is in the PDF report.",
    }


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):
    session_id = get_or_create_session(
        request.session_id,
        request.user_role,
        requester_student_id=request.requester_student_id,
        requester_advisor_id=request.requester_advisor_id,
    )

    previous_history = get_chat_history(session_id, limit=20)
    save_chat_message(session_id, "user", request.message)

    planner_message = _message_with_history_context(request.message, previous_history)
    effective_question = request.message
    learning_memory_row = None
    learning_memory_used = False

    # 1) Learn from explicit user corrections before normal routing.
    # Example: previous answer counted students; user says "i mean subject".
    # The system stores that correction and immediately reroutes the previous question.
    correction_plan, correction_question, correction_memory = learn_from_user_correction(
        message=request.message,
        language=request.language,
        user_role=request.user_role,
        requester_student_id=request.requester_student_id,
        requester_advisor_id=request.requester_advisor_id,
        session_id=session_id,
        history=previous_history,
    )

    if correction_plan:
        plan = correction_plan
        effective_question = correction_question or request.message
        learning_memory_row = correction_memory
        learning_memory_used = True
    else:
        # 2) Apply previous correction memories before the normal planner.
        memory_plan, matched_memory = apply_relevant_learning_memory(
            message=request.message,
            language=request.language,
            user_role=request.user_role,
            requester_student_id=request.requester_student_id,
            requester_advisor_id=request.requester_advisor_id,
            history=previous_history,
        )

        if memory_plan:
            plan = memory_plan
            learning_memory_row = matched_memory
            learning_memory_used = True
        else:
            # 3) Database Brain first: when the user's requested data domain is obvious
            # (subjects, documents, programs, advisors), use a high-confidence plan instead
            # of letting the LLM planner accidentally fetch the wrong table/collection.
            brain_plan = build_database_brain_plan(
                message=request.message,
                language=request.language,
                user_role=request.user_role,
                requester_student_id=request.requester_student_id,
                requester_advisor_id=request.requester_advisor_id,
                chat_history=previous_history,
            )
            if brain_plan:
                plan = brain_plan
            else:
                plan = route_to_role_agent(
                    message=planner_message,
                    language=request.language,
                    user_role=request.user_role,
                    requester_student_id=request.requester_student_id,
                    requester_advisor_id=request.requester_advisor_id,
                    chat_history=previous_history,
                )

    if learning_memory_used and learning_memory_row and learning_memory_row.get("id"):
        mark_ai_learning_memory_used(learning_memory_row.get("id"))
        # ดักคอ AI หลอน: ถ้าไม่มี tool_name ให้บังคับยัดเครื่องมือตาม Role ไปเลย
    if not plan.get("tool_name"):
        if request.user_role == "student":
            plan["tool_name"] = "mongodb_student_tool"
        else:
            plan["tool_name"] = "none"
        # --- 👇 เพิ่ม 3 บรรทัดนี้ เพื่อบังคับยัดสิทธิ์ (Role & ID) ให้ถูกต้องเสมอ 👇 ---
    plan["user_role"] = request.user_role
    plan["requester_student_id"] = request.requester_student_id
    plan["requester_advisor_id"] = request.requester_advisor_id
    # --- 👇 เพิ่มส่วนนี้เข้าไป เพื่อดัดนิสัย AI ที่ลืมใส่รหัสนักศึกษา 👇 ---
    if request.user_role == "student":
        if "arguments" not in plan or not isinstance(plan["arguments"], dict):
            plan["arguments"] = {}
        # บังคับยัดว่า "ต้องดึงข้อมูลของ S001 เท่านั้น" ยื่นให้ PDPA ตรวจ
        plan["arguments"]["student_id"] = request.requester_student_id
    # ----------------------------------------------------------------
    
    if plan.get("tool_name") == "none":
        mcp_result = {"success": True, "data": None, "note": "No MCP tool was needed; answer with normal AI chat mode."}
    else:
        mcp_result = call_mcp_server(plan)
        # Self-check layer: if the result domain clearly does not match the user question,
        # repair once and call the correct MCP tool before generating the final answer.
        repaired_plan = repair_plan_if_result_mismatch(
            message=effective_question,
            language=request.language,
            user_role=request.user_role,
            plan=plan,
            tool_result=mcp_result,
            requester_student_id=request.requester_student_id,
            requester_advisor_id=request.requester_advisor_id,
            chat_history=previous_history,
        )
        if repaired_plan:
            plan = repaired_plan
            mcp_result = call_mcp_server(plan)
        mcp_result = _maybe_create_large_admin_report(request, plan, mcp_result)

    if (request.user_role or "").lower() == "admin" and _admin_should_collect_extra_context(effective_question, plan):
        include_full = any(w in normalize_typos(effective_question) for w in ["every single thing", "full data", "all private", "all fields", "everything", "ข้อมูลทั้งหมด"])
        extra_bundle = _collect_admin_university_context(request.language, include_full_students=include_full)
        mcp_result = {
            "success": True,
            "tool_name": "admin_multi_tool_context",
            "data": {
                "primary_result": mcp_result,
                "admin_university_context": extra_bundle,
            },
            "policy_note": "Admin multi-tool context collected through MCP policy guard.",
        }
        plan["tool_name"] = "admin_multi_tool_context"
        plan["role_prompt_name"] = "ADMIN_SUPER_AGENT_PROMPT"
        plan["arguments"] = {"operation": "admin_multi_context", "reason": "Broad admin question needs multiple university data sources."}

    answer = generate_final_answer(
        user_message=effective_question,
        language=request.language,
        user_role=request.user_role,
        plan=plan,
        tool_result=mcp_result,
        chat_history=previous_history,
    )

    save_chat_message(
        session_id,
        "assistant",
        answer,
        metadata={
            "selected_tool": plan.get("tool_name"),
            "tool_arguments": plan.get("arguments", {}),
            "effective_question": effective_question,
            "learning_memory_used": learning_memory_used,
            "learning_memory_id": learning_memory_row.get("id") if isinstance(learning_memory_row, dict) else None,
        },
    )

    history = get_chat_history(session_id, limit=100)
    return ChatResponse(
        success=True,
        ai_response=answer,
        answer=answer,
        session_id=session_id,
        selected_agent=plan.get("selected_agent"),
        selected_tool=plan.get("tool_name"),
        tool_arguments=plan.get("arguments", {}),
        planner_warning=plan.get("planner_warning"),
        mcp_result=mcp_result,
        history=history,
    )


@app.get("/ai/learning/memories")
def ai_learning_memories(
    user_role: str = "admin",
    requester_student_id: Optional[str] = None,
    requester_advisor_id: Optional[str] = None,
    limit: int = 50,
):
    role = (user_role or "admin").lower()
    if role == "student":
        identifier = requester_student_id or "unknown_student"
    elif role == "advisor":
        identifier = requester_advisor_id or "unknown_advisor"
    else:
        identifier = "ADMIN"
    memories = list_ai_learning_memories(role, identifier, limit=min(max(limit, 1), 200))
    return {"success": True, "count": len(memories), "memories": memories}


@app.delete("/ai/learning/memories/{memory_id}")
def delete_ai_learning_memory(
    memory_id: int,
    user_role: str = "admin",
    requester_student_id: Optional[str] = None,
    requester_advisor_id: Optional[str] = None,
):
    role = (user_role or "admin").lower()
    if role == "student":
        identifier = requester_student_id or "unknown_student"
    elif role == "advisor":
        identifier = requester_advisor_id or "unknown_advisor"
    else:
        identifier = "ADMIN"
    deleted = deactivate_ai_learning_memory(memory_id, role, identifier)
    if not deleted:
        raise HTTPException(status_code=404, detail="Learning memory not found for this account.")
    return {"success": True, "deactivated_memory_id": memory_id}


@app.get("/chat/history")
def history(
    session_id: Optional[str] = None,
    user_role: str = "student",
    requester_student_id: Optional[str] = None,
    requester_advisor_id: Optional[str] = None,
):
    sid = get_or_create_session(session_id, user_role, requester_student_id, requester_advisor_id)
    return {"success": True, "session_id": sid, "messages": get_chat_history(sid, limit=120)}


@app.get("/chat/sessions")
def sessions(
    user_role: str = "student",
    requester_student_id: Optional[str] = None,
    requester_advisor_id: Optional[str] = None,
):
    rows = list_chat_sessions(user_role, requester_student_id, requester_advisor_id, limit=40)
    if not rows:
        sid = create_chat_session(user_role, requester_student_id, requester_advisor_id)
        rows = list_chat_sessions(user_role, requester_student_id, requester_advisor_id, limit=40)
        return {"success": True, "active_session_id": sid, "sessions": rows}
    return {"success": True, "active_session_id": rows[0]["session_id"], "sessions": rows}


@app.post("/chat/sessions/new")
def new_session(
    user_role: str = Form("student"),
    requester_student_id: Optional[str] = Form(None),
    requester_advisor_id: Optional[str] = Form(None),
):
    sid = create_chat_session(user_role, requester_student_id, requester_advisor_id)
    return {"success": True, "session_id": sid}


@app.delete("/chat/sessions/{session_id}")
def remove_chat_session(
    session_id: str,
    user_role: str = "student",
    requester_student_id: Optional[str] = None,
    requester_advisor_id: Optional[str] = None,
):
    deleted = delete_chat_session(session_id, user_role, requester_student_id, requester_advisor_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Chat session not found for this account.")
    return {"success": True, "deleted_session_id": session_id}




def _clean_json_text(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    m = re.search(r"\{.*\}", text, re.S)
    return m.group(0) if m else text

def _clean_pdf_text(text: str) -> str:
    text = text or ""
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    # Tesseract sometimes inserts spaces between every Thai character. Collapse those spaces.
    for _ in range(4):
        text = re.sub(r"([\u0E00-\u0E7F])\s+([\u0E00-\u0E7F])", r"\1\2", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _text_quality_score(text: str) -> float:
    if not text or len(text.strip()) < 20:
        return 0.0
    useful = len(re.findall(r"[A-Za-z0-9\u0E00-\u0E7F]", text))
    total = max(len(text), 1)
    words = len(text.split())
    return (useful / total) + min(words / 250, 1.0)


def _extract_with_pypdf(file_bytes: bytes) -> str:
    reader = PdfReader(BytesIO(file_bytes))
    pages: List[str] = []
    for i, page in enumerate(reader.pages, start=1):
        text = _clean_pdf_text(page.extract_text() or "")
        if text:
            pages.append(f"--- Page {i} ---\n{text}")
    return "\n\n".join(pages)


def _extract_with_pymupdf(file_bytes: bytes) -> str:
    doc = fitz.open(stream=file_bytes, filetype="pdf")
    pages: List[str] = []
    for i, page in enumerate(doc, start=1):
        text = _clean_pdf_text(page.get_text("text") or "")
        if text:
            pages.append(f"--- Page {i} ---\n{text}")
    doc.close()
    return "\n\n".join(pages)


def _extract_with_ocr(file_bytes: bytes, max_pages: int = 40) -> str:
    doc = fitz.open(stream=file_bytes, filetype="pdf")
    pages: List[str] = []
    for index, page in enumerate(doc):
        if index >= max_pages:
            pages.append(f"[OCR stopped after {max_pages} pages. Upload a shorter PDF or split the document for full OCR.]")
            break
        # Higher zoom is slower but gives much better OCR for Thai scans.
        matrix = fitz.Matrix(3.2, 3.2)
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        image = Image.open(BytesIO(pix.tobytes("png"))).convert("L")
        image = ImageOps.autocontrast(image)
        image = image.filter(ImageFilter.SHARPEN)
        config = "--oem 1 --psm 6"
        text = pytesseract.image_to_string(image, lang="tha+eng", config=config)
        text = _clean_pdf_text(text)
        if text:
            pages.append(f"--- Page {index + 1} ---\n{text}")
    doc.close()
    return "\n\n".join(pages)


def detect_language(text: str) -> str:
    thai_chars = len(re.findall(r"[\u0E00-\u0E7F]", text or ""))
    latin_chars = len(re.findall(r"[A-Za-z]", text or ""))
    if thai_chars and latin_chars:
        return "thai+english"
    if thai_chars:
        return "thai"
    if latin_chars:
        return "english"
    return "unknown"


def extract_pdf_text(file_bytes: bytes) -> Tuple[str, str, str, float]:
    # Try two embedded-text engines first because they are cleaner than OCR for real text PDFs.
    pypdf_text = _extract_with_pypdf(file_bytes)
    pymupdf_text = _extract_with_pymupdf(file_bytes)
    direct_text = pymupdf_text if _text_quality_score(pymupdf_text) >= _text_quality_score(pypdf_text) else pypdf_text
    direct_score = _text_quality_score(direct_text)

    if direct_score >= 1.05 and len(direct_text.split()) >= 20:
        return direct_text, "embedded_text", detect_language(direct_text), direct_score

    # OCR takes longer but gives better results for scanned PDF.
    ocr_text = _extract_with_ocr(file_bytes)
    ocr_score = _text_quality_score(ocr_text)
    if ocr_score > direct_score:
        return ocr_text, "ocr_tha_eng", detect_language(ocr_text), ocr_score

    return direct_text, "embedded_text_short", detect_language(direct_text), direct_score


def _first_meaningful_lines(text: str, limit: int = 10) -> List[str]:
    lines = []
    for line in (text or "").splitlines():
        clean = _clean_pdf_text(line)
        if len(clean) >= 12 and not clean.startswith("--- Page"):
            lines.append(clean[:500])
        if len(lines) >= limit:
            break
    if not lines:
        clean = _clean_pdf_text(text)
        lines = [clean[i:i + 320] for i in range(0, min(len(clean), 1600), 320) if clean[i:i + 320].strip()]
    return lines[:limit]



def _split_pdf_pages(text: str) -> List[Dict[str, Any]]:
    """Return page-aware text blocks from the extracted PDF text.

    extract_pdf_text already adds markers like --- Page 1 ---. This helper keeps those
    markers so PDF->Excel storage can preserve all readable data instead of only the
    AI summary/conclusion table.
    """
    clean = _clean_pdf_text(text)
    if not clean:
        return []
    pattern = re.compile(r"---\s*Page\s+(\d+)\s*---", re.IGNORECASE)
    matches = list(pattern.finditer(clean))
    pages: List[Dict[str, Any]] = []
    if not matches:
        return [{"page": 1, "text": clean}]
    for idx, match in enumerate(matches):
        page_no = int(match.group(1)) if match.group(1).isdigit() else idx + 1
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(clean)
        page_text = clean[start:end].strip()
        if page_text:
            pages.append({"page": page_no, "text": page_text})
    return pages or [{"page": 1, "text": clean}]


def _paragraph_chunks(page_text: str, max_chars: int = 850) -> List[str]:
    """Split page text into readable spreadsheet-sized chunks without dropping content."""
    raw_parts = [p.strip() for p in re.split(r"\n\s*\n|(?<=[.!?])\s+(?=[A-Z0-9])", page_text or "") if p.strip()]
    if not raw_parts:
        raw_parts = [ln.strip() for ln in (page_text or "").splitlines() if ln.strip()]
    chunks: List[str] = []
    buffer = ""
    for part in raw_parts:
        part = _clean_pdf_text(part)
        if not part:
            continue
        if len(part) > max_chars:
            if buffer:
                chunks.append(buffer.strip())
                buffer = ""
            for i in range(0, len(part), max_chars):
                piece = part[i:i + max_chars].strip()
                if piece:
                    chunks.append(piece)
            continue
        if not buffer:
            buffer = part
        elif len(buffer) + 1 + len(part) <= max_chars:
            buffer = f"{buffer} {part}"
        else:
            chunks.append(buffer.strip())
            buffer = part
    if buffer.strip():
        chunks.append(buffer.strip())
    return chunks


def _pdf_to_excel_structured_data(
    text: str,
    filename: str,
    extraction_method: str,
    detected_language: str,
    max_rows: int = 5000,
) -> Dict[str, Any]:
    """Convert every readable PDF paragraph/chunk into structured rows.

    This is used for the PDF_EXCEL_AGENT and also helps every storage target keep a
    full extraction table. The AI explanation table remains separate; this table is
    the raw searchable data layer.
    """
    clean = _clean_pdf_text(text)
    pages = _split_pdf_pages(clean)
    rows: List[Dict[str, Any]] = []
    page_summaries: List[Dict[str, Any]] = []
    for page in pages:
        page_no = page.get("page") or len(page_summaries) + 1
        chunks = _paragraph_chunks(str(page.get("text") or ""))
        page_summaries.append({
            "page": page_no,
            "chunk_count": len(chunks),
            "word_count": len(str(page.get("text") or "").split()),
            "char_count": len(str(page.get("text") or "")),
        })
        for chunk_index, chunk in enumerate(chunks, start=1):
            if len(rows) >= max_rows:
                break
            words = chunk.split()
            rows.append({
                "No": len(rows) + 1,
                "Page": page_no,
                "Chunk": chunk_index,
                "Extracted text": chunk,
                "Word count": len(words),
                "Character count": len(chunk),
            })
        if len(rows) >= max_rows:
            break
    truncated = sum(ps.get("chunk_count", 0) for ps in page_summaries) > len(rows)
    columns = ["No", "Page", "Chunk", "Extracted text", "Word count", "Character count"]
    return {
        "source_type": "pdf",
        "storage_mode": "pdf_to_excel_full_extraction_table",
        "filename": filename,
        "extraction_method": extraction_method,
        "detected_language": detected_language,
        "total_pages": len(pages),
        "total_rows": len(rows),
        "stored_row_count": len(rows),
        "truncated": truncated,
        "columns": columns,
        "rows": rows,
        "sample_rows": rows[:10],
        "page_summaries": page_summaries,
        "searchable_text": clean,
        "notes": [
            "PDF text is stored twice: AI explanation table for understanding, and full extraction rows for complete lookup/export-style viewing.",
            "If the PDF is scanned and OCR quality is poor, some extracted text may still need manual review.",
        ],
    }


def _attach_full_pdf_table(conclusion_table: Dict[str, Any], structured_data: Dict[str, Any], storage_target: str) -> Dict[str, Any]:
    """Attach full PDF extraction rows while keeping the AI explanation table separate."""
    if not isinstance(conclusion_table, dict):
        conclusion_table = {}
    rows = structured_data.get("rows") or []
    if rows:
        conclusion_table["full_extraction_table"] = {
            "title": "Full PDF extracted data",
            "description": "Every readable PDF paragraph/chunk stored as table rows. This is the complete data layer, not just the AI conclusion.",
            "columns": structured_data.get("columns") or ["No", "Page", "Chunk", "Extracted text", "Word count", "Character count"],
            "rows": rows,
            "total_rows": structured_data.get("total_rows", len(rows)),
            "total_pages": structured_data.get("total_pages"),
            "truncated": structured_data.get("truncated", False),
        }
        conclusion_table["full_text_row_count"] = len(rows)
        conclusion_table["pdf_total_pages"] = structured_data.get("total_pages")
        if storage_target == "excel":
            conclusion_table["status"] = "processed_pdf_to_excel_full_table"
            conclusion_table["clear_conclusion"] = (
                (conclusion_table.get("clear_conclusion") or conclusion_table.get("short_summary") or "The PDF was processed.")
                + f" The PDF_EXCEL_AGENT also stored {len(rows)} full extraction row(s), so the file is not limited to the short summary."
            )
    return conclusion_table



def _ai_pdf_table(text: str, filename: str, detected_language: str, extraction_method: str, quality_score: float) -> Optional[Tuple[str, Dict[str, Any]]]:
    """Use the configured AI provider to turn extracted PDF text into a clear explanation table."""
    clean = _clean_pdf_text(text)
    if not clean:
        return None

    excerpt = clean[:28000]
    prompt = f"""
You are a university document-reading AI agent.
Read this PDF text carefully. It may be Thai, English, or mixed. The user will ask questions later, so store the document in a way that is easy to explain naturally.
The user specifically needs rich stored information, not only a short conclusion. Extract as many useful details as possible from the readable text.
Do NOT return messy OCR fragments. If OCR text is unclear, say which parts are unclear.
Return ONLY valid JSON. No markdown.

JSON schema:
{{
  "short_summary": "2-4 sentence natural summary in the document language if possible",
  "clear_conclusion": "1-3 sentence conclusion: what the reader should understand after reading this document",
  "document_type": "lesson|announcement|policy|admission|grade|finance|assignment|unknown",
  "main_topic": "main topic/title in clean words",
  "important_dates": ["date or empty"],
  "key_points": ["clear point 1", "clear point 2"],
  "detailed_information": ["specific detail, rule, example, number, definition, or fact from the document"],
  "section_notes": ["section/chapter/topic notes when visible"],
  "requirements_or_conditions": ["requirement or empty"],
  "actions_or_next_steps": ["action or empty"],
  "student_takeaways": ["what a student should remember or do"],
  "recommended_questions": ["helpful question the user can ask about this PDF"],
  "explanation_table": [
    {{
      "Section": "Topic / purpose / key point / requirement / action / conclusion",
      "Main point": "short clear point",
      "Detailed information": "include concrete details, rules, dates, examples, numbers, or definitions from the PDF",
      "Simple explanation": "explain this point in easy language",
      "Why it matters": "why this point is useful or important"
    }}
  ],
  "confidence": "high|medium|low",
  "ocr_warning": "empty if readable; otherwise explain the OCR issue"
}}

Rules:
- Make the explanation_table useful for students/advisors/admin, not just copied text.
- Prefer 12-30 useful rows when enough information exists. Do not stop at only a conclusion.
- Include definitions, examples, requirements, dates, formulas, names, amounts, and key facts when present.
- Combine repeated OCR fragments into clear points.
- If the PDF is a lesson, focus on meaning, key concepts, and what to remember.
- If the PDF is an announcement/policy, focus on rule, conditions, dates, and actions.

Filename: {filename}
Detected language: {detected_language}
Extraction method: {extraction_method}
Quality score: {quality_score}

PDF text:
{excerpt}
"""
    try:
        raw = ai_generate_text(
            prompt=prompt,
            json_mode=True,
            timeout_env="GEMINI_DOCUMENT_TIMEOUT",
            default_timeout=240,
            temperature=0.1,
            max_output_tokens=8192,
        )
        if not raw:
            return None
        parsed = json.loads(_clean_json_text(raw))

        rows: List[Dict[str, Any]] = []
        table_rows = parsed.get("explanation_table") or []
        if isinstance(table_rows, list):
            for item in table_rows[:40]:
                if isinstance(item, dict):
                    rows.append({
                        "No": len(rows) + 1,
                        "Section": str(item.get("Section") or item.get("section") or "Key point").strip(),
                        "Main point": str(item.get("Main point") or item.get("main_point") or item.get("point") or "").strip(),
                        "Detailed information": str(item.get("Detailed information") or item.get("detailed_information") or item.get("details") or item.get("detail") or "").strip(),
                        "Simple explanation": str(item.get("Simple explanation") or item.get("simple_explanation") or item.get("explanation") or "").strip(),
                        "Why it matters": str(item.get("Why it matters") or item.get("why_it_matters") or item.get("importance") or "").strip(),
                    })

        def add_rows(section: str, values: Any):
            if isinstance(values, str) and values.strip():
                rows.append({
                    "No": len(rows) + 1,
                    "Section": section,
                    "Main point": values.strip(),
                    "Simple explanation": values.strip(),
                    "Why it matters": "Important for understanding the document.",
                })
            elif isinstance(values, list):
                for item in values:
                    item_text = str(item).strip()
                    if item_text:
                        rows.append({
                            "No": len(rows) + 1,
                            "Section": section,
                            "Main point": item_text,
                            "Simple explanation": item_text,
                            "Why it matters": "Useful detail from the document.",
                        })

        if not rows:
            add_rows("Summary", parsed.get("short_summary"))
            add_rows("Main topic", parsed.get("main_topic"))
            add_rows("Key points", parsed.get("key_points"))
            add_rows("Detailed information", parsed.get("detailed_information"))
            add_rows("Section notes", parsed.get("section_notes"))
            add_rows("Requirements / conditions", parsed.get("requirements_or_conditions"))
            add_rows("Actions / next steps", parsed.get("actions_or_next_steps"))
            add_rows("Student takeaways", parsed.get("student_takeaways"))
            add_rows("Conclusion", parsed.get("clear_conclusion"))
            add_rows("OCR warning", parsed.get("ocr_warning"))

        summary = parsed.get("short_summary") or "The document was processed and stored."
        conclusion = parsed.get("clear_conclusion") or summary
        table = {
            "filename": filename,
            "status": "processed_by_ai",
            "extraction_method": extraction_method,
            "detected_language": detected_language,
            "quality_score": round(quality_score, 3),
            "estimated_word_count": len(clean.split()),
            "columns": ["No", "Section", "Main point", "Detailed information", "Simple explanation", "Why it matters"],
            "rows": rows,
            "short_summary": summary,
            "clear_conclusion": conclusion,
            "document_type": parsed.get("document_type"),
            "main_topic": parsed.get("main_topic"),
            "important_dates": parsed.get("important_dates") or [],
            "key_points": parsed.get("key_points") or [],
            "detailed_information": parsed.get("detailed_information") or [],
            "section_notes": parsed.get("section_notes") or [],
            "requirements_or_conditions": parsed.get("requirements_or_conditions") or [],
            "actions_or_next_steps": parsed.get("actions_or_next_steps") or [],
            "student_takeaways": parsed.get("student_takeaways") or [],
            "recommended_questions": parsed.get("recommended_questions") or [],
            "confidence": parsed.get("confidence", "medium"),
            "ocr_warning": parsed.get("ocr_warning", ""),
        }
        return summary, table
    except Exception:
        return None


def make_document_summary(text: str, filename: str, quality_score: float, extraction_method: str) -> tuple[str, Dict[str, Any]]:
    clean = _clean_pdf_text(text)
    detected = detect_language(clean)
    if not clean:
        summary = "No readable text could be extracted. Try a clearer PDF scan or a text-based PDF."
        table = {
            "filename": filename,
            "status": "no_text",
            "extraction_method": extraction_method,
            "detected_language": detected,
            "quality_score": round(quality_score, 3),
            "columns": ["Section", "Information"],
            "rows": [{"Section": "Status", "Information": summary}],
            "short_summary": summary,
        }
        return summary, table

    # Prefer real AI summary/table when Gemini or the configured AI provider is available.
    ai_table = _ai_pdf_table(clean, filename, detected, extraction_method, quality_score)
    if ai_table:
        return ai_table

    # Safe fallback: do NOT show raw messy OCR as if it were a good summary.
    rows = _first_meaningful_lines(clean, limit=10)
    status = "processed_without_ai"
    if quality_score < 0.65 or len(clean.split()) < 20:
        status = "needs_review"

    if status == "needs_review":
        short_summary = "Text was extracted, but quality may be low. Check GEMINI_API_KEY for a cleaner AI summary or upload a clearer PDF."
        table_rows = [{"Section": "Status", "Information": short_summary}]
        table_rows += [{"Section": "Extracted text preview", "Information": row} for row in rows[:5]]
    else:
        short_summary = rows[0] if rows else clean[:400]
        table_rows = [{"Section": "Extracted information", "Information": row} for row in rows]

    table = {
        "filename": filename,
        "status": status,
        "extraction_method": extraction_method,
        "detected_language": detected,
        "quality_score": round(quality_score, 3),
        "estimated_word_count": len(clean.split()),
        "columns": ["Section", "Information"],
        "rows": table_rows,
        "short_summary": short_summary,
    }
    return short_summary, table




def _normalize_storage_target(storage_target: str) -> str:
    target = (storage_target or "postgres").lower().strip()
    return target if target in ALLOWED_STORAGE_TARGETS else "postgres"


def _file_extension(filename: str) -> str:
    return os.path.splitext(filename or "")[1].lower().strip()


def _source_type_from_filename(filename: str) -> str:
    ext = _file_extension(filename)
    if ext == ".pdf":
        return "pdf"
    if ext in {".xlsx", ".xls", ".csv"}:
        return "excel"
    return "unknown"


def _cloned_agent_name(source_type: str, storage_target: str) -> str:
    source = (source_type or "file").lower()
    target = (storage_target or "postgres").lower()
    if source == "excel":
        return f"EXCEL_{target.upper()}_AGENT"
    if source == "pdf":
        return f"PDF_{target.upper()}_AGENT"
    return f"KNOWLEDGE_{target.upper()}_AGENT"


def _json_safe_value(value: Any) -> Any:
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            return str(value)
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            return str(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _json_safe_record(record: Dict[str, Any]) -> Dict[str, Any]:
    return {str(k): _json_safe_value(v) for k, v in record.items()}


def _dataframe_to_sheet_payload(sheet_name: str, df: pd.DataFrame, max_store_rows: int = 5000) -> Dict[str, Any]:
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [str(c).strip() if str(c).strip() else f"Column {i + 1}" for i, c in enumerate(df.columns)]
    df = df.where(pd.notna(df), None)
    rows = [_json_safe_record(r) for r in df.head(max_store_rows).to_dict(orient="records")]
    sample_rows = rows[:10]

    numeric_summary: Dict[str, Any] = {}
    for col in df.columns:
        numeric = pd.to_numeric(df[col], errors="coerce")
        if numeric.notna().sum() > 0:
            numeric_summary[str(col)] = {
                "count": int(numeric.notna().sum()),
                "min": _json_safe_value(numeric.min()),
                "max": _json_safe_value(numeric.max()),
                "mean": _json_safe_value(round(float(numeric.mean()), 4)),
            }

    return {
        "sheet_name": sheet_name,
        "row_count": int(len(df)),
        "stored_row_count": len(rows),
        "truncated": int(len(df)) > len(rows),
        "column_count": int(len(df.columns)),
        "columns": [str(c) for c in df.columns],
        "sample_rows": sample_rows,
        "rows": rows,
        "numeric_summary": numeric_summary,
    }


def extract_excel_knowledge(file_bytes: bytes, filename: str) -> Tuple[Dict[str, Any], str, str, float]:
    ext = _file_extension(filename)
    sheets: List[Dict[str, Any]] = []
    if ext == ".csv":
        df = pd.read_csv(BytesIO(file_bytes))
        sheets.append(_dataframe_to_sheet_payload("CSV", df))
        method = "csv_pandas"
    else:
        xls = pd.ExcelFile(BytesIO(file_bytes))
        for sheet_name in xls.sheet_names:
            df = pd.read_excel(xls, sheet_name=sheet_name)
            sheets.append(_dataframe_to_sheet_payload(str(sheet_name), df))
        method = "excel_pandas"

    total_rows = sum(s.get("row_count", 0) for s in sheets)
    total_columns = sum(s.get("column_count", 0) for s in sheets)
    searchable_text_parts: List[str] = [f"Filename: {filename}"]
    for sheet in sheets:
        searchable_text_parts.append(
            f"Sheet {sheet['sheet_name']}: {sheet['row_count']} rows, columns: {', '.join(sheet['columns'][:40])}"
        )
        for row in sheet.get("sample_rows", [])[:5]:
            searchable_text_parts.append(json.dumps(row, ensure_ascii=False))

    structured = {
        "source_type": "excel",
        "filename": filename,
        "sheet_count": len(sheets),
        "total_rows": total_rows,
        "total_columns": total_columns,
        "sheets": sheets,
        "searchable_text": "\n".join(searchable_text_parts)[:50000],
    }
    quality = 1.0 if total_rows or total_columns else 0.2
    return structured, method, "structured_table", quality


def _excel_fallback_summary_table(structured: Dict[str, Any], filename: str) -> Tuple[str, Dict[str, Any]]:
    sheets = structured.get("sheets") or []
    rows: List[Dict[str, Any]] = []
    for sheet in sheets:
        columns = sheet.get("columns") or []
        numeric = sheet.get("numeric_summary") or {}
        rows.append({
            "No": len(rows) + 1,
            "Section": f"Sheet: {sheet.get('sheet_name')}",
            "Main point": f"{sheet.get('row_count', 0)} rows and {sheet.get('column_count', 0)} columns",
            "Detailed information": f"Columns: {', '.join(columns[:30])}",
            "Simple explanation": "This sheet has been converted into structured rows so the chat can answer questions from it.",
            "Why it matters": "The AI can search columns, sample rows, and numeric summaries without rereading the file.",
        })
        if numeric:
            rows.append({
                "No": len(rows) + 1,
                "Section": f"Numeric summary: {sheet.get('sheet_name')}",
                "Main point": "Numeric columns detected",
                "Detailed information": json.dumps(numeric, ensure_ascii=False)[:1200],
                "Simple explanation": "The system calculated count, min, max, and average for numeric columns.",
                "Why it matters": "Useful for quick questions like highest, lowest, average, and comparison.",
            })
    summary = f"Excel file “{filename}” was stored with {structured.get('sheet_count', 0)} sheet(s) and {structured.get('total_rows', 0)} total row(s)."
    table = {
        "filename": filename,
        "status": "processed_excel_without_ai",
        "source_type": "excel",
        "document_type": "excel_dataset",
        "main_topic": filename.rsplit('.', 1)[0],
        "short_summary": summary,
        "clear_conclusion": "The file is now searchable as structured spreadsheet data.",
        "columns": ["No", "Section", "Main point", "Detailed information", "Simple explanation", "Why it matters"],
        "rows": rows or [{"No": 1, "Section": "Excel", "Main point": "No rows found", "Detailed information": "", "Simple explanation": "The spreadsheet may be empty.", "Why it matters": "Upload a file with visible rows and columns."}],
        "key_points": [summary],
        "detailed_information": [f"Sheets: {', '.join(str(s.get('sheet_name')) for s in sheets)}"],
        "recommended_questions": ["What columns are in this Excel file?", "Summarize this spreadsheet", "What are the highest and lowest values?"],
        "confidence": "medium",
        "excel_metadata": {"sheet_count": structured.get("sheet_count"), "total_rows": structured.get("total_rows")},
    }
    return summary, table


def make_excel_summary(structured: Dict[str, Any], filename: str, quality_score: float, extraction_method: str) -> Tuple[str, Dict[str, Any]]:
    excerpt = {
        "filename": filename,
        "sheet_count": structured.get("sheet_count"),
        "total_rows": structured.get("total_rows"),
        "sheets": [
            {
                "sheet_name": s.get("sheet_name"),
                "row_count": s.get("row_count"),
                "columns": s.get("columns"),
                "sample_rows": s.get("sample_rows"),
                "numeric_summary": s.get("numeric_summary"),
            }
            for s in (structured.get("sheets") or [])[:8]
        ],
    }
    prompt = f"""
You are an Excel-reading AI agent for a university knowledge base.
The spreadsheet was parsed into sheets, columns, sample rows, and numeric summaries.
Create rich stored information so chat can answer later quickly. Do not only write a conclusion.
Return ONLY valid JSON. No markdown.

JSON schema:
{{
  "short_summary": "2-4 sentence summary",
  "clear_conclusion": "1-3 sentence conclusion",
  "document_type": "excel_dataset|grade_sheet|attendance|finance|program_list|student_list|unknown",
  "main_topic": "clean topic/title",
  "key_points": ["important insight"],
  "detailed_information": ["specific detail from sheets/columns/sample rows/numeric summary"],
  "important_columns": ["column name and why it matters"],
  "data_quality_notes": ["missing/truncated/empty notes"],
  "recommended_questions": ["questions the user can ask"],
  "explanation_table": [
    {{
      "Section": "Sheet / columns / numeric insight / sample rows / next use",
      "Main point": "short clear point",
      "Detailed information": "specific columns, counts, sample values, min/max/mean, or row facts",
      "Simple explanation": "easy explanation",
      "Why it matters": "how this helps chat answer later"
    }}
  ],
  "confidence": "high|medium|low"
}}

Spreadsheet JSON excerpt:
{json.dumps(excerpt, ensure_ascii=False)[:24000]}
""".strip()
    try:
        raw = ai_generate_text(
            prompt=prompt,
            json_mode=True,
            timeout_env="GEMINI_DOCUMENT_TIMEOUT",
            default_timeout=240,
            temperature=0.05,
            max_output_tokens=8192,
        )
        if not raw:
            return _excel_fallback_summary_table(structured, filename)
        parsed = json.loads(_clean_json_text(raw))
        rows: List[Dict[str, Any]] = []
        for item in (parsed.get("explanation_table") or [])[:40]:
            if isinstance(item, dict):
                rows.append({
                    "No": len(rows) + 1,
                    "Section": str(item.get("Section") or item.get("section") or "Excel detail").strip(),
                    "Main point": str(item.get("Main point") or item.get("main_point") or item.get("point") or "").strip(),
                    "Detailed information": str(item.get("Detailed information") or item.get("detailed_information") or item.get("details") or "").strip(),
                    "Simple explanation": str(item.get("Simple explanation") or item.get("simple_explanation") or item.get("explanation") or "").strip(),
                    "Why it matters": str(item.get("Why it matters") or item.get("why_it_matters") or item.get("importance") or "").strip(),
                })
        if not rows:
            _, fallback_table = _excel_fallback_summary_table(structured, filename)
            rows = fallback_table.get("rows", [])
        summary = parsed.get("short_summary") or _excel_fallback_summary_table(structured, filename)[0]
        table = {
            "filename": filename,
            "status": "processed_excel_by_ai",
            "source_type": "excel",
            "extraction_method": extraction_method,
            "detected_language": "structured_table",
            "quality_score": round(quality_score, 3),
            "document_type": parsed.get("document_type") or "excel_dataset",
            "main_topic": parsed.get("main_topic") or filename.rsplit('.', 1)[0],
            "short_summary": summary,
            "clear_conclusion": parsed.get("clear_conclusion") or summary,
            "columns": ["No", "Section", "Main point", "Detailed information", "Simple explanation", "Why it matters"],
            "rows": rows,
            "key_points": parsed.get("key_points") or [],
            "detailed_information": parsed.get("detailed_information") or [],
            "important_columns": parsed.get("important_columns") or [],
            "data_quality_notes": parsed.get("data_quality_notes") or [],
            "recommended_questions": parsed.get("recommended_questions") or [],
            "confidence": parsed.get("confidence") or "medium",
            "excel_metadata": {"sheet_count": structured.get("sheet_count"), "total_rows": structured.get("total_rows")},
        }
        return summary, table
    except Exception:
        return _excel_fallback_summary_table(structured, filename)


def _store_knowledge_to_mongo(payload: Dict[str, Any]) -> Optional[str]:
    try:
        client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
        db = client[MONGO_DB_NAME]
        result = db["knowledge_uploads"].insert_one(payload)
        return str(result.inserted_id)
    except Exception:
        return None


def process_knowledge_file(file_bytes: bytes, filename: str, storage_target: str) -> Dict[str, Any]:
    ext = _file_extension(filename)
    if ext not in SUPPORTED_KNOWLEDGE_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Only PDF, Excel (.xlsx/.xls), or CSV files are supported.")

    storage_target = _normalize_storage_target(storage_target)
    source_type = _source_type_from_filename(filename)
    cloned_agent = _cloned_agent_name(source_type, storage_target)

    if source_type == "pdf":
        text, extraction_method, detected_language, quality_score = extract_pdf_text(file_bytes)
        summary, conclusion_table = make_document_summary(text, filename, quality_score, extraction_method)
        # Important: PDF->Excel must not store only the AI conclusion.
        # Keep the natural AI explanation table AND a full extracted-text table.
        structured_data: Dict[str, Any] = _pdf_to_excel_structured_data(
            text=text,
            filename=filename,
            extraction_method=extraction_method,
            detected_language=detected_language,
        )
        conclusion_table = _attach_full_pdf_table(conclusion_table, structured_data, storage_target)
        conclusion_table["detected_language"] = detected_language
        conclusion_table["source_type"] = "pdf"
    elif source_type == "excel":
        structured_data, extraction_method, detected_language, quality_score = extract_excel_knowledge(file_bytes, filename)
        text = structured_data.get("searchable_text") or ""
        summary, conclusion_table = make_excel_summary(structured_data, filename, quality_score, extraction_method)
        conclusion_table["detected_language"] = detected_language
        conclusion_table["source_type"] = "excel"
    else:
        raise HTTPException(status_code=400, detail="Unsupported file type.")

    conclusion_table["storage_target"] = storage_target
    conclusion_table["cloned_agent_name"] = cloned_agent

    mongo_object_id = None
    if storage_target == "mongodb":
        mongo_payload = {
            "filename": filename,
            "source_type": source_type,
            "storage_target": storage_target,
            "cloned_agent_name": cloned_agent,
            "summary": summary,
            "conclusion_table": conclusion_table,
            "text": text,
            "structured_data": structured_data,
            "extraction_method": extraction_method,
            "detected_language": detected_language,
        }
        mongo_object_id = _store_knowledge_to_mongo(mongo_payload)
        conclusion_table["mongo_object_id"] = mongo_object_id

    return {
        "source_type": source_type,
        "storage_target": storage_target,
        "cloned_agent_name": cloned_agent,
        "summary": summary,
        "conclusion_table": conclusion_table,
        "text": text,
        "text_preview": text[:3000],
        "structured_data": structured_data,
        "extraction_method": extraction_method,
        "detected_language": detected_language,
        "quality_score": quality_score,
        "mongo_object_id": mongo_object_id,
    }

@app.post("/admin/documents/upload")
async def upload_admin_document(
    file: UploadFile = File(...),
    user_role: str = Form("admin"),
    uploaded_by: str = Form("ADMIN"),
    storage_target: str = Form("postgres"),
):
    if user_role.lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admin can upload and store knowledge files.")

    file_bytes = await file.read()
    processed = process_knowledge_file(file_bytes, file.filename, storage_target)

    row = save_admin_document(
        filename=file.filename,
        uploaded_by=uploaded_by,
        summary=processed["summary"],
        conclusion_table=processed["conclusion_table"],
        text_preview=processed["text_preview"],
        full_text=processed["text"],
        extraction_method=processed["extraction_method"],
        detected_language=processed["detected_language"],
        source_type=processed["source_type"],
        storage_target=processed["storage_target"],
        cloned_agent_name=processed["cloned_agent_name"],
        structured_data=processed["structured_data"],
        mongo_object_id=processed["mongo_object_id"],
    )
    return {"success": True, "document": row, "selected_agent_clone": processed["cloned_agent_name"]}


@app.get("/admin/documents")
def get_documents(user_role: str = "admin"):
    if user_role.lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admin can view uploaded document summaries.")
    return {"success": True, "documents": list_admin_documents(limit=50)}


@app.get("/admin/documents/{document_id}")
def get_document_detail(document_id: int, user_role: str = "admin"):
    if user_role.lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admin can view uploaded document details.")
    doc = get_admin_document(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"success": True, "document": doc}


@app.delete("/admin/documents/{document_id}")
def remove_admin_document(document_id: int, user_role: str = "admin"):
    if user_role.lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admin can delete admin/global knowledge files.")
    deleted = delete_admin_document(document_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"success": True, "deleted_document_id": document_id}


@app.get("/admin/all-documents")
def get_all_documents_for_admin(user_role: str = "admin"):
    """Admin knowledge panel: show both admin/global PDF/Excel files and advisor subject PDF/Excel files."""
    if user_role.lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admin can view all document stores.")
    return {"success": True, "documents": list_all_documents_for_admin(limit=100)}


@app.get("/admin/all-documents/{document_scope}/{document_id}")
def get_any_document_detail_for_admin(document_scope: str, document_id: int, user_role: str = "admin"):
    if user_role.lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admin can view all document stores.")
    doc = get_any_document_for_admin(document_scope, document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"success": True, "document": doc}


@app.delete("/admin/all-documents/{document_scope}/{document_id}")
def remove_any_document_for_admin(document_scope: str, document_id: int, user_role: str = "admin"):
    if user_role.lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admin can delete from all document stores.")
    deleted = delete_any_document_for_admin(document_scope, document_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"success": True, "deleted_document_id": document_id, "document_scope": document_scope}


# ---------- Advisor subject PDF/Excel upload/read endpoints ----------

@app.get("/advisor/subjects")
def get_advisor_subjects(
    user_role: str = "advisor",
    requester_advisor_id: Optional[str] = None,
):
    if user_role.lower() != "advisor":
        raise HTTPException(status_code=403, detail="Only advisor can view advisor subject upload choices.")
    if not requester_advisor_id:
        raise HTTPException(status_code=400, detail="Missing requester_advisor_id.")
    return {"success": True, "subjects": list_advisor_subjects(requester_advisor_id)}


@app.get("/student/subjects")
def get_student_subjects(
    user_role: str = "student",
    requester_student_id: Optional[str] = None,
):
    if user_role.lower() != "student":
        raise HTTPException(status_code=403, detail="Only student can view own subject links.")
    if not requester_student_id:
        raise HTTPException(status_code=400, detail="Missing requester_student_id.")
    return {"success": True, "subjects": list_student_subjects(requester_student_id)}


@app.post("/advisor/documents/upload")
async def upload_advisor_document(
    file: UploadFile = File(...),
    user_role: str = Form("advisor"),
    requester_advisor_id: Optional[str] = Form(None),
    subject_code: str = Form(...),
    uploaded_by: str = Form("ADVISOR"),
    storage_target: str = Form("postgres"),
):
    if user_role.lower() != "advisor":
        raise HTTPException(status_code=403, detail="Only advisor can upload advisor subject knowledge files.")
    if not requester_advisor_id:
        raise HTTPException(status_code=400, detail="Missing requester_advisor_id.")
    subject_code = (subject_code or "").strip().upper()
    taught = advisor_teaches_subject(requester_advisor_id, subject_code)
    if not taught:
        raise HTTPException(status_code=403, detail="You can only upload files for subjects you teach.")

    file_bytes = await file.read()
    processed = process_knowledge_file(file_bytes, file.filename, storage_target)
    processed["conclusion_table"]["document_scope"] = "advisor_subject_document"
    processed["conclusion_table"]["advisor_id"] = requester_advisor_id
    processed["conclusion_table"]["subject_code"] = subject_code
    processed["conclusion_table"]["subject_name"] = taught["subject_name"]

    row = save_advisor_document(
        advisor_id=requester_advisor_id,
        subject_code=subject_code,
        subject_name=taught["subject_name"],
        filename=file.filename,
        uploaded_by=uploaded_by or requester_advisor_id,
        summary=processed["summary"],
        conclusion_table=processed["conclusion_table"],
        text_preview=processed["text_preview"],
        full_text=processed["text"],
        extraction_method=processed["extraction_method"],
        detected_language=processed["detected_language"],
        source_type=processed["source_type"],
        storage_target=processed["storage_target"],
        cloned_agent_name=processed["cloned_agent_name"],
        structured_data=processed["structured_data"],
        mongo_object_id=processed["mongo_object_id"],
    )
    return {"success": True, "document": row, "selected_agent_clone": processed["cloned_agent_name"]}


@app.get("/advisor/documents")
def get_advisor_documents(
    user_role: str = "advisor",
    requester_advisor_id: Optional[str] = None,
):
    if user_role.lower() != "advisor":
        raise HTTPException(status_code=403, detail="Only advisor can view own uploaded subject knowledge files.")
    if not requester_advisor_id:
        raise HTTPException(status_code=400, detail="Missing requester_advisor_id.")
    return {"success": True, "documents": list_advisor_documents_for_advisor(requester_advisor_id, limit=50)}


@app.get("/advisor/documents/{document_id}")
def get_advisor_document_detail(
    document_id: int,
    user_role: str = "advisor",
    requester_advisor_id: Optional[str] = None,
):
    if user_role.lower() != "advisor":
        raise HTTPException(status_code=403, detail="Only advisor can view own uploaded subject knowledge file details.")
    if not requester_advisor_id:
        raise HTTPException(status_code=400, detail="Missing requester_advisor_id.")
    doc = get_advisor_document_for_advisor(document_id, requester_advisor_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found or not owned by this advisor.")
    return {"success": True, "document": doc}


@app.delete("/advisor/documents/{document_id}")
def remove_advisor_document(
    document_id: int,
    user_role: str = "advisor",
    requester_advisor_id: Optional[str] = None,
):
    if user_role.lower() != "advisor":
        raise HTTPException(status_code=403, detail="Only advisor can delete advisor subject knowledge files.")
    if not requester_advisor_id:
        raise HTTPException(status_code=400, detail="Missing requester_advisor_id.")
    deleted = delete_advisor_document_for_advisor(document_id, requester_advisor_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found or not owned by this advisor.")
    return {"success": True, "deleted_document_id": document_id}


@app.get("/student/documents")
def get_student_documents(
    user_role: str = "student",
    requester_student_id: Optional[str] = None,
):
    if user_role.lower() != "student":
        raise HTTPException(status_code=403, detail="Only student can view accessible advisor PDF/Excel files.")
    if not requester_student_id:
        raise HTTPException(status_code=400, detail="Missing requester_student_id.")
    return {"success": True, "documents": list_student_accessible_documents(requester_student_id, limit=50)}


@app.get("/student/documents/{document_id}")
def get_student_document_detail(
    document_id: int,
    user_role: str = "student",
    requester_student_id: Optional[str] = None,
):
    if user_role.lower() != "student":
        raise HTTPException(status_code=403, detail="Only student can view accessible advisor PDF details.")
    if not requester_student_id:
        raise HTTPException(status_code=400, detail="Missing requester_student_id.")
    doc = get_student_accessible_document(document_id, requester_student_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found or not accessible for this student's enrolled subjects.")
    return {"success": True, "document": doc}

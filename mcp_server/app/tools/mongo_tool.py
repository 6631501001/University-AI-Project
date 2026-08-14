from typing import Dict, Any, List, Optional
import os
from pymongo import MongoClient

MONGO_URI = os.getenv("MONGO_URI", "mongodb://mongo:27017")
MONGO_DB = os.getenv("MONGO_DB", "university_mongo")


def get_db():
    client = MongoClient(MONGO_URI)
    return client[MONGO_DB]


ALLOWED_STUDENT_QUERY_FIELDS = {
    "student_id", "name", "program", "gpa", "academic_status",
    "subject_grades.subject", "subject_grades.grade", "subject_grades.advisor_id",
}
ALLOWED_QUERY_OPS = {"$lt", "$lte", "$gt", "$gte", "$eq", "$ne", "$regex", "$options", "$in"}
ALLOWED_STUDENT_SORT_FIELDS = {"student_id", "name", "program", "gpa", "academic_status"}


def _safe_student_query_filter(raw_filter: Dict[str, Any]) -> Dict[str, Any]:
    """Validate LLM-created Mongo filters before database execution."""
    if not isinstance(raw_filter, dict):
        return {}
    clean: Dict[str, Any] = {}
    for field, value in raw_filter.items():
        if field not in ALLOWED_STUDENT_QUERY_FIELDS:
            continue
        if isinstance(value, dict):
            op_clean: Dict[str, Any] = {}
            for op, op_value in value.items():
                if op not in ALLOWED_QUERY_OPS:
                    continue
                if field == "gpa" and op != "$options":
                    try:
                        if op == "$in" and isinstance(op_value, list):
                            op_clean[op] = [float(x) for x in op_value]
                        else:
                            op_clean[op] = float(op_value)
                    except Exception:
                        continue
                else:
                    op_clean[op] = op_value
            if op_clean:
                # Regex must always be case-insensitive only; never allow arbitrary regex options.
                if "$regex" in op_clean:
                    op_clean["$options"] = "i"
                clean[field] = op_clean
        else:
            if field == "gpa":
                try:
                    clean[field] = float(value)
                except Exception:
                    continue
            else:
                clean[field] = value
    return clean


def _safe_sort(raw_sort: Any) -> list[tuple[str, int]]:
    if not isinstance(raw_sort, list):
        return [("student_id", 1)]
    clean: list[tuple[str, int]] = []
    for item in raw_sort:
        if not isinstance(item, dict):
            continue
        field = str(item.get("field") or "").strip()
        direction = str(item.get("direction") or "asc").lower()
        if field in ALLOWED_STUDENT_SORT_FIELDS:
            clean.append((field, -1 if direction == "desc" else 1))
    return clean or [("student_id", 1)]


def _safe_limit(value: Any, default: int = 200) -> int:
    try:
        n = int(value)
    except Exception:
        n = default
    return max(1, min(n, 5000))


def project_student(student: Dict[str, Any], requested_fields: List[str]) -> Dict[str, Any]:
    student = dict(student or {})
    student.pop("_id", None)
    if not requested_fields:
        return student
    return {field: student.get(field) for field in requested_fields if field in student}


def filter_advisor_subject_grades(student: Dict[str, Any], advisor_id: str) -> Dict[str, Any]:
    subject_grades = student.get("subject_grades", []) or []
    taught_grades = [item for item in subject_grades if item.get("advisor_id") == advisor_id]

    if not taught_grades:
        return {
            "student_id": student.get("student_id"),
            "name": student.get("name"),
            "message": "This advisor does not teach this student, so no grade data is available.",
        }

    return {
        "student_id": student.get("student_id"),
        "name": student.get("name"),
        "program": student.get("program"),
        "academic_status": student.get("academic_status"),
        "subject_grades": taught_grades,
    }


def _grade_summary_for_students(students: List[Dict[str, Any]], grade_target: Optional[str] = None) -> Dict[str, Any]:
    target = (grade_target or "").upper().strip() or None
    rows = []
    total_exact = 0
    total_all_grades = 0
    grade_distribution: Dict[str, int] = {}

    for student in students:
        grades = student.get("subject_grades", []) or []
        exact_count = 0
        grade_items = []
        for item in grades:
            if not isinstance(item, dict):
                continue
            grade = str(item.get("grade", "")).upper().strip()
            subject = item.get("subject")
            if grade:
                grade_distribution[grade] = grade_distribution.get(grade, 0) + 1
                total_all_grades += 1
            if target and grade == target:
                exact_count += 1
                total_exact += 1
            grade_items.append({"subject": subject, "grade": grade, "advisor_id": item.get("advisor_id")})

        row = {
            "student_id": student.get("student_id"),
            "name": student.get("name"),
            "program": student.get("program"),
            "grade_count": exact_count if target else len(grades),
            "grades": grade_items,
        }
        if target:
            row["grade_target"] = target
        rows.append(row)

    return {
        "type": "grade_summary",
        "grade_target": target,
        "total_matching_grades": total_exact if target else None,
        "total_grade_records": total_all_grades,
        "grade_distribution": grade_distribution,
        "students": rows,
    }



def _schema_overview(collection, sample_limit: int = 5) -> Dict[str, Any]:
    total = collection.count_documents({})
    samples = list(collection.find({}, {"_id": 0}).limit(sample_limit))
    fields: Dict[str, Dict[str, Any]] = {}
    for row in samples:
        for key, value in row.items():
            info = fields.setdefault(key, {"type_examples": set(), "example": None})
            info["type_examples"].add(type(value).__name__)
            if info["example"] is None:
                if isinstance(value, list):
                    info["example"] = f"list[{len(value)} items]"
                elif isinstance(value, dict):
                    info["example"] = "object"
                else:
                    info["example"] = value
    clean_fields = []
    for key, info in sorted(fields.items()):
        clean_fields.append({
            "field": key,
            "types": sorted(info["type_examples"]),
            "example": info["example"],
        })
    return {"type": "mongo_schema_overview", "collection": collection.name, "count": total, "fields": clean_fields}



def _subject_summary_for_students(students: List[Dict[str, Any]], scope: str = "all") -> Dict[str, Any]:
    """Summarize subjects/courses from student subject_grades.

    This answers questions like "how many subjects are there in this university"
    without confusing subjects with students.
    """
    subject_map: Dict[str, Dict[str, Any]] = {}
    total_grade_records = 0
    programs: Dict[str, int] = {}

    for student in students:
        program = student.get("program")
        if program:
            programs[program] = programs.get(program, 0) + 1
        for grade_item in student.get("subject_grades", []) or []:
            if not isinstance(grade_item, dict):
                continue
            subject = str(grade_item.get("subject") or "").strip()
            if not subject:
                continue
            total_grade_records += 1
            row = subject_map.setdefault(subject, {
                "subject": subject,
                "student_ids": set(),
                "advisors": set(),
                "grade_distribution": {},
                "grade_record_count": 0,
            })
            sid = student.get("student_id")
            advisor = grade_item.get("advisor_id")
            grade = str(grade_item.get("grade") or "").strip().upper()
            if sid:
                row["student_ids"].add(sid)
            if advisor:
                row["advisors"].add(advisor)
            if grade:
                row["grade_distribution"][grade] = row["grade_distribution"].get(grade, 0) + 1
            row["grade_record_count"] += 1

    subjects: List[Dict[str, Any]] = []
    for subject, row in sorted(subject_map.items(), key=lambda kv: kv[0].lower()):
        subjects.append({
            "subject": subject,
            "student_count": len(row["student_ids"]),
            "grade_record_count": row["grade_record_count"],
            "advisors": sorted(row["advisors"]),
            "grade_distribution": dict(sorted(row["grade_distribution"].items())),
        })

    top_subjects = sorted(subjects, key=lambda r: (-int(r.get("student_count") or 0), str(r.get("subject") or "")))[:20]
    return {
        "type": "subject_summary",
        "scope": scope,
        "unique_subject_count": len(subjects),
        "total_subject_grade_records": total_grade_records,
        "student_count_in_scope": len(students),
        "program_distribution": dict(sorted(programs.items())),
        "subjects": subjects,
        "top_subjects": top_subjects,
        "explanation": "unique_subject_count counts unique subject names found in subject_grades; total_subject_grade_records counts each student-subject grade record.",
    }


def mongodb_student_tool(arguments: Dict[str, Any]) -> Any:
    db = get_db()
    collection = db["students"]

    student_id = arguments.get("student_id", "S001")
    requested_fields = arguments.get("requested_fields", [])
    operation = arguments.get("operation") or "read_students"
    user_role = arguments.get("_user_role")
    requester_advisor_id = arguments.get("_requester_advisor_id")
    grade_target = arguments.get("grade_target")
    query_filter = _safe_student_query_filter(arguments.get("query_filter", {}))
    requested_student_ids = []
    for sid in arguments.get("requested_student_ids", []) or []:
        sid = str(sid).upper().strip()
        if sid and sid not in requested_student_ids:
            requested_student_ids.append(sid)
    sort_spec = _safe_sort(arguments.get("sort", []))
    limit = _safe_limit(arguments.get("limit"), default=5000 if student_id == "ALL" else 1)

    if operation == "schema_overview":
        return _schema_overview(collection)

    if operation == "subject_summary":
        mongo_query = dict(query_filter)
        if student_id != "ALL":
            mongo_query["student_id"] = student_id
        cursor = collection.find(mongo_query, {"_id": 0, "student_id": 1, "name": 1, "program": 1, "subject_grades": 1}).sort("student_id", 1)
        students = list(cursor.limit(limit))
        scope = "all_students"
        if user_role == "advisor":
            filtered_students = []
            for student in students:
                filtered_grades = [g for g in student.get("subject_grades", []) or [] if isinstance(g, dict) and g.get("advisor_id") == requester_advisor_id]
                if filtered_grades:
                    copy = dict(student)
                    copy["subject_grades"] = filtered_grades
                    filtered_students.append(copy)
            students = filtered_students
            scope = f"advisor_{requester_advisor_id}"
        elif user_role == "student":
            scope = f"student_{arguments.get('_requester_student_id') or student_id}"
        return _subject_summary_for_students(students, scope=scope)

    if operation == "count":
        mongo_query = dict(query_filter)
        if student_id != "ALL":
            mongo_query["student_id"] = student_id
        return {"type": "student_count", "count": collection.count_documents(mongo_query), "query_filter": mongo_query}

    if operation == "list_names":
        projection = {"_id": 0, "student_id": 1, "name": 1}
        mongo_query = dict(query_filter)
        if student_id != "ALL":
            mongo_query["student_id"] = student_id
        cursor = collection.find(mongo_query, projection)
        for field, direction in sort_spec:
            cursor = cursor.sort(field, direction)
            break
        students = list(cursor.limit(limit))
        if user_role == "advisor":
            # Advisor can see names only for students they teach at least one subject.
            all_students = list(collection.find({}, {"_id": 0, "student_id": 1, "name": 1, "subject_grades": 1}).sort("student_id", 1))
            students = []
            for s in all_students:
                if any(g.get("advisor_id") == requester_advisor_id for g in s.get("subject_grades", [])):
                    students.append({"student_id": s.get("student_id"), "name": s.get("name")})
        return {"type": "student_names", "students": students}

    if operation == "grade_summary":
        mongo_query = dict(query_filter)
        if student_id != "ALL":
            mongo_query["student_id"] = student_id
        cursor = collection.find(mongo_query, {"_id": 0})
        for field, direction in sort_spec:
            cursor = cursor.sort(field, direction)
            break
        students = list(cursor.limit(limit))
        if user_role == "advisor":
            advisor_filtered = []
            for student in students:
                result = filter_advisor_subject_grades(student, requester_advisor_id)
                if "subject_grades" in result:
                    advisor_filtered.append(result)
            students = advisor_filtered
        return _grade_summary_for_students(students, grade_target)

    if student_id == "ALL":
        cursor = collection.find(query_filter or {}, {"_id": 0})
        # Apply sort safely. For ranking questions this prevents pulling unsorted data.
        for field, direction in sort_spec:
            cursor = cursor.sort(field, direction)
            break
        students = list(cursor.limit(limit))

        # For explicit multi-ID questions, keep the answer complete: if one requested
        # ID does not exist, return a small placeholder instead of silently ignoring it.
        found_ids = {str(s.get("student_id", "")).upper() for s in students}
        missing_rows = [
            {"student_id": sid, "name": None, "message": f"No student found with ID {sid}"}
            for sid in requested_student_ids
            if sid not in found_ids
        ]

        if user_role == "advisor":
            filtered = []
            for student in students:
                result = filter_advisor_subject_grades(student, requester_advisor_id)
                # For broad advisor lists, hide students the advisor does not teach.
                # For explicit Sxxx questions, keep a safe message so the advisor knows
                # why that ID has no visible grade data.
                if "subject_grades" in result or requested_student_ids:
                    filtered.append(result)
            filtered.extend(missing_rows)
            return filtered

        rows = [project_student(student, requested_fields) for student in students]
        rows.extend(missing_rows)

        if requested_student_ids:
            order = {sid: i for i, sid in enumerate(requested_student_ids)}
            rows.sort(key=lambda r: order.get(str(r.get("student_id", "")).upper(), 999999))
        return rows

    student = collection.find_one({"student_id": student_id}, {"_id": 0})
    if not student:
        return {"message": f"No student found with ID {student_id}"}

    if user_role == "advisor":
        return filter_advisor_subject_grades(student, requester_advisor_id)

    return project_student(student, requested_fields)


def mongodb_advisor_tool(arguments: Dict[str, Any]) -> Any:
    db = get_db()
    advisor_id = arguments.get("advisor_id", "A001")
    requester_advisor_id = arguments.get("_requester_advisor_id")
    user_role = arguments.get("_user_role")
    operation = arguments.get("operation") or "read_advisors"

    if operation == "schema_overview" and user_role == "admin":
        return _schema_overview(db["advisors"])

    if user_role == "advisor" and requester_advisor_id:
        advisor_id = requester_advisor_id

    if user_role == "admin" and (operation == "list_advisors" or advisor_id == "ALL"):
        advisors = list(db["advisors"].find({}, {"_id": 0}).sort("advisor_id", 1))
        return {"type": "advisor_list", "advisors": advisors}

    advisor = db["advisors"].find_one({"advisor_id": advisor_id}, {"_id": 0})
    if not advisor:
        return {"message": f"No advisor found with ID {advisor_id}"}
    return advisor


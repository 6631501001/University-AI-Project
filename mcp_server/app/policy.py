from typing import Dict, Any, List

SENSITIVE_FIELDS = {"email", "phone", "national_id", "passport_id", "address"}

STUDENT_SELF_FIELDS = {
    "student_id", "name", "program", "gpa", "academic_status", "subject_grades", "email"
}

ADVISOR_STUDENT_FIELDS = {
    "student_id", "name", "program", "academic_status", "subject_grades"
}

ADMIN_FIELDS = {
    "student_id", "name", "program", "gpa", "academic_status", "subject_grades",
    "email", "phone", "national_id", "passport_id", "address", "advisor_note"
}


def check_pdpa_policy(
    tool_name: str,
    arguments: Dict[str, Any],
    user_role: str,
    requester_student_id: str | None = None,
    requester_advisor_id: str | None = None,
) -> Dict[str, Any]:
    user_role = (user_role or "").lower()

    if user_role == "admin":
        return {"allowed": True, "reason": "Admin access allowed."}

    if tool_name == "mongodb_student_tool":
        requested_student_id = arguments.get("student_id")

        if user_role == "student":
            if not requester_student_id:
                return {"allowed": False, "reason": "Student role requires logged-in student ID."}
            if requested_student_id != requester_student_id:
                return {"allowed": False, "reason": "Students can only access their own information."}
            return {"allowed": True, "reason": "Student can access own record only."}

        if user_role == "advisor":
            if not requester_advisor_id:
                return {"allowed": False, "reason": "Advisor role requires logged-in advisor ID."}
            return {"allowed": True, "reason": "Advisor can access only students and subject grades they teach."}

        return {"allowed": False, "reason": "Unknown role. Access denied."}

    if tool_name == "mongodb_advisor_tool":
        if user_role == "admin":
            return {"allowed": True, "reason": "Admin can access advisor data."}
        if user_role != "advisor":
            return {"allowed": False, "reason": "Only advisors or admin can access advisor profile data."}
        return {"allowed": True, "reason": "Advisor can access own advisor profile."}

    if tool_name == "postgres_university_tool":
        query_type = arguments.get("query_type")

        if query_type in {"documents", "all_documents", "query"} and user_role != "admin":
            return {"allowed": False, "reason": "Only admin can access admin/global/all document summaries or SQL query tools."}

        if query_type == "advisor_documents":
            if user_role == "student" and not requester_student_id:
                return {"allowed": False, "reason": "Student advisor-document access requires logged-in student ID."}
            if user_role == "advisor" and not requester_advisor_id:
                return {"allowed": False, "reason": "Advisor document access requires logged-in advisor ID."}
            return {"allowed": True, "reason": "Advisor documents are filtered by role, subject, advisor, and enrollment."}

        if query_type == "advisor_subjects":
            if user_role == "student" and not requester_student_id:
                return {"allowed": False, "reason": "Student subject access requires logged-in student ID."}
            if user_role == "advisor" and not requester_advisor_id:
                return {"allowed": False, "reason": "Advisor subject access requires logged-in advisor ID."}
            return {"allowed": True, "reason": "Subject lists are filtered by role."}

        return {"allowed": True, "reason": "Program information is public; protected data is filtered by policy and tools."}

    return {"allowed": True, "reason": "Tool access allowed."}


def minimize_requested_fields(
    tool_name: str,
    arguments: Dict[str, Any],
    user_role: str,
    requester_student_id: str | None = None,
    requester_advisor_id: str | None = None,
) -> Dict[str, Any]:
    user_role = (user_role or "").lower()

    if tool_name != "mongodb_student_tool":
        return arguments

    requested_fields: List[str] = arguments.get("requested_fields", [])

    if user_role == "student":
        arguments["student_id"] = requester_student_id
        if not requested_fields:
            arguments["requested_fields"] = list(STUDENT_SELF_FIELDS)
        else:
            arguments["requested_fields"] = [field for field in requested_fields if field in STUDENT_SELF_FIELDS]
        return arguments

    if user_role == "advisor":
        arguments["requested_fields"] = list(ADVISOR_STUDENT_FIELDS)
        return arguments

    if user_role == "admin":
        if not requested_fields:
            arguments["requested_fields"] = list(ADMIN_FIELDS)
        return arguments

    return arguments


def mask_value(value):
    if value is None:
        return None
    value = str(value)
    if "@" in value:
        name, domain = value.split("@", 1)
        return name[:2] + "***@" + domain
    if len(value) <= 4:
        return "***"
    return value[:2] + "***" + value[-2:]


def mask_sensitive_data(data: Any, user_role: str) -> Any:
    # Admin sees all. Student sees their own record because policy enforces own ID.
    if user_role in {"admin", "student"}:
        return data

    if isinstance(data, dict):
        return {
            key: mask_value(value) if key in SENSITIVE_FIELDS else mask_sensitive_data(value, user_role)
            for key, value in data.items()
        }

    if isinstance(data, list):
        return [mask_sensitive_data(item, user_role) for item in data]

    return data

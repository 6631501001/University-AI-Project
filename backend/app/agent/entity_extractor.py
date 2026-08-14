import re
from typing import Dict, Any, List


def extract_entities(message: str) -> Dict[str, Any]:
    text = message or ""

    student_ids = re.findall(r"\bS\d{3,6}\b", text, flags=re.I)
    advisor_ids = re.findall(r"\bA\d{3,6}\b", text, flags=re.I)

    return {
        "student_ids": [sid.upper() for sid in student_ids],
        "advisor_ids": [aid.upper() for aid in advisor_ids],
        "has_student_id": bool(student_ids),
        "has_advisor_id": bool(advisor_ids),
    }


def wants_profile_or_info(message: str) -> bool:
    text = (message or "").lower()

    keywords = [
        "profile",
        "information",
        "info",
        "detail",
        "details",
        "record",
        "data",
        "full",
        "about",
        "ข้อมูล",
        "ประวัติ",
        "รายละเอียด",
    ]

    return any(k in text for k in keywords)
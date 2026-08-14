from fastapi import APIRouter, HTTPException
from pymongo import MongoClient
import os
from app.db.postgres import get_or_create_session

router = APIRouter()

MONGO_URI = os.getenv("MONGO_URI", "mongodb://mongo:27017")
MONGO_DB = os.getenv("MONGO_DB", "university_mongo")

mongo_client = MongoClient(MONGO_URI)
mongo_db = mongo_client[MONGO_DB]


@router.post("/login")
def login(payload: dict):
    role = (payload.get("role") or "").lower()
    user_id = payload.get("user_id")
    password = payload.get("password")

    if role == "student":
        student = mongo_db.students.find_one({"student_id": user_id}, {"_id": 0})
        if not student:
            raise HTTPException(status_code=401, detail="Student not found")
        if str(student.get("national_id")) != str(password):
            raise HTTPException(status_code=401, detail="Incorrect password")
        session_id = get_or_create_session(None, "student", requester_student_id=student["student_id"])
        return {
            "success": True,
            "role": "student",
            "student_id": student["student_id"],
            "name": student["name"],
            "session_id": session_id,
        }

    if role == "advisor":
        advisor = mongo_db.advisors.find_one({"advisor_id": user_id}, {"_id": 0})
        if not advisor:
            raise HTTPException(status_code=401, detail="Advisor not found")
        if str(advisor.get("phone")) != str(password):
            raise HTTPException(status_code=401, detail="Incorrect password")
        session_id = get_or_create_session(None, "advisor", requester_advisor_id=advisor["advisor_id"])
        return {
            "success": True,
            "role": "advisor",
            "advisor_id": advisor["advisor_id"],
            "name": advisor["name"],
            "session_id": session_id,
        }

    if role == "admin":
        if user_id == "ADMIN" and password == "admin123":
            session_id = get_or_create_session(None, "admin")
            return {"success": True, "role": "admin", "name": "Administrator", "session_id": session_id}
        raise HTTPException(status_code=401, detail="Invalid admin credentials")

    raise HTTPException(status_code=400, detail="Invalid role")

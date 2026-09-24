from typing import Optional, Dict, Any, List
from app.agent.student_agent import plan_as_student_agent
from app.agent.advisor_agent import plan_as_advisor_agent
from app.agent.admin_agent import plan_as_admin_agent

# สมมติว่าเรามีฟังก์ชัน classify_intent ที่ส่งข้อความไปให้ AI หรือ Rule-based เช็ก
# และบังคับให้มัน Return ค่ากลับมาเป็นคำภาษาอังกฤษสั้นๆ เช่น "UPDATE_GRADE", "VIEW_GRADE"
from app.agent.intent_classifier import classify_intent 

def route_to_role_agent(
    message: str,
    language: str,
    user_role: str,
    requester_student_id: Optional[str] = None,
    requester_advisor_id: Optional[str] = None,
    chat_history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    
    role = (user_role or "student").lower()
    
    # ---------------------------------------------------------
    # ด่านคัดกรอง (Guardrails) - AI คิดและจำแนกเป็นภาษาอังกฤษ
    # ---------------------------------------------------------
    intent_decision = classify_intent(message, role, language, chat_history)
    intent = (intent_decision.get("intent") or "").upper()

    # กฎข้อที่ 1: นักศึกษาห้ามแก้เกรดเด็ดขาด
    if role == "student" and intent == "UPDATE_GRADE":
        # ค่อยมาแปลตอนส่งข้อความกลับหาผู้ใช้
        if language.lower() == "th":
            reject_msg = "ขออภัยครับ นักศึกษาไม่สามารถแก้ไขเกรดได้ หากมีข้อสงสัยเรื่องคะแนน กรุณาติดต่ออาจารย์ประจำวิชาครับ"
        else:
            reject_msg = "I cannot change your grades directly. If you have concerns about your grades, please contact your academic advisor."
            
        return {
            "status": "rejected",
            "response": reject_msg
        }

    # กฎข้อที่ 2: ถ้าเป็นคำสั่งที่ไม่สมบูรณ์ (เช่น "ช่วยแก้คะแนนให้หน่อย" แต่ไม่บอกว่าวิชาอะไร)
    if intent == "MISSING_INFORMATION":
        if language.lower() == "th":
            return {"status": "clarify", "response": "กรุณาระบุรหัสวิชา และ รหัสนักศึกษา ที่ต้องการแก้ไขคะแนนด้วยครับ"}
        else:
            return {"status": "clarify", "response": "Please specify the subject code and student ID you wish to update."}
    # ---------------------------------------------------------

    # ถ้าผ่านด่านทั้งหมดมาได้ แปลว่าสิทธิ์ถูกต้อง และข้อมูลพร้อมให้ AI ทำงานต่อ
    if role == "student":
        return plan_as_student_agent(message, language, requester_student_id, chat_history)

    if role == "advisor":
        return plan_as_advisor_agent(message, language, requester_advisor_id, chat_history)

    if role == "admin":
        return plan_as_admin_agent(message, language, chat_history)

    return plan_as_student_agent(message, language, requester_student_id, chat_history)
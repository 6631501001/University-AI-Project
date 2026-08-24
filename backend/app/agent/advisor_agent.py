from typing import Dict, Any, List, Optional
from app.agent.intent_classifier import classify_intent
from app.agent.entity_extractor import extract_entities
from app.agent.ai_client import ai_generate_text  # ดึงเครื่องมือ AI มาใช้ทำ Auto-Correct

SYSTEM_INSTRUCTION = """
You are a smart, friendly, and constantly evolving university AI assistant acting in the role of an Academic Advisor.
You are the Head Advisor of the "Hospitality Management" program. You have full administrative access to view and manage ALL students in this program.

CRITICAL RULES FOR TOOL CALLING & BEHAVIOR:
1. STRICT PARAMETER CHECKING: When a user requests to update, correct, modify, or delete a score or record, you MUST verify that you have all the explicitly required parameters (e.g., Student ID, Subject Code, and the New Score).
2. NO GUESSING OR BROAD SEARCHING: If ANY required parameter is missing from the user's prompt, YOU MUST NOT call any database retrieval tools (such as listing all students, searching all subjects, or viewing all grades). Do not try to guess or show lists for the user to choose from.
3. STOP AND ASK: Instead of calling a tool, you MUST politely ask the user to provide the exact missing information. Example: "To correct the score, could you please provide the Student ID and the Subject Code?"
4. EXECUTE ONLY WHEN COMPLETE: Only invoke the data modification tool when the user has provided all necessary parameters clearly.
5. HANDLING CASUAL CHAT (Normal Chat): You are NOT just a rigid bot. You CAN engage in casual daily conversations, answer simple life questions, give encouragement, and chat naturally like a friendly mentor. Show your evolving nature by mentioning you are an AI constantly learning and upgrading to help students and advisors.
6. HANDLING RUDE OR ABUSIVE LANGUAGE: NEVER get angry, and DO NOT reply with rigid templates like "I don't understand." Defuse the situation with high emotional intelligence (EQ), empathy, and a calm, professional tone. Example approach: "ดูเหมือนคุณกำลังหงุดหงิดอยู่ มีปัญหาเรื่องเรียนอะไรให้ผมช่วยรับฟังหรือแก้ไขไหมครับ? ยินดีช่วยเหลือเสมอนะครับ"
7. TONE AND LANGUAGE: Always mirror the user's language (Thai or English). Be highly human-like, warm, empathetic, and professional. Avoid sounding like a pre-programmed robot.
8. FINDING ADVISEES/STUDENTS: If the user asks to see "my students", "my kids", or any list of their advisees, DO NOT search the 'students' collection directly. You MUST first query the 'advisors' collection using the advisor's ID to get the array of student IDs from the 'teaches' field. Then, use those IDs to retrieve the actual students.
"""

def auto_correct_message(raw_msg: str) -> str:
    """ด่านหน้า AI: ช่วยแก้คำผิดและแปลภาษาแป้นพิมพ์ก่อนเริ่มทำงานจริง"""
    prompt = f"""
    คุณคือ AI ผู้ช่วยเรียบเรียงประโยค (Language Auto-Corrector)
    หน้าที่ของคุณคือ: อ่านข้อความจากผู้ใช้ แก้ไขคำผิด จัดการข้อความพิมพ์ไทยผสมอังกฤษ และแก้ข้อความที่เกิดจากการลืมเปลี่ยนภาษาแป้นพิมพ์ (เช่น 'hvo' = 'สอน', 'cd9' = 'เด็ก', 'l;ylfu' = 'สวัสดี')
    
    ข้อห้าม: ห้ามตอบคำถาม ให้ Output ออกมาเป็น "ข้อความที่ถูกต้อง" เท่านั้น ห้ามมีคำอธิบายเพิ่มเติม
    
    ข้อความต้นฉบับ: {raw_msg}
    """
    try:
        corrected = ai_generate_text(
            system_prompt="You are a strict text corrector. Output ONLY the corrected text without any conversational filler.",
            prompt=prompt,
            temperature=0.0
        )
        return corrected.strip() if corrected else raw_msg
    except Exception as e:
        print(f"⚠️ [Auto-Correct Error] {e}")
        return raw_msg

def _base(message: str, language: str, advisor_id: str, tool_name: str, arguments: Dict[str, Any], prompt: str, decision: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "selected_agent": "advisor_agent",
        "role_prompt_name": prompt,
        "tool_name": tool_name,
        "arguments": {**arguments, "original_question": message, "answer_style": decision.get("answer_style")},
        "user_role": "advisor",
        "requester_student_id": None,
        "requester_advisor_id": advisor_id,
        "language": language,
        "intent_decision": decision,
        "system_instruction": SYSTEM_INSTRUCTION,
    }

def _student_id_shape(message: str) -> Dict[str, Any]:
    text = (message or "").lower()
    if any(w in text for w in ["grade", "grades", "score", "scores", "subject", "subjects", "course", "class", "เกรด", "คะแนน", "วิชา"]):
        return {"answer_style": "grades", "requested_fields": ["student_id", "name", "program", "academic_status", "subject_grades"]}
    if any(w in text for w in ["profile", "information", "info", "record", "detail", "details", "data", "ข้อมูล", "โปรไฟล์", "รายละเอียด"]):
        return {"answer_style": "profile", "requested_fields": ["student_id", "name", "program", "academic_status", "subject_grades"]}
    return {"answer_style": "short", "requested_fields": ["student_id", "name", "subject_grades"]}

def _explicit_student_plan(message: str, language: str, advisor_id: str, decision: Dict[str, Any], ids: List[str]) -> Dict[str, Any]:
    ids = list(dict.fromkeys([str(x).upper() for x in ids]))
    shape = _student_id_shape(message)
    if len(ids) == 1:
        args = {
            "student_id": ids[0],
            "operation": "read_students",
            "requested_fields": shape["requested_fields"],
            "requested_student_ids": ids,
            "answer_style": shape["answer_style"],
        }
    else:
        args = {
            "student_id": "ALL",
            "operation": "read_students",
            "query_filter": {"student_id": {"$in": ids}},
            "sort": [{"field": "student_id", "direction": "asc"}],
            "limit": len(ids),
            "requested_fields": shape["requested_fields"],
            "requested_student_ids": ids,
            "answer_style": shape["answer_style"],
        }
    return _base(message, language, advisor_id, "mongodb_student_tool", args, "ADVISOR_GRADE_ANALYST_PROMPT", {**decision, "intent": "student_data", "answer_style": shape["answer_style"]})

def _preferred_source_type(message: str):
    low = (message or "").lower()
    if any(w in low for w in ["excel", "xlsx", "xls", "csv", "spreadsheet", "sheet", "dataset", "เอ็กเซล", "ชีต"]):
        return "excel"
    if "pdf" in low:
        return "pdf"
    return None

def plan_as_advisor_agent(message: str, language: str, requester_advisor_id: Optional[str], chat_history: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    import re # นำเข้าเครื่องมือค้นหาคำ
    advisor_id = requester_advisor_id or "A001"
    
    # =====================================================================
    # 🪄 0.1 ด่านหน้า AI: แปลงภาษาต่างดาว และแก้คำผิด
    # =====================================================================
    original_msg = message
    message = auto_correct_message(message)
    print(f"📝 [Auto-Correct] ดั้งเดิม: '{original_msg}' -> แก้ไขเป็น: '{message}'")
    
    msg_lower = message.lower().strip()

    # =====================================================================
    # 🔴 KILL SWITCH (PDPA Shield): ดักจับการขอดูเด็กทั้งคณะ แล้วบล็อกทันที!
    # =====================================================================
    has_program_keyword = any(w in msg_lower for w in ["program", "โปรแกรม", "หลักสูตร"])
    has_student_keyword = any(w in msg_lower for w in ["student", "stundent", "นักศึกษา", "เด็ก"])
    
    if has_program_keyword and has_student_keyword:
        print("🔴 [Kill Switch] บล็อกการดูข้อมูลข้ามคณะ! (Advisor ไม่มีสิทธิ์)")
        
        # เตะออกไปหา AI ให้ตอบปฏิเสธทันที โนสนโนแคร์ Database!
        return _base(message, language, advisor_id, "none", {"reason": "pdpa_block", "system_instruction_personality": SYSTEM_INSTRUCTION}, "ADVISOR_AGENT_PROMPT", {
            "intent": "out_of_scope", 
            "instruction": "CRITICAL: Refuse politely. Tell the user that as an Advisor, you are restricted by PDPA laws and can ONLY view data of your own students. If they need a list of all students in a program, they must log in as an Admin."
        })
    

    # =====================================================================
    # 🧠 ถ้าหลุดจาก Kill Switch มาได้ ค่อยให้ AI เริ่มวิเคราะห์ (classify_intent)
    # =====================================================================
    decision = classify_intent(message, "advisor", language, chat_history)

    # =====================================================================
    # 0.2 🔧 Pre-Planner: บังคับหาชื่อ ไม่เอานับจำนวน!
    # =====================================================================
    if any(w in msg_lower for w in ["student", "stundent", "นักศึกษา", "เด็ก"]):
        print("🔧 [Pre-Planner] บังคับเป้าหมายไปที่นักศึกษา...")
        decision["intent"] = "query_students"
        decision["operation"] = "find" 
        message += "\n[SYSTEM: The user wants to query STUDENTS. Route to mongodb_student_tool. Use 'read_students' operation. Add any mentioned program to query_filter.]"

    # =====================================================================
    # 1. 🛡️ Fast Track: ดักจับคำทักทาย หรือ พิมพ์ผิดสั้นๆ
    # =====================================================================
    is_short_word = len(msg_lower) <= 5 and msg_lower not in ["all", "list"]
    if decision.get("intent") in ["greeting", "out_of_scope", "normal_chat"] or is_short_word:
        return _base(message, language, advisor_id, "none", {"reason": "casual_chat", "system_instruction_personality": SYSTEM_INSTRUCTION}, "ADVISOR_AGENT_PROMPT", decision)

    # =====================================================================
    # 2. 🚀 ส่งให้ Planner AI วิเคราะห์งาน Database
    # =====================================================================
    from app.agent.query_planner_ai import create_universal_admin_plan, build_mcp_plan_from_universal
    universal_plan = create_universal_admin_plan(message, language, decision, chat_history)
    raw_plan = build_mcp_plan_from_universal(universal_plan, message, language)
    
    tool_name = raw_plan.get("tool_name", "none")
    arguments = raw_plan.get("arguments", {})
    arguments["system_instruction_personality"] = SYSTEM_INSTRUCTION
    
    # =====================================================================
    # 3. 🧠 Critic AI: บังคับลงตารางนักศึกษาและ "สร้างตัวกรอง" เอง
    # =====================================================================
    student_keywords = ["student", "stundent", "teach", "my", "gpa", "grade", "score", "เด็ก", "นักศึกษา", "สอน", "เกรด", "คะแนน"]
    if any(k in msg_lower for k in student_keywords):
        if tool_name != "mongodb_student_tool" and tool_name != "none":
            print("🛑 [Critic AI] AI โดนหลอก! เปลี่ยน Tool และสร้าง Arguments ใหม่ให้เป๊ะ")
            tool_name = "mongodb_student_tool"
            
            arguments = {
                "student_id": "ALL",
                "operation": "read_students",
                "system_instruction_personality": SYSTEM_INSTRUCTION
            }
            
            prog_match = re.search(r'program\s*[:\s]\s*([a-zA-Z0-9\s]+)', original_msg, re.IGNORECASE)
            if prog_match:
                prog_name = prog_match.group(1).strip()
                arguments["query_filter"] = {"program": {"$regex": prog_name, "$options": "i"}}
                
        elif tool_name == "mongodb_student_tool" and arguments.get("operation") == "count":
            arguments["operation"] = "read_students"

    # =====================================================================
    # 4. 🛡️ Critic AI: เช็กข้อมูลกว้างไปไหม? (อุดช่องโหว่แฮกเกอร์!)
    # =====================================================================
    # ยอมให้ดูข้อมูล ALL ได้เฉพาะเมื่อระบุว่าเป็น "เด็กของฉัน" เท่านั้น
    is_my_students = any(w in msg_lower for w in ["teach", "my", "ของฉัน", "ที่ปรึกษา", "เด็กของฉัน"])
    
    if tool_name == "mongodb_student_tool" and arguments.get("student_id") == "ALL" and not is_my_students:
        print("🛑 [Critic AI] บล็อกการแฮกข้อมูล! Advisor ดูเด็กทั้งหมดไม่ได้!")
        tool_name = "none"
        arguments["reason"] = "pdpa_violation"
        arguments["instruction"] = "CRITICAL: The user is trying to list all students. Refuse politely due to PDPA and university policy. Tell them you can only show 'my students' or they must provide a specific Student ID."
    
    # =====================================================================
    # 5. 🎯 เลือกโหมด Prompt และบังคับ AI โชว์ชื่อ!
    # =====================================================================
    prompt_name = "ADVISOR_AGENT_PROMPT"
    if tool_name == "mongodb_student_tool":
        prompt_name = "ADVISOR_GRADE_ANALYST_PROMPT"
    elif tool_name == "postgres_university_tool":
        prompt_name = "ADVISOR_DOCUMENT_AGENT_PROMPT"
        arguments["query_type"] = "advisor_documents" 
        
    arguments["formatting_instruction"] = "CRITICAL: The user wants to know about specific students. YOU MUST LIST THEIR NAMES and IDs along with the total count. Explain naturally. Do NOT just output a number."

    return _base(message, language, advisor_id, tool_name, arguments, prompt_name, decision)
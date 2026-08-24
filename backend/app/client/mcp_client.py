import os
import requests
from typing import Dict, Any

MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", "http://localhost:9000")

def call_mcp_server(plan: Dict[str, Any]) -> Dict[str, Any]:
    try:
        # สร้าง Payload ใหม่ เอาเฉพาะสิ่งที่ MCP Server ต้องการ ห้ามมีฟิลด์ส่วนเกิน
        clean_payload = {
            "tool_name": plan.get("tool_name"),
            "arguments": plan.get("arguments", {}),
            "user_role": plan.get("user_role"),
            "requester_student_id": plan.get("requester_student_id"),
            "requester_advisor_id": plan.get("requester_advisor_id")
        }

        response = requests.post(
            f"{MCP_SERVER_URL}/mcp/call-tool",
            json=clean_payload,  # ส่งตัวที่คลีนแล้วไปแทน plan ตัวเต็ม
            timeout=30
        )
        if not response.ok:
            return {
                "success": False,
                "status_code": response.status_code,
                "error": response.text
            }
        return response.json()
    except requests.RequestException as error:
        return {
            "success": False,
            "error": f"MCP Server connection error: {str(error)}"
        }   
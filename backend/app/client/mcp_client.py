import os
import requests
from typing import Dict, Any

MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", "http://localhost:9000")

def call_mcp_server(plan: Dict[str, Any]) -> Dict[str, Any]:
    try:
        response = requests.post(
            f"{MCP_SERVER_URL}/mcp/call-tool",
            json=plan,
            timeout=30
        )
        response.raise_for_status()
        return response.json()
    except requests.RequestException as error:
        return {
            "success": False,
            "error": f"MCP Server connection error: {str(error)}"
        }

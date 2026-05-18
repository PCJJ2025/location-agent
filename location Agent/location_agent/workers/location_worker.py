"""
LocationWorker：将用户输入的地址/位置描述解析为精确经纬度。
"""

import json
import logging
import re

from ..tool_registry import TOOL_DEFINITIONS
from .base_worker import BaseWorker, WorkerResult

logger = logging.getLogger(__name__)

_GEOCODE_TOOL = next(t for t in TOOL_DEFINITIONS if t["name"] == "geocode_address")

SYSTEM = """
你是位置解析专家。你的唯一任务是：
1. 调用 geocode_address 工具，将用户给出的地点解析为经纬度。
2. 如果地点描述模糊（如"附近"、"我这里"），返回错误提示，要求用户提供具体地址。
3. 解析成功后，用 JSON 格式输出结果：
   {"longitude": 116.xxxx, "latitude": 39.xxxx, "formatted_address": "解析后的完整地址"}
只输出 JSON，不要其他内容。
"""


class LocationWorker(BaseWorker):
    name = "location"
    system_prompt = SYSTEM
    tool_definitions = [_GEOCODE_TOOL]
    allowed_tools = ["geocode_address"]

    def _parse_result(self, text: str) -> WorkerResult:
        try:
            m = re.search(r"\{.*\}", text, re.DOTALL)
            if m:
                data = json.loads(m.group())
                if "longitude" in data and "latitude" in data:
                    return WorkerResult(
                        success=True,
                        data={"longitude": data["longitude"], "latitude": data["latitude"],
                              "formatted_address": data.get("formatted_address", "")},
                        summary=f"📍 已解析位置：{data.get('formatted_address', '')} "
                                f"（{data['longitude']:.4f}, {data['latitude']:.4f}）",
                    )
        except Exception:
            pass
        return WorkerResult(success=False, data=None, summary=text, error="位置解析失败")

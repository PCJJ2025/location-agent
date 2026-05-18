"""
工具注册表：Anthropic tool 定义 + 统一 dispatch 入口。
"""

import json
import logging

from .tools import (
    GeocodeInput, POISearchInput, ReviewSearchInput, SocialSearchInput,
    ToolCallError,
    geocode_address, search_poi_around, search_reviews, search_social,
)

logger = logging.getLogger(__name__)

# ── Anthropic Tool Definitions ────────────────────────────────────────────────

TOOL_DEFINITIONS = [
    {
        "name": "geocode_address",
        "description": "将文字地址或城市/区域名转换为经纬度坐标。支持'北京朝阳区三里屯'、'上海静安区'等中文地址。",
        "input_schema": {
            "type": "object",
            "properties": {
                "address": {"type": "string", "description": "地址字符串"},
                "city": {"type": "string", "description": "城市名，可选"},
            },
            "required": ["address"],
        },
    },
    {
        "name": "search_poi_around",
        "description": (
            "搜索指定坐标附近的商家/场所（POI）。返回名称、地址、距离、评分、人均消费。"
            "适合搜索：饭店、火锅、甜品、咖啡、剧本杀、密室、KTV、影院等。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "longitude": {"type": "number", "description": "中心点经度"},
                "latitude": {"type": "number", "description": "中心点纬度"},
                "keywords": {"type": "string", "description": "搜索关键词，如'火锅'、'剧本杀'"},
                "radius": {"type": "integer", "default": 3000, "description": "搜索半径（米）"},
                "limit": {"type": "integer", "default": 10, "minimum": 1, "maximum": 25},
                "sort_by": {
                    "type": "string",
                    "enum": ["distance", "weight"],
                    "default": "weight",
                    "description": "排序：distance=按距离，weight=综合排序",
                },
            },
            "required": ["longitude", "latitude", "keywords"],
        },
    },
    {
        "name": "search_reviews",
        "description": "获取指定商家的评分和用户评论（来自大众点评/美团）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "poi_name": {"type": "string", "description": "商家名称"},
                "poi_address": {"type": "string", "description": "商家地址"},
                "keywords": {"type": "string", "description": "评论关键词过滤，可选"},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["poi_name", "poi_address"],
        },
    },
    {
        "name": "search_social",
        "description": (
            "搜索小红书或抖音上的热门帖子/视频。"
            "返回标题、内容摘要、点赞数、热门评论。"
            "适合了解某个地点或商家的社媒口碑和网红程度。"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "platform": {
                    "type": "string",
                    "enum": ["xiaohongshu", "douyin"],
                    "description": "平台：xiaohongshu=小红书，douyin=抖音",
                },
                "keyword": {"type": "string", "description": "搜索关键词，如'三里屯火锅推荐'"},
                "limit": {"type": "integer", "default": 5, "minimum": 1, "maximum": 10},
            },
            "required": ["platform", "keyword"],
        },
    },
]

# ── Dispatch ──────────────────────────────────────────────────────────────────

def dispatch(tool_name: str, tool_input: dict) -> str:
    """统一工具调用入口，返回 JSON 字符串。"""
    logger.info("dispatch tool=%s input_keys=%s", tool_name, list(tool_input.keys()))
    try:
        result = _call_tool(tool_name, tool_input)
        return result.model_dump_json(ensure_ascii=False)
    except ToolCallError as exc:
        logger.warning("tool_error tool=%s code=%s msg=%s", tool_name, exc.error.code, exc.error.message)
        return exc.error.model_dump_json()
    except Exception as exc:
        logger.exception("tool_unexpected tool=%s", tool_name)
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def _call_tool(tool_name: str, tool_input: dict):
    if tool_name == "geocode_address":
        return geocode_address(GeocodeInput(**tool_input))
    if tool_name == "search_poi_around":
        return search_poi_around(POISearchInput(**tool_input))
    if tool_name == "search_reviews":
        return search_reviews(ReviewSearchInput(**tool_input))
    if tool_name == "search_social":
        return search_social(SocialSearchInput(**tool_input))
    from .tools.schemas import ToolError
    from .tools import ToolCallError as TCE
    raise TCE(ToolError(code="UNKNOWN_TOOL", message=f"未知工具: {tool_name}", retryable=False))

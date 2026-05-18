"""
POIWorker：根据经纬度和用户偏好，搜索附近商家并获取评论。
"""

import json
import logging
import re

from ..tool_registry import TOOL_DEFINITIONS
from .base_worker import BaseWorker, WorkerResult

logger = logging.getLogger(__name__)

_POI_TOOL = next(t for t in TOOL_DEFINITIONS if t["name"] == "search_poi_around")
_REVIEW_TOOL = next(t for t in TOOL_DEFINITIONS if t["name"] == "search_reviews")

SYSTEM = """
你是本地生活搜索专家。你的任务：
1. 根据提供的经纬度和用户偏好，调用 search_poi_around 搜索附近商家。
2. 对搜索结果中评分最高的前3家，分别调用 search_reviews 获取详细评论。
3. 整理并输出结构化的商家信息列表。

输出格式（JSON，放在 ```json ... ``` 代码块中）：
{
  "places": [
    {
      "poi_id": "xxx",
      "name": "商家名称",
      "type_name": "分类",
      "address": "地址",
      "distance": 500,
      "rating": 4.8,
      "cost_per_person": 80,
      "tel": "电话",
      "business_hours": "营业时间",
      "top_reviews": ["评论1", "评论2"],
      "review_rating": 4.7,
      "review_count": 234
    }
  ]
}

规则：
- 最多返回10个商家
- 优先选择有评分的商家排在前面
- top_reviews 取评论中最积极的2条
"""


class POIWorker(BaseWorker):
    name = "poi"
    system_prompt = SYSTEM
    tool_definitions = [_POI_TOOL, _REVIEW_TOOL]
    allowed_tools = ["search_poi_around", "search_reviews"]

    def _parse_result(self, text: str) -> WorkerResult:
        try:
            m = re.search(r"```json\s*(.*?)\s*```", text, re.DOTALL)
            if not m:
                m = re.search(r"\{.*\}", text, re.DOTALL)
            if m:
                data = json.loads(m.group(1) if "```" in text else m.group())
                places = data.get("places", [])
                if places:
                    summary_lines = [f"🗺️ 找到 {len(places)} 家商家："]
                    for p in places[:5]:
                        rating_str = f"⭐{p.get('rating', '暂无')}" if p.get("rating") else ""
                        cost_str = f"💰人均¥{p.get('cost_per_person', '?')}" if p.get("cost_per_person") else ""
                        dist_str = f"📏{p.get('distance', '?')}米" if p.get("distance") else ""
                        summary_lines.append(
                            f"  • {p['name']} {rating_str} {cost_str} {dist_str}"
                        )
                    return WorkerResult(
                        success=True,
                        data={"places": places},
                        summary="\n".join(summary_lines),
                    )
        except Exception as e:
            logger.warning("poi_worker parse failed: %s", e)
        return WorkerResult(success=True, data={"places": []}, summary=text)

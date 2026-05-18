"""
高德地图 POI 周边搜索。
文档：https://lbs.amap.com/api/webservice/guide/api/newpoisearch
"""

import logging
import os
from typing import Optional

from .base import ToolCallError, call_api
from .schemas import POIItem, POISearchInput, POISearchOutput, ToolError

logger = logging.getLogger(__name__)

AMAP_API_KEY = os.environ.get("AMAP_API_KEY", "")

# v5 周边搜索，返回更多字段（包含评分、人均消费）
AROUND_URL = "https://restapi.amap.com/v5/place/around"

# 关键词到高德 POI 类型代码的映射（type 参数）
CATEGORY_MAP = {
    "饭店": "050000",
    "餐厅": "050000",
    "火锅": "050000",
    "中餐": "050100",
    "日料": "050200",
    "西餐": "050200",
    "烧烤": "050000",
    "甜品": "050300",
    "奶茶": "050300",
    "咖啡": "050300",
    "酒吧": "050400",
    "KTV": "080601",
    "ktv": "080601",
    "剧本杀": "080603",
    "密室": "080603",
    "电影院": "080507",
    "影院": "080507",
    "游乐园": "060900",
    "购物": "060000",
    "超市": "060100",
    "便利店": "060200",
}


def _guess_type(keywords: str) -> Optional[str]:
    """根据关键词猜测高德 POI 类型代码。"""
    for kw, code in CATEGORY_MAP.items():
        if kw in keywords:
            return code
    return None


def search_poi_around(inp: POISearchInput) -> POISearchOutput:
    """搜索指定坐标附近的 POI，返回名称、地址、评分、人均消费等。"""
    if not AMAP_API_KEY:
        raise ToolCallError(ToolError(code="NO_API_KEY", message="缺少高德地图 API Key（AMAP_API_KEY）", retryable=False))

    params: dict = {
        "key": AMAP_API_KEY,
        "keywords": inp.keywords,
        "location": f"{inp.longitude},{inp.latitude}",
        "radius": inp.radius,
        "sortrule": inp.sort_by,
        "offset": inp.limit,
        "page": 1,
        "extensions": "all",
        "output": "JSON",
    }

    poi_type = _guess_type(inp.keywords)
    if poi_type:
        params["types"] = poi_type

    data = call_api("GET", AROUND_URL, params=params)

    if data.get("status") != "1":
        raise ToolCallError(ToolError(
            code="POI_SEARCH_FAILED",
            message=f"POI 搜索失败：{data.get('info', '未知错误')}",
            retryable=False,
        ))

    pois = data.get("pois") or []
    items = []

    for p in pois:
        loc = p.get("location", "")
        lng, lat = (float(x) for x in loc.split(",")) if "," in loc else (0.0, 0.0)

        biz = p.get("biz_ext") or {}
        rating_raw = biz.get("rating")
        cost_raw = biz.get("cost")
        open_time = biz.get("opentime_today") or p.get("business_area", "")

        items.append(POIItem(
            poi_id=p.get("id", ""),
            name=p.get("name", ""),
            type_name=p.get("type", ""),
            address=p.get("address", "") if isinstance(p.get("address"), str) else "",
            longitude=lng,
            latitude=lat,
            distance=int(p["distance"]) if p.get("distance") and str(p["distance"]).isdigit() else None,
            rating=float(rating_raw) if rating_raw and rating_raw not in ("[]", "", "暂无") else None,
            cost_per_person=float(cost_raw) if cost_raw and cost_raw not in ("[]", "", "暂无") else None,
            tel=p.get("tel", "") if isinstance(p.get("tel"), str) else "",
            business_hours=open_time if isinstance(open_time, str) else "",
            tag=p.get("tag", "") if isinstance(p.get("tag"), str) else "",
        ))

    return POISearchOutput(total=int(data.get("count", len(items))), items=items)

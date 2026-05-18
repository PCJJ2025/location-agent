"""
高德地图地理编码 API。
文档：https://lbs.amap.com/api/webservice/guide/api/georegeo
"""

import logging
import os

from .base import ToolCallError, call_api
from .schemas import GeocodeInput, GeocodeOutput, ToolError

logger = logging.getLogger(__name__)

AMAP_API_KEY = os.environ.get("AMAP_API_KEY", "")
GEOCODE_URL = "https://restapi.amap.com/v3/geocode/geo"
REGEO_URL = "https://restapi.amap.com/v3/geocode/regeo"


def geocode_address(inp: GeocodeInput) -> GeocodeOutput:
    """地址 → 经纬度。"""
    if not AMAP_API_KEY:
        raise ToolCallError(ToolError(code="NO_API_KEY", message="缺少高德地图 API Key（AMAP_API_KEY）", retryable=False))

    params: dict = {"key": AMAP_API_KEY, "address": inp.address, "output": "JSON"}
    if inp.city:
        params["city"] = inp.city

    data = call_api("GET", GEOCODE_URL, params=params, timeout=20.0)

    if data.get("status") != "1" or not data.get("geocodes"):
        raise ToolCallError(ToolError(
            code="GEOCODE_FAILED",
            message=f"地址解析失败：{data.get('info', '未知错误')}",
            retryable=False,
        ))

    geo = data["geocodes"][0]
    lng_str, lat_str = geo["location"].split(",")

    return GeocodeOutput(
        formatted_address=geo.get("formatted_address", inp.address),
        province=geo.get("province", ""),
        city=geo.get("city", "") if isinstance(geo.get("city"), str) else "",
        district=geo.get("district", "") if isinstance(geo.get("district"), str) else "",
        longitude=float(lng_str),
        latitude=float(lat_str),
        level=geo.get("level", ""),
    )


def reverse_geocode(longitude: float, latitude: float) -> GeocodeOutput:
    """经纬度 → 地址。"""
    if not AMAP_API_KEY:
        raise ToolCallError(ToolError(code="NO_API_KEY", message="缺少高德地图 API Key（AMAP_API_KEY）", retryable=False))

    params = {
        "key": AMAP_API_KEY,
        "location": f"{longitude},{latitude}",
        "output": "JSON",
        "extensions": "base",
    }
    data = call_api("GET", REGEO_URL, params=params, timeout=20.0)

    if data.get("status") != "1":
        raise ToolCallError(ToolError(code="REGEO_FAILED", message=data.get("info", "逆地理编码失败"), retryable=False))

    reg = data.get("regeocode", {})
    addr_comp = reg.get("addressComponent", {})

    return GeocodeOutput(
        formatted_address=reg.get("formatted_address", ""),
        province=addr_comp.get("province", "") if isinstance(addr_comp.get("province"), str) else "",
        city=addr_comp.get("city", "") if isinstance(addr_comp.get("city"), str) else "",
        district=addr_comp.get("district", "") if isinstance(addr_comp.get("district"), str) else "",
        longitude=longitude,
        latitude=latitude,
        level="精确坐标",
    )

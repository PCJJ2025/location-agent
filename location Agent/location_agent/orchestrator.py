"""
LocationOrchestrator：主控 Agent，协调所有 Worker 完成位置推荐任务。

流程：
  1. LocationWorker  → 解析用户输入的位置，获取经纬度
  2. POIWorker       → 搜索附近商家，获取评分和评论（与 SocialWorker 可并行）
  3. SocialWorker    → 搜索小红书/抖音热门内容
  4. RecommendWorker → 综合所有数据，生成推荐报告
"""

import json
import logging
import os
import re
import threading
from typing import Optional

import anthropic

from .workers import LocationWorker, POIWorker, RecommendWorker, SocialWorker
from .workers.base_worker import WorkerResult

logger = logging.getLogger(__name__)

PLAN_SYSTEM = """
你是本地生活推荐 Orchestrator。分析用户的请求，输出 JSON 任务计划。

用户可能提供：
- 位置（如"北京三里屯"、"上海静安区南京西路"、"西安回民街"）
- 偏好类型（如"火锅"、"甜品店"、"剧本杀"、"咖啡馆"、"肉夹馍"）
- 出行目的（如"约会"、"朋友聚餐"、"一个人吃饭"）

输出格式（只输出 JSON）：
{
  "location": "完整位置字符串，必须包含城市名",
  "city": "城市名，如'西安'、'北京'、'上海'",
  "category": "搜索类型关键词，如'火锅'",
  "purpose": "出行目的，如'朋友聚餐'，可为空",
  "radius": 2000,
  "valid": true,
  "error_message": ""
}

规则：
- location 必须包含城市名，同时保留用户提到的路名/街道/商圈等具体位置
- 用户输入"省+城市+路/街"时，location 取"城市+路/街"，省份不放入 location
- 如果用户提到城市（如"西安"、"北京"、"沈阳"），city 填入该城市，否则为空字符串
- 如果用户没有提供任何位置信息，valid=false，error_message="请提供具体位置"
- 如果位置明显是中国大陆以外的地方（如悉尼、东京、纽约、首尔、新加坡、香港、澳门、台湾等），valid=false，error_message="当前仅支持中国大陆地址，暂不支持海外及港澳台地区查询"
- 如果没有指定类型，category 默认为"餐厅"
- radius 根据描述判断（周边/附近=2000，整个区域=5000，步行距离=1000）

示例：
- 用户："西安肉夹馍回民街推荐"    → location="西安回民街",  city="西安",  category="肉夹馍"
- 用户："北京三里屯附近火锅"      → location="北京三里屯",  city="北京",  category="火锅"
- 用户："辽宁沈阳沈辽路美食"      → location="沈阳沈辽路",  city="沈阳",  category="美食"
- 用户："广东广州天河珠江新城咖啡" → location="广州珠江新城", city="广州",  category="咖啡"
- 用户："回民街附近吃饭"          → location="回民街",       city="",      category="餐厅"（城市不明确）
"""


_PROVINCE_PREFIXES = (
    "黑龙江省", "内蒙古自治区", "新疆维吾尔自治区", "西藏自治区",
    "广西壮族自治区", "宁夏回族自治区",
    "辽宁省", "吉林省", "河北省", "河南省", "山东省", "山西省",
    "陕西省", "甘肃省", "青海省", "四川省", "云南省", "贵州省",
    "湖南省", "湖北省", "安徽省", "江苏省", "浙江省", "福建省",
    "广东省", "江西省", "海南省",
)

def _strip_province(location: str) -> str:
    for prefix in _PROVINCE_PREFIXES:
        if location.startswith(prefix):
            return location[len(prefix):]
    return location


class LocationOrchestrator:
    def __init__(self):
        self._client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))

    def run(self, user_message: str) -> str:
        """处理用户消息，返回推荐报告。"""
        plan = self._parse_request(user_message)
        if not plan:
            return "抱歉，我没能理解您的请求，请描述一下您想在哪里找什么类型的地方。"

        if not plan.get("valid", True):
            return f"❌ {plan.get('error_message', '请提供位置信息')}"

        location_str = plan.get("location", "")
        city = plan.get("city", "")
        category = plan.get("category", "餐厅")
        purpose = plan.get("purpose", "")
        radius = plan.get("radius", 2000)

        logger.info("plan location=%s city=%s category=%s radius=%d", location_str, city, category, radius)

        # Step 1: 直接调用高德地理编码 API，不经过 LLM（确定性任务，无需 Agent）
        print(f"\n🔍 正在解析位置：{location_str}...")
        import time as _time
        from .tools.geocode import geocode_address
        from .tools.schemas import GeocodeInput
        geo = None
        last_err = None
        for _attempt in range(3):
            try:
                geo = geocode_address(GeocodeInput(address=location_str, city=city or None))
                break
            except Exception as e:
                last_err = e
                if _attempt < 2:
                    print(f"⚠️  解析超时，正在重试（{_attempt + 1}/3）...")
                    _time.sleep(2)
        if geo is None:
            return f"❌ 位置解析失败：{last_err}"

        # 验证编码结果是否与用户意图匹配（防止海外地名被错误匹配到国内某处）
        formatted_address = geo.formatted_address
        if city and city not in formatted_address:
            return (
                f"❌ 位置解析结果（{formatted_address}）与输入的城市「{city}」不符，"
                f"可能是海外地址或地名有歧义。当前仅支持中国大陆地址。"
            )

        lng = geo.longitude
        lat = geo.latitude
        print(f"📍 已解析位置：{formatted_address} （{lng:.4f}, {lat:.4f}）")

        # Step 2: POI 搜索 + 社媒搜索（并行）
        print(f"\n🗺️ 正在搜索附近{category}并分析社媒口碑...")

        poi_result: Optional[WorkerResult] = None
        social_result: Optional[WorkerResult] = None

        def run_poi():
            nonlocal poi_result
            task = (
                f"搜索经纬度 ({lng}, {lat}) 附近 {radius} 米内的{category}。"
                f"优先综合排序（weight），获取评分最高的10家，并获取前3家的用户评论。"
            )
            poi_result = POIWorker().run(task)

        def run_social():
            nonlocal social_result
            # 用原始输入的 location（含街道/商圈），去掉省份前缀，保留城市+路名
            area_hint = _strip_province(location_str)[:15]
            task = (
                f"搜索小红书和抖音上关于'{area_hint}'附近{category}的热门内容。"
                f"用户出行目的：{purpose or '休闲娱乐'}"
            )
            social_result = SocialWorker().run(task)

        t1 = threading.Thread(target=run_poi)
        t2 = threading.Thread(target=run_social)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        if poi_result:
            print(poi_result.summary)
        if social_result:
            print(social_result.summary)

        if not poi_result or not poi_result.success:
            return f"❌ 商家搜索失败：{poi_result.error if poi_result else '未知错误'}"

        # Step 3: 综合推荐
        print("\n✨ 正在生成推荐报告...")
        social_data = social_result.data or {} if social_result else {}
        context = {
            "formatted_address": formatted_address,
            "category": category,
            "places": (poi_result.data or {}).get("places", []),
            "social_insights": social_data.get("social_insights", {}),
            "source_posts": social_data.get("source_posts", []),
        }

        recommend_worker = RecommendWorker()
        rec_result = recommend_worker.run(
            user_request=user_message,
            context=context,
        )

        return rec_result.summary if rec_result.success else f"生成推荐失败：{rec_result.error}"

    def _parse_request(self, user_message: str) -> Optional[dict]:
        resp = self._client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=512,
            system=PLAN_SYSTEM,
            messages=[{"role": "user", "content": user_message}],
        )
        raw = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            return json.loads(m.group()) if m else None
        except Exception:
            logger.warning("plan parse failed: %s", raw[:200])
            return None

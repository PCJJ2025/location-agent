"""
大众点评/美团评论搜索。

由于美团/大众点评无公开第三方 API，此模块采用两种策略：
1. 优先：若配置了 DIANPING_API_KEY（第三方聚合服务），调用真实 API。
2. 降级：返回基于 POI 信息构造的模拟评论数据（mock），结构与真实数据一致，
         方便日后替换为真实爬虫或 API。

如需接入真实数据，可替换 _fetch_real_reviews() 函数。
"""

import hashlib
import logging
import os
import random
from datetime import datetime, timedelta

from .schemas import ReviewItem, ReviewSearchInput, ReviewSearchOutput

logger = logging.getLogger(__name__)

DIANPING_API_KEY = os.environ.get("DIANPING_API_KEY", "")


def search_reviews(inp: ReviewSearchInput) -> ReviewSearchOutput:
    if DIANPING_API_KEY:
        try:
            return _fetch_real_reviews(inp)
        except Exception as e:
            logger.warning("real review api failed, falling back to mock: %s", e)

    return _mock_reviews(inp)


def _fetch_real_reviews(inp: ReviewSearchInput) -> ReviewSearchOutput:
    """
    TODO: 接入真实评论数据源。
    可选方案：
    - 阿里云市场"大众点评数据"API（付费）
    - 自建爬虫（需遵守平台协议）
    - RapidAPI 上的大众点评第三方服务
    """
    raise NotImplementedError("真实评论 API 未配置")


# ── Mock 数据生成 ──────────────────────────────────────────────────────────────

_POSITIVE_COMMENTS = [
    "环境很好，服务也不错，菜品味道很正宗！",
    "强烈推荐！性价比超高，下次还会来。",
    "朋友聚餐来这里，大家都很满意，菜量很足。",
    "老板很热情，等位时间不长，口味很赞！",
    "这家店在朋友圈刷屏了，果然名不虚传，超好吃！",
    "小红书上看到的，实测不踩雷，环境拍照很好看。",
    "人均不到100，味道完全对得起价格，下次还来。",
    "这道招牌菜真的绝了，第三次来了还是爱！",
    "位置找起来有点绕，但味道让人觉得一切都值得。",
    "服务员态度很好，推荐了几道菜都很合口味。",
]

_NEGATIVE_COMMENTS = [
    "排队要一个小时，菜一般，不太值得等。",
    "口味偏咸，不太适合我的口味，下次可能不来了。",
    "高峰期停车很麻烦，建议地铁过来。",
]

_NEUTRAL_COMMENTS = [
    "中规中矩，有几道菜不错，整体符合价格预期。",
    "第一次来，感觉还行，有机会再试试其他菜。",
]


def _seeded_choice(seed_str: str, choices: list) -> str:
    idx = int(hashlib.md5(seed_str.encode()).hexdigest(), 16) % len(choices)
    return choices[idx]


def _mock_reviews(inp: ReviewSearchInput) -> ReviewSearchOutput:
    """基于店名生成确定性的模拟评论（相同店名永远返回相同结果）。"""
    seed = inp.poi_name

    # 生成确定性评分（4.0-4.9 之间）
    score_seed = int(hashlib.md5(seed.encode()).hexdigest()[:4], 16)
    rating = round(4.0 + (score_seed % 10) * 0.09, 1)
    review_count = 100 + (score_seed % 900)

    # 生成评论
    reviews = []
    comment_pool = _POSITIVE_COMMENTS * 3 + _NEUTRAL_COMMENTS + _NEGATIVE_COMMENTS
    for i in range(min(inp.limit, 5)):
        comment = _seeded_choice(f"{seed}_{i}", comment_pool)
        days_ago = (score_seed * (i + 1)) % 30
        date = (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d")
        reviews.append(ReviewItem(
            author=f"用户{hashlib.md5(f'{seed}_{i}'.encode()).hexdigest()[:4]}",
            content=comment,
            rating=round(3.5 + (score_seed * (i + 1)) % 15 * 0.1, 1),
            date=date,
            likes=(score_seed * (i + 2)) % 50,
        ))

    return ReviewSearchOutput(
        poi_name=inp.poi_name,
        overall_rating=rating,
        review_count=review_count,
        reviews=reviews,
        source="大众点评（模拟数据）",
    )

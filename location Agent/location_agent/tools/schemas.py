"""
所有工具的 Pydantic 输入/输出模型。
"""

from typing import Optional
from pydantic import BaseModel, Field


# ── Geocode ────────────────────────────────────────────────────────────────────

class GeocodeInput(BaseModel):
    address: str = Field(description="地址字符串，如'北京市朝阳区三里屯'或'上海静安区南京西路'")
    city: Optional[str] = Field(None, description="城市名，可选，用于缩小搜索范围")


class GeocodeOutput(BaseModel):
    formatted_address: str
    province: str
    city: str
    district: str
    longitude: float
    latitude: float
    level: str  # 解析精度级别


# ── POI Search ────────────────────────────────────────────────────────────────

class POIItem(BaseModel):
    poi_id: str
    name: str
    type_name: str          # 分类名称，如"中餐厅"
    address: str
    longitude: float
    latitude: float
    distance: Optional[int] = None   # 距中心点距离（米）
    rating: Optional[float] = None   # 评分（0-5，高德提供）
    cost_per_person: Optional[float] = None  # 人均消费（元）
    tel: Optional[str] = None
    business_hours: Optional[str] = None
    tag: Optional[str] = None        # 高德标签，如"wifi,停车场"


class POISearchInput(BaseModel):
    longitude: float
    latitude: float
    keywords: str = Field(description="搜索关键词，如'火锅'、'甜品'、'剧本杀'")
    radius: int = Field(default=3000, description="搜索半径（米），默认3000米")
    limit: int = Field(default=10, ge=1, le=25)
    sort_by: str = Field(default="distance", description="排序方式：distance（距离）或weight（综合）")


class POISearchOutput(BaseModel):
    total: int
    items: list[POIItem]


# ── Review ────────────────────────────────────────────────────────────────────

class ReviewItem(BaseModel):
    author: str
    content: str
    rating: Optional[float] = None
    date: Optional[str] = None
    likes: Optional[int] = None


class ReviewSearchInput(BaseModel):
    poi_name: str
    poi_address: str
    keywords: Optional[str] = None
    limit: int = Field(default=5, ge=1, le=20)


class ReviewSearchOutput(BaseModel):
    poi_name: str
    overall_rating: Optional[float]
    review_count: Optional[int]
    reviews: list[ReviewItem]
    source: str = "大众点评/美团"


# ── Social Media ──────────────────────────────────────────────────────────────

class SocialPost(BaseModel):
    platform: str           # "xiaohongshu" or "douyin"
    title: str
    content: str
    author: str
    likes: int
    comments: int
    tags: list[str]
    top_comments: list[str]
    url: Optional[str] = None


class SocialSearchInput(BaseModel):
    platform: str = Field(description="平台：'xiaohongshu'（小红书）或'douyin'（抖音）")
    keyword: str = Field(description="搜索关键词，如'三里屯火锅推荐'")
    limit: int = Field(default=5, ge=1, le=10)


class SocialSearchOutput(BaseModel):
    platform: str
    keyword: str
    posts: list[SocialPost]


# ── Recommendation ────────────────────────────────────────────────────────────

class RecommendedPlace(BaseModel):
    rank: int
    name: str
    type_name: str
    address: str
    distance: Optional[int] = None
    rating: Optional[float] = None
    cost_per_person: Optional[float] = None
    why: str            # 推荐理由
    social_buzz: str    # 社媒热度描述
    tips: str           # 实用小贴士


class RecommendationOutput(BaseModel):
    location_summary: str       # 区域总结
    total_candidates: int
    recommendations: list[RecommendedPlace]
    best_for: dict[str, str]    # {"约会": "XX店", "家庭聚餐": "YY店"}


# ── Tool Error ─────────────────────────────────────────────────────────────────

class ToolError(BaseModel):
    code: str
    message: str
    retryable: bool = False

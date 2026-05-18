"""
RecommendWorker：综合 POI 数据和社媒洞察，生成带真实来源链接的推荐报告。
"""

import logging
import os
from urllib.parse import quote

import anthropic

from .base_worker import WorkerResult

logger = logging.getLogger(__name__)

SYSTEM = """
你是专业的本地生活推荐官，擅长综合多方信息为用户推荐最适合的娱乐场所。

你会收到：
1. 附近商家列表（来自高德地图，含评分、人均消费、距离、用户评论）
2. 社媒洞察（来自小红书/抖音，含热门店铺、好评关键词、适合场景）
4. 用户的原始需求

请生成一份有温度、有个性的推荐报告，要求：
- 推荐3-5家最值得去的店，每家给出推荐理由（结合真实评分和社媒口碑）
- 用🥇🥈🥉等符号标注排名
- 给出实用小贴士（如：建议平日来避开排队 / 适合带小朋友 / 要提前预约）
- 最后用一句话总结这个区域的整体氛围
- 语气活泼友好，像朋友推荐一样，不要太正式
- 全程使用中文
- 不要在正文中加任何链接，链接由系统统一附在报告末尾
"""

_SEARCH_URLS = {
    "xiaohongshu": "https://www.xiaohongshu.com/search_result?keyword={kw}&source=web_search_result_notes",
    "douyin":      "https://www.douyin.com/search/{kw}?type=video",
}


class RecommendWorker:
    name = "recommend"

    def __init__(self):
        self._client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))

    def run(self, user_request: str, context: dict) -> WorkerResult:
        import json
        places = context.get("places", [])
        social_insights = context.get("social_insights", {})
        source_posts = context.get("source_posts", [])
        formatted_address = context.get("formatted_address", "")
        category = context.get("category", "")

        if not places:
            return WorkerResult(
                success=False,
                data=None,
                summary="😕 附近没有找到符合条件的商家，请尝试扩大搜索范围或更换关键词。",
                error="no places found",
            )

        content = f"""
用户需求：{user_request}
目标位置：{formatted_address}

【附近商家数据（来自高德地图）】
{json.dumps(places[:10], ensure_ascii=False, indent=2, default=str)}

【社媒洞察（来自小红书/抖音）】
{json.dumps(social_insights, ensure_ascii=False, indent=2, default=str)}

请基于以上数据，生成一份个性化推荐报告。
"""

        resp = self._client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=2048,
            system=SYSTEM,
            messages=[{"role": "user", "content": content}],
        )
        report = next((b.text for b in resp.content if b.type == "text"), "")

        # 拼接来源链接（真实帖子 + 兜底搜索直达链接）
        report += _build_sources_section(source_posts, formatted_address, category)

        return WorkerResult(success=True, data=None, summary=report)


def _build_sources_section(source_posts: list, location: str, category: str) -> str:
    """
    生成参考来源区域：
    - 有真实帖子时展示帖子直链
    - 附上各平台搜索直达链接供用户自行查看
    """
    platform_icons = {"xiaohongshu": "📕 小红书", "douyin": "🎵 抖音", "wechat": "💬 公众号", "weibo": "🐦 微博"}

    def _icon_for_url(url: str, platform: str) -> str:
        if "weibo.com" in url:
            return "🐦 微博"
        if "mp.weixin.qq.com" in url:
            return "💬 公众号"
        if "douyin.com" in url:
            return "🎵 抖音"
        if "xiaohongshu.com" in url or "xhslink.com" in url:
            return "📕 小红书"
        return platform_icons.get(platform, "🔗")

    REAL_DOMAINS = ("xiaohongshu.com", "xhslink.com", "douyin.com", "weibo.com", "mp.weixin.qq.com")
    EXCLUDE_PATTERNS = ("search_result", "douyin.com/search", "weibo.com/search",
                        "xiaohongshu.com/search", "sogou.com", "bing.com")

    real_posts = [
        p for p in source_posts
        if p.get("url")
        and any(d in p["url"] for d in REAL_DOMAINS)
        and not any(pat in p["url"] for pat in EXCLUDE_PATTERNS)
    ]

    lines = ["\n\n---"]

    # 只有真实帖子时才显示"参考来源"
    if real_posts:
        lines.append("📎 **参考来源**\n")
        for i, post in enumerate(real_posts[:8], 1):
            icon = _icon_for_url(post["url"], post.get("platform", ""))
            title = (post.get("title") or "相关帖子")[:40]
            lines.append(f"{i}. {icon}｜{title}\n   🔗 {post['url']}")

    # 搜索直达（独立区块，不与帖子混淆）
    search_kw = f"{location}{category}".strip() or location
    encoded_kw = quote(search_kw)
    lines.append(f"\n🔍 **自行搜索「{search_kw}」**")
    lines.append(f"- 📕 [小红书]({_SEARCH_URLS['xiaohongshu'].format(kw=encoded_kw)})")
    lines.append(f"- 🎵 [抖音]({_SEARCH_URLS['douyin'].format(kw=encoded_kw)})")
    lines.append(f"- 🐦 [微博](https://s.weibo.com/weibo?q={encoded_kw})")
    lines.append(f"- 💬 [微信公众号](https://weixin.sogou.com/weixin?type=2&query={encoded_kw})")

    return "\n".join(lines)

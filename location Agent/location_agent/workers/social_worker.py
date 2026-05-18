"""
SocialWorker：搜索小红书、抖音以及微博/微信公众号等网页来源，汇总真实帖子链接。
"""

import logging

from .base_worker import WorkerResult
from ..tools.search_social import search_social, _sogou_wechat
from ..tools.schemas import SocialSearchInput

logger = logging.getLogger(__name__)


class SocialWorker:
    name = "social"

    def run(self, task: str) -> WorkerResult:
        keyword = _extract_keyword(task)

        source_posts = []

        # 小红书 + 抖音（有 Cookie 则抓真实帖子，否则用搜索直达链接）
        for platform in ("xiaohongshu", "douyin"):
            try:
                kw = keyword + ("推荐" if platform == "xiaohongshu" else "")
                result = search_social(SocialSearchInput(platform=platform, keyword=kw, limit=5))
                for post in result.posts:
                    if post.url:
                        source_posts.append({
                            "platform": platform,
                            "title": post.title,
                            "content": post.content,
                            "url": post.url,
                        })
            except Exception as e:
                logger.warning("social search failed for %s: %s", platform, e)

        # 始终补充微信公众号文章
        try:
            wechat_posts = _sogou_wechat(keyword, limit=3)
            for post in wechat_posts:
                source_posts.append({
                    "platform": "wechat",
                    "title": post.title,
                    "content": post.content,
                    "url": post.url,
                })
        except Exception as e:
            logger.warning("wechat search failed: %s", e)

        # 微博 API 需要登录（Sina Visitor System 拦截），暂不支持

        all_titles = " ".join(p["title"] for p in source_posts if p.get("title"))
        social_insights = {
            "hot_stores": [],
            "positive_keywords": _extract_keywords(all_titles),
            "negative_keywords": [],
            "best_for": [],
            "raw_posts_summary": f"共获取 {len(source_posts)} 条相关帖子/视频",
        }

        post_count = len(source_posts)
        summary = (
            f"📱 社媒搜索完成，获取 {post_count} 条真实帖子\n"
            f"  ✅ 关键词：{', '.join(social_insights['positive_keywords'][:4]) or '暂无'}"
        )

        return WorkerResult(
            success=True,
            data={"social_insights": social_insights, "source_posts": source_posts},
            summary=summary,
        )


def _extract_keyword(task: str) -> str:
    """从 task 字符串中提取搜索关键词（取引号内内容 + category）。"""
    import re
    # 匹配 '...' 或 "..." 内的区域关键词
    m = re.search(r"['\"](.+?)['\"]", task)
    area = m.group(1) if m else ""
    # 匹配"附近XXX"中的类型
    m2 = re.search(r"附近(.+?)的", task)
    category = m2.group(1) if m2 else ""
    return (area + category).strip() or task[:20]


def _extract_keywords(text: str) -> list[str]:
    """从帖子标题中提炼简单关键词。"""
    import re
    # 常见评价词
    patterns = ["好吃", "推荐", "必打卡", "性价比", "环境好", "排队", "踩雷", "好评", "值得去", "隐藏", "网红"]
    found = [p for p in patterns if p in text]
    # 也提取 hashtag
    tags = re.findall(r"#(\w{2,6})", text)
    return (found + tags)[:6]

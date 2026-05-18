"""
小红书 & 抖音社交媒体内容搜索。

现实限制：小红书和抖音屏蔽外部爬虫，DuckDuckGo/Google 均无法可靠索引其内容。
当前策略：
1. 尝试通过搜索引擎找真实帖子链接（偶尔有效）
2. 始终返回可直接点击的平台搜索直达链接（保证可访问）
3. 若配置了 XHS_COOKIE / DOUYIN_COOKIE，调用平台内部 API（最准确）

如需接入真实帖子，需要配置 Cookie，详见 .env.example。
"""

import logging
import os
import threading
from urllib.parse import quote

from .base import ToolCallError
from .schemas import SocialPost, SocialSearchInput, SocialSearchOutput, ToolError

logger = logging.getLogger(__name__)

# 全局锁：防止多个 Chrome 实例同时启动（与登录窗口冲突）
_chrome_lock = threading.Lock()

_PLATFORM_SUFFIX = {"xiaohongshu": "小红书", "douyin": "抖音"}
_PLATFORM_DOMAIN = {"xiaohongshu": "xiaohongshu.com", "douyin": "douyin.com"}

# 平台搜索页直达链接（点击即可在平台内搜索，100% 真实可访问）
_SEARCH_URLS = {
    "xiaohongshu": "https://www.xiaohongshu.com/search_result?keyword={kw}&source=web_search_result_notes",
    "douyin": "https://www.douyin.com/search/{kw}?type=video",
}


_LOGIN_WAIT_SECONDS = 60  # 等待登录的最长时间


def search_social(inp: SocialSearchInput) -> SocialSearchOutput:
    if inp.platform not in _PLATFORM_SUFFIX:
        raise ToolCallError(ToolError(code="UNKNOWN_PLATFORM", message=f"不支持的平台：{inp.platform}", retryable=False))

    env_key = "XHS_COOKIE" if inp.platform == "xiaohongshu" else "DOUYIN_COOKIE"
    cookie = os.environ.get(env_key, "")
    posts: list[SocialPost] = []

    if cookie:
        # 有 Cookie → 用真实 Chrome 爬取
        try:
            posts = _fetch_xhs_posts(inp, cookie) if inp.platform == "xiaohongshu" else _fetch_douyin_posts(inp, cookie)
        except Exception as e:
            logger.warning("%s scrape failed: %s", inp.platform, e)
    else:
        # 无 Cookie → 等待后台登录（最多60秒）同时搜索其他平台
        posts = _wait_for_login_or_fallback(inp, env_key)

    # 搜其他平台兜底（登录失败或帖子为空时）
    if not posts:
        posts = _search_via_web(inp)

    # 始终附上平台搜索直达链接
    search_url = _SEARCH_URLS[inp.platform].format(kw=quote(inp.keyword))
    suffix = _PLATFORM_SUFFIX[inp.platform]
    posts.append(SocialPost(
        platform=inp.platform,
        title=f"🔍 在{suffix}搜索「{inp.keyword}」（查看全部最新帖子/视频）",
        content=f"点击打开{suffix}，查看关于『{inp.keyword}』的最新真实内容",
        author="",
        likes=0,
        comments=0,
        tags=[],
        top_comments=[],
        url=search_url,
    ))

    return SocialSearchOutput(platform=inp.platform, keyword=inp.keyword, posts=posts)


def _wait_for_login_or_fallback(inp: SocialSearchInput, env_key: str) -> list[SocialPost]:
    """
    Cookie 未就绪时，并行执行：
    - 等待后台登录线程写入 Cookie（最多60秒）
    - 同时搜索其他网站
    哪个先完成/登录超时就返回对应结果。
    """
    import threading

    cookie_holder: list[str] = []
    alt_posts: list[list] = [[]]

    def _poll_cookie():
        import time
        for _ in range(_LOGIN_WAIT_SECONDS):
            c = os.environ.get(env_key, "")
            if c:
                cookie_holder.append(c)
                return
            # 浏览器被关闭或登录流程已结束 → 立即退出，不再等待
            if os.environ.get("_AGENT_LOGIN_DONE"):
                return
            time.sleep(1)

    def _search_alt():
        alt_posts[0] = _search_via_web(inp)

    t_cookie = threading.Thread(target=_poll_cookie, daemon=True)
    t_alt = threading.Thread(target=_search_alt, daemon=True)
    t_cookie.start()
    t_alt.start()

    # 等待登录，超时则放弃
    t_cookie.join(timeout=_LOGIN_WAIT_SECONDS)
    t_alt.join(timeout=15)

    if cookie_holder:
        cookie = cookie_holder[0]
        logger.info("login completed, using %s cookie", env_key)
        try:
            return _fetch_xhs_posts(inp, cookie) if inp.platform == "xiaohongshu" else _fetch_douyin_posts(inp, cookie)
        except Exception as e:
            logger.warning("scrape after login failed: %s", e)

    return alt_posts[0]


# ── 策略1：Cookie 直连平台 API ────────────────────────────────────────────────

def _fetch_xhs_posts(inp: SocialSearchInput, cookie: str) -> list[SocialPost]:
    # XHS API requires x-s/x-t cryptographic signatures; use Playwright scraping instead
    return _scrape_xhs_via_playwright(inp, cookie)


_CHROME_PATHS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",
]


def _find_chrome() -> str:
    from pathlib import Path
    for p in _CHROME_PATHS:
        if Path(p).exists():
            return p
    return ""


def _scrape_xhs_via_playwright(inp: SocialSearchInput, cookie: str) -> list[SocialPost]:
    """Use real Chrome (non-headless) to bypass XHS bot detection and extract post links."""
    import asyncio

    chrome_path = _find_chrome()
    if not chrome_path:
        logger.warning("Chrome not found, skipping XHS scrape")
        return []

    if not _chrome_lock.acquire(timeout=30):
        logger.warning("chrome lock timeout, skipping XHS scrape")
        return []

    async def _scrape():
        from playwright.async_api import async_playwright

        search_url = (
            f"https://www.xiaohongshu.com/search_result"
            f"?keyword={quote(inp.keyword)}&source=web_search_result_notes"
        )

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                executable_path=chrome_path,
                headless=False,
                args=[
                    "--window-position=-2000,0",  # 默认偏离屏幕
                    "--window-size=1280,800",
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
            )
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                ),
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
            )

            xhs_cookies = _parse_cookie_str(cookie, "xiaohongshu.com")
            if xhs_cookies:
                await context.add_cookies(xhs_cookies)

            page = await context.new_page()
            await page.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
            )

            try:
                await page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
                try:
                    await page.wait_for_load_state("networkidle", timeout=15000)
                except Exception:
                    await page.wait_for_timeout(3000)

                # 检测是否需要登录（无帖子内容 = 登录墙）
                posts_data = await _extract_xhs_posts(page)
                if not posts_data:
                    # 把窗口移到屏幕上，提示用户扫码
                    await page.evaluate("window.moveTo(100, 100)")
                    print("   🔐 小红书需要扫码登录，请在弹出的浏览器中完成（最多等60秒，关闭可跳过）...")

                    login_done = asyncio.Event()
                    page_closed = asyncio.Event()

                    def _on_response(response):
                        if any(s in response.url for s in ["/api/sns/web/v2/user/me", "/api/sns/web/v1/user/selfinfo"]):
                            if response.status == 200:
                                login_done.set()

                    page.on("response", _on_response)
                    page.on("close", lambda: page_closed.set())
                    context.on("close", lambda: page_closed.set())

                    # 等待登录或关闭，最多60秒
                    for _ in range(60):
                        if login_done.is_set() or page_closed.is_set():
                            break
                        await asyncio.sleep(1)

                    if login_done.is_set():
                        print("   ✅ 登录成功，正在提取 Cookie 并搜索...")
                        await asyncio.sleep(1)
                        # 保存新 Cookie 到 .env
                        new_cookies = await context.cookies()
                        xhs_kv = {c["name"]: c["value"] for c in new_cookies if "xiaohongshu.com" in c.get("domain", "")}
                        if xhs_kv:
                            from pathlib import Path as _Path
                            from dotenv import set_key as _set_key
                            _env = str(_Path(__file__).parent.parent.parent / ".env")
                            cookie_str = "; ".join(f"{k}={v}" for k, v in xhs_kv.items())
                            _set_key(_env, "XHS_COOKIE", cookie_str)
                            os.environ["XHS_COOKIE"] = cookie_str
                        # 重新导航到搜索页
                        await page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
                        try:
                            await page.wait_for_load_state("networkidle", timeout=15000)
                        except Exception:
                            await page.wait_for_timeout(3000)
                        posts_data = await _extract_xhs_posts(page)
                    else:
                        print("   ℹ️  跳过小红书登录")

                posts = []
                for item in posts_data[: inp.limit]:
                    url = item.get("url", "")
                    if url:
                        posts.append(SocialPost(
                            platform="xiaohongshu",
                            title=item.get("title") or "小红书帖子",
                            content="", author="", likes=0, comments=0,
                            tags=[], top_comments=[], url=url,
                        ))
                logger.warning("xhs scraped %d posts", len(posts))
                return posts
            except Exception as e:
                logger.warning("xhs chrome scrape failed: %s", e)
                return []
            finally:
                try:
                    await browser.close()
                except Exception:
                    pass

    try:
        return asyncio.run(_scrape())
    except Exception as e:
        logger.warning("xhs chrome runner failed: %s", e)
        return []
    finally:
        _chrome_lock.release()


async def _extract_xhs_posts(page) -> list[dict]:
    """从已加载的 XHS 页面提取帖子链接。"""
    try:
        return await page.evaluate("""() => {
            const results = [];
            const seen = new Set();
            document.querySelectorAll('a[href]').forEach(a => {
                const href = a.href || '';
                if (!href.includes('xiaohongshu.com')) return;
                const isPost = href.includes('/explore/')
                    || href.includes('/discovery/item/')
                    || /xiaohongshu\\.com\\/[0-9a-f]{24}/.test(href);
                if (isPost && !seen.has(href)) {
                    seen.add(href);
                    const title = (a.closest('section,div[class]')
                        ?.querySelector('[class*="title"],[class*="desc"],span')
                        ?.textContent || a.textContent || '').trim().slice(0, 80);
                    results.push({ url: href, title });
                }
            });
            return results;
        }""")
    except Exception:
        return []


def _parse_cookie_str(cookie_str: str, domain: str) -> list[dict]:
    """Parse 'key=value; key=value' string into Playwright cookie dicts."""
    cookies = []
    for part in cookie_str.split(";"):
        part = part.strip()
        if "=" in part:
            name, _, value = part.partition("=")
            name = name.strip()
            value = value.strip()
            if name:
                cookies.append({
                    "name": name,
                    "value": value,
                    "domain": f".{domain}",
                    "path": "/",
                })
    return cookies


def _fetch_douyin_posts(inp: SocialSearchInput, cookie: str) -> list[SocialPost]:
    # Douyin API blocks bots with 403; use Playwright scraping instead
    return _scrape_douyin_via_playwright(inp, cookie)


def _scrape_douyin_via_playwright(inp: SocialSearchInput, cookie: str) -> list[SocialPost]:
    """Use real Chrome (non-headless) to load Douyin search and extract video links."""
    import asyncio

    chrome_path = _find_chrome()
    if not chrome_path:
        logger.warning("Chrome not found, skipping Douyin scrape")
        return []

    # 等待锁：确保不与登录窗口或其他抓取同时启动 Chrome
    if not _chrome_lock.acquire(timeout=30):
        logger.warning("chrome lock timeout, skipping Douyin scrape")
        return []

    async def _scrape():
        from playwright.async_api import async_playwright

        search_url = f"https://www.douyin.com/search/{quote(inp.keyword)}?type=video"

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                executable_path=chrome_path,
                headless=False,
                args=[
                    "--window-position=-2000,0",
                    "--window-size=1280,800",
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
            )
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                ),
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
            )
            await context.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
            )

            douyin_cookies = _parse_cookie_str(cookie, "douyin.com")
            if douyin_cookies:
                await context.add_cookies(douyin_cookies)

            page = await context.new_page()
            try:
                await page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
                try:
                    await page.wait_for_selector(
                        "a[href*='/video/'], .video-card",
                        timeout=10000,
                    )
                except Exception:
                    try:
                        await page.wait_for_timeout(2000)
                    except Exception:
                        pass  # page may have been closed by redirect

                posts_data = await page.evaluate("""() => {
                    const results = [];
                    const seen = new Set();
                    document.querySelectorAll('a[href*="/video/"]').forEach(a => {
                        const href = a.href;
                        if (!href || seen.has(href)) return;
                        // Filter to /video/{numeric_id} pattern
                        if (!/\/video\/\d+/.test(href)) return;
                        seen.add(href);
                        const title = (a.querySelector('[class*="title"], span')?.textContent || '').trim().slice(0, 80);
                        results.push({ url: href, title: title });
                    });
                    return results;
                }""")

                posts = []
                for item in posts_data[: inp.limit]:
                    url = item.get("url", "")
                    if not url:
                        continue
                    posts.append(SocialPost(
                        platform="douyin",
                        title=item.get("title") or "抖音视频",
                        content="",
                        author="",
                        likes=0,
                        comments=0,
                        tags=[],
                        top_comments=[],
                        url=url,
                    ))
                logger.info("douyin playwright scraped %d posts", len(posts))
                return posts
            except Exception as e:
                logger.warning("douyin playwright scrape failed: %s", e)
                return []
            finally:
                await browser.close()

    try:
        return asyncio.run(_scrape())
    except Exception as e:
        logger.warning("douyin playwright runner failed: %s", e)
        return []
    finally:
        _chrome_lock.release()


# ── 备用：微博 / 微信公众号 / 综合搜索 ────────────────────────────────────────

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"


def _search_via_web(inp: SocialSearchInput) -> list[SocialPost]:
    """XHS/抖音不可用时，依次尝试搜狗微信公众号、微博（via Bing）、Bing 综合搜索。"""
    keyword = inp.keyword
    posts: list[SocialPost] = []

    posts += _sogou_wechat(keyword, inp.limit)
    if len(posts) < inp.limit:
        posts += _bing_weibo(keyword, inp.limit - len(posts))
    if len(posts) < inp.limit:
        posts += _bing(keyword, inp, inp.limit - len(posts))

    logger.info("fallback web search: %d results for '%s'", len(posts), keyword)
    return posts[:inp.limit]


def _sogou_wechat(keyword: str, limit: int) -> list[SocialPost]:
    """搜狗微信文章搜索 —— 返回 mp.weixin.qq.com 直链。"""
    import httpx, re, base64
    try:
        resp = httpx.get(
            "https://weixin.sogou.com/weixin",
            params={"type": "2", "query": keyword, "ie": "utf8"},
            headers={
                "user-agent": _UA,
                "accept-language": "zh-CN,zh;q=0.9",
                "referer": "https://weixin.sogou.com/",
            },
            timeout=10, follow_redirects=True,
        )
        posts: list[SocialPost] = []

        # 方式一：直接找 mp.weixin.qq.com 链接
        direct = re.findall(r'"(https://mp\.weixin\.qq\.com/[^"]+)"', resp.text)
        titles = re.findall(r'<h3[^>]*>.*?<a[^>]*>(.*?)</a>', resp.text, re.DOTALL)
        for i, url in enumerate(direct[:limit]):
            title_raw = titles[i] if i < len(titles) else ""
            title = re.sub(r"<[^>]+>", "", title_raw).strip()[:80] or "公众号文章"
            posts.append(SocialPost(
                platform="xiaohongshu",
                title=f"[公众号] {title}",
                content="", author="", likes=0, comments=0,
                tags=[], top_comments=[], url=url,
            ))

        # 方式二：解码搜狗跳转链接（url 参数为 base64）
        if not posts:
            for raw_link in re.findall(r'href="(/link\?url=[^"]+)"', resp.text)[:limit]:
                m = re.search(r'url=([^&"]+)', raw_link)
                if not m:
                    continue
                from urllib.parse import unquote
                encoded = unquote(m.group(1))
                # 尝试 base64 解码
                try:
                    real_url = base64.b64decode(encoded + "==").decode("utf-8", errors="ignore")
                    if "mp.weixin.qq.com" not in real_url:
                        real_url = encoded
                except Exception:
                    real_url = encoded
                if "mp.weixin.qq.com" in real_url:
                    posts.append(SocialPost(
                        platform="xiaohongshu",
                        title="[公众号] 相关文章",
                        content="", author="", likes=0, comments=0,
                        tags=[], top_comments=[], url=real_url,
                    ))

        logger.info("sogou wechat: %d articles (status=%d)", len(posts), resp.status_code)
        return posts[:limit]
    except Exception as e:
        logger.warning("sogou wechat failed: %s", e)
        return []


def _weibo_search(keyword: str, limit: int) -> list[SocialPost]:
    """微博手机端 API 搜索（无需登录，可获取公开帖子）。"""
    import httpx, re
    try:
        # containerid 内部的 = 和 & 需要预先编码，避免 httpx 二次编码
        url = (
            "https://m.weibo.cn/api/container/getIndex"
            f"?containerid=100103type%3D1%26q%3D{quote(keyword)}"
            "&page_type=searchall"
        )
        resp = httpx.get(
            url,
            headers={
                "user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 15_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148",
                "referer": "https://m.weibo.cn/",
                "accept": "application/json, text/plain, */*",
                "accept-language": "zh-CN,zh;q=0.9",
            },
            timeout=10,
            follow_redirects=True,
        )
        if resp.status_code != 200 or "application/json" not in resp.headers.get("content-type", ""):
            logger.warning("weibo mobile api bad response: status=%d content-type=%s body=%r",
                           resp.status_code, resp.headers.get("content-type"), resp.text[:200])
            return []
        data = resp.json()
        posts: list[SocialPost] = []
        cards = data.get("data", {}).get("cards", [])
        for card in cards:
            mblog = card.get("mblog") or {}
            if not mblog:
                for sub in card.get("card_group", []):
                    mblog = sub.get("mblog") or {}
                    if mblog:
                        break
            if not mblog:
                continue
            bid = mblog.get("bid", "")
            uid = str(mblog.get("user", {}).get("id", ""))
            if not bid or not uid:
                continue
            url = f"https://weibo.com/{uid}/{bid}"
            raw_text = mblog.get("text", "")
            title = re.sub(r"<[^>]+>", "", raw_text).strip()[:80] or "微博帖子"
            posts.append(SocialPost(
                platform="douyin",
                title=f"[微博] {title}",
                content="", author="", likes=0, comments=0,
                tags=[], top_comments=[], url=url,
            ))
            if len(posts) >= limit:
                break
        if not posts:
            logger.warning("weibo mobile api: 0 posts (ok=%s, cards=%d)", data.get("ok"), len(cards))
        else:
            logger.info("weibo mobile api: %d posts", len(posts))
        return posts
    except Exception as e:
        logger.warning("weibo mobile api failed: %s", e)
        return []


def _bing_weibo(keyword: str, limit: int) -> list[SocialPost]:
    """微博搜索（优先直搜，备用 Bing site:weibo.com）。"""
    posts = _weibo_search(keyword, limit)
    if posts:
        return posts
    # 备用：Bing 搜索，提取 cite 里含 weibo.com 的条目对应的跳转链接
    import httpx, re
    try:
        resp = httpx.get(
            "https://cn.bing.com/search",
            params={"q": f"site:weibo.com {keyword}", "setlang": "zh-CN"},
            headers={"user-agent": _UA, "accept-language": "zh-CN,zh;q=0.9"},
            timeout=10, follow_redirects=True,
        )
        # 找含 weibo.com 的 cite，向上找同一结果块里的 h2 a href
        blocks = re.findall(
            r'(<li[^>]*class="b_algo"[^>]*>.*?</li>)',
            resp.text, re.DOTALL,
        )
        seen: set[str] = set()
        result: list[SocialPost] = []
        for block in blocks:
            if "weibo.com" not in block:
                continue
            m = re.search(r'<h2[^>]*>.*?href="([^"]+)"[^>]*>(.*?)</a>', block, re.DOTALL)
            if not m:
                continue
            url, raw_title = m.group(1), m.group(2)
            if url in seen:
                continue
            seen.add(url)
            title = re.sub(r"<[^>]+>", "", raw_title).strip()[:80] or "微博帖子"
            result.append(SocialPost(
                platform="douyin",
                title=f"[微博] {title}",
                content="", author="", likes=0, comments=0,
                tags=[], top_comments=[], url=url,
            ))
            if len(result) >= limit:
                break
        logger.info("bing_weibo fallback: %d posts", len(result))
        return result
    except Exception as e:
        logger.warning("bing_weibo fallback failed: %s", e)
        return []


def _bing(keyword: str, inp: SocialSearchInput, limit: int) -> list[SocialPost]:
    """Bing 综合搜索兜底，过滤掉搜索引擎自身域名。"""
    import httpx, re
    try:
        resp = httpx.get(
            "https://cn.bing.com/search",
            params={"q": f"{keyword} 推荐 评价", "setlang": "zh-CN", "count": limit + 5},
            headers={"user-agent": _UA, "accept-language": "zh-CN,zh;q=0.9"},
            timeout=10, follow_redirects=True,
        )
        skip = ("bing.com", "microsoft.com", "google.com")
        # Bing 结果链接在 <h2><a href="...">
        items = re.findall(r'<h2[^>]*><a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>.*?<p[^>]*>(.*?)</p>',
                           resp.text, re.DOTALL)
        posts: list[SocialPost] = []
        seen: set[str] = set()
        for url, raw_title, raw_body in items:
            if url in seen or any(d in url for d in skip):
                continue
            seen.add(url)
            title = re.sub(r"<[^>]+>", "", raw_title).strip()[:80]
            body = re.sub(r"<[^>]+>", "", raw_body).strip()[:200]
            posts.append(SocialPost(
                platform=inp.platform,
                title=title, content=body, author="",
                likes=0, comments=0, tags=_extract_tags(title + body),
                top_comments=[], url=url,
            ))
            if len(posts) >= limit:
                break
        logger.info("bing: %d results", len(posts))
        return posts
    except Exception as e:
        logger.warning("bing failed: %s", e)
        return []


def _extract_tags(text: str) -> list[str]:
    import re
    return re.findall(r"#(\w+)", text)[:5]

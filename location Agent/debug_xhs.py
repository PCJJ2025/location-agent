"""测试：用真实 Chrome（非无头）注入 Cookie 访问 XHS 搜索"""
import asyncio
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")
XHS_COOKIE = os.environ.get("XHS_COOKIE", "")

CHROME_PATH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
if not Path(CHROME_PATH).exists():
    print("❌ 找不到 Chrome，请确认已安装 Google Chrome")
    exit(1)

async def test():
    from playwright.async_api import async_playwright

    keyword = "西安回民街肉夹馍"
    search_url = f"https://www.xiaohongshu.com/search_result?keyword={keyword}&source=web_search_result_notes"

    async with async_playwright() as pw:
        # 用真实 Chrome，窗口移到屏幕外（用户不会看到）
        browser = await pw.chromium.launch(
            executable_path=CHROME_PATH,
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
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
        )

        # 注入 Cookie
        cookies = []
        for part in XHS_COOKIE.split(";"):
            part = part.strip()
            if "=" in part:
                name, _, value = part.partition("=")
                name = name.strip(); value = value.strip()
                if name:
                    cookies.append({"name": name, "value": value, "domain": ".xiaohongshu.com", "path": "/"})
        await context.add_cookies(cookies)
        print(f"✅ 注入 {len(cookies)} 个 Cookie")

        page = await context.new_page()
        await page.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined});")

        print(f"\n🔍 访问搜索页...")
        await page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
        print(f"   标题: {await page.title()}")
        print(f"   URL: {page.url}")

        print("\n⏳ 等待内容渲染（最多20秒）...")
        try:
            await page.wait_for_selector("section.note-item, a[href*='/explore/']", timeout=20000)
            print("   ✅ 找到内容！")
        except Exception:
            print("   ⚠️  超时，继续统计...")
            await page.wait_for_timeout(3000)

        counts = await page.evaluate("""() => ({
            noteItems: document.querySelectorAll('section.note-item').length,
            exploreLinks: document.querySelectorAll('a[href*="/explore/"]').length,
            bodyText: document.body?.innerText?.slice(0, 200) || ''
        })""")
        print(f"\n📊 结果:")
        print(f"   note-item 数量: {counts['noteItems']}")
        print(f"   /explore/ 链接数量: {counts['exploreLinks']}")
        print(f"   页面文字: {counts['bodyText'][:150]}")

        if counts['exploreLinks'] > 0:
            links = await page.evaluate("""() => {
                const r = [];
                document.querySelectorAll('a[href*="/explore/"]').forEach(a => {
                    r.push({ url: a.href, title: (a.textContent||'').trim().slice(0,50) });
                });
                return r.slice(0, 5);
            }""")
            print("\n🔗 帖子链接：")
            for i, l in enumerate(links, 1):
                print(f"   {i}. {l['title'] or '（无标题）'}")
                print(f"      {l['url']}")

        await browser.close()

asyncio.run(test())

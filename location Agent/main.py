"""
Location Agent 入口。
用法：ANTHROPIC_API_KEY=sk-ant-... AMAP_API_KEY=your-key python3 main.py
"""

import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv, set_key

ENV_FILE = Path(__file__).parent / ".env"

load_dotenv(ENV_FILE)

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)

if os.environ.get("DEBUG"):
    logging.getLogger("location_agent").setLevel(logging.DEBUG)


# ── 环境变量检查 ───────────────────────────────────────────────────────────────

def check_env():
    missing = []
    if not os.environ.get("ANTHROPIC_API_KEY"):
        missing.append("ANTHROPIC_API_KEY")
    if not os.environ.get("AMAP_API_KEY"):
        missing.append("AMAP_API_KEY（高德地图 API Key，https://lbs.amap.com 免费申请）")
    if missing:
        print("❌ 缺少以下环境变量：")
        for m in missing:
            print(f"   - {m}")
        print("\n请在 .env 文件中配置，参考 .env.example")
        sys.exit(1)


# ── Cookie 配置 ───────────────────────────────────────────────────────────────

COOKIE_TARGETS = {
    "XHS_COOKIE": {
        "name": "小红书",
        "domains": [".xiaohongshu.com", "www.xiaohongshu.com"],
        "required": ["web_session"],
        # 用这个接口验证登录态：返回 success=true 说明有效
        "validate_url": "https://edith.xiaohongshu.com/api/sns/web/v2/user/me",
        "validate_method": "GET",
        "valid_check": lambda r: r.get("success") is True or r.get("code") == 0,
    },
    "DOUYIN_COOKIE": {
        "name": "抖音",
        "domains": [".douyin.com", "www.douyin.com"],
        "required": ["ttwid"],
        "validate_url": "https://www.douyin.com/aweme/v1/web/user/profile/self/",
        "validate_method": "GET",
        "valid_check": lambda r: r.get("status_code") == 0,
    },
}

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"


# ── Cookie 有效性验证 ─────────────────────────────────────────────────────────

def _is_cookie_valid(env_key: str) -> bool:
    """向平台发一个轻量请求，验证 Cookie 是否仍有效（未过期）。"""
    cookie_str = os.environ.get(env_key, "")
    if not cookie_str:
        return False

    cfg = COOKIE_TARGETS[env_key]
    try:
        import httpx
        headers = {
            "cookie": cookie_str,
            "user-agent": _UA,
            "referer": f"https://www.{'xiaohongshu' if 'XHS' in env_key else 'douyin'}.com/",
        }
        resp = httpx.request(
            cfg["validate_method"],
            cfg["validate_url"],
            headers=headers,
            timeout=8,
            follow_redirects=False,
        )
        # 被重定向到登录页 → 已过期
        if resp.status_code in (301, 302, 303):
            return False
        # 401 / 403 → 已过期
        if resp.status_code in (401, 403):
            return False
        # 尝试解析 JSON 并用平台自定义的校验函数判断
        if resp.status_code == 200:
            try:
                return cfg["valid_check"](resp.json())
            except Exception:
                # 解析失败但返回 200，保守认为有效
                return True
        return False
    except Exception:
        # 网络超时等异常，保守跳过验证
        return True


# ── Cookie 从 Chrome 提取 ─────────────────────────────────────────────────────

def _extract_cookie_from_chrome(domains: list, required: list) -> str:
    """
    从 Chrome 本地数据库读取指定域名的 Cookie。
    通过先复制数据库文件到临时目录的方式绕过 Chrome 的文件锁，
    无需关闭 Chrome 即可读取。
    """
    try:
        import browser_cookie3
    except ImportError:
        return ""

    import shutil
    import tempfile

    # Chrome Cookie 数据库路径（macOS）
    chrome_cookie_path = Path.home() / "Library/Application Support/Google/Chrome/Default/Cookies"
    if not chrome_cookie_path.exists():
        # 兼容 Chrome Canary / 其他 profile
        for alt in [
            Path.home() / "Library/Application Support/Google/Chrome Canary/Default/Cookies",
            Path.home() / "Library/Application Support/Chromium/Default/Cookies",
        ]:
            if alt.exists():
                chrome_cookie_path = alt
                break

    # 把数据库复制到临时文件，绕过文件锁
    tmp_dir = tempfile.mkdtemp()
    tmp_cookie = Path(tmp_dir) / "Cookies"
    try:
        shutil.copy2(chrome_cookie_path, tmp_cookie)
    except Exception:
        pass  # 复制失败则退回原路径，让 browser_cookie3 自己处理

    all_cookies: dict[str, str] = {}
    for domain in domains:
        try:
            # 临时替换环境变量让 browser_cookie3 读副本
            original = os.environ.get("BROWSER_COOKIE3_CHROME_COOKIE_PATH")
            os.environ["BROWSER_COOKIE3_CHROME_COOKIE_PATH"] = str(tmp_cookie)
            try:
                for c in browser_cookie3.chrome(domain_name=domain):
                    all_cookies[c.name] = c.value
            finally:
                if original is None:
                    os.environ.pop("BROWSER_COOKIE3_CHROME_COOKIE_PATH", None)
                else:
                    os.environ["BROWSER_COOKIE3_CHROME_COOKIE_PATH"] = original
        except Exception:
            # 环境变量方式不支持时，直接读（可能需要 Chrome 关闭）
            try:
                for c in browser_cookie3.chrome(domain_name=domain):
                    all_cookies[c.name] = c.value
            except Exception as e:
                if "database is locked" in str(e).lower():
                    print("\n⚠️  无法读取 Chrome 数据库，请完全退出 Chrome 后重试。")
                    return ""

    shutil.rmtree(tmp_dir, ignore_errors=True)

    if not any(k in all_cookies for k in required):
        return ""

    return "; ".join(f"{k}={v}" for k, v in all_cookies.items())


LOGIN_URLS = {
    "XHS_COOKIE":    "https://www.xiaohongshu.com",
    "DOUYIN_COOKIE": "https://www.douyin.com",
}
LOGIN_SIGNALS = {
    "XHS_COOKIE": [
        "/api/sns/web/v2/user/me", "/api/sns/web/v1/user/selfinfo",
        "/api/sns/web/v1/feed",   "/api/sns/web/v1/homefeed",
    ],
    "DOUYIN_COOKIE": [
        "/aweme/v1/web/user/profile/self", "/passport/web/account/info",
        "/passport/user/info",             "/aweme/v1/web/tab/feed",
    ],
}


def _do_fetch(platforms: list[tuple[str, dict]]) -> list[str]:
    """
    两步策略：
    1. 先用 browser_cookie3 从 Chrome 读取已有 Cookie（Chrome 可以开着）。
    2. 若读不到（真正未登录），再用独立 Chromium 打开登录页，等用户扫码后提取。
    """
    updated = []

    for env_key, cfg in platforms:
        name = cfg["name"]

        # ── 第一步：尝试从已运行的 Chrome 直接读取 ──────────────────────────────
        print(f"\n📡 尝试从 Chrome 读取 {name} Cookie...", end=" ", flush=True)
        cookie_str = _extract_cookie_from_chrome(cfg["domains"], cfg["required"])
        if cookie_str:
            set_key(str(ENV_FILE), env_key, cookie_str)
            os.environ[env_key] = cookie_str
            print(f"✅ 成功！")
            updated.append(name)
            continue

        # ── 第二步：未读到，说明 Chrome 里没有登录态，打开独立浏览器登录 ─────────
        print(f"未找到，需要登录")
        print(f"   🌐 将打开浏览器登录页，请扫码登录 {name}...")
        import asyncio
        cookie_str = asyncio.run(_browser_login(env_key, cfg))
        if cookie_str:
            set_key(str(ENV_FILE), env_key, cookie_str)
            os.environ[env_key] = cookie_str
            print(f"   🎉 {name} Cookie 已保存！")
            updated.append(name)
        else:
            print(f"   ❌ {name} 登录未完成，跳过")

    # 通知 search_social 等待线程：登录流程已结束（成功或关闭），无需继续等待
    os.environ["_AGENT_LOGIN_DONE"] = "1"
    return updated


async def _browser_login(env_key: str, cfg: dict) -> str:
    """用独立的 Chromium 打开登录页，等用户扫码，返回提取到的 Cookie 字符串。"""
    import asyncio as _asyncio
    from playwright.async_api import async_playwright

    base_keyword = cfg["domains"][0].lstrip(".").split(".")[0]

    async with async_playwright() as p:
        # 用临时 profile 的 Chromium，不依赖用户 Chrome，不需要关闭 Chrome
        browser = await p.chromium.launch(
            headless=False,
            args=[
                "--no-first-run",
                "--disable-blink-features=AutomationControlled",
                "--disable-infobars",
            ],
        )
        context = await browser.new_context(
            user_agent=_UA,
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            viewport={"width": 1280, "height": 800},
        )
        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'plugins',   { get: () => [1,2,3,4,5] });
            Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN','zh','en'] });
            window.chrome = { runtime: {} };
        """)

        login_event = _asyncio.Event()
        browser_closed = _asyncio.Event()

        def on_response(response):
            if login_event.is_set():
                return
            for signal in LOGIN_SIGNALS[env_key]:
                if signal in response.url and response.status == 200:
                    login_event.set()

        page = await context.new_page()
        page.on("response", on_response)
        # 用户关闭浏览器窗口时立即退出等待
        page.on("close", lambda: browser_closed.set())
        context.on("close", lambda: browser_closed.set())

        try:
            await page.goto(LOGIN_URLS[env_key], wait_until="domcontentloaded")
            await page.bring_to_front()
        except Exception:
            # 页面在导航期间被关闭
            browser_closed.set()

        if not browser_closed.is_set():
            print(f"   ⏳ 请在弹出的浏览器中扫码登录，登录成功后自动继续（关闭窗口可跳过）...")
            while not login_event.is_set() and not browser_closed.is_set():
                await _asyncio.sleep(0.3)

        if browser_closed.is_set() and not login_event.is_set():
            print(f"   ℹ️  登录窗口已关闭，将使用其他数据源")
            os.environ["_AGENT_LOGIN_DONE"] = "1"  # 立即通知搜索线程停止等待
            try:
                await browser.close()
            except Exception:
                pass
            return ""

        print(f"   ✅ 检测到登录！正在提取 Cookie...")
        try:
            await page.wait_for_timeout(1000)
            cookies = await context.cookies()
        except Exception:
            cookies = []
        domain_cookies = {
            c["name"]: c["value"]
            for c in cookies
            if base_keyword in c.get("domain", "")
        }
        try:
            await browser.close()
        except Exception:
            pass

    if not domain_cookies:
        return ""
    return "; ".join(f"{k}={v}" for k, v in domain_cookies.items())


# ── 主流程 ────────────────────────────────────────────────────────────────────

def main():
    check_env()

    from location_agent import LocationOrchestrator
    orchestrator = LocationOrchestrator()

    print("=" * 60)
    print("🗺️  Location Agent — 本地生活智能推荐")
    print("=" * 60)
    print("示例：")
    print("  • 北京三里屯附近有什么好吃的火锅推荐？")
    print("  • 上海静安区南京西路约会吃饭去哪里比较好")
    print("  • 成都宽窄巷子周边的剧本杀推荐")
    print("  • 深圳南山区性价比高的甜品店")
    print("输入 'quit' 退出\n")

    # 检查 Cookie 状态（不阻塞，不触发登录）
    unavailable = []
    for env_key, cfg in COOKIE_TARGETS.items():
        if not os.environ.get(env_key):
            unavailable.append((cfg["name"], "未配置"))
        elif not _is_cookie_valid(env_key):
            unavailable.append((cfg["name"], "已过期"))
    if unavailable:
        for name, reason in unavailable:
            print(f"⚠️  {name} Cookie {reason}")
        print("   社媒搜索将使用微博/公众号备用数据源。运行 /get-cookies 可更新 Cookie。\n")

    while True:
        try:
            user_input = input("你: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break

        if not user_input:
            continue
        if user_input.lower() in ("quit", "exit", "退出", "q"):
            print("再见！")
            break

        print()
        result = orchestrator.run(user_input)
        print(f"\n{result}\n")
        print("-" * 60)


def auto_fetch_cookies_blocking():
    """同步阻塞版：等待所有平台登录完成后退出（供 skill 调用）。"""
    missing, expired = [], []
    for env_key, cfg in COOKIE_TARGETS.items():
        if not os.environ.get(env_key):
            missing.append((env_key, cfg))
        else:
            print(f"🔍 验证 {cfg['name']} Cookie...", end=" ", flush=True)
            if _is_cookie_valid(env_key):
                print("✅ 有效")
            else:
                print("⚠️  已过期")
                expired.append((env_key, cfg))

    need_update = missing + expired
    already_valid = [cfg["name"] for env_key, cfg in COOKIE_TARGETS.items()
                     if (env_key, cfg) not in need_update]

    if not need_update:
        print("\n✅ 所有平台 Cookie 均有效，无需更新。")
        return

    updated = _do_fetch(need_update)
    all_ok = already_valid + updated
    skipped = [cfg["name"] for env_key, cfg in need_update if cfg["name"] not in updated]

    print()
    if all_ok:
        print(f"✅ 可用平台：{', '.join(all_ok)}")
    if skipped:
        print(f"⚠️  跳过平台：{', '.join(skipped)}（搜索时将自动使用微博/公众号等备用数据源）")
    if not all_ok:
        print("😕 所有平台均未能获取 Cookie，将使用备用数据源。")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--get-cookies":
        check_env()
        auto_fetch_cookies_blocking()
    else:
        main()

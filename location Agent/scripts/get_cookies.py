"""
Cookie 自动提取工具。

从 Chrome 本地数据库读取小红书/抖音的登录 Cookie，
自动写入项目根目录的 .env 文件。

使用方法：
  python3 scripts/get_cookies.py

前提：
  1. 已安装 Chrome 浏览器
  2. Chrome 中已登录小红书 / 抖音（网页版）
  3. 运行时 Chrome 必须完全关闭（否则数据库被锁）
"""

import os
import re
import sys
from pathlib import Path

# ── 配置 ──────────────────────────────────────────────────────────────────────

TARGETS = {
    "xiaohongshu": {
        "env_key": "XHS_COOKIE",
        "domains": [".xiaohongshu.com", "www.xiaohongshu.com"],
        "required_keys": ["web_session"],   # 必须包含的关键 Cookie，否则视为未登录
    },
    "douyin": {
        "env_key": "DOUYIN_COOKIE",
        "domains": [".douyin.com", "www.douyin.com"],
        "required_keys": ["ttwid"],
    },
}

ENV_FILE = Path(__file__).parent.parent / ".env"


# ── 核心逻辑 ──────────────────────────────────────────────────────────────────

def extract_cookies(platform: str) -> str:
    """从 Chrome 提取指定平台的 Cookie，返回 'key=value; key=value' 格式字符串。"""
    try:
        import browser_cookie3
    except ImportError:
        print("❌ 缺少依赖，请先运行：pip3 install browser-cookie3")
        sys.exit(1)

    cfg = TARGETS[platform]
    all_cookies: dict[str, str] = {}

    for domain in cfg["domains"]:
        try:
            jar = browser_cookie3.chrome(domain_name=domain)
            for c in jar:
                all_cookies[c.name] = c.value
        except Exception as e:
            # 常见原因：Chrome 未关闭导致数据库锁定
            if "database is locked" in str(e).lower():
                print(f"\n⚠️  Chrome 数据库被锁定，请完全关闭 Chrome 后重试。")
                print("   （退出所有 Chrome 窗口，等待 3 秒再运行此脚本）")
                sys.exit(1)
            pass

    if not all_cookies:
        return ""

    # 检查是否包含必要的登录态 Cookie
    required = cfg["required_keys"]
    if not any(k in all_cookies for k in required):
        return ""

    return "; ".join(f"{k}={v}" for k, v in all_cookies.items())


def update_env(key: str, value: str):
    """将指定 key 写入（或更新）.env 文件。"""
    if not ENV_FILE.exists():
        ENV_FILE.write_text("")

    content = ENV_FILE.read_text(encoding="utf-8")
    pattern = rf"^{re.escape(key)}\s*=.*$"

    new_line = f"{key}={value}"
    if re.search(pattern, content, flags=re.MULTILINE):
        # 已有该 key，替换
        content = re.sub(pattern, new_line, content, flags=re.MULTILINE)
    else:
        # 没有该 key，追加
        content = content.rstrip("\n") + f"\n{new_line}\n"

    ENV_FILE.write_text(content, encoding="utf-8")


# ── 主流程 ────────────────────────────────────────────────────────────────────

def main():
    print("=" * 55)
    print("🍪  Location Agent — Cookie 自动提取工具")
    print("=" * 55)
    print()
    print("⚠️  请确认：")
    print("   1. Chrome 中已登录小红书 / 抖音网页版")
    print("   2. Chrome 已完全退出（所有窗口关闭）")
    print()
    input("确认以上条件后，按回车键开始提取...")
    print()

    success_count = 0

    for platform, cfg in TARGETS.items():
        platform_name = "小红书" if platform == "xiaohongshu" else "抖音"
        print(f"📡 正在读取 {platform_name} Cookie...", end=" ", flush=True)

        cookie_str = extract_cookies(platform)

        if not cookie_str:
            print(f"❌ 未找到（可能未登录 {platform_name} 网页版）")
            continue

        update_env(cfg["env_key"], cookie_str)
        preview = cookie_str[:60] + "..." if len(cookie_str) > 60 else cookie_str
        print(f"✅ 成功！")
        print(f"   {cfg['env_key']}={preview}")
        success_count += 1

    print()
    if success_count > 0:
        print(f"🎉 已将 {success_count} 个平台的 Cookie 写入 {ENV_FILE.name}")
        print(f"   文件位置：{ENV_FILE}")
        print()
        print("现在可以运行：python3 main.py")
    else:
        print("😕 未提取到任何 Cookie，请确认已在 Chrome 网页版登录对应平台。")
        print()
        print("手动操作步骤：")
        print("  1. 用 Chrome 打开 https://www.xiaohongshu.com 并登录")
        print("  2. 打开 https://www.douyin.com 并登录")
        print("  3. 完全退出 Chrome（Command+Q）")
        print("  4. 重新运行此脚本")


if __name__ == "__main__":
    main()

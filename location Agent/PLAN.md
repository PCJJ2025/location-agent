# Location Agent — 规划文档

## 目标
构建一个多 Agent 智能体系统，能够：
1. 获取当前定位或用户输入的位置
2. 从美团、高德地图抓取附近店铺评分、评论
3. 从小红书、抖音检索该地点的热门帖子和评论
4. 综合所有信息，推荐附近娱乐设施（饭店、甜品店、剧本杀等）

---

## 参考：LEARN AGENT 结构
需要读取 `/Users/daidaixiaolaodi/AI/LEARN AGENT/` 了解：
- Agent 架构模式（orchestrator + sub-agents）
- 工具调用方式（tool use）
- 流式输出 / 对话管理

---

## 拟定 Agent 架构

### Orchestrator Agent（主控 Agent）
- 接收用户输入（位置 + 偏好类型）
- 协调各子 Agent 并行工作
- 汇总结果，生成最终推荐

### Sub-Agents

| Agent | 职责 | 数据源 |
|-------|------|--------|
| `LocationAgent` | 解析位置，获取经纬度 | 高德地图 Geocoding API |
| `MeituanAgent` | 搜索附近店铺，抓取评分/评论 | 美团 / 大众点评 API 或爬虫 |
| `MapAgent` | 高德地图 POI 搜索，获取商家基础信息 | 高德地图 POI API |
| `XHSAgent` | 小红书热门帖子搜索，抽取关键词和评论 | 小红书非官方 API / 爬虫 |
| `DouyinAgent` | 抖音热门视频/帖子，抽取评论情感 | 抖音非官方 API / 爬虫 |
| `RankingAgent` | 综合所有数据，对店铺打分排序 | 本地计算 |
| `RecommendAgent` | 生成自然语言推荐报告 | Claude LLM |

---

## 技术栈
- Python 3.11+
- Anthropic SDK（tool use + multi-agent）
- 高德地图开放平台 API（免费，需申请 key）
- 小红书 / 抖音：使用开源爬虫库（如 `ReelScraper`、`Douyin_TikTok_Download_API`）
- 美团：大众点评 API 或第三方聚合
- `asyncio` 并发执行多个 Agent

---

## 核心流程
```
用户输入位置/偏好
    ↓
LocationAgent → 经纬度
    ↓ (并行)
MeituanAgent + MapAgent + XHSAgent + DouyinAgent
    ↓
RankingAgent → 综合评分
    ↓
RecommendAgent → 自然语言推荐
```

---

## 待确认事项
1. LEARN AGENT 的具体代码结构（需要读取）
2. 是否有高德地图 / 美团 API key
3. 小红书 / 抖音是否优先用爬虫还是非官方 API
4. 推荐结果的输出形式（终端 / Web UI / 聊天界面）

---

## 执行步骤（当前 session）
- [ ] 读取 LEARN AGENT 代码结构
- [ ] 搭建项目目录结构
- [ ] 实现 LocationAgent（高德地图）
- [ ] 实现 MapAgent（POI 搜索）
- [ ] 实现 XHSAgent / DouyinAgent（爬虫）
- [ ] 实现 MeituanAgent（大众点评）
- [ ] 实现 RankingAgent + RecommendAgent
- [ ] 集成 Orchestrator
- [ ] 测试

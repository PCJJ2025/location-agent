"""
BaseWorker：每个 Worker 持有自己的工具子集，通过 ReAct 循环完成任务。
"""

import json
import logging
import os
from typing import Any, Optional

import anthropic

logger = logging.getLogger(__name__)

MAX_ITER = 8


class WorkerResult:
    def __init__(self, success: bool, data: Any, summary: str, error: Optional[str] = None):
        self.success = success
        self.data = data
        self.summary = summary
        self.error = error


class BaseWorker:
    name: str = "worker"
    system_prompt: str = "你是一个助手。"
    tool_definitions: list = []
    allowed_tools: list = []

    def __init__(self):
        self._client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))

    def dispatch(self, tool_name: str, tool_input: dict) -> str:
        from ..tool_registry import dispatch as registry_dispatch
        if self.allowed_tools and tool_name not in self.allowed_tools:
            logger.warning("[%s] blocked unauthorized tool=%s", self.name, tool_name)
            return json.dumps({"error": f"Worker {self.name} 无权调用工具 {tool_name}"})
        return registry_dispatch(tool_name, tool_input)

    def run(self, task: str, context: Optional[dict] = None) -> WorkerResult:
        system = self.system_prompt
        if context:
            system += f"\n\n前序步骤的结果（可直接使用其中的数据）：\n{json.dumps(context, ensure_ascii=False, default=str)}"

        messages = [{"role": "user", "content": task}]

        for i in range(MAX_ITER):
            resp = self._client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=4096,
                system=system,
                tools=self.tool_definitions,
                messages=messages,
            )
            logger.info("[%s] iter=%d stop=%s", self.name, i + 1, resp.stop_reason)
            messages.append({"role": "assistant", "content": resp.content})

            if resp.stop_reason == "end_turn":
                text = next((b.text for b in resp.content if b.type == "text"), "")
                return self._parse_result(text)

            if resp.stop_reason != "tool_use":
                break

            tool_results = []
            for block in resp.content:
                if block.type != "tool_use":
                    continue
                logger.info("[%s] tool=%s", self.name, block.name)
                result_str = self.dispatch(block.name, block.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result_str,
                })
            messages.append({"role": "user", "content": tool_results})

        return WorkerResult(success=False, data=None, summary="", error="超出最大迭代次数")

    def _parse_result(self, text: str) -> WorkerResult:
        return WorkerResult(success=True, data=None, summary=text)

import json
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse
from .config import ROOT, required


class ChatClient:
    """兼容 Chat Completions 的最小客户端；密钥不进入提示词和运行记录。"""
    def __init__(self, temperature=None):
        self.key = required("LLM_API_KEY")
        self.model = required("LLM_MODEL")
        self.base = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        if not self.base.startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise ValueError("API 地址须使用 HTTPS，本机服务可使用 HTTP")
        raw = temperature if temperature is not None else os.environ.get("LLM_TEMPERATURE")
        # None keeps the provider default; the effective value is recorded either way.
        self.temperature = None if raw in (None, "") else float(raw)
        self.records = []

    def periodic_reasoning(self, requested='auto'):
        """Compact periodic calls may disable DeepSeek reasoning; other calls keep defaults."""
        deepseek = urlparse(self.base).hostname == 'api.deepseek.com'
        if requested == 'default':
            return None
        if requested == 'auto':
            return 'none' if deepseek else None
        if requested not in ('none', 'low', 'high', 'max') or not deepseek:
            raise ValueError('显式 reasoning-effort 仅适用于官方 DeepSeek 地址；其他服务用 auto/default')
        return requested

    def ask(self, role, payload, max_tokens=None, timeout_s=None, reasoning_effort=None):
        system = (ROOT / "prompts" / f"{role}.txt").read_text(encoding="utf-8")
        body = {"model": self.model, "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}
        if os.environ.get("LLM_JSON_MODE", "true").lower() == "true":
            body["response_format"] = {"type": "json_object"}
        if max_tokens is not None:
            body['max_tokens']=max_tokens
        if self.temperature is not None:
            body['temperature'] = self.temperature
        if reasoning_effort is not None:
            body['reasoning_effort'] = self.periodic_reasoning(reasoning_effort)
        request = urllib.request.Request(self.base + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"})
        started = time.perf_counter()
        # 不自动重试付费请求，不在错误中回显响应正文或请求头。
        try:
            with urllib.request.urlopen(request, timeout=timeout_s or float(os.environ.get("LLM_TIMEOUT", "90"))) as response:
                result = json.load(response)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"LLM HTTP {exc.code}；请核对地址、密钥、模型、JSON mode。响应正文未写入日志。") from None
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(f"LLM 网络请求失败：{type(exc).__name__}") from None
        choices = result.get('choices') or []
        choice = choices[0] if choices else {}
        content = (choice.get('message') or {}).get('content')
        finish = choice.get('finish_reason')
        self.records.append({"role": role, "model": self.model,
                             "wall_time_s": time.perf_counter() - started, "usage": result.get("usage"),
                             "finish_reason": finish, "content_chars": len(content) if isinstance(content, str) else 0,
                             "reasoning_effort": reasoning_effort, "temperature": self.temperature})
        if finish == 'length':
            raise ValueError(f'{role} 输出达到 token 上限，拒绝截断动作；本次不回退到 mock')
        try:
            text = result["choices"][0]["message"]["content"].strip()
            if text.startswith("```"):
                text = "\n".join(text.splitlines()[1:-1])
            value = json.loads(text)
        except (KeyError, IndexError, AttributeError, TypeError, json.JSONDecodeError):
            raise ValueError(f"{role} 没有返回合法 JSON 对象；本次不回退到 mock") from None
        if not isinstance(value, dict):
            raise ValueError("LLM 输出必须是 JSON 对象")
        return value

import math
import time

import httpx

import config


class ModelError(RuntimeError):
    pass


class Models:
    def __init__(self, run):
        self.run = run
        if not config.LLM_API_KEY:
            raise ModelError("缺少模型密钥")
        self.client = httpx.Client(
            base_url=config.MODEL_BASE_URL + "/",
            headers={"Authorization": "Bearer " + config.LLM_API_KEY},
            timeout=httpx.Timeout(config.MODEL_READ_TIMEOUT, connect=config.MODEL_CONNECT_TIMEOUT),
        )

    def close(self):
        self.client.close()

    def request(self, path, payload, task):
        embedding = path == "embeddings"
        kind = "Embedding" if embedding else "LLM"
        model = payload["model"]
        size = len(payload["input"]) if embedding else len(payload["messages"][1]["content"])
        for attempt in range(config.MODEL_ATTEMPTS):
            wait = 2 ** (attempt + 1)
            usage = {}
            try:
                response = self.client.post(path, json=payload)
                status = response.status_code
                if status == 200:
                    data = response.json()
                    usage = data.get("usage") or {}
                    self.run.tool(task, f"{size} 字符", f"输入 {usage.get('prompt_tokens', 0)} "
                                  f"输出 {usage.get('completion_tokens', 0)} tokens")
                    return data
                self.run.warn(f"{task} HTTP {status} 第 {attempt+1} 次请求")
                if status in (401, 403):
                    raise ModelError("模型访问未授权")
                if status not in (408, 409, 425, 429) and status < 500:
                    raise ModelError("模型请求未通过")
                retry = response.headers.get("Retry-After", "")
                if retry.isdigit():
                    wait = min(120, max(wait, int(retry)))
            except (httpx.TransportError, ValueError) as exc:
                self.run.warn(f"{task} {type(exc).__name__} 第 {attempt+1} 次请求")
            finally:
                self.run.usage.record(kind, model, usage, int(embedding))
            if attempt + 1 < config.MODEL_ATTEMPTS:
                time.sleep(wait)
        raise ModelError("模型服务暂不可用，请重试")

    def chat(self, prompt_key, text, max_tokens=512):
        result = self.request("chat/completions", {
            "model": config.CHAT_MODEL,
            "messages": [
                {"role": "system", "content": config.PROMPTS[prompt_key]},
                {"role": "user", "content": text},
            ],
            "enable_thinking": False,
            "temperature": config.MODEL_TEMPERATURE,
            "max_tokens": max_tokens,
        }, prompt_key)
        try:
            content = result["choices"][0]["message"]["content"]
        except (KeyError, TypeError, IndexError) as exc:
            raise ModelError("未获取到有效回复") from exc
        if not isinstance(content, str) or not content.strip():
            raise ModelError("模型回复为空")
        return content.strip().replace("\x00", "")

    def embed(self, text):
        result = self.request("embeddings", {
            "model": config.EMBEDDING_MODEL,
            "input": text,
            "dimensions": config.EMBEDDING_DIMS,
            "encoding_format": "float",
        }, "文本向量")
        try:
            values = [float(x) for x in result["data"][0]["embedding"]]
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ModelError("向量格式无效") from exc
        if len(values) != config.EMBEDDING_DIMS or not any(values) or not all(map(math.isfinite, values)):
            raise ModelError("向量数据无效")
        return values

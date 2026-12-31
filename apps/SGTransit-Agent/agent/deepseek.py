"""Small official-endpoint client; credentials never enter prompts or errors."""
from __future__ import annotations

import json
import os
from urllib.request import Request, build_opener, HTTPSHandler, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError


class ModelError(RuntimeError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def configured_key():
    value = os.environ.get('DEEPSEEK_API_KEY')
    if value is not None:  # explicit empty process value disables registry fallback
        return value.strip()
    if os.name == 'nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment') as handle:
                value, _ = winreg.QueryValueEx(handle, 'DEEPSEEK_API_KEY')
                return value.strip() if isinstance(value, str) else ''
        except OSError:
            pass
    return ''


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class DeepSeek:
    ENDPOINT = 'https://api.deepseek.com/chat/completions'

    def __init__(self, *, key=None, model=None, transport=None):
        self._key = configured_key() if key is None else key
        self.model = model or os.environ.get('DEEPSEEK_MODEL', 'deepseek-flash')
        if not isinstance(self.model, str) or not self.model or len(self.model) > 80:
            raise ModelError('configuration', '模型名称配置无效。')
        self.transport = transport

    @property
    def configured(self):
        return bool(self._key)

    def complete(self, messages, tools):
        if not self._key:
            raise ModelError('missing_key', '未找到 DEEPSEEK_API_KEY；可设置 Windows 用户变量后重新启动。')
        body = dict(model=self.model, messages=messages, tools=tools, stream=False,
                    thinking={'type':'disabled'}, max_tokens=1800)
        encoded = json.dumps(body, ensure_ascii=False, allow_nan=False).encode('utf-8')
        if len(encoded) > 220000:
            raise ModelError('context_limit', '会话超过上下文预算，请清空对话后重新查询。')
        try:
            if self.transport:
                result = self.transport(body)
            else:
                request = Request(self.ENDPOINT, data=encoded, method='POST', headers={
                    'Authorization':'Bearer '+self._key, 'Content-Type':'application/json'})
                # Fixed official endpoint, no redirects or environment proxy credential forwarding.
                opener = build_opener(ProxyHandler({}), HTTPSHandler(), NoRedirect())
                with opener.open(request, timeout=40) as response:
                    raw = response.read(262145)
                if len(raw) > 262144:
                    raise ModelError('response_limit', '模型响应超过大小限制。')
                result = json.loads(raw)
            choice = result['choices'][0]
            if choice.get('finish_reason') not in ('stop', 'tool_calls'):
                raise ModelError('incomplete_response', '模型未完整返回结果，请重试或缩小问题。')
            message = choice['message']
            if message.get('role') != 'assistant':
                raise ValueError()
            clean = {k: message[k] for k in ('role', 'content', 'tool_calls') if k in message}
            usage = result.get('usage', {})
            return clean, {k: v for k, v in usage.items()
                           if k in ('prompt_tokens','completion_tokens','total_tokens') and type(v) is int and v >= 0}
        except ModelError:
            raise
        except HTTPError as exc:
            code = exc.code
            exc.close()
            labels = {401:'密钥认证失败。', 402:'DeepSeek 账户余额不足。', 429:'DeepSeek 限流；本程序不会自动重试。'}
            raise ModelError('provider_http', labels.get(code, f'DeepSeek 请求失败（HTTP {code}），未回显响应或密钥。')) from None
        except Exception:
            raise ModelError('provider_unavailable', 'DeepSeek 请求失败或响应格式无效，未回显认证信息。') from None

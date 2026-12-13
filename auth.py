"""星月邮箱登录模块。

本模块先独立于 checkin.py 使用；登录成功只返回新 Token，不负责覆盖
GitHub Secret，也不在日志中输出账号、密码、Token、Cookie 或响应正文。
"""
import base64
import json
import os
import re
import uuid
from typing import Any, Dict

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad


API_BASE = os.getenv(
    "XINGYUE_API_BASE",
    "https://c.xingyuexiezuo.com/api/v1",
).rstrip("/")
API_ROOT = (
    API_BASE[:-len("/api/v1")]
    if API_BASE.endswith("/api/v1")
    else API_BASE
)
LOGIN_URL = os.getenv(
    "XINGYUE_LOGIN_URL",
    f"{API_ROOT}/api/user/login",
)

# 与当前网站前端公开的请求加密配置一致。
_AES_KEY = b"chloefuckityoall"
_AES_IV = b"9311019310287172"
_CLIENT_VERSION = "1.0.6"


class XingyueAuthError(Exception):
    """登录失败；message 仅包含可安全展示的诊断信息。"""


class CaptchaRequiredError(XingyueAuthError):
    """服务端要求完成验证码，当前自动流程不尝试绕过。"""


class InvalidCredentialsError(XingyueAuthError):
    """账号或密码被服务端拒绝。"""


def encrypt_payload(payload: Dict[str, Any]) -> str:
    """按前端 AES-CBC-PKCS7 规则加密 JSON 请求体。"""
    raw = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    cipher = AES.new(_AES_KEY, AES.MODE_CBC, _AES_IV)
    encrypted = cipher.encrypt(pad(raw, AES.block_size))
    return base64.b64encode(encrypted).decode("ascii")


def decrypt_response(encoded: str) -> Any:
    """解密前端 data.encoded 响应字段。"""
    if not isinstance(encoded, str) or not encoded or len(encoded) % 4:
        raise XingyueAuthError("服务端加密响应格式无效")

    try:
        ciphertext = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError):
        raise XingyueAuthError("服务端加密响应不是有效 Base64") from None

    if len(ciphertext) < AES.block_size or len(ciphertext) % AES.block_size:
        raise XingyueAuthError("服务端加密响应长度无效")

    try:
        cipher = AES.new(_AES_KEY, AES.MODE_CBC, _AES_IV)
        plaintext = unpad(
            cipher.decrypt(ciphertext),
            AES.block_size,
        ).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise XingyueAuthError("服务端响应解密或填充校验失败") from None

    try:
        return json.loads(plaintext)
    except json.JSONDecodeError:
        return plaintext


def _safe_error_text(value: Any) -> str:
    """仅在内存中提取错误线索；绝不打印原始响应。"""
    if isinstance(value, str):
        return value[:500]
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            if key.lower() in {
                "code", "message", "msg", "reason", "type", "name",
                "error", "detail", "description",
            }:
                if isinstance(item, (str, int)):
                    parts.append(str(item))
                elif isinstance(item, dict):
                    parts.append(_safe_error_text(item))
        return " ".join(parts)[:500]
    return ""


def _raise_api_error(body: Any, http_status: int) -> None:
    error_value = body.get("error") if isinstance(body, dict) else None
    text = _safe_error_text(error_value or body).lower()

    captcha_markers = (
        "captcharequired",
        "captcha_required",
        "captcha",
        "验证码",
    )
    if any(marker in text for marker in captcha_markers):
        raise CaptchaRequiredError(
            "星月登录要求验证码；自动登录已停止，原有 Token 不会被覆盖。"
        )

    credential_markers = (
        "invalidpassword",
        "invalid_password",
        "wrongpassword",
        "wrong_password",
        "账号或密码",
        "密码错误",
    )
    if any(marker in text for marker in credential_markers):
        raise InvalidCredentialsError("星月拒绝了登录凭据，请检查邮箱和密码。")

    if http_status in (401, 403):
        raise InvalidCredentialsError(
            "星月登录认证失败（HTTP 401/403）；原有 Token 不会被覆盖。"
        )

    # 不回显服务端正文，避免将敏感字段带入 Actions 日志。
    code = ""
    if isinstance(error_value, dict):
        code = str(error_value.get("code", ""))[:40]
    elif isinstance(error_value, (str, int)):
        code = str(error_value)[:40]

    suffix = f"（错误代码：{code}）" if code else ""
    raise XingyueAuthError(
        f"星月登录失败，HTTP 状态码 {http_status}{suffix}。"
    )


def _decode_api_body(body: Any, http_status: int) -> Dict[str, Any]:
    if not isinstance(body, dict):
        raise XingyueAuthError("星月返回了非 JSON 对象响应。")

    # 前端响应解包器 ei() 明确拒绝顶层 code 字段。
    if "error" in body:
        _raise_api_error(body, http_status)
    if "code" in body:
        _raise_api_error(body, http_status)

    if "data" not in body:
        _raise_api_error(body, http_status)

    data = body["data"]
    if isinstance(data, dict) and "encoded" in data:
        data = decrypt_response(data["encoded"])

    if not isinstance(data, dict):
        raise XingyueAuthError("登录响应解密成功，但用户资料结构不正确。")

    return data


def login(email: str, password: str) -> str:
    """执行一次邮箱登录；成功返回 Token，失败抛出明确异常。

    不自动重试登录，避免验证码挑战时重复提交。
    """
    email = (email or "").strip().lower()
    if not email or not password:
        raise XingyueAuthError("缺少登录邮箱或密码环境变量。")

    payload = {"email": email, "password": password}
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Bundle": "web",
        "Device": "web",
        "Platform": "web",
        "X-Client-Version": _CLIENT_VERSION,
        "Request-Id": str(uuid.uuid4()),
    }

    try:
        response = requests.post(
            LOGIN_URL,
            headers=headers,
            json={"data": encrypt_payload(payload)},
            timeout=(10, 25),
        )
    except requests.RequestException as exc:
        # 不输出异常原文，避免泄露代理或请求细节。
        raise XingyueAuthError(
            f"连接星月登录接口失败（{type(exc).__name__}）。"
        ) from None

    try:
        body = response.json()
    except ValueError:
        raise XingyueAuthError(
            f"星月登录接口返回非 JSON 响应（HTTP {response.status_code}）。"
        ) from None

    user_info = _decode_api_body(body, response.status_code)
    token = user_info.get("token")

    if not isinstance(token, str) or not token.strip():
        raise XingyueAuthError(
            "登录响应中没有有效 Token；原有 Token 不会被覆盖。"
        )

    token = token.strip()
    # 仅做基本格式校验，不假设 Token 是 JWT。
    if len(token) > 4096 or re.search(r"\s", token):
        raise XingyueAuthError("登录响应中的 Token 格式异常。")

    return token

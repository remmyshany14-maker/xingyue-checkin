import os
import re
import time
import random
import requests
import smtplib
import json
import base64
from auth import login as xingyue_login, XingyueAuthError, CaptchaRequiredError
from update_github_secret import update_repository_secret, SecretUpdateError
from datetime import datetime
from email.mime.text import MIMEText
from email.header import Header

# ======================
# CONFIG
# ======================

BASE_URL = "https://c.xingyuexiezuo.com/api/v1"
SITE_NAME = "星月"

TOKENS = [
    t.strip()
    for t in re.split(r"[,\n，]+", os.getenv("SECRET_TOKENS", ""))
    if t.strip()
]

EMAIL_USER = os.getenv("EMAIL_USER")
EMAIL_PASS = os.getenv("EMAIL_PASS")
EMAIL_TO = os.getenv("EMAIL_TO")

# 仅对用户指定的账号位置启用自动登录；默认第 2 个账号。
AUTO_LOGIN_TOKEN_INDEX = int(os.getenv("AUTO_LOGIN_TOKEN_INDEX", "2"))
AUTO_LOGIN_EMAIL = os.getenv("AUTO_LOGIN_EMAIL", "")
AUTO_LOGIN_PASSWORD = os.getenv("AUTO_LOGIN_PASSWORD", "")
GH_TOKEN = os.getenv("GH_TOKEN", "")
GITHUB_REPOSITORY = os.getenv("GITHUB_REPOSITORY", "")

# ======================
# TOKEN解析（昵称优先）
# ======================

def parse_token_info(token):
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)

        obj = json.loads(
            base64.urlsafe_b64decode(part).decode()
        )

        exp = obj.get("exp")

        expire_time = None

        if exp:
            expire_time = datetime.fromtimestamp(exp)

        return {
            "uid": obj.get("uid"),
            "name": obj.get("nickname") or f"UID-{obj.get('uid')}",
            "expire_time": expire_time
        }

    except Exception:
        return {
            "uid": None,
            "name": "无法解析的账号",
            "expire_time": None
        }

def check_token_expire(info):
    expire_time = info.get("expire_time")

    if not expire_time:
        return None

    now = datetime.now()

    days = (expire_time - now).days

    if days < 0:
        return f"{info['name']} Token 已过期"

    if days <= 7:
        return f"{info['name']} Token 将在 {days} 天后过期"

    return None
# ======================
# 安全日志：只输出诊断所需字段，不输出完整响应
# ======================

def log_response_summary(res):
    if not isinstance(res, dict):
        print(f"[RESPONSE] unexpected_type={type(res).__name__}")
        return

    # 只记录白名单字段；不打印 data、token、用户资料或完整响应。
    summary = {"response_keys": sorted(str(k)[:40] for k in res.keys())}
    safe_fields = (
        "_http_status", "http_status", "code", "status", "error",
        "message", "msg", "detail", "description", "reason",
        "request_id", "requestId", "trace_id", "traceId"
    )
    for key in safe_fields:
        if key not in res:
            continue

        value = res[key]
        if value is None or isinstance(value, (int, float, bool)):
            summary[key] = value
        elif isinstance(value, str):
            safe_value = re.sub(r"(?i)(bearer\s+)\S+", r"\1[REDACTED]", value)
            safe_value = re.sub(
                r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b",
                "[REDACTED_JWT]",
                safe_value
            )
            summary[key] = safe_value[:120]
        else:
            summary[key] = f"<{type(value).__name__}>"

    # 新版接口可能把业务字段包在 data 对象中；只输出字段名和白名单状态值。
    nested = res.get("data")
    if isinstance(nested, dict):
        summary["data_type"] = "object"
        summary["data_keys"] = sorted(str(k)[:40] for k in nested.keys())
        for key in ("code", "status", "error", "message", "msg"):
            if key not in nested:
                continue
            value = nested[key]
            if value is None or isinstance(value, (int, float, bool)):
                summary[f"data.{key}"] = value
            elif isinstance(value, str):
                summary[f"data.{key}"] = value[:80]
            else:
                summary[f"data.{key}"] = f"<{type(value).__name__}>"
    elif "data" in res:
        summary["data_type"] = type(nested).__name__

    print("[RESPONSE SUMMARY]", summary)

# ======================
# HTTP请求（带重试）
# ======================

def request_post(url, token, data=None, retry=3):
    for i in range(retry):
        try:
            r = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Bundle": "web",
                    "Device": "web",
                    "Platform": "web",
                    "X-Client-Version": "1.0.5"
                },
                json=data or {},
                timeout=10
            )

            # 只记录 HTTP 元信息，不记录 Authorization 或 Token。
            request_id = (
                r.headers.get("X-Request-ID")
                or r.headers.get("X-Trace-ID")
                or r.headers.get("Trace-ID")
                or "not_provided"
            )
            print(
                f"[HTTP] status={r.status_code} "
                f"content_type={r.headers.get('Content-Type', 'unknown')} "
                f"request_id={str(request_id)[:80]}"
            )

            try:
                payload = r.json()
            except ValueError:
                return {
                    "code": -1,
                    "error": "non_json_response",
                    "http_status": r.status_code
                }

            if isinstance(payload, dict):
                payload["_http_status"] = r.status_code
                return payload

            return {
                "code": -1,
                "error": "unexpected_response_type",
                "http_status": r.status_code
            }

        except requests.exceptions.ProxyError:
            print("[NETWORK] ProxyError (proxy details redacted)")
            time.sleep(2 ** i + random.uniform(0.5, 1.5))
        except requests.exceptions.RequestException as e:
            # 不输出异常原文，避免意外泄露代理地址或认证信息。
            print(f"[NETWORK] {type(e).__name__}")
            time.sleep(2 ** i + random.uniform(0.5, 1.5))

    return {"code": -1, "error": "network_failed"}

# ======================
# 签到接口
# ======================

def checkin(token):
    return request_post(
        f"{BASE_URL}/forum/checkin",
        token,
        {"data": "RUTjr2nDiRda1I+NCO3FqQ=="}
    )

# ======================
# 状态解析（统一标准）
# ======================

def parse_state(res):
    if not isinstance(res, dict):
        return "异常", "响应异常"

    # API 响应有时把业务字段放在 data 对象中。
    # 只解包 JSON 对象；不猜测或解密未知字符串，也不把未知结构判为成功。
    payload = res.get("data")
    if not isinstance(payload, dict):
        payload = res

    error = payload.get("error")
    code = payload.get("code")
    status = str(payload.get("status", ""))
    http_status = res.get("_http_status", res.get("http_status"))

    # 5150 是历史运行中确认过的“今日已签到”业务码。
    if error == 5150 or str(error) == "5150" or code == 5150 or str(code) == "5150":
        return "已签到", None

    auth_errors = (401, 403, "401", "403", "Unauthorized", "unauthorized")
    if (
        str(error) in auth_errors
        or str(code) in auth_errors
        or http_status in (401, 403)
    ):
        return "Token失效", "认证失败（401/403），请重新获取Token并更新 GitHub Secret"

    if error is not None:
        # 不回显可能包含用户资料的复杂对象。
        if isinstance(error, (str, int, float, bool)):
            return "异常", str(error)[:120]
        return "异常", "服务端返回业务错误"

    if code == 0 or "已签到" in status:
        return "已签到", None

    return "异常", status or "响应中未找到可识别的签到状态字段"

# ======================
# retry层（自愈核心）
# ======================

def retry_checkin(token, max_retry=3):
    last_error = None
    last_res = None

    for i in range(max_retry):
        res = checkin(token)
        last_res = res
        state, reason = parse_state(res)

        if state in ["已签到", "未签到"]:
            return res, state, reason

        last_error = reason

        # HTTP 已成功且服务端返回业务错误时，保留原响应并停止重复请求。
        # 网络异常仍可按原策略重试。
        if isinstance(res, dict) and "_http_status" in res and "error" in res:
            # 保留 parse_state 的业务分类（尤其是 Token失效），
            # HTTP 成功的业务错误停止重试，但不能把认证失败降级成“异常”。
            return res, state, reason

        if i < max_retry - 1:
            time.sleep(2 + i)

    return last_res or {"code": -1, "error": str(last_error)}, "异常", last_error

# ======================
# 邮件发送
# ======================

def send_email(title, html):
    try:
        msg = MIMEText(html, "html", "utf-8")
        msg["Subject"] = Header(title, "utf-8")
        msg["From"] = EMAIL_USER
        msg["To"] = EMAIL_TO

        server = smtplib.SMTP_SSL("smtp.qq.com", 465, timeout=30)
        server.login(EMAIL_USER, EMAIL_PASS)
        server.sendmail(EMAIL_USER, [EMAIL_TO], msg.as_string())
        server.quit()

        print("[EMAIL] sent")

    except Exception as e:
        # 异常原文可能包含服务器返回的敏感信息，只记录异常类型。
        print(f"[EMAIL ERROR] {type(e).__name__}")

# ======================
# 邮件内容
# ======================

def build_email(results, token_warnings=None):

    ok = sum(1 for r in results if r["state"] == "已签到")
    fail = sum(1 for r in results if r["state"] == "未签到")
    err = sum(1 for r in results if r["state"] == "异常")
    token_error = sum(
        1 for r in results if r["state"] == "Token失效"
    )

    status = "全部成功" if ok == len(results) else "部分失败"


    html = f"""
    <html>
    <body style="font-family:Arial;background:#f6f6f6;padding:20px">

    <div style="background:white;padding:20px;border-radius:10px">

    <h1>🚀 {SITE_NAME}签到报告</h1>

    <h2>状态：{status}</h2>

    <p>{datetime.now().strftime('%Y-%m-%d %H:%M')}</p>


    <h3>📌 汇总</h3>

    <p>
    已签到：{ok}
    ｜未签到：{fail}
    ｜Token失效：{token_error}
    ｜异常：{err}
    </p>


    <h3>📌 账号状态</h3>

    <ul>
    """

    for r in results:
        html += f"<li><b>{r['name']}</b> → {r['state']}</li>"


    html += "</ul>"


    if token_warnings:

        html += """
        <h3>⚠️ Token提醒</h3>
        <ul>
        """

        for w in token_warnings:
            html += f"<li>{w}</li>"

        html += "</ul>"


    html += """
    </div>
    </body>
    </html>
    """

    return html

# ======================
# 指定账号自动续期
# ======================

def refresh_target_account(account_index, tokens):
    """只刷新指定位置的账号；先验证新 Token，再更新 GitHub Secret。"""
    if account_index != AUTO_LOGIN_TOKEN_INDEX:
        return None, None, "该账号未启用自动续期"

    if not AUTO_LOGIN_EMAIL or not AUTO_LOGIN_PASSWORD:
        return None, None, "缺少 AUTO_LOGIN_EMAIL / AUTO_LOGIN_PASSWORD，未尝试自动登录"

    if not GH_TOKEN or not GITHUB_REPOSITORY:
        return None, None, "缺少 GitHub Secret 更新权限配置，未尝试自动登录"

    if len(tokens) != 2 or account_index < 1 or account_index > len(tokens):
        return None, None, "Token 列表数量与配置不匹配；为防止替换错账号，已停止续期"

    try:
        new_token = xingyue_login(AUTO_LOGIN_EMAIL, AUTO_LOGIN_PASSWORD)
    except CaptchaRequiredError:
        return None, None, "星月要求验证码，自动续期已停止；请人工登录处理"
    except XingyueAuthError as exc:
        return None, None, str(exc)

    # 必须先用新 Token 实际调用签到接口。只有明确得到“已签到”才视为有效。
    verify_res = checkin(new_token)
    verify_state, verify_reason = parse_state(verify_res)
    log_response_summary(verify_res)
    if verify_state != "已签到":
        return None, None, (
            "新登录 Token 未通过签到接口验证"
            + (f"：{verify_reason}" if verify_reason else "")
        )

    updated_tokens = list(tokens)
    updated_tokens[account_index - 1] = new_token
    serialized_tokens = ",".join(updated_tokens)

    try:
        update_repository_secret(
            GITHUB_REPOSITORY,
            "SECRET_TOKENS",
            serialized_tokens,
            GH_TOKEN,
        )
    except SecretUpdateError as exc:
        # 保留安全的 HTTP 状态码/错误说明，且明确标记 Secret 未更新。
        # 不打印 Token、登录凭据或 GitHub API 响应正文。
        return new_token, verify_res, (
            "GitHub Secret 更新失败；旧 Secret 保持不变。"
            + str(exc)
        )

    print(f"[TOKEN] account_index={account_index} refreshed and verified; GitHub Secret updated")
    return new_token, verify_res, "Token 已验证并更新 GitHub Secret"


# ======================
# 主流程
# ======================

def run():
    print("===== START 3.1 =====")

    if not TOKENS:
        print("[FATAL] SECRET_TOKENS is empty; no accounts were checked.")
        raise SystemExit(1)

    results = []
    checked_today = set()
    token_warnings = []

    for account_index, token in enumerate(TOKENS, start=1):
        print(f"[ACCOUNT] index={account_index}")

        info = parse_token_info(token)

        # Token有效期检测
        warning = check_token_expire(info)

        if warning:
            token_warnings.append(warning)

        # 防重复
        if info["uid"] and info["uid"] in checked_today:
            print(f"[SKIP] {info['name']}")
            continue

        checked_today.add(info["uid"])

        # retry签到；仅指定位置的 Token 失效时尝试自动续期。
        res, state, reason = retry_checkin(token)

        if state == "Token失效" and account_index == AUTO_LOGIN_TOKEN_INDEX:
            print(f"[TOKEN] account_index={account_index} expired; attempting controlled refresh")
            new_token, verified_res, refresh_note = refresh_target_account(account_index, TOKENS)
            if new_token and verified_res:
                token = new_token
                res = verified_res
                state, reason = parse_state(res)
            token_warnings.append(f"账号 {account_index}：{refresh_note}")

        log_response_summary(res)
        print("STATE:", state)

        results.append({
            "name": info["name"],
            "state": state,
            "reason": reason
        })

        time.sleep(random.uniform(1.5, 3.5))


    # 邮件标题
    if all(r["state"] == "已签到" for r in results):
        title = f"{SITE_NAME}｜全部账号签到成功"

    elif any(r["state"] == "Token失效" for r in results):
        title = f"{SITE_NAME}｜Token失效提醒"

    elif any(r["state"] == "异常" for r in results):
        title = f"{SITE_NAME}｜签到异常"

    else:
        title = f"{SITE_NAME}｜部分账号未签到"


    html = build_email(results, token_warnings)

    send_email(title, html)

    failed = [r for r in results if r["state"] != "已签到"]
    if failed:
        print(f"[FAILED] {len(failed)} account(s) did not confirm check-in.")
        raise SystemExit(1)

    print("DONE: all accounts confirmed checked in.")

if __name__ == "__main__":
    run()

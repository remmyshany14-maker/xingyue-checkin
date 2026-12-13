"""Securely replace one GitHub Actions repository secret.

The secret value is encrypted with GitHub's repository public key using
libsodium sealed boxes. Neither the value nor the access token is logged.
"""
import base64
import os
import re

import requests
from nacl.public import PublicKey, SealedBox


API_ROOT = "https://api.github.com"
API_VERSION = "2022-11-28"


class SecretUpdateError(Exception):
    """Safe-to-display GitHub Secret update error."""


def update_repository_secret(
    repository: str,
    secret_name: str,
    secret_value: str,
    github_token: str,
) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository or ""):
        raise SecretUpdateError("GITHUB_REPOSITORY 格式无效。")
    if not re.fullmatch(r"[A-Za-z0-9_]+", secret_name or ""):
        raise SecretUpdateError("Secret 名称格式无效。")
    if not secret_value:
        raise SecretUpdateError("待更新的 Secret 值为空。")
    if not github_token:
        raise SecretUpdateError("缺少 GitHub Actions 写入凭据。")

    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {github_token}",
        "X-GitHub-Api-Version": API_VERSION,
    }
    base = f"{API_ROOT}/repos/{repository}/actions/secrets"

    try:
        key_response = requests.get(
            f"{base}/public-key",
            headers=headers,
            timeout=(10, 20),
        )
        if key_response.status_code != 200:
            raise SecretUpdateError(
                f"读取 GitHub Secret 公钥失败（HTTP {key_response.status_code}）。"
            )
        key_data = key_response.json()
        public_key = PublicKey(
            base64.b64decode(key_data["key"], validate=True)
        )
        encrypted = SealedBox(public_key).encrypt(secret_value.encode("utf-8"))
        encrypted_value = base64.b64encode(encrypted).decode("ascii")

        put_response = requests.put(
            f"{base}/{secret_name}",
            headers=headers,
            json={
                "encrypted_value": encrypted_value,
                "key_id": key_data["key_id"],
            },
            timeout=(10, 20),
        )
        if put_response.status_code not in (201, 204):
            raise SecretUpdateError(
                f"写入 GitHub Secret 失败（HTTP {put_response.status_code}）。"
            )
    except SecretUpdateError:
        raise
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise SecretUpdateError(
            "GitHub Secret 更新过程失败；请检查网络和仓库 Actions 写入权限。"
        ) from None


def main() -> None:
    repository = os.getenv("GITHUB_REPOSITORY", "")
    secret_name = os.getenv("SECRET_NAME", "SECRET_TOKENS")
    secret_value = os.getenv("NEW_SECRET_VALUE", "")
    github_token = os.getenv("GH_TOKEN", "")

    update_repository_secret(
        repository,
        secret_name,
        secret_value,
        github_token,
    )
    print(f"[GITHUB] repository secret {secret_name} updated successfully")


if __name__ == "__main__":
    main()

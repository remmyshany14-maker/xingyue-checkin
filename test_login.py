"""Safe, login-only smoke test for the Xingyue account.

Prints only success/failure and token length. Never prints credentials or token.
"""
import os
from auth import login, XingyueAuthError


def main():
    email = os.getenv("AUTO_LOGIN_EMAIL", "")
    password = os.getenv("AUTO_LOGIN_PASSWORD", "")
    if not email or not password:
        print("[LOGIN TEST] missing required GitHub Actions secrets")
        raise SystemExit(2)

    try:
        token = login(email, password)
    except XingyueAuthError as exc:
        print(f"[LOGIN TEST] failed: {exc}")
        raise SystemExit(1)
    except Exception as exc:
        # Do not print exception text; it may contain request details.
        print(f"[LOGIN TEST] failed: unexpected {type(exc).__name__}")
        raise SystemExit(1)

    print(f"[LOGIN TEST] success; token_length={len(token)}")
    del token


if __name__ == "__main__":
    main()

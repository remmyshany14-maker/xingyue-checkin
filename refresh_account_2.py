"""Run one isolated refresh test for account 2; never check account 1 in."""
import checkin


def main():
    if len(checkin.TOKENS) != 2:
        print("[REFRESH] stopped: expected exactly two configured tokens.")
        raise SystemExit(1)

    print("[REFRESH] starting isolated account-2 login and check-in verification.")
    new_token, verified_response, note = checkin.refresh_target_account(
        2, checkin.TOKENS
    )

    if not new_token or not verified_response:
        # Do not print credentials, tokens, or raw server response bodies.
        print("[REFRESH] failed; GitHub Secret was not confirmed updated.")
        raise SystemExit(1)

    # A verified login Token is not enough: the persistent Secret update must
    # also have succeeded before this one-off workflow can report success.
    if note != "Token 已验证并更新 GitHub Secret":
        print("[REFRESH] Token verification passed, but GitHub Secret update failed.")
        print(f"[REFRESH] safe_reason={note}")
        raise SystemExit(1)

    state, _ = checkin.parse_state(verified_response)
    if state != "已签到":
        print("[REFRESH] verification did not confirm success.")
        raise SystemExit(1)

    print("[REFRESH] account 2 verified; SECRET_TOKENS update request completed.")
    print("[REFRESH] account 1 was not checked in.")


if __name__ == "__main__":
    main()

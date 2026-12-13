import unittest
from unittest.mock import patch

import checkin
import refresh_account_2


class TargetedRefreshTests(unittest.TestCase):
    def setUp(self):
        checkin.AUTO_LOGIN_TOKEN_INDEX = 2
        checkin.AUTO_LOGIN_EMAIL = "account2@example.com"
        checkin.AUTO_LOGIN_PASSWORD = "dummy-password"
        checkin.GH_TOKEN = "dummy-github-token"
        checkin.GITHUB_REPOSITORY = "owner/repo"

    @patch("checkin.update_repository_secret")
    @patch("checkin.checkin", return_value={"code": 0})
    @patch("checkin.xingyue_login", return_value="new-second-token")
    def test_only_second_token_is_replaced_after_verification(
        self, login, checkin_call, update_secret
    ):
        tokens = ["first-token-unchanged", "old-second-token"]

        new_token, verified, note = checkin.refresh_target_account(2, tokens)

        self.assertEqual(new_token, "new-second-token")
        self.assertEqual(verified, {"code": 0})
        self.assertIn("更新 GitHub Secret", note)
        login.assert_called_once_with("account2@example.com", "dummy-password")
        checkin_call.assert_called_once_with("new-second-token")
        update_secret.assert_called_once_with(
            "owner/repo",
            "SECRET_TOKENS",
            "first-token-unchanged,new-second-token",
            "dummy-github-token",
        )
        self.assertEqual(tokens, ["first-token-unchanged", "old-second-token"])

    @patch("checkin.update_repository_secret", side_effect=checkin.SecretUpdateError("写入 GitHub Secret 失败（HTTP 403）。"))
    @patch("checkin.checkin", return_value={"error": 5150, "_http_status": 200})
    @patch("checkin.xingyue_login", return_value="new-second-token")
    def test_secret_update_failure_is_reported_after_successful_verification(
        self, login, checkin_call, update_secret
    ):
        new_token, verified, note = checkin.refresh_target_account(
            2, ["first-token-unchanged", "old-second-token"]
        )

        self.assertEqual(new_token, "new-second-token")
        self.assertEqual(verified, {"error": 5150, "_http_status": 200})
        self.assertIn("GitHub Secret 更新失败", note)
        self.assertIn("HTTP 403", note)
        update_secret.assert_called_once()

    @patch("refresh_account_2.checkin.TOKENS", ["first-token-unchanged", "old-second-token"])
    @patch(
        "refresh_account_2.checkin.refresh_target_account",
        return_value=(
            "new-second-token",
            {"error": 5150, "_http_status": 200},
            "GitHub Secret 更新失败；旧 Secret 保持不变。写入失败（HTTP 403）。",
        ),
    )
    def test_refresh_workflow_exits_nonzero_when_secret_update_fails(
        self, refresh
    ):
        with self.assertRaises(SystemExit) as raised:
            refresh_account_2.main()

        self.assertEqual(raised.exception.code, 1)
        refresh.assert_called_once()

    @patch("checkin.update_repository_secret")
    @patch("checkin.checkin", return_value={"error": 401, "_http_status": 200})
    @patch("checkin.xingyue_login", return_value="unverified-token")
    def test_unverified_token_never_updates_secret(
        self, login, checkin_call, update_secret
    ):
        result = checkin.refresh_target_account(
            2, ["first-token", "old-second-token"]
        )
        self.assertIsNone(result[0])
        update_secret.assert_not_called()

    @patch("checkin.xingyue_login")
    def test_wrong_account_index_never_attempts_login(self, login):
        result = checkin.refresh_target_account(
            1, ["first-token", "second-token"]
        )
        self.assertIsNone(result[0])
        login.assert_not_called()

    @patch("checkin.xingyue_login")
    def test_unexpected_token_count_fails_closed(self, login):
        result = checkin.refresh_target_account(
            2, ["only-one-token"]
        )
        self.assertIsNone(result[0])
        login.assert_not_called()

    @patch("checkin.checkin", return_value={"_http_status": 200, "error": 401})
    def test_retry_preserves_token_invalid_state_for_http_200_business_401(self, checkin_call):
        response, state, reason = checkin.retry_checkin("expired-token")

        self.assertEqual(response, {"_http_status": 200, "error": 401})
        self.assertEqual(state, "Token失效")
        self.assertIn("认证失败", reason)
        checkin_call.assert_called_once_with("expired-token")

    def test_parse_state_classifies_http_200_business_401_as_token_invalid(self):
        state, reason = checkin.parse_state({"_http_status": 200, "error": 401})

        self.assertEqual(state, "Token失效")
        self.assertIn("认证失败", reason)

    def test_parse_state_recognizes_nested_already_checked_in_code(self):
        state, reason = checkin.parse_state({
            "_http_status": 200,
            "data": {"error": 5150},
        })

        self.assertEqual(state, "已签到")
        self.assertIsNone(reason)

    def test_parse_state_recognizes_nested_success_code(self):
        state, reason = checkin.parse_state({
            "_http_status": 200,
            "data": {"code": 0},
        })

        self.assertEqual(state, "已签到")
        self.assertIsNone(reason)

    def test_parse_state_recognizes_nested_auth_error(self):
        state, reason = checkin.parse_state({
            "_http_status": 200,
            "data": {"error": 401},
        })

        self.assertEqual(state, "Token失效")
        self.assertIn("认证失败", reason)

    def test_parse_state_fails_closed_for_unknown_nested_data(self):
        state, reason = checkin.parse_state({
            "_http_status": 200,
            "data": {"profile": {"nickname": "private"}},
        })

        self.assertEqual(state, "异常")
        self.assertIn("未找到", reason)


if __name__ == "__main__":
    unittest.main()

import base64
import unittest
from unittest.mock import Mock, patch

import requests
from nacl.public import PrivateKey, SealedBox

import update_github_secret as updater


class GitHubSecretUpdateTests(unittest.TestCase):
    @patch("update_github_secret.requests.put")
    @patch("update_github_secret.requests.get")
    def test_secret_is_sealed_before_put(self, get, put):
        private_key = PrivateKey.generate()
        get_response = Mock()
        get_response.status_code = 200
        get_response.json.return_value = {
            "key_id": "test-key-id",
            "key": base64.b64encode(
                bytes(private_key.public_key)
            ).decode("ascii"),
        }
        get.return_value = get_response

        put_response = Mock()
        put_response.status_code = 201
        put.return_value = put_response

        updater.update_repository_secret(
            "owner/repo",
            "SECRET_TOKENS",
            "dummy-token-value",
            "dummy-github-token",
        )

        payload = put.call_args.kwargs["json"]
        encrypted = base64.b64decode(payload["encrypted_value"])
        decrypted = SealedBox(private_key).decrypt(encrypted)
        self.assertEqual(decrypted.decode("utf-8"), "dummy-token-value")
        self.assertEqual(payload["key_id"], "test-key-id")

    def test_empty_secret_is_rejected_before_network(self):
        with self.assertRaises(updater.SecretUpdateError):
            updater.update_repository_secret(
                "owner/repo", "SECRET_TOKENS", "", "dummy-github-token"
            )

    @patch("update_github_secret.requests.put")
    @patch("update_github_secret.requests.get")
    def test_public_key_403_fails_without_put(self, get, put):
        get.return_value = Mock(status_code=403)

        with self.assertRaisesRegex(
            updater.SecretUpdateError, "公钥失败（HTTP 403）"
        ):
            updater.update_repository_secret(
                "owner/repo", "SECRET_TOKENS",
                "dummy-secret-value", "dummy-github-token"
            )

        put.assert_not_called()

    @patch("update_github_secret.requests.put")
    @patch("update_github_secret.requests.get")
    def test_put_http_errors_are_reported(self, get, put):
        private_key = PrivateKey.generate()
        get_response = Mock(status_code=200)
        get_response.json.return_value = {
            "key_id": "test-key-id",
            "key": base64.b64encode(
                bytes(private_key.public_key)
            ).decode("ascii"),
        }
        get.return_value = get_response

        for status in (403, 404, 422):
            with self.subTest(status=status):
                put.return_value = Mock(status_code=status)
                with self.assertRaisesRegex(
                    updater.SecretUpdateError,
                    f"写入 GitHub Secret 失败（HTTP {status}）",
                ):
                    updater.update_repository_secret(
                        "owner/repo", "SECRET_TOKENS",
                        "dummy-secret-value", "dummy-github-token"
                    )

        self.assertEqual(put.call_count, 3)

    @patch("update_github_secret.requests.put")
    @patch("update_github_secret.requests.get")
    def test_put_201_and_204_are_success(self, get, put):
        private_key = PrivateKey.generate()
        get_response = Mock(status_code=200)
        get_response.json.return_value = {
            "key_id": "test-key-id",
            "key": base64.b64encode(
                bytes(private_key.public_key)
            ).decode("ascii"),
        }
        get.return_value = get_response

        for status in (201, 204):
            with self.subTest(status=status):
                put.return_value = Mock(status_code=status)
                self.assertIsNone(
                    updater.update_repository_secret(
                        "owner/repo", "SECRET_TOKENS",
                        "dummy-secret-value", "dummy-github-token"
                    )
                )

        self.assertEqual(put.call_count, 2)
        self.assertTrue(put.call_args.kwargs["json"]["encrypted_value"])

    @patch("update_github_secret.requests.get")
    def test_network_error_is_reported_without_credentials(self, get):
        get.side_effect = requests.ConnectionError(
            "sensitive transport detail"
        )

        with self.assertRaises(updater.SecretUpdateError) as raised:
            updater.update_repository_secret(
                "owner/repo", "SECRET_TOKENS",
                "dummy-secret-value", "dummy-github-token"
            )

        self.assertIn("更新过程失败", str(raised.exception))
        self.assertNotIn("sensitive transport detail", str(raised.exception))
        self.assertNotIn("dummy-github-token", str(raised.exception))
        self.assertNotIn("dummy-secret-value", str(raised.exception))

    @patch("update_github_secret.requests.put")
    @patch("update_github_secret.requests.get")
    def test_invalid_public_key_payload_fails_safely(self, get, put):
        response = Mock(status_code=200)
        response.json.return_value = {
            "key": "not-valid-base64!",
            "key_id": "test-key-id",
        }
        get.return_value = response

        with self.assertRaisesRegex(
            updater.SecretUpdateError, "更新过程失败"
        ):
            updater.update_repository_secret(
                "owner/repo", "SECRET_TOKENS",
                "dummy-secret-value", "dummy-github-token"
            )

        put.assert_not_called()


if __name__ == "__main__":
    unittest.main()

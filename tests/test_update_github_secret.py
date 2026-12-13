import base64
import unittest
from unittest.mock import Mock, patch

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


if __name__ == "__main__":
    unittest.main()

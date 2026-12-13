import base64
import json
import unittest
from unittest.mock import Mock, patch

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

import auth


def encrypted_json(value):
    raw = json.dumps(
        value, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    cipher = AES.new(auth._AES_KEY, AES.MODE_CBC, auth._AES_IV)
    return base64.b64encode(
        cipher.encrypt(pad(raw, AES.block_size))
    ).decode("ascii")


class AuthCryptoTests(unittest.TestCase):
    def test_encrypt_payload_is_valid_frontend_ciphertext(self):
        payload = {"email": "test@example.com", "password": "dummy-password"}
        encoded = auth.encrypt_payload(payload)
        self.assertEqual(auth.decrypt_response(encoded), payload)

    def test_decrypt_response_accepts_json_and_plain_text(self):
        self.assertEqual(
            auth.decrypt_response(encrypted_json({"token": "dummy-token"})),
            {"token": "dummy-token"},
        )
        self.assertEqual(
            auth.decrypt_response(encrypted_json("plain")),
            "plain",
        )

    def test_invalid_ciphertext_is_rejected(self):
        with self.assertRaises(auth.XingyueAuthError):
            auth.decrypt_response("not-base64")


class AuthLoginTests(unittest.TestCase):
    @patch("auth.requests.post")
    def test_login_sends_encrypted_email_and_password(self, post):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "data": {"encoded": encrypted_json({"token": "dummy-token"})}
        }
        post.return_value = response

        token = auth.login(" Test@Example.com ", "dummy-password")

        self.assertEqual(token, "dummy-token")
        args, kwargs = post.call_args
        self.assertEqual(args[0], auth.LOGIN_URL)
        self.assertTrue(args[0].endswith("/api/user/login"))
        sent = auth.decrypt_response(kwargs["json"]["data"])
        self.assertEqual(
            sent,
            {"email": "test@example.com", "password": "dummy-password"},
        )
        self.assertNotIn("Authorization", kwargs["headers"])

    @patch("auth.requests.post")
    def test_captcha_error_is_classified(self, post):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "error": {"code": "CaptchaRequired", "message": "captcha"}
        }
        post.return_value = response

        with self.assertRaises(auth.CaptchaRequiredError):
            auth.login("test@example.com", "dummy-password")

    @patch("auth.requests.post")
    def test_missing_token_does_not_return_success(self, post):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "data": {"encoded": encrypted_json({"uid": 123})}
        }
        post.return_value = response

        with self.assertRaises(auth.XingyueAuthError):
            auth.login("test@example.com", "dummy-password")


if __name__ == "__main__":
    unittest.main()

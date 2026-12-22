import time
import unittest

import support  # noqa: F401  (puts src on the path, skips without dependencies)

from daily_tracker.redact import MARK, redact

# Fake secrets are assembled here so that secret scanners leave this file alone.
A1 = "a1" * 30
SECRETS = {
    "private-key": "-----BEGIN " + "RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----",
    "aws-key-id": "AKIA" + "ABCD1234" * 2,
    "github-token": "gh" + "p_" + A1[:36],
    "api-key": "sk" + "-proj-" + A1[:32],
    "stripe-key": "sk" + "_live_" + A1[:24],
    "google-key": "AI" + "za" + A1[:35],
    "slack-token": "xo" + "xb-" + "1234567890-abcdef",
    "npm-token": "np" + "m_" + A1[:36],
    "jwt": "eyJ" + A1[:10] + ".eyJ" + A1[:10] + "." + A1[:20],
}


class Redaction(unittest.TestCase):
    def test_known_token_shapes(self):
        for kind, secret in SECRETS.items():
            with self.subTest(kind=kind):
                text, found = redact(f"before {secret} after")
                self.assertEqual((text, found), (f"before {MARK} after", {kind: 1}))

    def test_an_unfinished_private_key_goes_entirely(self):
        text, _ = redact("-----BEGIN " + "PRIVATE KEY-----\nabc\ndef")
        self.assertEqual(text, MARK)

    def test_only_the_secret_part_is_replaced(self):
        # (text around the secret, the secret): joined here, again for the scanners.
        cases = [
            ("password = '{}'", "correct-" + "horse"),
            ('API_KEY="{}"', "abcdef" + "123456"),
            ("client_secret: {}", "q8Zr2m" + "P0xL"),
            ('{{"token": "{}"}}', "abcd1234" + "efgh"),
            ("Authorization: Bearer {}", A1[:24]),
            ("postgres://app:{}@db/x", "s3cret" + "pw"),
        ]
        for around, secret in cases:
            with self.subTest(around=around):
                self.assertEqual(redact(around.format(secret))[0], around.format(MARK))

    def test_ordinary_code_and_prose_are_left_alone(self):
        for text in ("token = get_token()", "password: str", "api_key = settings.api_key",
                     'password = os.environ["PW"]', "token = $TOKEN", 'secret = "${SECRET}"',
                     'password = "<your password>"', "the secret to good code is tests",
                     'error_token: "unexpected end of input"', "sk-this-is-a-long-css-class-name",
                     "https://example.com:8080/path@x", "git commit 3f2a9c1b4d5e6f7a8b9c"):
            with self.subTest(text=text):
                self.assertEqual(redact(text), (text, {}))

    def test_long_dotted_text_is_quick(self):
        started = time.perf_counter()
        redact("a." * 100_000)
        self.assertLess(time.perf_counter() - started, 5)

    def test_running_twice_changes_nothing_more(self):
        once, _ = redact(f"password = 'abcdefgh' and {SECRETS['github-token']}")
        self.assertEqual(redact(once), (once, {}))


if __name__ == "__main__":
    unittest.main()

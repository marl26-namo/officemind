import base64
import hashlib
import unittest
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

from app.services import google_sign_in
from app.services.google_sign_in import (
    GoogleSignIn, GoogleSignInError, access_token, consent_url, exchange_code,
    pkce_pair, refresh_access_token,
)


class FakeRequester:
    def __init__(self, answer=None, error=None):
        self.answer = answer or {"access_token": "ya29.new", "refresh_token": "1//refresh",
                                 "expires_in": 3600, "scope": google_sign_in.SHEETS_SCOPE}
        self.error = error
        self.calls = []

    def __call__(self, url, fields):
        self.calls.append((url, dict(fields)))
        if self.error:
            raise GoogleSignInError(self.error)
        return dict(self.answer)


class CodeTests(unittest.TestCase):
    def test_pkce_challenge_is_the_sha256_of_the_verifier(self):
        verifier, challenge = pkce_pair()
        expected = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
        self.assertEqual(challenge, expected)
        self.assertNotIn("=", challenge)
        self.assertNotEqual(verifier, pkce_pair()[0])

    def test_the_consent_address_asks_for_offline_access_and_pkce(self):
        url = consent_url("123-abc.apps.googleusercontent.com", "http://127.0.0.1:8123/",
                          state="st-1", challenge="ch-1")
        query = parse_qs(urlparse(url).query)
        self.assertTrue(url.startswith(google_sign_in.AUTH_URL))
        self.assertEqual(query["client_id"], ["123-abc.apps.googleusercontent.com"])
        self.assertEqual(query["redirect_uri"], ["http://127.0.0.1:8123/"])
        self.assertEqual(query["scope"], [google_sign_in.SHEETS_SCOPE])
        self.assertEqual(query["access_type"], ["offline"])
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(query["code_challenge"], ["ch-1"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["state"], ["st-1"])

    def test_the_code_is_exchanged_with_its_verifier(self):
        requester = FakeRequester()
        tokens = exchange_code("cid", "the-code", "http://127.0.0.1:8123/", "ver-1",
                               "secret-1", requester=requester)
        url, fields = requester.calls[0]
        self.assertEqual(url, google_sign_in.TOKEN_URL)
        self.assertEqual(fields["code"], "the-code")
        self.assertEqual(fields["code_verifier"], "ver-1")
        self.assertEqual(fields["client_secret"], "secret-1")
        self.assertEqual(fields["grant_type"], "authorization_code")
        self.assertEqual(tokens["access_token"], "ya29.new")
        self.assertEqual(tokens["refresh_token"], "1//refresh")
        self.assertTrue(tokens["expires_at"])

    def test_an_answer_without_a_token_is_an_error(self):
        with self.assertRaises(GoogleSignInError):
            exchange_code("cid", "code", "http://127.0.0.1:1/", "ver",
                          requester=lambda url, fields: {"error": "invalid_grant"})

    def test_a_refresh_token_buys_a_new_access_token(self):
        requester = FakeRequester(answer={"access_token": "ya29.fresh", "expires_in": 3600})
        tokens = refresh_access_token("cid", "secret", "1//refresh", requester=requester)
        _, fields = requester.calls[0]
        self.assertEqual(fields["grant_type"], "refresh_token")
        self.assertEqual(fields["refresh_token"], "1//refresh")
        self.assertEqual(tokens["access_token"], "ya29.fresh")


class AccessTokenTests(unittest.TestCase):
    def test_a_saved_token_is_used_when_there_is_nothing_to_refresh_with(self):
        self.assertEqual(access_token({"token": "ya29.saved"}), "ya29.saved")

    def test_a_refresh_token_is_used_when_it_exists(self):
        requester = FakeRequester(answer={"access_token": "ya29.fresh"})
        token = access_token({"token": "ya29.old", "refresh_token": "1//r",
                              "client_id": "cid", "client_secret": "s"}, requester=requester)
        self.assertEqual(token, "ya29.fresh")
        self.assertEqual(requester.calls[0][1]["grant_type"], "refresh_token")

    def test_a_failed_refresh_falls_back_to_the_saved_token(self):
        requester = FakeRequester(error="invalid_grant")
        token = access_token({"token": "ya29.old", "refresh_token": "1//r",
                              "client_id": "cid"}, requester=requester)
        self.assertEqual(token, "ya29.old")

    def test_without_any_token_it_asks_for_a_sign_in(self):
        with self.assertRaises(GoogleSignInError) as caught:
            access_token({})
        self.assertIn("Sign in with Google", str(caught.exception))


class LocalFlowTests(unittest.TestCase):
    """The whole flow, with a browser stand-in and a fake Google answer."""

    def opener(self, url):
        query = parse_qs(urlparse(url).query)
        redirect, state = query["redirect_uri"][0], query["state"][0]
        with urlopen(f"{redirect}?code=the-code&state={state}", timeout=10) as answer:
            answer.read()

    def test_the_answer_from_the_browser_becomes_tokens(self):
        requester = FakeRequester()
        tokens = GoogleSignIn("cid", "secret", opener=self.opener,
                              requester=requester, wait=20).run()
        self.assertEqual(tokens["access_token"], "ya29.new")
        _, fields = requester.calls[0]
        self.assertEqual(fields["code"], "the-code")
        self.assertTrue(fields["redirect_uri"].startswith("http://127.0.0.1:"))

    def test_a_refused_sign_in_is_reported(self):
        def opener(url):
            query = parse_qs(urlparse(url).query)
            with urlopen(f"{query['redirect_uri'][0]}?error=access_denied"
                         f"&state={query['state'][0]}", timeout=10) as answer:
                answer.read()

        flow = GoogleSignIn("cid", opener=opener, requester=FakeRequester(), wait=20)
        with self.assertRaises(GoogleSignInError) as caught:
            flow.run()
        self.assertIn("access_denied", str(caught.exception))

    def test_a_refused_client_says_what_to_check(self):
        def opener(url):
            query = parse_qs(urlparse(url).query)
            with urlopen(f"{query['redirect_uri'][0]}?error=invalid_client"
                         f"&state={query['state'][0]}", timeout=10) as answer:
                answer.read()

        flow = GoogleSignIn("cid", opener=opener, requester=FakeRequester(), wait=20)
        with self.assertRaises(GoogleSignInError) as caught:
            flow.run()
        self.assertIn("Desktop app", str(caught.exception))

    def test_a_cancelled_sign_in_returns_nothing(self):
        flow = GoogleSignIn("cid", opener=lambda url: None, requester=FakeRequester(), wait=20)
        flow.start()
        try:
            flow.cancel()
            self.assertIsNone(flow.answer())
        finally:
            flow.close()

    def test_a_client_id_is_needed(self):
        with self.assertRaises(GoogleSignInError):
            GoogleSignIn("").start()


if __name__ == "__main__":
    unittest.main()

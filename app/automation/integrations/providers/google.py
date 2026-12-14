"""Shared sign-in for the Google integrations (Gmail, Sheets, Calendar, Drive)."""
from __future__ import annotations

from ..base import AuthError, CredentialError, Integration


class GoogleIntegration(Integration):
    """A Google app that uses an OAuth token from a saved Google connection."""

    base_url = "https://www.googleapis.com"
    scopes: tuple = ()

    def validate_credentials(self, credentials: dict) -> list[str]:
        values = credentials or {}
        token = str(values.get("token") or "").strip()
        refresh = str(values.get("refresh_token") or "").strip()
        client_id = str(values.get("client_id") or "").strip()
        if token:
            return []
        if refresh and client_id:
            return []
        return [f"Connect a Google account for {self.name}. Use 'Sign in with Google' "
                f"in the connection, or paste an access token."]

    def authenticate(self, credentials: dict) -> dict:
        from ....services.google_sign_in import GoogleSignInError, access_token

        problems = self.validate_credentials(credentials)
        if problems:
            raise CredentialError(problems[0])
        try:
            token = access_token(dict(credentials))
        except GoogleSignInError as exc:
            raise AuthError(f"Google refused the sign-in for {self.name}: {exc}") from exc
        return {**credentials, "token": token}

    def refresh_credentials(self, credentials: dict) -> dict | None:
        from ....services.google_sign_in import GoogleSignInError, refresh_access_token

        client_id = str(credentials.get("client_id") or "").strip()
        refresh = str(credentials.get("refresh_token") or "").strip()
        if not client_id or not refresh:
            return None
        try:
            tokens = refresh_access_token(client_id, str(credentials.get("client_secret") or ""),
                                          refresh)
        except GoogleSignInError:
            return None
        return {**credentials, "token": tokens.get("access_token", "")}

    def call(self, http, method: str, path: str, token: str, *, params=None,
             json_body=None, data=None, headers=None, absolute: str = ""):
        url = absolute or (self.base_url + path)
        return http.request(method, url, headers={"Authorization": f"Bearer {token}",
                                                  **(headers or {})},
                            params=params, json_body=json_body, data=data)


__all__ = ["GoogleIntegration"]

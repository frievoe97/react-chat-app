"""Ephemeral test credentials; no reusable secrets are checked in."""
import secrets

TEST_LOGIN_PASSWORD = secrets.token_urlsafe(24)

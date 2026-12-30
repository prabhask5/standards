"""Settings of an invented owner's for a test that needs some: the framework itself has nobody's in it."""

from unittest import mock

from standards_ci import standard

REPOSITORY = "alex/my-standards"
OWN = {"owner": "alex", "repositories": "all", "iphone": {"prefix": "com.example", "domain": "example.com"}, "dashboard": {"address": "https://ci.example.com"}}
_read = standard.read


def settings(own: dict = OWN):
    """For setUpModule: every look at the settings finds these."""
    whole = standard.over(_read(standard.KIT / "standard.toml"), own)
    return [mock.patch.object(standard, "here", lambda *_: whole), mock.patch.object(standard, "repository", lambda *_: REPOSITORY),
            mock.patch.object(standard, "read", lambda path: _read(path) if path.is_file() else whole)]

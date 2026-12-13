"""Forge URL parsing/routing (forge_api.parse_forge_url, get_forge_api,
parse_owner_repo) — the entry point of every forge install/update flow."""
import unittest

from tests.base import setup_test_data

setup_test_data()

from infrastructure.api.forge_api import ForgeApi, get_forge_api, parse_forge_url  # noqa: E402
from infrastructure.api.gitea_api import GiteaApi  # noqa: E402
from infrastructure.api.github_api import GithubApi  # noqa: E402
from infrastructure.api.gitlab_api import GitlabApi  # noqa: E402


class ParseForgeUrlTest(unittest.TestCase):
    def test_github_variants(self):
        for url in [
            "https://github.com/owner/repo",
            "http://github.com/owner/repo",
            "github.com/owner/repo",
            "https://www.github.com/owner/repo",
            "https://github.com/owner/repo.git",
            "https://github.com/owner/repo/",
            "https://github.com/owner/repo/releases/tag/v1.0",
            "https://github.com/owner/repo/tree/main",
            "https://github.com/owner/repo?tab=readme",
            "https://github.com/owner/repo#readme",
            "git@github.com:owner/repo.git",
        ]:
            parsed = parse_forge_url(url)
            self.assertIsNotNone(parsed, url)
            api, owner, repo = parsed
            self.assertIsInstance(api, GithubApi)
            self.assertEqual((owner, repo), ("owner", "repo"), url)

    def test_gitlab_nested_groups(self):
        api, owner, repo = parse_forge_url(
            "https://gitlab.com/group/subgroup/project/-/releases"
        )
        self.assertIsInstance(api, GitlabApi)
        self.assertEqual(owner, "group/subgroup")
        self.assertEqual(repo, "project")

    def test_gitlab_selfhosted(self):
        api, owner, repo = parse_forge_url("https://gitlab.example.org/team/app")
        self.assertIsInstance(api, GitlabApi)
        self.assertEqual(api.host, "gitlab.example.org")
        self.assertEqual((owner, repo), ("team", "app"))

    def test_codeberg_and_forgejo_gitea_hosts(self):
        api, _, _ = parse_forge_url("https://codeberg.org/owner/repo")
        self.assertIsInstance(api, GiteaApi)
        self.assertEqual(api.NAME, "Codeberg")
        for host in ["gitea.example.org", "forgejo.example.org", "next.forgejo.org"]:
            api, _, _ = parse_forge_url(f"https://{host}/owner/repo")
            self.assertIsInstance(api, GiteaApi, host)
            self.assertEqual(api.NAME, "Forgejo/Gitea")

    def test_unsupported_or_invalid_urls(self):
        for url in [
            None,
            "",
            "not a url",
            "https://example.com/owner/repo",
            "https://github.com/onlyowner",
            "https://github.com/",
            "ftp://github.com/owner/repo",  # host ok but scheme irrelevant — still github
        ]:
            if url == "ftp://github.com/owner/repo":
                # scheme is not restricted to https — host routing still works
                self.assertIsNotNone(parse_forge_url(url))
                continue
            self.assertIsNone(parse_forge_url(url), repr(url))

    def test_project_url_roundtrip(self):
        api, owner, repo = parse_forge_url("https://github.com/owner/repo")
        self.assertEqual(api.project_url(owner, repo), "https://github.com/owner/repo")
        self.assertIsNotNone(parse_forge_url(api.project_url(owner, repo)))

    def test_host_case_insensitive(self):
        api, owner, repo = parse_forge_url("https://GitHub.COM/Owner/Repo")
        self.assertEqual(api.host, "github.com")
        # owner/repo keep their case (forges are case-insensitive but the
        # stored URL must round-trip)
        self.assertEqual((owner, repo), ("Owner", "Repo"))


class SplitUrlTest(unittest.TestCase):
    def test_split_basic(self):
        self.assertEqual(ForgeApi.split_url("https://github.com/o/r"), ("github.com", "o/r"))

    def test_split_with_port(self):
        self.assertEqual(ForgeApi.split_url("https://gitea.local:3000/o/r"), ("gitea.local", "o/r"))

    def test_split_invalid(self):
        for url in [None, "", "   ", "no-host"]:
            self.assertIsNone(ForgeApi.split_url(url), repr(url))

    def test_scheme_only_url_never_routes_to_a_forge(self):
        # split_url("https://") technically parses "https" as a host, but
        # no forge matches it — the routing guarantee is what matters.
        self.assertIsNone(parse_forge_url("https://"))


class GetForgeApiTest(unittest.TestCase):
    def test_returns_none_when_owner_repo_missing(self):
        self.assertIsNone(get_forge_api("https://github.com/onlyowner"))

    def test_returns_none_for_unknown_host(self):
        self.assertIsNone(get_forge_api("https://bitbucket.org/o/r"))


if __name__ == "__main__":
    unittest.main()

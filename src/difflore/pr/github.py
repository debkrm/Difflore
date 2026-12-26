"""GitHub REST API client for pull request creation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from difflore.core.errors import ServiceUnavailableError, ValidationError


@dataclass(frozen=True)
class PullRequestResult:
    """Metadata returned by GitHub after creating a pull request."""

    number: int
    html_url: str
    api_url: str
    state: str
    head: str
    base: str
    title: str


class GitHubClient:
    """Thin GitHub REST API v3 client for opening pull requests."""

    def __init__(
        self,
        *,
        token: str | None = None,
        api_base_url: str = "https://api.github.com",
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._token = token
        self._api_base_url = api_base_url.rstrip("/")
        self._http_client = http_client
        self._timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def create_pull_request(
        self,
        *,
        repo_full_name: str,
        title: str,
        body: str,
        head: str,
        base: str,
        draft: bool = False,
    ) -> PullRequestResult:
        """Open a pull request on `repo_full_name` from `head` into `base`."""
        parts = [p for p in repo_full_name.strip().split("/") if p]
        if len(parts) != 2:
            raise ValidationError(
                "repo_full_name must be in 'owner/name' format",
                details={"repository": repo_full_name},
            )
        if not self._token and self._http_client is None:
            raise ServiceUnavailableError(
                "GITHUB_TOKEN is required to open a pull request on GitHub"
            )

        url = f"{self._api_base_url}/repos/{parts[0]}/{parts[1]}/pulls"
        payload: dict[str, Any] = {
            "title": title.strip()[:256],
            "body": body.strip(),
            "head": head.strip(),
            "base": base.strip(),
            "draft": draft,
        }

        if self._http_client is not None:
            resp = self._http_client.post(url, json=payload, headers=self._headers())
        else:
            with httpx.Client(timeout=self._timeout_seconds) as client:
                resp = client.post(url, json=payload, headers=self._headers())

        if resp.status_code >= 400:
            detail = resp.text[:400]
            raise ServiceUnavailableError(
                f"GitHub PR creation failed ({resp.status_code}): {detail}",
                details={"status_code": resp.status_code, "repository": repo_full_name},
            )

        data = resp.json()
        return PullRequestResult(
            number=int(data["number"]),
            html_url=str(data["html_url"]),
            api_url=str(data.get("url") or data["html_url"]),
            state=str(data.get("state") or "open"),
            head=head,
            base=base,
            title=str(data.get("title") or title),
        )

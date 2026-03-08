#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "typer>=0.12.0",
#   "requests>=2.32.0",
#   "cffconvert>=2.0.0",
#   "python-dotenv>=1.0.0",
# ]
# ///

from __future__ import annotations

import base64
import logging
import os
import re
from pathlib import Path
from typing import Any, Iterable

import requests
import typer
from cffconvert import Citation
from dotenv import load_dotenv

API_BASE = "https://api.github.com"
PER_PAGE = 100
LOGGER = logging.getLogger("citation_scanner")
app = typer.Typer(
    add_completion=False,
    help=(
        "Scan GitHub org CITATION.cff files and print BibTeX. "
        "Uses GITHUB_TOKEN or CITATION_GITHUB_TOKEN if set "
        "(CITATION_GITHUB_TOKEN can be loaded from ~/.env)."
    ),
)


class FatalError(Exception):
    """Raised for fatal, top-level errors that should terminate the script."""


def configure_logging() -> None:
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(levelname)s: %(message)s",
    )


def load_home_env() -> None:
    env_path = Path.home() / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)
        LOGGER.info("Loaded environment from %s", env_path)
    else:
        LOGGER.debug("No ~/.env found at %s", env_path)


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "Accept": "application/vnd.github+json",
            "User-Agent": "citation-cff-bibtex-scanner",
            "X-GitHub-Api-Version": "2022-11-28",
        }
    )
    token = os.getenv("GITHUB_TOKEN")
    token_name = "GITHUB_TOKEN"
    if not token:
        token = os.getenv("CITATION_GITHUB_TOKEN")
        token_name = "CITATION_GITHUB_TOKEN"

    if token:
        session.headers["Authorization"] = f"Bearer {token}"
        LOGGER.info("Using %s authentication.", token_name)
    else:
        LOGGER.warning(
            "No GITHUB_TOKEN or CITATION_GITHUB_TOKEN found; using unauthenticated API requests (low rate limits)."
        )
    return session


def _raise_for_github_error(response: requests.Response, context: str) -> None:
    status = response.status_code
    message = ""
    try:
        payload = response.json()
        message = str(payload.get("message", ""))
    except ValueError:
        message = response.text.strip()

    if status == 404:
        raise FatalError(f"{context}: not found (404).")
    if status == 401:
        raise FatalError(
            f"{context}: unauthorized (401). Check GITHUB_TOKEN or CITATION_GITHUB_TOKEN."
        )
    if status == 403:
        remaining = response.headers.get("X-RateLimit-Remaining")
        reset = response.headers.get("X-RateLimit-Reset")
        if remaining == "0":
            extra = f" Rate limit exceeded. Reset epoch: {reset}." if reset else " Rate limit exceeded."
            raise FatalError(f"{context}: forbidden (403).{extra}")
        raise FatalError(f"{context}: forbidden (403). {message}")
    raise FatalError(f"{context}: HTTP {status}. {message}")


def github_json_get(
    session: requests.Session, url: str, *, params: dict[str, Any] | None = None, context: str
) -> Any:
    try:
        response = session.get(url, params=params, timeout=30)
    except requests.RequestException as exc:
        raise FatalError(f"{context}: request failed: {exc}") from exc

    if response.status_code >= 400:
        _raise_for_github_error(response, context)
    try:
        return response.json()
    except ValueError as exc:
        raise FatalError(f"{context}: invalid JSON response.") from exc


def list_org_repos(session: requests.Session, organization: str, max_repos: int | None) -> Iterable[dict[str, Any]]:
    emitted = 0
    page = 1

    while True:
        url = f"{API_BASE}/orgs/{organization}/repos"
        payload = github_json_get(
            session,
            url,
            params={
                "type": "public",
                "per_page": PER_PAGE,
                "page": page,
            },
            context=f"Listing repos for org '{organization}'",
        )
        if not isinstance(payload, list):
            raise FatalError(f"Unexpected API response while listing repos for '{organization}'.")
        if not payload:
            return

        for repo in payload:
            if repo.get("archived", False):
                continue
            emitted += 1
            yield repo
            if max_repos is not None and emitted >= max_repos:
                return

        page += 1


def fetch_citation_cff(session: requests.Session, full_name: str) -> str | None:
    for candidate in ("CITATION.cff", "citation.cff"):
        url = f"{API_BASE}/repos/{full_name}/contents/{candidate}"
        try:
            payload = github_json_get(session, url, context=f"Fetching {candidate} in {full_name}")
        except FatalError as exc:
            if "not found (404)" in str(exc):
                continue
            raise

        if not isinstance(payload, dict):
            raise FatalError(f"Unexpected contents response for {full_name}/{candidate}.")
        if payload.get("type") != "file":
            raise FatalError(f"{full_name}/{candidate} exists but is not a file.")

        encoded = payload.get("content")
        encoding = payload.get("encoding")
        if not isinstance(encoded, str) or encoding != "base64":
            raise FatalError(f"{full_name}/{candidate} has unsupported encoding metadata.")
        try:
            decoded = base64.b64decode(encoded, validate=False)
            return decoded.decode("utf-8")
        except Exception as exc:
            raise FatalError(f"Unable to decode {full_name}/{candidate}: {exc}") from exc

    return None


def make_bibtex_key(repo_name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", repo_name).strip("_").lower()
    if not slug:
        slug = "repo"
    if not slug[0].isalpha():
        slug = f"repo_{slug}"
    return f"{slug}_gh"


def normalize_entry_type(entry_type: str) -> str:
    cleaned = entry_type.strip().lower().lstrip("@")
    if not re.fullmatch(r"[a-z][a-z0-9_:-]*", cleaned):
        raise ValueError(
            "Invalid BibTeX entry type. Use letters/digits/underscore/colon/hyphen and start with a letter."
        )
    return cleaned


def set_bibtex_header(bibtex: str, key: str, entry_type: str) -> str:
    cleaned_entry_type = normalize_entry_type(entry_type)
    updated = re.sub(
        r"@[A-Za-z]+\s*\{\s*[^,]+\s*,",
        f"@{cleaned_entry_type}{{{key},",
        bibtex,
        count=1,
    )
    if updated == bibtex:
        raise ValueError("Unable to locate BibTeX entry header.")
    return updated


def cff_to_bibtex(cff_text: str, repo_name: str, entry_type: str) -> str:
    citation = None
    init_attempts: list[Any] = [
        lambda: Citation(cffstr=cff_text),
        lambda: Citation(cff_text),
    ]
    for attempt in init_attempts:
        try:
            citation = attempt()
            break
        except Exception:
            continue
    if citation is None:
        raise ValueError("Failed to initialize cffconvert Citation object.")

    if hasattr(citation, "as_bibtex"):
        bib = citation.as_bibtex()
        if isinstance(bib, str):
            return set_bibtex_header(bib, make_bibtex_key(repo_name), entry_type)
    raise ValueError("cffconvert Citation object does not expose as_bibtex().")


@app.command()
def main(
    organization: str = typer.Argument(..., help="GitHub organization to scan (for example: scikit-hep)."),
    max_repos: int | None = typer.Option(
        None,
        "--max-repos",
        min=1,
        help="Maximum number of non-archived public repos to scan.",
    ),
    entry_type: str = typer.Option(
        "software",
        "--entry-type",
        help="BibTeX entry type for emitted references (default: software).",
    ),
) -> None:
    """Scan org repositories for CITATION.cff and print BibTeX entries to stdout. Auth via GITHUB_TOKEN or CITATION_GITHUB_TOKEN (for example from ~/.env)."""
    configure_logging()
    load_home_env()
    session = make_session()

    try:
        cleaned_entry_type = normalize_entry_type(entry_type)
    except ValueError as exc:
        LOGGER.error("%s", exc)
        raise typer.Exit(code=1) from exc

    try:
        scanned = 0
        converted = 0
        for repo in list_org_repos(session, organization, max_repos):
            full_name = str(repo.get("full_name", "unknown/unknown"))
            scanned += 1
            LOGGER.info("Scanning %s", full_name)
            try:
                cff_text = fetch_citation_cff(session, full_name)
            except FatalError as exc:
                LOGGER.warning("%s", exc)
                continue

            if cff_text is None:
                LOGGER.debug("No CITATION.cff found in %s", full_name)
                continue

            try:
                repo_name = str(repo.get("name", "repo"))
                bibtex = cff_to_bibtex(cff_text, repo_name, cleaned_entry_type)
            except Exception as exc:
                LOGGER.warning("Conversion failed for %s: %s", full_name, exc)
                continue

            print(bibtex.strip())
            print()
            converted += 1

        LOGGER.info("Done. Scanned %d repos, converted %d CITATION.cff files.", scanned, converted)
    except FatalError as exc:
        LOGGER.error("%s", exc)
        raise typer.Exit(code=1) from exc


if __name__ == "__main__":
    app()

"""Enrich RIS citation records by aggregating metadata from scholarly APIs."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
import requests_cache
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from risforge.cleaning import parse_ris_records, write_ris_records
from risforge.io_utils import atomic_write_text

logger = logging.getLogger(__name__)

TITLE_MATCH_THRESHOLD = 0.95
CACHE_EXPIRE_DAYS = 7
REQUEST_TIMEOUT_SECONDS = 10
CANCEL_POLL_SECONDS = 0.05

DOI_PATTERN = re.compile(r"(10\.\d{4,9}/[-._;()/:A-Z0-9]+)", re.IGNORECASE)

RISPY_FIELD_MAP: dict[str, str] = {
    "doi": "doi",
    "title": "title",
    "authors": "authors",
    "journal": "secondary_title",
    "publisher": "publisher",
    "year": "year",
    "date": "date",
    "volume": "volume",
    "issue": "number",
    "start_page": "start_page",
    "end_page": "end_page",
    "abstract": "abstract",
    "issn": "issn",
    "url": "urls",
    "pdf_url": "file_attachments1",
    "keywords": "keywords",
}

_LIST_TYPE_FIELDS = {"authors", "keywords", "urls"}


def _is_cancelled(cancel_event: Any | None) -> bool:
    return cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)()


def _get_user_cache_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "risforge"


def resolve_cache_path(cache_name: str | Path | None) -> Path:
    """Resolve the on-disk base path for the requests-cache database."""
    if cache_name is None or cache_name == "risforge_cache":
        return _get_user_cache_dir() / "risforge_cache"
    return Path(cache_name).expanduser()


def build_cached_session(cache_name: str | Path | None = None) -> requests.Session:
    """Build the cached, retrying HTTP session used for scholarly API calls."""
    cache_path = resolve_cache_path(cache_name)
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    session = requests_cache.CachedSession(
        str(cache_path),
        expire_after=CACHE_EXPIRE_DAYS * 86400,
        allowable_codes=[200],
    )

    retries = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )

    session.mount("https://", HTTPAdapter(max_retries=retries))
    return session


def _interruptible_sleep(seconds: float, cancel_event: Any | None) -> bool:
    if seconds <= 0:
        return False

    deadline = time.monotonic() + seconds
    while True:
        if _is_cancelled(cancel_event):
            return True

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False

        time.sleep(min(CANCEL_POLL_SECONDS, remaining))


class RisEnricher:
    """Enriches RIS citation records with metadata from scholarly APIs."""

    def __init__(
        self,
        email: str,
        cache_name: str | Path | None = "risforge_cache",
        session: requests.Session | None = None,
    ) -> None:
        self.email = email

        if not email or "@" not in email:
            logger.warning(
                "RisEnricher initialized without a valid contact email; "
                "polite-pool access may be rejected by scholarly APIs."
            )

        self.stats: dict[str, Any] = {
            "processed": 0,
            "enriched": 0,
            "failed": 0,
            "skipped_malformed": 0,
            "api_calls": {
                "crossref": 0,
                "openalex": 0,
                "semanticscholar": 0,
                "unpaywall": 0,
            },
        }

        self.failed_records: list[dict[str, Any]] = []
        self.session = session or build_cached_session(cache_name)
        self.session.headers.update(
            {"User-Agent": f"risforge/2.0 (mailto:{self.email})"}
        )

    def extract_doi(self, record: dict[str, Any]) -> str | None:
        """Extract a DOI from a record's DOI or URL fields."""
        doi = record.get("doi", "")
        if isinstance(doi, list):
            doi = doi[0] if doi else ""

        if not doi:
            urls = record.get("urls", "")
            doi = (
                " ".join(str(u) for u in urls) if isinstance(urls, list) else str(urls)
            )

        if not isinstance(doi, str):
            doi = str(doi)

        match = DOI_PATTERN.search(doi)
        return match.group(1).lower() if match else None

    def string_similarity(self, source_text: str, target_text: str) -> float:
        """Calculate fuzzy string similarity for title comparisons."""
        if not source_text or not target_text:
            return 0.0
        return SequenceMatcher(None, source_text.lower(), target_text.lower()).ratio()

    def resolve_doi_by_title(self, record: dict[str, Any]) -> str | None:
        """Resolve a DOI via Crossref title search with secondary validation."""
        title = record.get("title")
        if not title:
            return None

        url = (
            f"https://api.crossref.org/works?query.title={quote(str(title))}"
            f"&select=DOI,title,author,issued,container-title&rows=3&mailto={self.email}"
        )

        try:
            response = self.session.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
            self.stats["api_calls"]["crossref"] += 1

            if response.status_code == 200:
                items = response.json().get("message", {}).get("items", [])

                for item in items:
                    titles = item.get("title", [""])
                    api_title = titles[0] if titles else ""
                    similarity = self.string_similarity(str(title), api_title)

                    if similarity < TITLE_MATCH_THRESHOLD:
                        continue

                    validated = False
                    src_year = str(record.get("year", "")).strip()
                    issued_parts = item.get("issued", {}).get("date-parts", [[None]])
                    api_year = (
                        str(issued_parts[0][0])
                        if issued_parts
                        and issued_parts[0]
                        and issued_parts[0][0] is not None
                        else ""
                    )

                    if src_year and api_year and src_year == api_year:
                        validated = True
                    else:
                        containers = item.get("container-title", [""])
                        api_journal = containers[0] if containers else ""
                        src_journal = str(record.get("secondary_title", "")).strip()

                        if (
                            src_journal
                            and api_journal
                            and self.string_similarity(src_journal, api_journal) > 0.8
                            or similarity >= 0.98
                        ):
                            validated = True

                    if validated:
                        doi_value = item.get("DOI")
                        if doi_value:
                            return str(doi_value).lower()

        except (requests.RequestException, ValueError, KeyError) as error:
            logger.warning("Title resolution failed for '%s': %s", title, error)

        return None

    def fetch_crossref_metadata(self, doi: str) -> dict[str, Any]:
        """Fetch authoritative bibliographic metadata from Crossref."""
        url = f"https://api.crossref.org/works/{quote(doi)}?mailto={self.email}"

        try:
            response = self.session.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
            self.stats["api_calls"]["crossref"] += 1

            if response.status_code == 200:
                payload = response.json().get("message", {})

                titles = payload.get("title", [""])
                article_title = titles[0] if titles else ""

                authors_list = []
                for author_data in payload.get("author", []):
                    family = author_data.get("family", "")
                    given = author_data.get("given", "")
                    author_str = f"{family}, {given}".strip(", ")
                    if author_str:
                        authors_list.append(author_str)

                containers = payload.get("container-title", [""])
                journal_title = containers[0] if containers else ""

                issued_parts = payload.get("issued", {}).get("date-parts", [[None]])
                published_year = None
                if issued_parts and issued_parts[0] and issued_parts[0][0] is not None:
                    published_year = str(issued_parts[0][0])

                page_string = payload.get("page", "")
                start_page, end_page = None, None
                if page_string:
                    pages = page_string.split("-", 1)
                    start_page = pages[0] if pages else None
                    end_page = pages[1] if len(pages) > 1 else None

                issns = payload.get("ISSN", [""])
                issn_value = issns[0] if issns else None

                return {
                    "title": article_title,
                    "authors": authors_list,
                    "journal": journal_title,
                    "publisher": payload.get("publisher"),
                    "year": published_year,
                    "volume": payload.get("volume"),
                    "issue": payload.get("issue"),
                    "start_page": start_page,
                    "end_page": end_page,
                    "issn": issn_value,
                }

        except (requests.RequestException, ValueError, KeyError, IndexError) as error:
            logger.warning("Crossref failed for %s: %s", doi, error)

        return {}

    def fetch_openalex_metadata(self, doi: str) -> dict[str, Any]:
        """Fetch open-access status and concepts from OpenAlex."""
        url = f"https://api.openalex.org/works/doi:{quote(doi)}?mailto={self.email}"

        try:
            response = self.session.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
            self.stats["api_calls"]["openalex"] += 1

            if response.status_code == 200:
                payload = response.json()
                concepts = [
                    c.get("display_name")
                    for c in payload.get("concepts", [])
                    if c.get("level", 99) <= 1 and c.get("display_name")
                ]
                oa_url = payload.get("open_access", {}).get("oa_url")

                return {
                    "keywords": concepts,
                    "pdf_url": oa_url,
                    "url": payload.get("id"),
                }

        except (requests.RequestException, ValueError, KeyError) as error:
            logger.warning("OpenAlex failed for %s: %s", doi, error)

        return {}

    def fetch_semanticscholar_metadata(self, doi: str) -> dict[str, Any]:
        """Fetch parsed abstract text from Semantic Scholar."""
        url = (
            f"https://api.semanticscholar.org/graph/v1/paper/DOI:{quote(doi)}"
            f"?fields=abstract,referenceCount,citationCount"
        )

        try:
            response = self.session.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
            self.stats["api_calls"]["semanticscholar"] += 1

            if response.status_code == 200:
                return {"abstract": response.json().get("abstract")}

        except (requests.RequestException, ValueError, KeyError) as error:
            logger.warning("Semantic Scholar failed for %s: %s", doi, error)

        return {}

    def fetch_unpaywall_pdf(self, doi: str) -> dict[str, Any]:
        """Fetch open-access PDF location from Unpaywall."""
        url = f"https://api.unpaywall.org/v2/{quote(doi)}?email={self.email}"

        try:
            response = self.session.get(url, timeout=REQUEST_TIMEOUT_SECONDS)
            self.stats["api_calls"]["unpaywall"] += 1

            if response.status_code == 200:
                best_oa = response.json().get("best_oa_location")
                if best_oa and best_oa.get("url_for_pdf"):
                    return {"pdf_url": best_oa.get("url_for_pdf")}

        except (requests.RequestException, ValueError, KeyError) as error:
            logger.warning("Unpaywall failed for %s: %s", doi, error)

        return {}

    def enrich_record(self, record: dict[str, Any]) -> dict[str, Any]:
        """Aggregate missing metadata selectively from scholarly APIs."""
        self.stats["processed"] += 1

        doi = self.extract_doi(record)
        title = record.get("title")

        if not doi and title:
            doi = self.resolve_doi_by_title(record)

        if not doi:
            self.stats["failed"] += 1
            self.failed_records.append(
                {
                    "original_title": title,
                    "reason": "Unresolved or Low-Confidence DOI Match",
                }
            )
            return record

        enriched_data: dict[str, Any] = {"doi": doi}

        missing_core = any(
            not record.get(f)
            for f in ("title", "authors", "secondary_title", "year", "volume")
        )
        missing_abstract = not record.get("abstract")
        missing_keywords = not record.get("keywords")
        missing_pdf = not record.get("file_attachments1")

        if missing_core:
            enriched_data.update(self.fetch_crossref_metadata(doi))

        if missing_abstract:
            enriched_data.update(self.fetch_semanticscholar_metadata(doi))

        if missing_keywords or missing_pdf:
            enriched_data.update(self.fetch_openalex_metadata(doi))

        if missing_pdf and not enriched_data.get("pdf_url"):
            unpaywall_data = self.fetch_unpaywall_pdf(doi)
            if unpaywall_data.get("pdf_url"):
                enriched_data["pdf_url"] = unpaywall_data["pdf_url"]

        modified = False

        for logical_key, rispy_field in RISPY_FIELD_MAP.items():
            new_value = enriched_data.get(logical_key)
            if not new_value:
                continue

            if not record.get(rispy_field):
                if rispy_field in _LIST_TYPE_FIELDS:
                    record[rispy_field] = (
                        new_value if isinstance(new_value, list) else [str(new_value)]
                    )
                else:
                    record[rispy_field] = (
                        new_value if isinstance(new_value, str) else str(new_value)
                    )
                modified = True

        if modified:
            self.stats["enriched"] += 1

        return record

    def enrich_file(
        self,
        input_path: str | Path,
        output_path: str | Path,
        fail_report_path: str | Path = "failed_records.json",
        request_delay_seconds: float = 0.1,
        progress_callback: Callable[[int, int], None] | None = None,
        cancel_event: Any | None = None,
    ) -> dict[str, Any]:
        """Enrich every record in a RIS file, respecting cooperative cancellation."""
        in_path = Path(input_path).expanduser()
        out_path = Path(output_path).expanduser()
        report_path = Path(fail_report_path).expanduser()

        logger.info("Loading %s...", in_path)

        try:
            records, parse_errors = parse_ris_records(in_path)
        except (OSError, TypeError, ValueError) as error:
            logger.error("Failed to parse RIS file: %s", error)
            return self.stats

        if parse_errors:
            logger.warning(
                "Encountered %d malformed record block(s) in %s, skipped.",
                len(parse_errors),
                in_path,
            )
            self.stats["skipped_malformed"] = len(parse_errors)

        total = len(records)
        enriched_records = []

        for index, record in enumerate(records):
            if _is_cancelled(cancel_event):
                logger.info("Enrichment cancelled cooperatively.")
                break

            enriched_records.append(self.enrich_record(record))

            if progress_callback is not None:
                progress_callback(index + 1, total)

            if (
                index < total - 1
                and request_delay_seconds
                and _interruptible_sleep(request_delay_seconds, cancel_event)
            ):
                logger.info("Enrichment cancelled cooperatively.")
                break

        if _is_cancelled(cancel_event):
            logger.warning(
                "Enrichment stopped early; output contains %d of %d records.",
                len(enriched_records),
                total,
            )

        write_ris_records(enriched_records, out_path)

        if self.failed_records:
            text = json.dumps(self.failed_records, indent=2, ensure_ascii=False)
            atomic_write_text(report_path, text)

        logger.info("Complete. Stats: %s", json.dumps(self.stats, indent=2))
        return self.stats

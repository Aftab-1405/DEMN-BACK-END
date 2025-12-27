import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any

import requests
from google.genai import types

from .base import GeminiBaseService
from .dependencies import APIRateLimiter

logger = logging.getLogger(__name__)

# ==============================================================================
# URL VALIDATION & CITATION UTILITIES
# ==============================================================================

# Cache for URL validation results (in-memory, per-process)
# In production, consider using Redis for cross-process caching
_url_validation_cache: dict[str, bool] = {}


def is_url_valid(url: str, timeout: int = 4) -> bool:
    """
    Quickly check if URL returns 200 OK (HEAD request for speed).

    Uses a simple in-memory cache to avoid re-validating the same URL.
    Filters out Google Search result pages which are dynamic and often 404.

    Args:
        url: The URL to validate
        timeout: Request timeout in seconds

    Returns:
        True if URL is accessible (200 OK), False otherwise
    """
    if not url or not url.startswith(("http://", "https://")):
        return False

    # Skip Google search result pages - they're dynamic and unreliable
    if "google.com/search" in url or "google.com/url?" in url:
        logger.debug(f"[URL VALIDATION] Skipping Google search URL: {url[:60]}...")
        return False

    # Check cache first
    if url in _url_validation_cache:
        return _url_validation_cache[url]

    try:
        response = requests.head(url, timeout=timeout, allow_redirects=True)
        is_valid = response.status_code == 200
        _url_validation_cache[url] = is_valid

        if not is_valid:
            logger.debug(
                f"[URL VALIDATION] Invalid ({response.status_code}): {url[:60]}..."
            )

        return is_valid
    except requests.RequestException as exc:
        logger.debug(f"[URL VALIDATION] Failed ({type(exc).__name__}): {url[:60]}...")
        _url_validation_cache[url] = False
        return False


def validate_urls_parallel(
    urls: list[str], timeout: int = 4, max_workers: int = 5
) -> dict[str, bool]:
    """
    Validate multiple URLs in parallel using ThreadPoolExecutor.

    Args:
        urls: List of URLs to validate
        timeout: Timeout per request
        max_workers: Maximum parallel workers

    Returns:
        Dict mapping URL -> is_valid
    """
    if not urls:
        return {}

    # Filter out duplicates and already-cached URLs
    unique_urls = list(set(urls))
    uncached_urls = [u for u in unique_urls if u not in _url_validation_cache]

    # Get cached results
    results = {
        u: _url_validation_cache[u] for u in unique_urls if u in _url_validation_cache
    }

    if not uncached_urls:
        return results

    # Validate uncached URLs in parallel
    with ThreadPoolExecutor(
        max_workers=min(max_workers, len(uncached_urls))
    ) as executor:
        future_to_url = {
            executor.submit(is_url_valid, url, timeout): url for url in uncached_urls
        }

        for future in future_to_url:
            url = future_to_url[future]
            try:
                results[url] = future.result(timeout=timeout + 1)
            except FuturesTimeoutError:
                logger.debug(f"[URL VALIDATION] Timeout for {url[:40]}")
                results[url] = False
                _url_validation_cache[url] = False
            except Exception as exc:
                logger.debug(
                    f"[URL VALIDATION] Parallel check failed for {url[:40]}: {exc}"
                )
                results[url] = False
                _url_validation_cache[url] = False

    return results


def extract_grounding_sources(response) -> list[dict[str, Any]]:
    """
    Extract and validate sources from Gemini's grounding_metadata.

    This is the KEY function that actually uses the grounding data from Gemini,
    rather than trusting the LLM's self-reported sources in the text.

    Args:
        response: The Gemini API response object

    Returns:
        List of validated source dictionaries with name, url, domain, and reliability
    """
    sources = []
    seen_urls = set()

    try:
        if not response.candidates or not response.candidates[0].grounding_metadata:
            logger.warning("[GROUNDING] No grounding metadata in response")
            return sources

        metadata = response.candidates[0].grounding_metadata
        chunks = (
            metadata.grounding_chunks if hasattr(metadata, "grounding_chunks") else []
        )

        if not chunks:
            logger.warning("[GROUNDING] No grounding chunks found")
            return sources

        # Extract all unique URLs for parallel validation
        urls_to_validate = []
        chunk_data = []

        for chunk in chunks:
            if not hasattr(chunk, "web") or not chunk.web:
                continue

            web = chunk.web
            url = getattr(web, "uri", None) or getattr(web, "url", None)
            title = getattr(web, "title", None) or "Source"

            if not url or url in seen_urls:
                continue

            seen_urls.add(url)
            urls_to_validate.append(url)
            chunk_data.append(
                {
                    "url": url,
                    "title": title.strip() if title else "Source",
                }
            )

        # Validate URLs in parallel
        validation_results = validate_urls_parallel(urls_to_validate)

        # Build validated source list
        for chunk_info in chunk_data:
            url = chunk_info["url"]
            title = chunk_info["title"]

            # Truncate long titles
            if len(title) > 70:
                title = title[:67] + "..."

            # Extract domain from URL
            try:
                domain = url.split("://")[-1].split("/")[0]
            except Exception:
                domain = "unknown"

            # Determine reliability based on domain
            reliability = _assess_source_reliability(domain)

            # Check if URL is valid
            is_valid = validation_results.get(url, False)

            sources.append(
                {
                    "name": title,
                    "url": url if is_valid else None,  # Only include URL if valid
                    "domain": domain,
                    "reliability": reliability,
                    "url_valid": is_valid,
                }
            )

        logger.info(
            f"[GROUNDING] Extracted {len(sources)} sources from grounding metadata"
        )
        valid_count = sum(1 for s in sources if s["url_valid"])
        logger.info(f"[GROUNDING] Valid URLs: {valid_count}/{len(sources)}")

    except Exception as exc:
        logger.error(f"[GROUNDING] Error extracting sources: {exc}", exc_info=True)

    return sources


def _assess_source_reliability(domain: str) -> str:
    """
    Assess the reliability of a source based on its domain.

    High reliability: Major news agencies, official sources, academic
    Medium reliability: Established news outlets, reputable blogs
    Low reliability: Unknown or potentially unreliable sources
    """
    domain_lower = domain.lower()

    high_reliability_domains = [
        # News agencies
        "reuters.com",
        "apnews.com",
        "afp.com",
        "bbc.com",
        "bbc.co.uk",
        # Major newspapers
        "nytimes.com",
        "washingtonpost.com",
        "theguardian.com",
        "wsj.com",
        # Official sources
        ".gov",
        ".edu",
        "who.int",
        "un.org",
        "worldbank.org",
        "imf.org",
        # Academic/Science
        "nature.com",
        "science.org",
        "nih.gov",
        "cdc.gov",
        "nejm.org",
        "thelancet.com",
        # Business/Finance
        "bloomberg.com",
        "ft.com",
        "forbes.com",
        "cnbc.com",
        # Sports
        "espn.com",
        "fifa.com",
        "icc-cricket.com",
        "nba.com",
        "nfl.com",
        # Tech
        "techcrunch.com",
        "wired.com",
        "theverge.com",
    ]

    medium_reliability_domains = [
        "cnn.com",
        "foxnews.com",
        "msnbc.com",
        "nbcnews.com",
        "cbsnews.com",
        "huffpost.com",
        "usatoday.com",
        "latimes.com",
        "economist.com",
        "wikipedia.org",  # Good for general info, but can be edited
    ]

    for high_domain in high_reliability_domains:
        if high_domain in domain_lower:
            return "high"

    for medium_domain in medium_reliability_domains:
        if medium_domain in domain_lower:
            return "medium"

    return "medium"  # Default to medium for unknown but accessible sources


def check_grounding_was_used(response) -> bool:
    """
    Check if Gemini actually performed web search grounding.

    This checks the actual metadata, not the LLM's self-reported field.
    """
    try:
        if not response.candidates or not response.candidates[0].grounding_metadata:
            return False

        metadata = response.candidates[0].grounding_metadata

        # Check for web search queries (most reliable indicator)
        if hasattr(metadata, "web_search_queries") and metadata.web_search_queries:
            return True

        # Check for grounding chunks
        if hasattr(metadata, "grounding_chunks") and metadata.grounding_chunks:
            return True

        # Check for search entry point
        if hasattr(metadata, "search_entry_point") and metadata.search_entry_point:
            return True

        return False
    except Exception:
        return False


def get_search_queries(response) -> list[str]:
    """Extract the actual search queries used by Gemini."""
    try:
        if not response.candidates or not response.candidates[0].grounding_metadata:
            return []

        metadata = response.candidates[0].grounding_metadata
        if hasattr(metadata, "web_search_queries") and metadata.web_search_queries:
            return list(metadata.web_search_queries)
        return []
    except Exception:
        return []


class HolisticVerifier:
    """Runs holistic verification with Gemini + Google search grounding."""

    def __init__(self, service: GeminiBaseService) -> None:
        self.service = service

    def verify_holistic_content(self, text: str) -> dict[str, Any]:
        try:
            logger.info("=" * 80)
            logger.info("[HOLISTIC VERIFICATION V2] Starting analysis & fact-check")
            logger.info("=" * 80)
            try:
                logger.info(f"[CONTENT] Analyzing text: {text[:200]}...")
            except UnicodeEncodeError:  # pragma: no cover - logging safety
                logger.info(f"[CONTENT] Analyzing text: {repr(text[:200])}...")

            logger.info("\n[SMART WEB SEARCH] AI-Controlled Web Search ENABLED.")

            # Get system instruction and user content separately
            system_instruction = self.service._resolve_system_instruction("holistic_verification")
            user_content = self.service._resolve_prompt(
                "holistic_verification",
                text=text,
            )

            grounding_tool = types.Tool(google_search=types.GoogleSearch())
            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                tools=[grounding_tool],
                temperature=0.1,
            )

            estimated_tokens = (
                APIRateLimiter.estimate_tokens(
                    text=user_content, image_count=0, expected_output=2000
                )
                if APIRateLimiter
                else 2500
            )

            def run_with_model(active_model: str):
                logger.info("\n[VERIFICATION] Sending request to Gemini AI...")
                logger.info(
                    "[VERIFICATION] Configuration: Web Search = ALWAYS ENABLED (AI controlled, using types.Tool)"
                )
                logger.info(
                    f"[VERIFICATION] Using model: {active_model} (CRITICAL TASK)"
                )
                return self.service._retry_with_backoff(
                    self.service.client.models.generate_content,
                    model=active_model,
                    contents=user_content,
                    config=config,
                    estimated_tokens=estimated_tokens,
                    model_name=active_model,
                )

            response = self.service._execute_with_model_failover(
                "holistic_verification", run_with_model
            )

            if not response or not response.text:
                logger.error("[VERIFICATION ERROR] Empty response from Gemini API")
                return {"success": False, "error": "Empty response from AI"}

            # ==================================================================
            # GROUNDING METADATA EXTRACTION (CRITICAL FIX)
            # ==================================================================
            # Check if web search was ACTUALLY used (not self-reported)
            actual_web_search_used = check_grounding_was_used(response)
            search_queries = get_search_queries(response)

            # Extract REAL sources from grounding metadata
            grounding_sources = extract_grounding_sources(response)

            logger.info("\n" + "=" * 60)
            logger.info("[GROUNDING METADATA] Analysis")
            logger.info("=" * 60)
            logger.info(
                f"[GROUNDING] Web search actually used: {'✅ YES' if actual_web_search_used else '❌ NO'}"
            )
            if search_queries:
                logger.info(f"[GROUNDING] Search queries: {search_queries}")
            logger.info(f"[GROUNDING] Sources found: {len(grounding_sources)}")
            for src in grounding_sources[:5]:  # Log top 5
                status = "✅" if src.get("url_valid") else "⚠️"
                logger.info(
                    f"  {status} {src.get('name', 'Unknown')[:50]} ({src.get('domain', 'unknown')})"
                )
            logger.info("=" * 60 + "\n")

            result_text = response.text.strip()
            result = self.service._extract_json(result_text)

            if not result:
                logger.error("[VERIFICATION ERROR] Failed to parse AI response")
                return {"success": False, "error": "Failed to parse AI response"}

            if result.get("nature") == "personal":
                logger.info(
                    "[HOLISTIC VERIFICATION V2] AI classified as 'personal'. Stopping early."
                )
                return {"success": True, "nature": "personal", "status": "personal"}

            overall_status = result.get("overall_status", "unverified")

            # ==================================================================
            # USE ACTUAL GROUNDING DATA, NOT SELF-REPORTED (CRITICAL FIX)
            # ==================================================================
            # Use the ACTUAL web search indicator from grounding metadata
            # instead of trusting the LLM's self-reported field
            used_search = actual_web_search_used

            # Log comparison between what LLM claimed vs reality
            llm_claimed_search = False
            if result.get("verification_results"):
                llm_claimed_search = result["verification_results"][0][
                    "verification"
                ].get("used_web_search", False)

            if llm_claimed_search != actual_web_search_used:
                logger.warning(
                    f"[GROUNDING MISMATCH] LLM claimed used_web_search={llm_claimed_search}, "
                    f"but actual grounding metadata shows: {actual_web_search_used}"
                )

            logger.info("\n" + "=" * 80)
            logger.info("[VERIFICATION COMPLETE] Result Summary")
            logger.info("=" * 80)
            logger.info(f"[STATUS] {overall_status.upper()}")
            logger.info(
                f"[WEB SEARCH USED] {'✅ YES (verified via grounding metadata)' if used_search else '❌ NO'}"
            )
            if search_queries:
                logger.info(f"[SEARCH QUERIES] {', '.join(search_queries)}")
            logger.info("=" * 80)

            # Extract LLM response data (we'll clean this up later)
            verification_results = result.get("verification_results", [])
            edit_suggestions = result.get("edit_suggestions", [])

            # ==================================================================
            # BUILD FINAL SOURCES LIST (CRITICAL FIX)
            # ==================================================================
            # Priority: Use VALIDATED grounding sources over LLM-generated ones
            all_sources = []

            if grounding_sources:
                # Use validated grounding sources (from actual web search)
                for src in grounding_sources:
                    source_entry = {
                        "name": src.get("name", "Source"),
                        "domain": src.get("domain", "unknown"),
                        "reliability": src.get("reliability", "medium"),
                        "validated": True,
                    }

                    # Only include URL if it's been validated as accessible
                    if src.get("url_valid") and src.get("url"):
                        source_entry["url"] = src["url"]
                    else:
                        # Fallback: include domain-only reference
                        source_entry["url"] = None
                        source_entry["fallback_text"] = (
                            f"{src.get('name', 'Source')} ({src.get('domain', 'unknown')})"
                        )

                    all_sources.append(source_entry)

                logger.info(
                    f"[SOURCES] Using {len(all_sources)} validated grounding sources"
                )

            elif used_search and verification_results:
                # Fallback: Use LLM-reported sources if grounding extraction failed
                # but validate them before including
                logger.warning(
                    "[SOURCES] Grounding extraction failed, falling back to LLM-reported sources"
                )
                ai_sources = verification_results[0]["verification"].get("sources", [])

                if ai_sources:
                    # Validate LLM-reported URLs
                    urls_to_check = [s.get("url") for s in ai_sources if s.get("url")]
                    validation_results = validate_urls_parallel(urls_to_check)

                    for src in ai_sources:
                        url = src.get("url")
                        is_valid = validation_results.get(url, False) if url else False

                        all_sources.append(
                            {
                                "name": src.get("name", "Source"),
                                "url": url if is_valid else None,
                                "reliability": src.get("reliability", "medium"),
                                "validated": is_valid,
                                "fallback_text": f"{src.get('name', 'Source')}"
                                if not is_valid
                                else None,
                            }
                        )

            # Log source summary
            valid_sources = sum(1 for s in all_sources if s.get("url"))
            logger.info(
                f"[SOURCES SUMMARY] Total: {len(all_sources)}, With valid URLs: {valid_sources}"
            )

            # ==================================================================
            # CLEAN VERIFICATION_RESULTS - REMOVE LLM ARTIFACTS, INJECT VALIDATED DATA
            # ==================================================================
            # The frontend reads from verification_results[].verification
            # We need to:
            # 1. Replace LLM-reported sources with validated grounding sources
            # 2. Update used_web_search with actual value from grounding metadata
            # 3. Keep only fields the frontend actually uses

            cleaned_verification_results = []
            cleaned_claims = []  # Extract claims for database backward compatibility

            for vr in verification_results:
                if vr.get("verification"):
                    # Extract claim for database field
                    claim_data = vr.get("claim", {})
                    if claim_data:
                        cleaned_claims.append(claim_data)

                    # Build clean verification object with only needed fields
                    clean_verification = {
                        "status": vr["verification"].get("status", "unverified"),
                        "verified_info": vr["verification"].get("verified_info", ""),
                        "explanation": vr["verification"].get("explanation", ""),
                        # Use validated sources from grounding, not LLM-reported
                        "sources": all_sources,
                    }

                    cleaned_verification_results.append(
                        {
                            "claim": claim_data,
                            "verification": clean_verification,
                        }
                    )
                else:
                    # Keep as-is for context mismatch results (no verification field)
                    cleaned_verification_results.append(vr)

            logger.info(
                f"[CLEANUP] Cleaned {len(cleaned_verification_results)} verification results"
            )
            logger.info(
                "[CLEANUP] Removed LLM-reported sources, injected validated grounding sources"
            )

            # ==================================================================
            # FINAL RESPONSE - ONLY WHAT FRONTEND/DATABASE NEEDS
            # ==================================================================
            # Frontend uses: status, verification_results, edit_suggestions
            # Database needs: claims (for claims_detected field), sources (for sources field)

            return {
                "success": True,
                "nature": "factual",
                "status": overall_status,
                # Claims extracted from verification_results (for database)
                "claims": cleaned_claims,
                # Clean verification_results (contains claims + verification + validated sources)
                "verification_results": cleaned_verification_results,
                # Validated sources (for database)
                "sources": all_sources,
                # Edit suggestions
                "edit_suggestions": edit_suggestions if edit_suggestions else [],
            }

        except Exception as exc:  # pragma: no cover - API edge cases
            logger.error(
                f"[GEMINI ERROR] verify_holistic_content failed: {exc}",
                exc_info=True,
            )
            return {"success": False, "error": str(exc)}

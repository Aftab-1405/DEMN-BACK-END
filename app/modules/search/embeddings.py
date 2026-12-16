"""
Embedding Service for Vector-based Semantic Search

This service generates embeddings using Gemini API and provides
vector similarity search functionality for posts and reels.
"""

import json
import logging

import numpy as np
from flask import current_app
from google import genai
from google.genai import types

logger = logging.getLogger(__name__)


# Gemini supports up to 2048 tokens (~6000-8000 chars depending on language)
# Increased from 2000 to 6000 to preserve more context, especially fact-check data
MAX_CHARS = 6000


class EmbeddingService:
    """
    Service for generating and working with text embeddings using Gemini API.

    Uses Gemini's gemini-embedding-001 model for semantic search.
    Generates 768-dimensional embeddings to match database schema.
    """

    def __init__(self, api_key: str | None = None):
        """
        Initialize the embedding service.

        Args:
            api_key: Gemini API key. If None, will try to get from app config.
        """
        if not api_key:
            try:
                api_key = current_app.config.get("GEMINI_API_KEY")
            except RuntimeError:
                # Outside app context
                pass

        if not api_key:
            raise ValueError("Gemini API key is required")

        # Initialize Gemini client (matches existing GeminiService pattern)
        self.client = genai.Client(api_key=api_key)
        # Use official Gemini embedding model
        self.model_name = "gemini-embedding-001"

        logger.info(
            f"[EMBEDDING] Initialized with model: {self.model_name} (768 dimensions)"
        )

    def generate_document_embedding(self, text: str) -> list[float]:
        """
        Generate embedding for document/content (posts/reels).

        Args:
            text: The text content to embed (caption + extracted_text)

        Returns:
            List of floats representing the embedding vector (768 dimensions)
        """
        if not text or not text.strip():
            logger.warning("[EMBEDDING] Empty text provided for embedding")
            return []

        try:
            text = text.strip()

            if len(text) > MAX_CHARS:
                logger.info(
                    f"[EMBEDDING] Document length {len(text)} chars exceeds {MAX_CHARS}, truncating..."
                )
                text = text[:MAX_CHARS]

            # Use the correct Google GenAI embedding API
            logger.debug(
                "[EMBEDDING] Calling client.models.embed_content for document..."
            )
            logger.debug(
                f"[EMBEDDING] Model: {self.model_name}, Text length: {len(text)} chars"
            )

            config = types.EmbedContentConfig(
                task_type="RETRIEVAL_DOCUMENT",
                output_dimensionality=768,
            )
            logger.debug(
                "[EMBEDDING] Requesting document embedding with output_dimensionality=768"
            )
            result = self.client.models.embed_content(
                model=self.model_name,
                contents=text,
                config=config,
            )

            logger.debug(
                f"[EMBEDDING] API call successful, result type: {type(result)}"
            )

            # Extract embedding from result
            # result.embeddings is a list of ContentEmbedding objects
            # Each ContentEmbedding has a .values attribute containing the actual embedding
            if hasattr(result, "embeddings") and len(result.embeddings) > 0:
                content_embedding = result.embeddings[
                    0
                ]  # Get first ContentEmbedding object

                # ContentEmbedding has a .values attribute with the actual float list
                if hasattr(content_embedding, "values"):
                    embedding = content_embedding.values
                    logger.info(
                        "[EMBEDDING] Extracted embedding from result.embeddings[0].values"
                    )
                else:
                    # Fallback: ContentEmbedding might be iterable itself
                    embedding = list(content_embedding)
                    logger.info(
                        "[EMBEDDING] Extracted embedding by iterating ContentEmbedding"
                    )
            else:
                logger.error("[EMBEDDING] Unexpected result structure")
                logger.error(f"[EMBEDDING] Result type: {type(result)}")
                logger.error(f"[EMBEDDING] Result attributes: {dir(result)}")
                raise ValueError(
                    f"Could not extract embedding from API response: {type(result)}"
                )

            # Validate embedding
            if not embedding or len(embedding) == 0:
                logger.error("[EMBEDDING] Empty embedding returned")
                raise ValueError("Empty embedding returned from API")

            logger.info(
                f"[EMBEDDING] Generated document embedding: {len(embedding)} dimensions"
            )
            return embedding

        except Exception as e:
            logger.error(
                f"[EMBEDDING] Failed to generate document embedding: {e}", exc_info=True
            )
            raise

    def generate_query_embedding(self, query: str) -> list[float]:
        """
        Generate embedding for search query.

        Args:
            query: The user's search query

        Returns:
            List of floats representing the query embedding vector (768 dimensions)
        """
        if not query or not query.strip():
            logger.warning("[EMBEDDING] Empty query provided for embedding")
            return []

        try:
            query = query.strip()

            # Use the correct Google GenAI embedding API
            logger.debug("[EMBEDDING] Calling client.models.embed_content for query...")
            logger.debug(
                f"[EMBEDDING] Model: {self.model_name}, Query length: {len(query)} chars"
            )

            config = types.EmbedContentConfig(
                task_type="RETRIEVAL_QUERY",
                output_dimensionality=768,
            )
            logger.debug(
                "[EMBEDDING] Requesting query embedding with output_dimensionality=768"
            )
            result = self.client.models.embed_content(
                model=self.model_name,
                contents=query,
                config=config,
            )

            logger.debug(
                f"[EMBEDDING] API call successful, result type: {type(result)}"
            )

            # Extract embedding from result
            # result.embeddings is a list of ContentEmbedding objects
            # Each ContentEmbedding has a .values attribute containing the actual embedding
            if hasattr(result, "embeddings") and len(result.embeddings) > 0:
                content_embedding = result.embeddings[
                    0
                ]  # Get first ContentEmbedding object

                # ContentEmbedding has a .values attribute with the actual float list
                if hasattr(content_embedding, "values"):
                    embedding = content_embedding.values
                    logger.info(
                        "[EMBEDDING] Extracted embedding from result.embeddings[0].values"
                    )
                else:
                    # Fallback: ContentEmbedding might be iterable itself
                    embedding = list(content_embedding)
                    logger.info(
                        "[EMBEDDING] Extracted embedding by iterating ContentEmbedding"
                    )
            else:
                logger.error("[EMBEDDING] Unexpected result structure")
                logger.error(f"[EMBEDDING] Result type: {type(result)}")
                logger.error(f"[EMBEDDING] Result attributes: {dir(result)}")
                raise ValueError(
                    f"Could not extract embedding from API response: {type(result)}"
                )

            # Validate embedding
            if not embedding or len(embedding) == 0:
                logger.error("[EMBEDDING] Empty embedding returned")
                raise ValueError("Empty embedding returned from API")

            logger.info(
                f"[EMBEDDING] Generated query embedding: {len(embedding)} dimensions"
            )
            return embedding

        except Exception as e:
            logger.error(
                f"[EMBEDDING] Failed to generate query embedding: {e}", exc_info=True
            )
            raise

    def cosine_similarity(self, vec1: list[float], vec2: list[float]) -> float:
        """
        Calculate cosine similarity between two embedding vectors.

        Args:
            vec1: First embedding vector
            vec2: Second embedding vector

        Returns:
            Similarity score between -1 and 1 (higher = more similar)
        """
        if not vec1 or not vec2:
            return 0.0

        if len(vec1) != len(vec2):
            logger.warning(
                f"[EMBEDDING] Vector dimension mismatch: {len(vec1)} vs {len(vec2)}"
            )
            return 0.0

        try:
            vec1_array = np.array(vec1, dtype=np.float32)
            vec2_array = np.array(vec2, dtype=np.float32)

            # Calculate cosine similarity
            dot_product = np.dot(vec1_array, vec2_array)
            norm1 = np.linalg.norm(vec1_array)
            norm2 = np.linalg.norm(vec2_array)

            if norm1 == 0 or norm2 == 0:
                return 0.0

            similarity = dot_product / (norm1 * norm2)
            return float(similarity)

        except Exception as e:
            logger.error(
                f"[EMBEDDING] Failed to calculate similarity: {e}", exc_info=True
            )
            return 0.0

    def generate_content_embedding(self, document_text: str) -> list[float]:
        """Compatibility helper that delegates to generate_document_embedding."""
        return self.generate_document_embedding(document_text)

    def build_embedding_document(
        self, content_type: str, content, fact_check=None, image_description: str = None
    ) -> str:
        """
        Build a focused, content-rich text document for semantic search embeddings.

        OPTIMIZED: Removed noise fields (likes, comments, URLs, timestamps) that
        don't contribute to semantic understanding. Focus on searchable content.

        Priority order:
        1. Caption (primary searchable text)
        2. Image/Video description from AI vision (critical for visual content)
        3. Extracted text from fact-check (text from images/videos)
        4. Fact-check claims and summary (what the content is about)
        5. Verification context (searchable status descriptors)

        Args:
            content_type: 'post' or 'reel'
            content: SQLAlchemy model instance
            fact_check: Optional FactCheck instance
            image_description: Optional AI-generated description of visual content
        """
        parts = []

        # === PRIORITY 1: Caption (most important) ===
        caption = getattr(content, "caption", "") or ""
        if caption.strip():
            # Add caption with context prefix for better embedding
            parts.append(f"Content caption: {caption.strip()}")

        # === PRIORITY 2: AI-generated image/video description ===
        # This is critical for searching visual content by what's IN the image
        if image_description and image_description.strip():
            parts.append(f"Visual content shows: {image_description.strip()}")

        # === PRIORITY 3: Extracted text from images/videos ===
        if fact_check and fact_check.extracted_text:
            extracted = fact_check.extracted_text.strip()
            if extracted:
                parts.append(f"Text in image/video: {extracted}")

        # === PRIORITY 4: Fact-check claims and findings ===
        if fact_check:
            # Claims are searchable content descriptions
            if fact_check.claims_detected:
                try:
                    claims = fact_check.claims_detected
                    if isinstance(claims, str):
                        claims = json.loads(claims)
                    if isinstance(claims, list):
                        claims_text = ". ".join(str(c) for c in claims if c)
                        if claims_text:
                            parts.append(f"Claims made: {claims_text}")
                    elif isinstance(claims, dict):
                        claims_text = json.dumps(claims, ensure_ascii=False)
                        parts.append(f"Claims: {claims_text}")
                except (json.JSONDecodeError, TypeError):
                    pass

            # Verification summary provides semantic context
            if fact_check.verification_results:
                try:
                    results = fact_check.verification_results
                    if isinstance(results, str):
                        results = json.loads(results)
                    if isinstance(results, dict):
                        summary = results.get("summary") or results.get(
                            "conclusion", ""
                        )
                        if summary:
                            parts.append(f"Verification finding: {summary}")
                except (json.JSONDecodeError, TypeError):
                    pass

        # === PRIORITY 5: Verification status descriptors ===
        # Include status as natural language for searching "verified", "disputed", etc.
        verification_status = getattr(content, "verification_status", None)
        if verification_status:
            status_descriptions = {
                "verified": "This content has been verified as accurate and trustworthy.",
                "approved": "This content has been approved and verified.",
                "pending": "This content is pending verification review.",
                "flagged": "This content has been flagged as potentially misleading or disputed.",
                "disputed": "This content contains disputed or controversial claims.",
                "unverified": "This content has not yet been verified.",
            }
            status_desc = status_descriptions.get(
                verification_status.lower(),
                f"Verification status: {verification_status}",
            )
            parts.append(status_desc)

        # Add fact-check status if different from verification
        if fact_check and fact_check.status:
            fc_status = fact_check.status.lower()
            if fc_status != (verification_status or "").lower():
                fc_descriptions = {
                    "verified": "Fact-check confirmed this content is accurate.",
                    "flagged": "Fact-check flagged potential misinformation.",
                    "disputed": "Fact-check found disputed claims.",
                    "pending": "Fact-check is in progress.",
                }
                if fc_status in fc_descriptions:
                    parts.append(fc_descriptions[fc_status])

        # === CONTENT TYPE CONTEXT ===
        type_context = (
            "This is a photo post."
            if content_type.lower() == "post"
            else "This is a video reel."
        )
        parts.append(type_context)

        # Assemble document - join with spaces for natural language flow
        document = " ".join(p for p in parts if p)

        # Ensure we don't exceed embedding limits
        if len(document) > MAX_CHARS:
            document = document[:MAX_CHARS]

        return document

    def generate_image_description(self, image_path_or_url: str) -> str | None:
        """
        Generate a natural language description of an image using Gemini Vision.
        This enables searching for visual content by what's actually in the image.

        Args:
            image_path_or_url: Path or URL to the image

        Returns:
            String description of the image content, or None if failed
        """
        try:
            import os

            import requests
            from google.genai import types

            # Determine if it's a URL or local path
            if image_path_or_url.startswith(("http://", "https://")):
                # Fetch image from URL
                response = requests.get(image_path_or_url, timeout=10)
                if response.status_code != 200:
                    logger.warning(
                        f"[EMBEDDING] Failed to fetch image: {response.status_code}"
                    )
                    return None
                image_data = response.content
            else:
                # Read local file
                if not os.path.exists(image_path_or_url):
                    logger.warning(
                        f"[EMBEDDING] Image file not found: {image_path_or_url}"
                    )
                    return None
                with open(image_path_or_url, "rb") as f:
                    image_data = f.read()

            # Use Gemini vision model to describe the image
            prompt = """Describe this image in detail for search indexing. Include:
1. Main subjects/objects visible
2. Actions or activities happening
3. Setting/location/background
4. Any text visible in the image
5. Colors, mood, or style

Keep the description factual and concise (2-3 sentences max).
Focus on what would help someone find this image through text search."""

            # Create image part for multimodal request
            image_part = types.Part.from_bytes(
                data=image_data,
                mime_type="image/jpeg",  # Gemini handles most image formats
            )

            response = self.client.models.generate_content(
                model="gemini-2.5-flash-lite",  # Fast, cheap vision model
                contents=[prompt, image_part],
                config=types.GenerateContentConfig(
                    max_output_tokens=150, temperature=0.2
                ),
            )

            if response and hasattr(response, "text") and response.text:
                description = response.text.strip()
                logger.info(
                    f"[EMBEDDING] Generated image description: {description[:100]}..."
                )
                return description

            return None

        except Exception as e:
            logger.warning(f"[EMBEDDING] Failed to generate image description: {e}")
            return None

    def batch_similarity_search(
        self,
        query_embedding: list[float],
        content_embeddings: list[tuple[int, str, list[float]]],
    ) -> list[tuple[int, str, float]]:
        """
        Perform batch similarity search.

        Args:
            query_embedding: The query embedding vector
            content_embeddings: List of (content_id, content_type, embedding) tuples

        Returns:
            List of (content_id, content_type, similarity_score) tuples, sorted by similarity
        """
        if not query_embedding:
            return []

        similarities = []

        for content_id, content_type, content_embedding in content_embeddings:
            if not content_embedding:
                continue

            similarity = self.cosine_similarity(query_embedding, content_embedding)
            similarities.append((content_id, content_type, similarity))

        # Sort by similarity (descending)
        similarities.sort(key=lambda x: x[2], reverse=True)

        return similarities

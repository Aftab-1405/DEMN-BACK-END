import base64
import logging
import os
from typing import Any

from moviepy.editor import VideoFileClip

from .base import GeminiBaseService
from .dependencies import APIRateLimiter

logger = logging.getLogger(__name__)


class SpeechExtractor:
    """Extracts speech/audio transcripts from videos using Gemini."""

    def __init__(self, service: GeminiBaseService) -> None:
        self.service = service

    def extract_speech_from_video_file(self, video_path: str) -> dict[str, Any]:
        logger.info(f"[GEMINI] Processing video file: {video_path}")

        if not os.path.exists(video_path):
            return {"success": False, "error": "Video file not found"}

        audio_path = os.path.splitext(video_path)[0] + ".mp3"

        try:
            logger.debug("[GEMINI] Extracting audio from video... (using moviepy)")
            video_clip = VideoFileClip(video_path)
            video_clip.audio.write_audiofile(audio_path, codec="mp3", logger=None)
            video_clip.close()

            audio_size_mb = os.path.getsize(audio_path) / (1024 * 1024)
            logger.info(
                f"[GEMINI] Audio extracted successfully: {audio_path} ({audio_size_mb:.2f} MB)"
            )

            with open(audio_path, "rb") as file_handle:
                audio_data = file_handle.read()

            encoded_audio = base64.b64encode(audio_data).decode("utf-8")

            # Get system instruction and user content separately
            system_instruction = self.service._resolve_system_instruction("speech_extraction")
            user_content = self.service._resolve_prompt("speech_extraction")

            estimated_tokens = (
                APIRateLimiter.estimate_tokens(
                    text=user_content, image_count=0, expected_output=1000
                )
                if APIRateLimiter
                else 1500
            )
            estimated_tokens += 300

            def run_with_model(active_model: str):
                from google.genai import types

                logger.info(
                    f"[GEMINI] Using model '{active_model}' for speech extraction"
                )
                
                # Build config with system instruction
                config = types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.1,
                )
                
                return self.service._retry_with_backoff(
                    self.service.client.models.generate_content,
                    model=active_model,
                    contents=[
                        {
                            "parts": [
                                {"text": user_content},
                                {
                                    "inline_data": {
                                        "mime_type": "audio/mp3",
                                        "data": encoded_audio,
                                    }
                                },
                            ]
                        }
                    ],
                    config=config,
                    estimated_tokens=estimated_tokens,
                    model_name=active_model,
                )

            response = self.service._execute_with_model_failover(
                "speech_extraction", run_with_model
            )

            if not response or not response.text:
                return {"success": False, "error": "No transcription response"}

            result_text = response.text.strip()
            if result_text == "NO_SPEECH_FOUND":
                return {"success": True, "transcript": "", "has_speech": False}

            return {"success": True, "transcript": result_text, "has_speech": True}

        except Exception as exc:  # pragma: no cover - media edge cases
            logger.error(
                f"[GEMINI ERROR] Video processing failed: {exc}", exc_info=True
            )
            return {"success": False, "error": f"Video processing failed: {exc}"}

        finally:
            if os.path.exists(audio_path):
                try:
                    os.remove(audio_path)
                    logger.debug(f"[GEMINI] Cleaned up temp audio file: {audio_path}")
                except Exception as cleanup_error:  # pragma: no cover - IO edge case
                    logger.warning(
                        f"[GEMINI WARNING] Failed to delete temp audio file: {cleanup_error}"
                    )

"""
Smart Model Selector for Intelligent Model Routing

Combines content complexity analysis and real-time capacity checking
to select the optimal Gemini model for each request.
"""

import logging

logger = logging.getLogger(__name__)


class SmartModelSelector:
    """
    Intelligent model selection based on content complexity and capacity.

    Selection Strategy:
    1. Analyze content complexity (simple/medium/complex)
    2. Check real-time model capacity (which models have quota)
    3. Match complexity to model quality/speed
    4. Select best available model
    """

    def __init__(self, analyzer, capacity_checker):
        """
        Initialize smart selector.

        Args:
            analyzer: ContentComplexityAnalyzer instance
            capacity_checker: ModelCapacityChecker instance
        """
        self.analyzer = analyzer
        self.capacity = capacity_checker

        logger.info("[SMART SELECTOR] Initialized with intelligent routing")

    def select_best_model(
        self,
        task_type: str,
        caption: str = "",
        extracted_text: str = "",
        image_present: bool = False,
        video_present: bool = False,
        prefer_quality: bool = False,
    ) -> tuple[str, str]:
        """
        Select the best model for a request.

        Args:
            task_type: Type of task (e.g., 'holistic_verification')
            caption: Post/reel caption
            extracted_text: OCR/speech extracted text
            image_present: Whether content has images
            video_present: Whether content is a video
            prefer_quality: Force highest quality model regardless of complexity

        Returns:
            tuple: (model_name, selection_reason)
        """
        try:
            # Step 1: Analyze complexity
            complexity = self.analyzer.analyze(
                caption=caption,
                extracted_text=extracted_text,
                image_present=image_present,
                video_present=video_present,
            )

            # Step 2: Get available models for this task
            capacity_map = self.capacity.get_available_models_for_task(task_type)

            if not capacity_map:
                # No models configured for this task - fall back to default
                from app.ai_config.gemini_models import MODEL_FLASH_2_5

                reason = "no_models_configured_for_task"
                logger.warning(
                    f"[SMART SELECT] {reason}, using default: {MODEL_FLASH_2_5}"
                )
                return MODEL_FLASH_2_5, reason

            # Step 3: Apply selection logic
            selected_model, reason = self._apply_selection_rules(
                task_type=task_type,
                complexity=complexity,
                capacity=capacity_map,
                prefer_quality=prefer_quality,
            )

            logger.info(
                f"[SMART SELECT] Task='{task_type}', Complexity='{complexity}' "
                f"→ Model='{selected_model}' ({reason})"
            )

            return selected_model, reason

        except Exception as e:
            # Safety fallback: On any error, use static selection
            logger.error(
                f"[SMART SELECT] Error in smart selection: {e}, falling back to static"
            )
            from app.ai_config.gemini_models import get_model_for_task

            model_name, _, _ = get_model_for_task(
                task_type, prefer_quality=prefer_quality
            )
            return model_name, f"error_fallback: {str(e)[:50]}"

    def _apply_selection_rules(
        self, task_type: str, complexity: str, capacity: dict, prefer_quality: bool
    ) -> tuple[str, str]:
        """
        Core selection algorithm.

        Selection Logic:
        1. If prefer_quality=True: Always try highest quality model
        2. If complexity='simple': Try fastest models first
        3. If complexity='medium': Try balanced models
        4. If complexity='complex': Try highest quality models
        5. Fallback: Use any available model
        6. Last resort: Use default and let rate limiter wait

        Args:
            task_type: Task type
            complexity: Content complexity ('simple', 'medium', 'complex')
            capacity: Dict of {model_name: capacity_info}
            prefer_quality: Force high quality

        Returns:
            tuple: (model_name, reason)
        """
        from app.ai_config.gemini_models import (
            MODEL_FLASH_2_0,
            MODEL_FLASH_2_5,
            MODEL_FLASH_LITE_2_0,
            MODEL_FLASH_LITE_2_5,
            MODEL_PRO_2_5,
        )

        # Define preference order based on complexity
        if prefer_quality:
            # Quality-first: Best models first
            preference_order = [MODEL_PRO_2_5, MODEL_FLASH_2_5, MODEL_FLASH_LITE_2_5]
            reason_prefix = "quality_preferred"

        elif complexity == "simple":
            # Simple content: Fastest models first (save premium quota)
            preference_order = [
                MODEL_FLASH_LITE_2_0,  # Fastest, highest RPM
                MODEL_FLASH_LITE_2_5,  # Fast, good RPM
                MODEL_FLASH_2_0,  # Fast with high TPM
                MODEL_FLASH_2_5,  # Balanced (if others busy)
            ]
            reason_prefix = "simple_content"

        elif complexity == "medium":
            # Medium content: Balanced quality/speed
            preference_order = [
                MODEL_FLASH_2_5,  # Best balance
                MODEL_FLASH_LITE_2_5,  # Good quality, faster
                MODEL_FLASH_2_0,  # High throughput
                MODEL_PRO_2_5,  # If others busy
            ]
            reason_prefix = "medium_content"

        else:  # complex
            # Complex content: Quality first
            preference_order = [
                MODEL_PRO_2_5,  # Highest quality
                MODEL_FLASH_2_5,  # Good quality
                MODEL_FLASH_LITE_2_5,  # Acceptable quality
            ]
            reason_prefix = "complex_content"

        # Try to find an available model in preference order
        for model_name in preference_order:
            if model_name in capacity:
                model_capacity = capacity[model_name]
                if model_capacity["available"]:
                    reason = (
                        f"{reason_prefix}, "
                        f"rpm={model_capacity['rpm_remaining']}/{model_capacity['rpm_limit']}, "
                        f"load={model_capacity['load_percentage']}%"
                    )
                    return model_name, reason

        # Fallback 1: Pick ANY available model from capacity map
        for model_name, model_capacity in capacity.items():
            if model_capacity["available"]:
                reason = (
                    f"fallback_any_available, load={model_capacity['load_percentage']}%"
                )
                logger.warning(
                    f"[SMART SELECT] All preferred models busy, using fallback: {model_name}"
                )
                return model_name, reason

        # Fallback 2: All models rate-limited - use default and let rate limiter handle it
        # Pick the model with the most remaining capacity (closest to being available)
        best_model = None
        best_remaining = -1

        for model_name, model_capacity in capacity.items():
            if model_capacity["rpm_remaining"] > best_remaining:
                best_remaining = model_capacity["rpm_remaining"]
                best_model = model_name

        if best_model:
            reason = f"all_rate_limited, picked_least_busy (rpm_left={best_remaining})"
            logger.warning(
                f"[SMART SELECT] All models rate-limited, using least busy: {best_model}"
            )
            return best_model, reason

        # Last resort: Return default model (should never reach here)
        from app.ai_config.gemini_models import MODEL_FLASH_2_5

        reason = "emergency_fallback"
        logger.error(
            f"[SMART SELECT] Emergency fallback (should not happen): {MODEL_FLASH_2_5}"
        )
        return MODEL_FLASH_2_5, reason

    def get_selection_stats(self) -> dict:
        """
        Get statistics about model selection and system capacity.

        Useful for monitoring and debugging.

        Returns:
            dict: System-wide capacity stats
        """
        try:
            all_status = self.capacity.get_all_models_status()

            total_models = len(all_status)
            available_models = sum(1 for s in all_status.values() if s["available"])
            avg_load = (
                sum(s["load_percentage"] for s in all_status.values()) / total_models
                if total_models > 0
                else 0
            )

            # Find most and least loaded models
            most_loaded = (
                max(all_status.items(), key=lambda x: x[1]["load_percentage"])
                if all_status
                else (None, {"load_percentage": 0})
            )

            least_loaded = (
                min(all_status.items(), key=lambda x: x[1]["load_percentage"])
                if all_status
                else (None, {"load_percentage": 0})
            )

            return {
                "total_models": total_models,
                "available_models": available_models,
                "average_load_percentage": round(avg_load, 1),
                "most_loaded_model": most_loaded[0],
                "most_loaded_percentage": most_loaded[1]["load_percentage"],
                "least_loaded_model": least_loaded[0],
                "least_loaded_percentage": least_loaded[1]["load_percentage"],
                "all_models_status": all_status,
            }

        except Exception as e:
            logger.error(f"[SMART SELECT] Error getting selection stats: {e}")
            return {"error": str(e)}

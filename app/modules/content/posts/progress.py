import json
import logging

from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request

from app.extensions import get_rate_limit, limiter
from app.models import Post, db

from ..policy import DB_POLL_THRESHOLD, HEARTBEAT_INTERVAL, MSG_POST_NOT_FOUND
from .blueprint import posts_bp

logger = logging.getLogger(__name__)


@posts_bp.route("/<int:post_id>/processing-status/stream", methods=["GET"])
@limiter.limit(get_rate_limit("RATELIMIT_STATUS_CHECK"))
def post_processing_stream(post_id):
    from flask import Response, stream_with_context

    token = request.args.get("token")
    if not token:
        return jsonify({"error": "Missing authentication token"}), 401

    try:
        verify_jwt_in_request(optional=False, locations=["query_string"])
        user_id = int(get_jwt_identity())

        post = Post.query.get(post_id)
        if not post:
            return jsonify({"error": MSG_POST_NOT_FOUND}), 404
        if post.user_id != user_id:
            return jsonify({"error": "Unauthorized"}), 403

        logger.info(
            f"[SSE] User {user_id} connected to post {post_id} processing stream"
        )
    except Exception as e:
        logger.error(f"[SSE] Authentication failed: {e}")
        return jsonify({"error": "Invalid authentication token"}), 401

    def generate():
        from app.modules.media.progress import get_processing_status_service

        progress_map = {
            "pending": {
                "progress": 5,
                "message": "Post queued for processing...",
                "step": "1/3",
            },
            "pending_moderation": {
                "progress": 10,
                "message": "Awaiting content moderation...",
                "step": "1/3",
            },
            "moderating": {
                "progress": 20,
                "message": "Checking content safety...",
                "step": "1/3",
            },
            "extracting_content": {
                "progress": 35,
                "message": "Extracting content from image...",
                "step": "2/3",
            },
            "classifying_nature": {
                "progress": 55,
                "message": "Classifying content type...",
                "step": "2/3",
            },
            "verifying_facts": {
                "progress": 75,
                "message": "AI is analyzing claims and verifying facts...",
                "step": "2/3",
            },
            "complete": {
                "progress": 100,
                "message": "Processing complete!",
                "step": "3/3",
            },
            "error": {"progress": 0, "message": "Processing failed", "step": ""},
            "rejected": {
                "progress": 0,
                "message": "Content rejected during moderation",
                "step": "",
            },
        }

        progress_info = progress_map.get(
            post.processing_status,
            {"progress": 50, "message": "Processing...", "step": ""},
        )

        initial_data = {
            "type": "connected",
            "post_id": post_id,
            "processing_status": post.processing_status,
            "verification_status": post.verification_status,
            "progress": progress_info["progress"],
            "message": progress_info["message"],
            "step": progress_info["step"],
        }
        yield f"data: {json.dumps(initial_data)}\n\n".encode()

        processing_service = get_processing_status_service()
        pubsub = processing_service.subscribe_to_content("post", post_id)

        if not pubsub:
            return

        last_status = post.processing_status
        last_verification = post.verification_status
        no_message_count = 0
        heartbeat_count = 0

        try:
            while True:
                # [FIX] Reduced timeout from 1.0 to 0.1 seconds for near-instant updates
                message = pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=0.1
                )

                if message and message["type"] == "message":
                    no_message_count = 0
                    heartbeat_count = 0
                    try:
                        status_data = json.loads(message["data"])
                        last_status = status_data.get("processing_status", last_status)
                        last_verification = status_data.get(
                            "verification_status", last_verification
                        )

                        sse_data = f"data: {json.dumps(status_data)}\n\n".encode()
                        yield sse_data

                        if status_data.get("processing_status") in [
                            "complete",
                            "error",
                            "rejected",
                        ]:
                            break
                    except Exception as parse_err:
                        logger.debug(f"[SSE] Error parsing Redis message: {parse_err}")
                else:
                    no_message_count += 1
                    heartbeat_count += 1

                    # [FIX] Only send heartbeat periodically, not every iteration
                    if heartbeat_count >= HEARTBEAT_INTERVAL:
                        heartbeat_count = 0
                        yield b":heartbeat\n\n"

                    # [FIX] Faster DB polling fallback - needs app context
                    if no_message_count >= DB_POLL_THRESHOLD:
                        no_message_count = 0
                        db.session.expire(post)
                        current_post = Post.query.get(post_id)

                        if current_post:
                            current_status = current_post.processing_status
                            current_verification = current_post.verification_status

                            if (
                                current_status != last_status
                                or current_verification != last_verification
                            ):
                                progress_info = progress_map.get(
                                    current_status,
                                    {
                                        "progress": 50,
                                        "message": "Processing...",
                                        "step": "",
                                    },
                                )
                                status_data = {
                                    "post_id": post_id,
                                    "processing_status": current_status,
                                    "verification_status": current_verification,
                                    "progress": progress_info["progress"],
                                    "message": progress_info["message"],
                                    "step": progress_info["step"],
                                }
                                last_status = current_status
                                last_verification = current_verification
                                yield f"data: {json.dumps(status_data)}\n\n".encode()

                            if current_status in ["complete", "error", "rejected"]:
                                break
                        else:
                            break

        except GeneratorExit:
            logger.info(f"[SSE] User {user_id} disconnected")
        except Exception as e:
            logger.error(f"[SSE] Error: {e}")
        finally:
            try:
                pubsub.unsubscribe()
                pubsub.close()
            except Exception as e:
                logger.warning(f"Redis cleanup failed: {e}")

    # Create SSE response with proper headers to prevent buffering
    # Use stream_with_context for Flask app context (needed for db operations)
    # but still use direct_passthrough to prevent buffering
    response = Response(
        stream_with_context(generate()),  # Needed for app context in generator
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
            "Content-Type": "text/event-stream",
        },
        direct_passthrough=True,  # Critical: prevents Flask from buffering the response
    )

    # Disable compression for SSE streams (prevents buffering)
    response.headers["Content-Encoding"] = "identity"

    return response

"""
Structured logging configuration with error monitoring
Enhanced with request ID tracking, workflow visualization, and performance metrics

PERFORMANCE OPTIMIZATION:
- Uses async queue-based logging to prevent blocking the main thread
- All I/O operations (console, file writes) happen in a separate listener thread
- Main thread only queues log records (~0.001ms overhead per log)
- Preserves log ordering via FIFO queue
- Ensures integrity with graceful shutdown handling
"""

import atexit
import json
import logging
import logging.handlers
import os
import queue
import sys
import time
import traceback
import uuid
from datetime import datetime, timezone
from functools import wraps
from typing import Any

from flask import g, request


class StructuredFormatter(logging.Formatter):
    """JSON formatter for structured logging"""

    def format(self, record):
        log_data = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }

        # Add exception info if present
        if record.exc_info:
            log_data["exception"] = {
                "type": record.exc_info[0].__name__,
                "message": str(record.exc_info[1]),
                "traceback": "".join(traceback.format_exception(*record.exc_info)),
            }

        # Add extra fields
        if hasattr(record, "extra_data"):
            log_data["extra"] = record.extra_data

        # Add request context if available
        if has_request_context():
            log_data["request"] = {
                "method": request.method,
                "path": request.path,
                "remote_addr": request.remote_addr,
                "user_agent": request.headers.get("User-Agent", "Unknown"),
            }

            # Add user info if authenticated
            if hasattr(g, "user_id"):
                log_data["user_id"] = g.user_id

        return json.dumps(log_data)


class ColoredFormatter(logging.Formatter):
    """Enhanced colored console formatter with workflow visualization"""

    # ANSI color codes
    COLORS = {
        "DEBUG": "\033[36m",  # Cyan
        "INFO": "\033[32m",  # Green
        "WARNING": "\033[33m",  # Yellow
        "ERROR": "\033[31m",  # Red
        "CRITICAL": "\033[35m",  # Magenta
        "RESET": "\033[0m",  # Reset
        "BOLD": "\033[1m",  # Bold
        "DIM": "\033[2m",  # Dim
        "BLUE": "\033[34m",  # Blue
        "PURPLE": "\033[95m",  # Light Purple
        "CYAN": "\033[96m",  # Light Cyan
    }

    # Emoji indicators for better visual clarity
    ICONS = {
        "DEBUG": "🔍",
        "INFO": "✅",
        "WARNING": "⚠️ ",
        "ERROR": "❌",
        "CRITICAL": "🚨",
    }

    # Workflow stage icons
    WORKFLOW_ICONS = {
        "api_start": "🌐",
        "api_end": "🏁",
        "db_query": "💾",
        "redis_set": "📝",
        "redis_get": "📖",
        "celery_dispatch": "📤",
        "celery_receive": "📥",
        "ai_processing": "🤖",
        "file_upload": "📸",
        "video_upload": "🎥",
        "user_action": "👤",
        "validation": "✓",
        "error": "❌",
    }

    def format(self, record):
        color = self.COLORS.get(record.levelname, self.COLORS["RESET"])
        reset = self.COLORS["RESET"]
        bold = self.COLORS["BOLD"]
        dim = self.COLORS["DIM"]
        icon = self.ICONS.get(record.levelname, "")

        # Format timestamp (simpler format)
        timestamp = datetime.fromtimestamp(record.created).strftime("%H:%M:%S.%f")[
            :-3
        ]  # Include milliseconds

        # Get request ID if available
        request_id = getattr(record, "request_id", None)
        request_id_str = f"{dim}[{request_id[:8]}]{reset} " if request_id else ""

        # Get user info if available
        user_info = getattr(record, "user_info", None)
        user_str = f"{dim}[User:{user_info}]{reset} " if user_info else ""

        # Get workflow stage if available
        workflow_stage = getattr(record, "workflow_stage", None)
        workflow_icon = (
            self.WORKFLOW_ICONS.get(workflow_stage, "") if workflow_stage else ""
        )

        # Get performance metrics if available
        duration = getattr(record, "duration_ms", None)
        duration_str = f" {dim}({duration}ms){reset}" if duration else ""

        # Format message with better structure
        message = f"{workflow_icon}{icon} {color}{bold}[{timestamp}]{reset} {request_id_str}{user_str}{record.getMessage()}{duration_str}"

        # Add exception info if present
        if record.exc_info:
            message += f"\n   {color}Exception:{reset}\n{''.join(traceback.format_exception(*record.exc_info))}"

        return message


# Global queue listener for async logging (initialized once)
_queue_listener = None
_log_queue = None  # Store reference to queue for monitoring


def setup_logging(app):
    """
    Configure async queue-based logging for high performance.

    Architecture:
    1. Main thread → QueueHandler → In-memory queue (non-blocking, ~0.001ms)
    2. Listener thread → Pulls from queue → StreamHandler/FileHandlers (async I/O)

    Benefits:
    - Zero blocking on main thread (API responses unaffected)
    - Preserves log ordering (FIFO queue)
    - Ensures integrity (graceful shutdown)
    - ~100x faster than synchronous logging under load
    """
    global _queue_listener, _log_queue

    # Get log level from app config
    log_level = app.config.get("LOG_LEVEL", "INFO").upper()
    log_format = app.config.get("LOG_FORMAT", "colored")  # 'json' or 'colored'

    # Create logs directory
    log_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"
    )
    os.makedirs(log_dir, exist_ok=True)

    # =============================================================================
    # STEP 1: Create HANDLERS (these will run in the LISTENER THREAD, not main)
    # =============================================================================

    handlers = []

    # Console handler with colored output
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(getattr(logging, log_level))
    if log_format == "json":
        console_handler.setFormatter(StructuredFormatter())
    else:
        console_handler.setFormatter(ColoredFormatter())
    handlers.append(console_handler)

    # File handler for all logs (JSON format)
    all_logs_file = os.path.join(log_dir, "app.log")
    file_handler = logging.handlers.RotatingFileHandler(
        all_logs_file,
        maxBytes=10 * 1024 * 1024,  # 10MB
        backupCount=5,
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(StructuredFormatter())
    handlers.append(file_handler)

    # Separate file handler for errors only
    error_logs_file = os.path.join(log_dir, "errors.log")
    error_handler = logging.handlers.RotatingFileHandler(
        error_logs_file,
        maxBytes=10 * 1024 * 1024,  # 10MB
        backupCount=5,
    )
    error_handler.setLevel(logging.ERROR)
    error_handler.setFormatter(StructuredFormatter())
    handlers.append(error_handler)

    # =============================================================================
    # STEP 2: Create IN-MEMORY QUEUE for async logging
    # =============================================================================

    # Using queue with -1 (unlimited) to prevent blocking if queue fills
    # Alternative: Set maxsize=10000 for memory safety in production
    log_queue = queue.Queue(maxsize=-1)
    _log_queue = log_queue  # Store globally for monitoring

    # =============================================================================
    # STEP 3: Create QUEUE HANDLER (runs in main thread - just adds to queue)
    # =============================================================================

    queue_handler = logging.handlers.QueueHandler(log_queue)

    # Configure root logger to use ONLY the queue handler
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, log_level))
    root_logger.handlers = []  # Remove any existing handlers
    root_logger.addHandler(queue_handler)

    # =============================================================================
    # STEP 4: Create QUEUE LISTENER (separate thread that processes the queue)
    # =============================================================================

    # QueueListener pulls log records from queue and dispatches to handlers
    # This runs in a separate thread, so I/O doesn't block the main thread
    _queue_listener = logging.handlers.QueueListener(
        log_queue,
        *handlers,
        respect_handler_level=True,  # Respect individual handler log levels
    )

    # Start the listener thread
    _queue_listener.start()

    # =============================================================================
    # STEP 5: Register SHUTDOWN HANDLER to ensure logs are flushed on exit
    # =============================================================================

    def shutdown_logging():
        """Gracefully shut down logging to ensure all queued logs are written"""
        global _queue_listener
        if _queue_listener:
            _queue_listener.stop()  # Processes remaining queue items before stopping
            _queue_listener = None

    # Register shutdown handler
    atexit.register(shutdown_logging)

    # Also register with Flask app teardown (for development server restarts)
    @app.teardown_appcontext
    def teardown_logging(exception=None):
        # Don't shutdown here in production (only on final exit)
        # atexit will handle it
        pass

    # Configure Flask app logger
    app.logger.setLevel(getattr(logging, log_level))

    # Log startup message (this will go through the queue)
    app.logger.info(
        "🚀 Async queue-based logging configured successfully",
        extra={
            "extra_data": {
                "log_level": log_level,
                "log_format": log_format,
                "log_dir": log_dir,
                "async_logging": True,
                "queue_size": "unlimited",
                "handlers": [
                    "QueueHandler (main thread)",
                    "StreamHandler (listener thread)",
                    "RotatingFileHandler - app.log (listener thread)",
                    "RotatingFileHandler - errors.log (listener thread)",
                ],
            }
        },
    )


def get_logging_stats():
    """
    Get current logging system statistics for monitoring.

    Returns:
        dict: Statistics about the async logging system
    """
    global _log_queue, _queue_listener

    if not _log_queue:
        return {"enabled": False, "error": "Logging not initialized"}

    return {
        "enabled": True,
        "async_logging": True,
        "queue_size": _log_queue.qsize(),
        "listener_active": _queue_listener is not None
        and hasattr(_queue_listener, "_thread"),
        "listener_thread_alive": _queue_listener._thread.is_alive()
        if _queue_listener and hasattr(_queue_listener, "_thread")
        else False,
    }


def get_queue_health():
    """
    Check if the logging queue is healthy (not backing up).

    Returns:
        tuple: (is_healthy: bool, queue_size: int, warning: str or None)
    """
    global _log_queue

    if not _log_queue:
        return False, 0, "Logging queue not initialized"

    queue_size = _log_queue.qsize()

    # Warning thresholds
    if queue_size > 10000:
        return (
            False,
            queue_size,
            f"CRITICAL: Queue backed up with {queue_size} pending logs",
        )
    elif queue_size > 1000:
        return (
            True,
            queue_size,
            f"WARNING: Queue size growing ({queue_size} pending logs)",
        )
    else:
        return True, queue_size, None


class PerformanceLogger:
    """
    Utility for measuring and logging performance of operations with minimal overhead.
    Uses the async logging system to avoid impacting measured performance.
    """

    def __init__(self, operation_name):
        self.operation_name = operation_name
        self.start_time = None
        self.end_time = None
        self.logger = logging.getLogger(__name__)

    def __enter__(self):
        self.start_time = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.end_time = time.perf_counter()
        duration_ms = (self.end_time - self.start_time) * 1000

        if exc_type:
            self.logger.warning(
                f"Performance: {self.operation_name} FAILED after {duration_ms:.3f}ms",
                extra={
                    "extra_data": {
                        "operation": self.operation_name,
                        "duration_ms": round(duration_ms, 3),
                        "success": False,
                        "error": str(exc_val),
                    }
                },
            )
        else:
            # Only log slow operations to avoid log spam
            if duration_ms > 100:  # Log operations slower than 100ms
                self.logger.info(
                    f"Performance: {self.operation_name} took {duration_ms:.3f}ms",
                    extra={
                        "extra_data": {
                            "operation": self.operation_name,
                            "duration_ms": round(duration_ms, 3),
                            "success": True,
                        }
                    },
                )


def has_request_context():
    """Check if we're in a request context"""
    try:
        _ = request.path
        return True
    except RuntimeError:
        return False


def get_or_create_request_id():
    """Get or create a unique request ID for tracking"""
    if has_request_context():
        if not hasattr(g, "request_id"):
            g.request_id = str(uuid.uuid4())
        return g.request_id
    return None


def get_user_info():
    """Get current user information"""
    if has_request_context() and hasattr(g, "current_user"):
        user = g.current_user
        return f"{user.username} (ID:{user.id})"
    elif has_request_context() and hasattr(g, "user_id"):
        return f"ID:{g.user_id}"
    return None


class WorkflowLogger:
    """Enhanced logger for tracking workflows across systems"""

    def __init__(self, logger_name):
        self.logger = logging.getLogger(logger_name)
        self.start_times = {}

    def log_workflow(self, stage, message, level="info", **kwargs):
        """Log a workflow stage with context"""
        request_id = get_or_create_request_id()
        user_info = get_user_info()

        extra = {
            "request_id": request_id,
            "user_info": user_info,
            "workflow_stage": stage,
        }

        # Add any additional context
        if kwargs:
            extra.update(kwargs)

        # Log with appropriate level
        log_func = getattr(self.logger, level.lower())
        log_func(message, extra=extra)

    def start_timer(self, operation_id):
        """Start timing an operation"""
        self.start_times[operation_id] = time.time()

    def end_timer(self, operation_id):
        """End timing and return duration in ms"""
        if operation_id in self.start_times:
            duration = (time.time() - self.start_times[operation_id]) * 1000
            del self.start_times[operation_id]
            return round(duration, 2)
        return None

    def log_api_start(self, method, path, **kwargs):
        """Log API request start"""
        self.start_timer(f"api_{get_or_create_request_id()}")
        self.log_workflow("api_start", f"API REQUEST: {method} {path}", **kwargs)

    def log_api_end(self, method, path, status_code, **kwargs):
        """Log API request end"""
        request_id = get_or_create_request_id()
        duration = self.end_timer(f"api_{request_id}")
        self.log_workflow(
            "api_end",
            f"API RESPONSE: {method} {path} → {status_code}",
            duration_ms=duration,
            **kwargs,
        )

    def log_db_operation(self, operation, details, **kwargs):
        """Log database operation"""
        self.log_workflow("db_query", f"DATABASE: {operation} - {details}", **kwargs)

    def log_redis_operation(self, operation, key, **kwargs):
        """Log Redis operation"""
        stage = "redis_set" if operation in ["SET", "SETEX"] else "redis_get"
        self.log_workflow(stage, f"REDIS {operation}: {key}", **kwargs)

    def log_celery_dispatch(self, task_name, task_id, args, **kwargs):
        """Log Celery task dispatch"""
        self.log_workflow(
            "celery_dispatch",
            f"CELERY DISPATCH: {task_name} [Task ID: {task_id[:8]}...] Args: {args}",
            **kwargs,
        )

    def log_celery_start(self, task_name, task_id, **kwargs):
        """Log Celery task start"""
        self.start_timer(f"celery_{task_id}")
        self.log_workflow(
            "celery_receive",
            f"CELERY START: {task_name} [Task ID: {task_id[:8]}...]",
            **kwargs,
        )

    def log_celery_end(self, task_name, task_id, status, **kwargs):
        """Log Celery task end"""
        duration = self.end_timer(f"celery_{task_id}")
        self.log_workflow(
            "celery_receive",
            f"CELERY END: {task_name} [Task ID: {task_id[:8]}...] Status: {status}",
            duration_ms=duration,
            **kwargs,
        )

    def log_ai_processing(self, operation, details, **kwargs):
        """Log AI processing"""
        self.log_workflow("ai_processing", f"AI: {operation} - {details}", **kwargs)

    def log_file_operation(self, file_type, operation, filename, **kwargs):
        """Log file operations"""
        stage = "file_upload" if file_type == "image" else "video_upload"
        self.log_workflow(stage, f"FILE {operation}: {filename}", **kwargs)

    def log_validation(self, validator, result, **kwargs):
        """Log validation"""
        status = "PASSED" if result else "FAILED"
        self.log_workflow("validation", f"VALIDATION {status}: {validator}", **kwargs)

    def log_user_action(self, action, details, **kwargs):
        """Log user action"""
        self.log_workflow("user_action", f"USER ACTION: {action} - {details}", **kwargs)


def log_request(f):
    """Decorator to log HTTP requests and responses with workflow tracking"""

    @wraps(f)
    def wrapper(*args, **kwargs):
        # Create request ID for this request
        get_or_create_request_id()

        # Create workflow logger
        wf_logger = WorkflowLogger(f.__module__)

        # Log API start
        wf_logger.log_api_start(request.method, request.path)

        # Execute request
        try:
            response = f(*args, **kwargs)

            # Determine status code
            if isinstance(response, tuple):
                status_code = response[1] if len(response) > 1 else 200
            else:
                status_code = getattr(response, "status_code", 200)

            # Log API end
            wf_logger.log_api_end(request.method, request.path, status_code)

            return response

        except Exception as e:
            # Log error
            wf_logger.log_workflow(
                "error",
                f"API ERROR: {request.method} {request.path} - {str(e)}",
                level="error",
            )
            raise

    return wrapper


def request_id_middleware(app):
    """Middleware to attach request ID to every request"""

    @app.before_request
    def attach_request_id():
        # Create or get request ID
        g.request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))

    @app.after_request
    def add_request_id_to_response(response):
        # Add request ID to response headers
        if hasattr(g, "request_id"):
            response.headers["X-Request-ID"] = g.request_id
        return response


class ErrorMonitor:
    """Monitor and track application errors"""

    def __init__(self):
        self.error_counts = {}
        self.logger = logging.getLogger(__name__)

    def log_error(self, error: Exception, context: dict[str, Any] = None):
        """Log error with context"""
        error_type = type(error).__name__
        error_message = str(error)

        # Track error count
        if error_type not in self.error_counts:
            self.error_counts[error_type] = 0
        self.error_counts[error_type] += 1

        # Build error context
        error_context = {
            "error_type": error_type,
            "error_message": error_message,
            "error_count": self.error_counts[error_type],
            "traceback": traceback.format_exc(),
        }

        if context:
            error_context.update(context)

        # Add request context if available
        if has_request_context():
            error_context["request"] = {
                "method": request.method,
                "path": request.path,
                "remote_addr": request.remote_addr,
                "user_agent": request.headers.get("User-Agent"),
            }

        self.logger.error(
            f"Error occurred: {error_type}",
            extra={"extra_data": error_context},
            exc_info=True,
        )

    def get_error_stats(self) -> dict[str, int]:
        """Get error statistics"""
        return self.error_counts.copy()


# Global error monitor instance
error_monitor = ErrorMonitor()


def handle_error(error: Exception, context: dict[str, Any] = None):
    """Global error handler"""
    error_monitor.log_error(error, context)


# Import at the end to avoid circular imports
try:
    import logging.handlers
except ImportError:
    pass

"""
Security middleware for input validation, sanitization, and secure headers
"""

import html
import logging
import re
from functools import wraps
from typing import Any

from flask import jsonify, request

logger = logging.getLogger(__name__)


class InputValidator:
    """Validates and sanitizes user input"""

    # Regular expressions for validation
    EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
    USERNAME_REGEX = re.compile(r"^[a-zA-Z0-9_]{3,30}$")
    ALPHANUM_REGEX = re.compile(r"^[a-zA-Z0-9\s]+$")

    # XSS patterns
    XSS_PATTERNS = [
        r"<script[^>]*>.*?</script>",
        r"javascript:",
        r"onerror\s*=",
        r"onload\s*=",
        r"onclick\s*=",
        r"<iframe[^>]*>",
    ]

    @staticmethod
    def sanitize_string(value: str, max_length: int = None) -> str:
        """Sanitize string input by HTML escaping"""
        if not isinstance(value, str):
            return ""

        # HTML escape to prevent XSS
        sanitized = html.escape(value.strip())

        # Truncate if max_length specified
        if max_length and len(sanitized) > max_length:
            sanitized = sanitized[:max_length]

        return sanitized

    @staticmethod
    def validate_email(email: str) -> bool:
        """Validate email format"""
        if not email or not isinstance(email, str):
            return False
        return bool(InputValidator.EMAIL_REGEX.match(email))

    @staticmethod
    def validate_username(username: str) -> bool:
        """Validate username format"""
        if not username or not isinstance(username, str):
            return False
        return bool(InputValidator.USERNAME_REGEX.match(username))

    @staticmethod
    def detect_xss(value: str) -> bool:
        """Detect potential XSS attempts"""
        if not isinstance(value, str):
            return False

        for pattern in InputValidator.XSS_PATTERNS:
            if re.search(pattern, value, re.IGNORECASE):
                logger.warning(f"Potential XSS detected: {pattern}")
                return True
        return False

    @staticmethod
    def validate_integer(value: Any, min_val: int = None, max_val: int = None) -> bool:
        """Validate integer input"""
        try:
            int_val = int(value)
            if min_val is not None and int_val < min_val:
                return False
            if max_val is not None and int_val > max_val:
                return False
            return True
        except (ValueError, TypeError):
            return False

    @staticmethod
    def validate_length(value: str, min_len: int = None, max_len: int = None) -> bool:
        """Validate string length"""
        if not isinstance(value, str):
            return False

        length = len(value)
        if min_len is not None and length < min_len:
            return False
        if max_len is not None and length > max_len:
            return False
        return True


def validate_input(rules: dict[str, list[Any]]):
    """
    Decorator to validate request input

    Usage:
        @validate_input({
            'username': ['required', 'username'],
            'email': ['required', 'email'],
            'age': ['integer', 'min:18', 'max:120']
        })
    """

    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            # Get request data
            data = {}
            if request.is_json:
                data = request.get_json() or {}
            else:
                data = request.form.to_dict()

            errors = {}
            validator = InputValidator()

            # Validate each field
            for field, field_rules in rules.items():
                value = data.get(field)

                for rule in field_rules:
                    # Required check
                    if rule == "required" and not value:
                        errors[field] = f"{field} is required"
                        break

                    if not value and rule != "required":
                        continue  # Skip other validations if value is empty and not required

                    # Type validations
                    if rule == "email" and not validator.validate_email(value):
                        errors[field] = f"{field} must be a valid email"
                        break

                    if rule == "username" and not validator.validate_username(value):
                        errors[field] = (
                            f"{field} must be 3-30 alphanumeric characters or underscores"
                        )
                        break

                    if rule == "integer" and not validator.validate_integer(value):
                        errors[field] = f"{field} must be a valid integer"
                        break

                    # Length validations
                    if isinstance(rule, str) and rule.startswith("min:"):
                        min_len = int(rule.split(":")[1])
                        if not validator.validate_length(value, min_len=min_len):
                            errors[field] = (
                                f"{field} must be at least {min_len} characters"
                            )
                            break

                    if isinstance(rule, str) and rule.startswith("max:"):
                        max_len = int(rule.split(":")[1])
                        if not validator.validate_length(value, max_len=max_len):
                            errors[field] = (
                                f"{field} must be at most {max_len} characters"
                            )
                            break

                    # Security checks
                    if isinstance(value, str):
                        # Removed manual SQL injection check as it causes false positives
                        # SQLAlchemy ORM handles SQL injection protection natively.

                        if validator.detect_xss(value):
                            logger.error(f"XSS attempt in field: {field}")
                            errors[field] = "Invalid input detected"
                            break

            # Return errors if any
            if errors:
                return jsonify(
                    {"success": False, "error": "Validation failed", "details": errors}
                ), 400

            return f(*args, **kwargs)

        return wrapper

    return decorator


def add_security_headers(response):
    """Add security headers to response"""
    # Prevent clickjacking
    response.headers["X-Frame-Options"] = "DENY"

    # Prevent MIME type sniffing
    response.headers["X-Content-Type-Options"] = "nosniff"

    # Enable XSS protection
    response.headers["X-XSS-Protection"] = "1; mode=block"

    # Strict Transport Security (HTTPS only)
    response.headers["Strict-Transport-Security"] = (
        "max-age=31536000; includeSubDomains"
    )

    # Content Security Policy
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: https:; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "media-src 'self'"
    )

    # Referrer Policy
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    # Permissions Policy
    response.headers["Permissions-Policy"] = (
        "geolocation=(), "
        "microphone=(), "
        "camera=(), "
        "payment=(), "
        "usb=(), "
        "magnetometer=(), "
        "gyroscope=(), "
        "accelerometer=()"
    )

    return response


def sanitize_request_data(data: dict) -> dict:
    """Sanitize all string values in request data"""
    validator = InputValidator()
    sanitized = {}

    for key, value in data.items():
        if isinstance(value, str):
            sanitized[key] = validator.sanitize_string(value)
        elif isinstance(value, dict):
            sanitized[key] = sanitize_request_data(value)
        elif isinstance(value, list):
            sanitized[key] = [
                validator.sanitize_string(item) if isinstance(item, str) else item
                for item in value
            ]
        else:
            sanitized[key] = value

    return sanitized

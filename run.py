"""
═══════════════════════════════════════════════════════════
WORKFLOWS IN THIS FILE:

  1. APP INITIALIZATION FLOW → _create_flask_app() - Load env, create Flask app instance
  2. SERVER STARTUP FLOW     → app.run() - Start Flask development server
═══════════════════════════════════════════════════════════
"""

import os
import sys

from dotenv import load_dotenv

load_dotenv()

sys.stdout.reconfigure(line_buffering=True) if hasattr(
    sys.stdout, "reconfigure"
) else None
os.environ["PYTHONUNBUFFERED"] = "1"


def _create_flask_app():
    # ─── APP INITIALIZATION FLOW ─── Create Flask app with environment-specific config
    from app import create_app as create_flask_app

    return create_flask_app(os.getenv("FLASK_ENV", "development"))


app = _create_flask_app()

if __name__ == "__main__":
    # ─── SERVER STARTUP FLOW ─── Start Flask development server on configured port
    port = int(os.getenv("PORT", 5000))
    print(f"[SERVER] Starting INDIA backend on port {port}...")
    print("[SERVER] Logging configured for immediate output in background threads")
    app.run(
        host="0.0.0.0",  # noqa: S104 - dev server exposed intentionally
        port=port,
        debug=os.getenv("FLASK_DEBUG", "False").lower() == "true",
        use_reloader=False,
    )

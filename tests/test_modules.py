"""Checks specific to the feature layout."""

import ast
from pathlib import Path
from unittest.mock import Mock

from app.models import Notification
from app.modules.notifications.service import create_notification
from app.modules.notifications.stream import notification_service


def test_features_do_not_import_another_features_http_handlers():
    root = Path(__file__).resolve().parents[1] / "app" / "modules"
    http_modules = {"accounts.auth", "accounts.users", "content.posts", "content.reels"}
    http_modules.update(f"{p.parent.name}.routes" for p in root.glob("*/routes.py"))
    for file in root.glob("*/**/*.py"):
        owner = file.relative_to(root).parts[0]
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                imports = [f"{node.module}.{alias.name}" for alias in node.names]
            elif isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            else:
                continue
            for name in imports:
                for target in http_modules:
                    if target.split(".")[0] == owner:
                        continue
                    prefix = "app.modules." + target
                    assert name != prefix and not name.startswith(prefix + "."), (
                        file,
                        name,
                    )


def test_notification_service_persists_and_publishes(application, monkeypatch):
    publish = Mock()
    monkeypatch.setattr(notification_service, "publish_notification", publish)
    with application.app_context():
        assert create_notification(1, 1, "follow") is None
        first = create_notification(2, 1, "like", post_id=1)
        second = create_notification(2, 1, "like", post_id=1)
        assert first.id == second.id
        assert Notification.query.filter_by(user_id=2).count() == 1
        assert publish.call_count == 2
        recipient, event = publish.call_args.args
        assert recipient == 2
        assert event["actor"]["username"] == "reader"
        assert event["post_id"] == 1

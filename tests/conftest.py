import pytest

from app import create_app, db
from app.models import FactCheck, Like, Post, Reel, User
from config import Config, config


@pytest.fixture(scope="session")
def application():
    class TestConfig(Config):
        TESTING = True
        CORS_ORIGINS = ["https://app.example.org"]
        SQLALCHEMY_DATABASE_URI = "sqlite://"
        SQLALCHEMY_ENGINE_OPTIONS = {}
        CACHE_TYPE = "SimpleCache"
        CACHE_OPTIONS = {}
        RATELIMIT_ENABLED = False
        JWT_SECRET_KEY = "local-test-key-for-contract-tests-only"

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(config, "contracts", TestConfig)
        patch.setenv("SERVE_FRONTEND", "false")
        app = create_app("contracts")
        with app.app_context():
            viewer = User(
                username="reader", email="reader@example.org", password_hash="unused"
            )
            author = User(
                username="author", email="author@example.org", password_hash="unused"
            )
            db.session.add_all([viewer, author])
            db.session.flush()
            viewer.follow(author)
            db.session.add_all(
                [
                    Post(
                        user_id=author.id,
                        image_url="/image",
                        verification_status="verified",
                        likes_count=1,
                    ),
                    Post(
                        user_id=author.id,
                        image_url="/pending",
                        verification_status="pending",
                    ),
                    Reel(
                        user_id=author.id,
                        video_url="/video",
                        verification_status="verified",
                        likes_count=2,
                    ),
                ]
            )
            db.session.flush()
            db.session.add_all(
                [
                    Like(user_id=viewer.id, post_id=1),
                    FactCheck(post_id=1, status="verified"),
                ]
            )
            db.session.commit()
        yield app
        with app.app_context():
            db.session.remove()
            db.drop_all()

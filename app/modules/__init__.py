"""Composition root for feature blueprints. Import only after extension setup."""


def register_modules(app):
    from app.modules.accounts.auth import auth_bp
    from app.modules.accounts.users import users_bp
    from app.modules.analytics.routes import analytics_bp
    from app.modules.content.posts import posts_bp
    from app.modules.content.reels import reels_bp
    from app.modules.media.routes import uploads_bp
    from app.modules.notifications.routes import notifications_bp
    from app.modules.social.routes import social_bp
    from app.modules.verification.routes import fact_check_bp

    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(users_bp, url_prefix="/api/users")
    app.register_blueprint(posts_bp, url_prefix="/api/posts")
    app.register_blueprint(reels_bp, url_prefix="/api/reels")
    app.register_blueprint(social_bp, url_prefix="/api/social")
    app.register_blueprint(fact_check_bp, url_prefix="/api/fact-check")
    app.register_blueprint(analytics_bp, url_prefix="/api/analytics")
    app.register_blueprint(uploads_bp, url_prefix="/api/uploads")
    app.register_blueprint(notifications_bp, url_prefix="/api/notifications")

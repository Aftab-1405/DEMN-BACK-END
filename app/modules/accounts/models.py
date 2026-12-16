from datetime import datetime, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db

# Association table for followers
followers = db.Table(
    "followers",
    db.Column("follower_id", db.Integer, db.ForeignKey("users.id"), primary_key=True),
    db.Column("followed_id", db.Integer, db.ForeignKey("users.id"), primary_key=True),
    db.Column(
        "created_at",
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    ),
)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    # Industry standards: username (30), email (254 RFC 5321), full_name (100)
    username = db.Column(db.String(30), unique=True, nullable=False, index=True)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(100), index=True)
    bio = db.Column(db.Text)  # 150 chars enforced at app level
    profile_picture = db.Column(db.String(2048))  # Industry standard URL length
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), index=True
    )
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    followers_count = db.Column(db.Integer, default=0, nullable=False)
    following_count = db.Column(db.Integer, default=0, nullable=False)
    posts_count = db.Column(db.Integer, default=0, nullable=False)

    posts = db.relationship(
        "Post", backref="author", lazy="dynamic", cascade="all, delete-orphan"
    )
    reels = db.relationship(
        "Reel", backref="author", lazy="dynamic", cascade="all, delete-orphan"
    )
    comments = db.relationship(
        "Comment", backref="author", lazy="dynamic", cascade="all, delete-orphan"
    )
    likes = db.relationship(
        "Like", backref="user", lazy="dynamic", cascade="all, delete-orphan"
    )

    followed = db.relationship(
        "User",
        secondary=followers,
        primaryjoin=(followers.c.follower_id == id),
        secondaryjoin=(followers.c.followed_id == id),
        backref=db.backref("followers", lazy="dynamic"),
        lazy="dynamic",
    )

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def follow(self, user):
        if not self.is_following(user):
            self.followed.append(user)
            self.following_count += 1
            user.followers_count += 1

    def unfollow(self, user):
        if self.is_following(user):
            self.followed.remove(user)
            self.following_count = max(0, self.following_count - 1)
            user.followers_count = max(0, user.followers_count - 1)

    def is_following(self, user):
        return (
            self.followed.filter(followers.c.followed_id == user.id).first() is not None
        )

    def get_follower_count(self):
        return self.followers_count

    def get_following_count(self):
        return self.following_count

    def to_dict(self, include_email=False):
        data = {
            "id": self.id,
            "username": self.username,
            "full_name": self.full_name,
            "bio": self.bio,
            "profile_picture": self.profile_picture,
            "followers_count": self.followers_count,
            "following_count": self.following_count,
            "posts_count": self.posts_count,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if include_email:
            data["email"] = self.email
        return data


class RefreshToken(db.Model):
    """
    Refresh token model for secure token refresh mechanism.

    Stores refresh tokens in database to enable:
    - Token revocation on logout
    - Device/session tracking
    - Security audit trail
    """

    __tablename__ = "refresh_tokens"

    __table_args__ = (
        db.Index("idx_refresh_token_user", "user_id"),
        db.Index("idx_refresh_token_expires", "expires_at"),
        db.Index("idx_refresh_token_token", "token"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token = db.Column(db.String(255), unique=True, nullable=False, index=True)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    revoked_at = db.Column(db.DateTime, nullable=True)
    device_info = db.Column(
        db.String(255), nullable=True
    )  # Optional: browser/device info
    ip_address = db.Column(db.String(45), nullable=True)  # Optional: IPv4 or IPv6

    user = db.relationship("User", backref="refresh_tokens")

    def is_expired(self):
        """Check if token has expired."""
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        # Handle both timezone-aware and naive datetimes
        if self.expires_at.tzinfo is None:
            expires = self.expires_at.replace(tzinfo=timezone.utc)
        else:
            expires = self.expires_at
        return now > expires

    def is_revoked(self):
        """Check if token has been revoked."""
        return self.revoked_at is not None

    def revoke(self):
        """Revoke the refresh token."""
        from datetime import datetime, timezone

        self.revoked_at = datetime.now(timezone.utc)

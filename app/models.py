from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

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


class Post(db.Model):
    __tablename__ = "posts"

    __table_args__ = (
        db.Index("idx_user_created", "user_id", "created_at"),
        db.Index("idx_verification_status", "verification_status"),
        db.Index("idx_processing_status", "processing_status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    image_url = db.Column(
        db.String(2048), nullable=False
    )  # Industry standard URL length
    caption = db.Column(db.Text)  # 2200 chars enforced at app level
    verification_status = db.Column(db.String(20), default="pending", index=True)
    processing_status = db.Column(db.String(30), default="pending", index=True)
    is_edited = db.Column(db.Boolean, default=False)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), index=True
    )
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    likes_count = db.Column(db.Integer, default=0, nullable=False)
    comments_count = db.Column(db.Integer, default=0, nullable=False)

    # Vector embedding fields for semantic search
    embedding = db.Column(
        db.Text, nullable=True
    )  # JSON array of floats (768 dimensions)
    embedding_model = db.Column(
        db.String(50), nullable=True, default="text-embedding-004"
    )
    embedding_task_type = db.Column(
        db.String(50), nullable=True, default="retrieval_document"
    )
    embedding_updated_at = db.Column(db.DateTime, nullable=True)

    comments = db.relationship(
        "Comment", backref="post", lazy="dynamic", cascade="all, delete-orphan"
    )
    likes = db.relationship(
        "Like", backref="post", lazy="dynamic", cascade="all, delete-orphan"
    )
    fact_checks = db.relationship(
        "FactCheck", backref="post", lazy="dynamic", cascade="all, delete-orphan"
    )

    def get_like_count(self):
        return self.likes.count()

    def get_comment_count(self):
        return self.comments.count()

    def is_liked_by(self, user_id):
        return self.likes.filter_by(user_id=user_id).count() > 0

    def to_dict(self, current_user_id=None, is_liked=None, fact_check=None):
        fact_check_data = None
        if fact_check:
            fact_check_data = fact_check.to_dict()
        else:
            latest_fact_check = self.fact_checks.order_by(
                FactCheck.created_at.desc()
            ).first()
            if latest_fact_check:
                fact_check_data = latest_fact_check.to_dict()

        liked_status = False
        if is_liked is not None:
            liked_status = is_liked
        elif current_user_id:
            liked_status = self.is_liked_by(current_user_id)

        return {
            "id": self.id,
            "user_id": self.user_id,
            "author": self.author.to_dict(),
            "image_url": self.image_url,
            "caption": self.caption,
            "verification_status": self.verification_status,
            "processing_status": self.processing_status,
            "is_edited": self.is_edited,
            "likes_count": self.likes_count,
            "comments_count": self.comments_count,
            "is_liked": liked_status,
            "fact_check": fact_check_data,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Reel(db.Model):
    __tablename__ = "reels"

    __table_args__ = (
        db.Index("idx_reel_user_created", "user_id", "created_at"),
        db.Index("idx_reel_verification_status", "verification_status"),
        db.Index("idx_reel_processing_status", "processing_status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    video_url = db.Column(
        db.String(2048), nullable=False
    )  # Industry standard URL length
    thumbnail_url = db.Column(db.String(2048))  # Industry standard URL length
    caption = db.Column(db.Text)  # 2200 chars enforced at app level
    verification_status = db.Column(db.String(20), default="pending", index=True)
    processing_status = db.Column(db.String(30), default="pending", index=True)
    is_edited = db.Column(db.Boolean, default=False)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), index=True
    )
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    likes_count = db.Column(db.Integer, default=0, nullable=False)
    comments_count = db.Column(db.Integer, default=0, nullable=False)

    # Vector embedding fields for semantic search
    embedding = db.Column(
        db.Text, nullable=True
    )  # JSON array of floats (768 dimensions)
    embedding_model = db.Column(
        db.String(50), nullable=True, default="text-embedding-004"
    )
    embedding_task_type = db.Column(
        db.String(50), nullable=True, default="retrieval_document"
    )
    embedding_updated_at = db.Column(db.DateTime, nullable=True)

    comments = db.relationship(
        "Comment", backref="reel", lazy="dynamic", cascade="all, delete-orphan"
    )
    likes = db.relationship(
        "Like", backref="reel", lazy="dynamic", cascade="all, delete-orphan"
    )
    fact_checks = db.relationship(
        "FactCheck", backref="reel", lazy="dynamic", cascade="all, delete-orphan"
    )

    def get_like_count(self):
        return self.likes.count()

    def get_comment_count(self):
        return self.comments.count()

    def is_liked_by(self, user_id):
        return self.likes.filter_by(user_id=user_id).count() > 0

    def to_dict(self, current_user_id=None, is_liked=None, fact_check=None):
        fact_check_data = None
        if fact_check:
            fact_check_data = fact_check.to_dict()
        else:
            latest_fact_check = self.fact_checks.order_by(
                FactCheck.created_at.desc()
            ).first()
            if latest_fact_check:
                fact_check_data = latest_fact_check.to_dict()

        liked_status = False
        if is_liked is not None:
            liked_status = is_liked
        elif current_user_id:
            liked_status = self.is_liked_by(current_user_id)

        return {
            "id": self.id,
            "user_id": self.user_id,
            "author": self.author.to_dict(),
            "video_url": self.video_url,
            "thumbnail_url": self.thumbnail_url,
            "caption": self.caption,
            "verification_status": self.verification_status,
            "processing_status": self.processing_status,
            "is_edited": self.is_edited,
            "likes_count": self.likes_count,
            "comments_count": self.comments_count,
            "is_liked": liked_status,
            "fact_check": fact_check_data,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Comment(db.Model):
    __tablename__ = "comments"

    __table_args__ = (
        db.Index("idx_comment_post_created", "post_id", "created_at"),
        db.Index("idx_comment_reel_created", "reel_id", "created_at"),
        db.Index("idx_comment_user", "user_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    post_id = db.Column(
        db.Integer, db.ForeignKey("posts.id"), nullable=True, index=True
    )
    reel_id = db.Column(
        db.Integer, db.ForeignKey("reels.id"), nullable=True, index=True
    )
    text = db.Column(db.Text, nullable=False)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), index=True
    )
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "author": self.author.to_dict(),
            "post_id": self.post_id,
            "reel_id": self.reel_id,
            "text": self.text,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Like(db.Model):
    __tablename__ = "likes"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    post_id = db.Column(
        db.Integer, db.ForeignKey("posts.id"), nullable=True, index=True
    )
    reel_id = db.Column(
        db.Integer, db.ForeignKey("reels.id"), nullable=True, index=True
    )
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), index=True
    )

    __table_args__ = (
        db.UniqueConstraint("user_id", "post_id", name="unique_post_like"),
        db.UniqueConstraint("user_id", "reel_id", name="unique_reel_like"),
        db.Index("idx_like_post_created", "post_id", "created_at"),
        db.Index("idx_like_reel_created", "reel_id", "created_at"),
    )


class FactCheck(db.Model):
    __tablename__ = "fact_checks"

    __table_args__ = (
        db.Index("idx_factcheck_post", "post_id"),
        db.Index("idx_factcheck_reel", "reel_id"),
        db.Index("idx_factcheck_status", "status"),
        db.Index("idx_factcheck_created", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(
        db.Integer, db.ForeignKey("posts.id"), nullable=True, index=True
    )
    reel_id = db.Column(
        db.Integer, db.ForeignKey("reels.id"), nullable=True, index=True
    )

    extracted_text = db.Column(db.Text)
    claims_detected = db.Column(db.JSON)
    verification_results = db.Column(db.JSON)
    sources = db.Column(db.JSON)
    status = db.Column(db.String(20))
    edit_suggestions = db.Column(db.JSON)

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    verified_at = db.Column(db.DateTime)

    def to_dict(self):
        return {
            "id": self.id,
            "post_id": self.post_id,
            "reel_id": self.reel_id,
            "extracted_text": self.extracted_text,
            "claims_detected": self.claims_detected,
            "verification_results": self.verification_results,
            "sources": self.sources,
            "status": self.status,
            "edit_suggestions": self.edit_suggestions,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "verified_at": self.verified_at.isoformat() if self.verified_at else None,
        }


class Notification(db.Model):
    __tablename__ = "notifications"

    __table_args__ = (
        db.Index("idx_notification_user_read", "user_id", "is_read"),
        db.Index("idx_notification_user_created", "user_id", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    actor_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )

    type = db.Column(db.String(20), nullable=False, index=True)

    post_id = db.Column(db.Integer, db.ForeignKey("posts.id"), nullable=True)
    reel_id = db.Column(db.Integer, db.ForeignKey("reels.id"), nullable=True)
    comment_id = db.Column(db.Integer, db.ForeignKey("comments.id"), nullable=True)

    is_read = db.Column(db.Boolean, default=False, index=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), index=True
    )

    user = db.relationship(
        "User", foreign_keys=[user_id], backref="notifications_received"
    )
    actor = db.relationship(
        "User", foreign_keys=[actor_id], backref="notifications_sent"
    )

    # [FIX] Added cascades to these relationships so notifications get deleted
    # when the parent object (Post, Reel, or Comment) is deleted.
    post = db.relationship(
        "Post",
        foreign_keys=[post_id],
        backref=db.backref("notifications", cascade="all, delete-orphan"),
    )
    reel = db.relationship(
        "Reel",
        foreign_keys=[reel_id],
        backref=db.backref("notifications", cascade="all, delete-orphan"),
    )
    comment = db.relationship(
        "Comment",
        foreign_keys=[comment_id],
        backref=db.backref("notifications", cascade="all, delete-orphan"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "actor": self.actor.to_dict() if self.actor else None,
            "type": self.type,
            "post_id": self.post_id,
            "reel_id": self.reel_id,
            "comment_id": self.comment_id,
            "is_read": self.is_read,
            "created_at": (
                self.created_at.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z")
                if self.created_at
                else None
            ),
            "post": {"id": self.post.id, "image_url": self.post.image_url}
            if self.post
            else None,
            "reel": {"id": self.reel.id, "video_url": self.reel.video_url}
            if self.reel
            else None,
            "comment_text": self.comment.text if self.comment else None,
        }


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

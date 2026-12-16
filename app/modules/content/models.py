from datetime import datetime, timezone

from app.extensions import db
from app.modules.verification.models import FactCheck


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

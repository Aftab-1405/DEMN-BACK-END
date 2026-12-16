from datetime import datetime, timezone

from app.extensions import db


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

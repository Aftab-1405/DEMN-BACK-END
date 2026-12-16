from datetime import datetime, timezone

from app.extensions import db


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

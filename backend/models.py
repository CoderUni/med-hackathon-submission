from datetime import date, datetime, timezone
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func

db = SQLAlchemy()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Prescription(db.Model):
    __tablename__ = "prescriptions"
    __table_args__ = (
        db.CheckConstraint(
            "pathway IN ('IN_HOUSE', 'EXTERNAL', 'BOTH')",
            name="ck_prescriptions_pathway",
        ),
        db.CheckConstraint(
            "external_delivery_status IN "
            "('NOT_APPLICABLE', 'PENDING_PAYMENT', 'DELIVERING', 'ARRIVED', 'PRE_ARRANGED')",
            name="ck_prescriptions_external_delivery_status",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    prescription_no = db.Column(db.String(64), unique=True, nullable=False)
    patient_no = db.Column(db.String(64), nullable=False, index=True)
    patient_name = db.Column(db.String(100), nullable=True)
    id_card = db.Column(db.String(32), nullable=True)
    medication_date = db.Column(
        db.Date, nullable=False, default=date.today, server_default=func.current_date()
    )
    pathway = db.Column(db.String(16), nullable=False)
    progress_id = db.Column(db.SmallInteger, nullable=False, default=10)
    external_delivery_status = db.Column(
        db.String(24),
        nullable=False,
        default="NOT_APPLICABLE",
        server_default="NOT_APPLICABLE",
    )
    external_arrived_at = db.Column(db.DateTime(timezone=True), nullable=True)
    is_rescheduled = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default=db.false(),
    )
    step_entered_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )
    checkin_time = db.Column(db.DateTime(timezone=True), nullable=True)
    compounding_time = db.Column(db.DateTime(timezone=True), nullable=True)
    verification_time = db.Column(db.DateTime(timezone=True), nullable=True)
    signoff_time = db.Column(db.DateTime(timezone=True), nullable=True)
    predicted_total_wait_mins = db.Column(db.Float, nullable=True)
    predicted_wait_mins = db.Column(db.Float, nullable=True)
    alert_acknowledged = db.Column(db.Boolean, nullable=False, default=False)
    exception_note = db.Column(db.Text, nullable=True)
    is_prescription_edited = db.Column(db.Boolean, nullable=False, default=False)
    prescription_edited_at = db.Column(db.DateTime(timezone=True), nullable=True)
    edit_summary = db.Column(db.Text, nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )

    items = db.relationship(
        "PrescriptionItem",
        back_populates="prescription",
        cascade="all, delete-orphan",
        order_by="PrescriptionItem.id",
    )
    logs = db.relationship(
        "ProgressLog",
        back_populates="prescription",
        cascade="all, delete-orphan",
        order_by="ProgressLog.changed_at.desc(), ProgressLog.id.desc()",
    )
    patient_notifications = db.relationship(
        "PatientNotification",
        back_populates="prescription",
        cascade="all, delete-orphan",
        order_by="PatientNotification.created_at.desc(), PatientNotification.id.desc()",
    )


class PrescriptionItem(db.Model):
    __tablename__ = "prescription_items"

    id = db.Column(db.Integer, primary_key=True)
    prescription_id = db.Column(
        db.Integer,
        db.ForeignKey("prescriptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    drug_name = db.Column(db.String(255), nullable=False)
    specification = db.Column(db.String(120), nullable=True)
    is_external = db.Column(db.Boolean, nullable=False, default=False)

    prescription = db.relationship("Prescription", back_populates="items")


class ProgressLog(db.Model):
    __tablename__ = "progress_logs"
    __table_args__ = (
        db.CheckConstraint(
            "action_type IN ('ADVANCE', 'UNDO', 'EDIT', 'DELIVERY')",
            name="ck_progress_logs_action_type",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    prescription_id = db.Column(
        db.Integer,
        db.ForeignKey("prescriptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    from_progress_id = db.Column(db.SmallInteger, nullable=True)
    to_progress_id = db.Column(db.SmallInteger, nullable=False)
    action_type = db.Column(db.String(16), nullable=False)
    changed_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )

    prescription = db.relationship("Prescription", back_populates="logs")


class PatientNotification(db.Model):
    __tablename__ = "patient_notifications"
    __table_args__ = (
        db.CheckConstraint(
            "event_type IN ('ADVANCE', 'UNDO', 'EDIT', 'DELIVERY', 'DELAY')",
            name="ck_patient_notifications_event_type",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    patient_no = db.Column(db.String(64), nullable=False, index=True)
    prescription_id = db.Column(
        db.Integer,
        db.ForeignKey("prescriptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    prescription_no = db.Column(db.String(64), nullable=False)
    event_type = db.Column(db.String(16), nullable=False)
    from_progress_id = db.Column(db.SmallInteger, nullable=True)
    to_progress_id = db.Column(db.SmallInteger, nullable=False)
    title = db.Column(db.String(120), nullable=False)
    message = db.Column(db.Text, nullable=False)
    card_payload = db.Column(db.JSON, nullable=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )

    prescription = db.relationship(
        "Prescription", back_populates="patient_notifications"
    )

    def to_dict(self) -> dict:
        created = self.created_at
        if created is not None and created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return {
            "id": self.id,
            "patient_no": self.patient_no,
            "prescription_id": self.prescription_id,
            "prescription_no": self.prescription_no,
            "event_type": self.event_type,
            "from_progress_id": self.from_progress_id,
            "to_progress_id": self.to_progress_id,
            "title": self.title,
            "message": self.message,
            "card_payload": self.card_payload,
            "is_read": bool(self.is_read),
            "created_at": created.isoformat() if created is not None else None,
        }

"""
Notification service for CaptureMoments using Amazon SNS in AWS mode
and a transparent local notification log/database in LOCAL mode.
"""

import json
import os
import uuid
from datetime import datetime, timezone
from config import Config

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
except ImportError:
    boto3 = None
    BotoCoreError = Exception
    ClientError = Exception


class SNSService:
    """Publishes booking lifecycle notifications via Amazon SNS or local fallback."""

    def __init__(self, db_service=None, monitor_service=None):
        self.db_service = db_service
        self.monitor = monitor_service
        self.aws_mode = Config.is_aws_mode()
        self.topic_arn = Config.SNS_TOPIC_ARN
        self._sns_client = None

        os.makedirs(os.path.dirname(Config.LOCAL_NOTIFICATION_LOG), exist_ok=True)

        if self.aws_mode and boto3 is not None:
            try:
                self._sns_client = boto3.client("sns", region_name=Config.AWS_REGION)
            except Exception as exc:
                if self.monitor:
                    self.monitor.log_event("ERROR", "SNS_INIT_FAILED", str(exc))

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def send_booking_notification(
        self,
        event_type: str,
        booking: dict,
        extra_note: str = "",
    ) -> dict:
        """
        Send a notification for booking creation, confirmation, cancellation, or status change.
        Returns metadata describing how the notification was delivered.
        """
        recipient = booking.get("user_email", "unknown@example.com")
        booking_id = booking.get("booking_id", "N/A")
        photographer = booking.get("photographer_name", "Assigned Photographer")
        status = booking.get("status", "Pending")

        subject_map = {
            "BOOKING_CREATED": f"[CaptureMoments] Booking Received ({booking_id})",
            "BOOKING_CONFIRMED": f"[CaptureMoments] Booking Confirmed ({booking_id})",
            "BOOKING_CANCELLED": f"[CaptureMoments] Booking Cancelled ({booking_id})",
            "BOOKING_STATUS_CHANGED": f"[CaptureMoments] Booking Status Updated to {status} ({booking_id})",
        }
        subject = subject_map.get(event_type, f"[CaptureMoments] Booking Update ({booking_id})")

        body_lines = [
            f"Hello {booking.get('user_name', 'Valued Client')},",
            "",
            f"Your photography reservation ({booking_id}) has an update: {status}.",
            f"Photographer: {photographer}",
            f"Event Type: {booking.get('event_type')}",
            f"Date & Time: {booking.get('event_date')} | {booking.get('time_slot')}",
            f"Location: {booking.get('event_location')}",
            f"Package: {booking.get('package_name')} (₹{booking.get('total_price', 0):,.2f})",
        ]
        if extra_note:
            body_lines.extend(["", f"Note: {extra_note}"])
        body_lines.extend(["", "Thank you for choosing CaptureMoments!"])
        message = "\n".join(body_lines)

        return self._dispatch(
            event_type=event_type,
            recipient_email=recipient,
            subject=subject,
            message=message,
            booking_id=booking_id,
        )

    def send_contact_notification(self, contact_data: dict) -> dict:
        """Notify administrators when a visitor submits the Contact Us form."""
        subject = f"[CaptureMoments Contact] {contact_data.get('subject', 'New Inquiry')}"
        message = (
            f"From: {contact_data.get('name')} <{contact_data.get('email')}>\n"
            f"Subject: {contact_data.get('subject')}\n\n"
            f"{contact_data.get('message')}"
        )
        return self._dispatch(
            event_type="CONTACT_INQUIRY",
            recipient_email="admin@capturemoments.com",
            subject=subject,
            message=message,
            booking_id=None,
        )

    def _dispatch(
        self,
        event_type: str,
        recipient_email: str,
        subject: str,
        message: str,
        booking_id: str | None,
    ) -> dict:
        notification_id = f"ntf-{uuid.uuid4().hex[:10]}"
        timestamp = self._now()

        if self.aws_mode and self._sns_client and self.topic_arn:
            try:
                resp = self._sns_client.publish(
                    TopicArn=self.topic_arn,
                    Subject=subject[:100],
                    Message=message,
                    MessageAttributes={
                        "event_type": {"DataType": "String", "StringValue": event_type},
                        "recipient_email": {"DataType": "String", "StringValue": recipient_email},
                    },
                )
                delivery_mode = "AWS_SNS"
                status = f"Sent (MessageId: {resp.get('MessageId', 'ok')})"
            except (BotoCoreError, ClientError, Exception) as exc:
                delivery_mode = "AWS_SNS_FAILED"
                status = f"Failed: {exc}"
                if self.monitor:
                    self.monitor.log_event("ERROR", "SNS_PUBLISH_FAILED", str(exc))
        elif self.aws_mode:
            delivery_mode = "AWS_SNS_UNCONFIGURED"
            status = "Skipped (SNS_TOPIC_ARN not configured)"
        else:
            delivery_mode = "LOCAL_FALLBACK_LOG"
            status = "Logged Locally (AWS SNS not connected in LOCAL mode)"

        record = {
            "notification_id": notification_id,
            "event_type": event_type,
            "recipient_email": recipient_email,
            "subject": subject,
            "message": message,
            "booking_id": booking_id,
            "delivery_mode": delivery_mode,
            "status": status,
            "created_at": timestamp,
        }

        self._write_local_log(record)
        if self.db_service:
            try:
                self.db_service.record_notification(record)
            except Exception as exc:
                if self.monitor:
                    self.monitor.log_event("ERROR", "NOTIFICATION_DB_SAVE_FAILED", str(exc))

        if self.monitor:
            self.monitor.log_event(
                "INFO",
                "NOTIFICATION_DISPATCHED",
                f"{event_type} -> {recipient_email} [{delivery_mode}]",
                {"booking_id": booking_id, "status": status},
            )

        return record

    @staticmethod
    def _write_local_log(record: dict) -> None:
        try:
            with open(Config.LOCAL_NOTIFICATION_LOG, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
        except OSError:
            pass

"""
CloudWatch monitoring and application logging service for CaptureMoments.

- LOCAL mode: Writes structured events and metrics to instance/app_monitor.log
  and provides log/metric inspection for the Admin Dashboard without AWS credentials.
- AWS mode: Publishes logs to Amazon CloudWatch Logs and custom metrics to
  Amazon CloudWatch Metrics using boto3 and the attached EC2 IAM role.
"""

import json
import logging
import os
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from config import Config

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
except ImportError:
    boto3 = None
    BotoCoreError = Exception
    ClientError = Exception


class CloudWatchService:
    """Unified monitoring and logging wrapper supporting LOCAL and AWS modes."""

    def __init__(self):
        self.aws_mode = Config.is_aws_mode()
        self.log_group = Config.CLOUDWATCH_LOG_GROUP
        self.log_stream = Config.CLOUDWATCH_LOG_STREAM
        self.namespace = Config.CLOUDWATCH_NAMESPACE
        self._cw_client = None
        self._logs_client = None
        self._sequence_token = None

        os.makedirs(os.path.dirname(Config.LOCAL_MONITOR_LOG), exist_ok=True)
        self.logger = logging.getLogger("CaptureMomentsMonitor")
        self.logger.setLevel(logging.INFO)
        target_log_path = os.path.abspath(Config.LOCAL_MONITOR_LOG)
        existing_matches = any(
            getattr(h, "baseFilename", None) == target_log_path for h in self.logger.handlers
        )
        if not existing_matches:
            for h in list(self.logger.handlers):
                h.close()
                self.logger.removeHandler(h)
            handler = RotatingFileHandler(
                target_log_path, maxBytes=1_048_576, backupCount=3, encoding="utf-8"
            )
            handler.setFormatter(logging.Formatter("%(message)s"))
            self.logger.addHandler(handler)

        if self.aws_mode and boto3 is not None:
            try:
                self._cw_client = boto3.client("cloudwatch", region_name=Config.AWS_REGION)
                self._logs_client = boto3.client("logs", region_name=Config.AWS_REGION)
                self._ensure_log_stream()
            except Exception as exc:
                self.logger.error(
                    json.dumps(
                        {
                            "timestamp": self._now(),
                            "level": "ERROR",
                            "event": "AWS_CLOUDWATCH_INIT_FAILED",
                            "message": str(exc),
                        }
                    )
                )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _ensure_log_stream(self) -> None:
        if not self._logs_client:
            return
        try:
            self._logs_client.create_log_group(logGroupName=self.log_group)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ResourceAlreadyExistsException":
                raise
        try:
            self._logs_client.create_log_stream(
                logGroupName=self.log_group, logStreamName=self.log_stream
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ResourceAlreadyExistsException":
                raise

    def log_event(self, level: str, event_name: str, message: str, metadata: dict | None = None) -> None:
        """Record an application event locally and, in AWS mode, forward to CloudWatch Logs."""
        entry = {
            "timestamp": self._now(),
            "mode": Config.APP_MODE,
            "level": level.upper(),
            "event": event_name,
            "message": message,
            "metadata": metadata or {},
        }
        serialized = json.dumps(entry)
        self.logger.info(serialized)

        if self.aws_mode and self._logs_client:
            try:
                kwargs = {
                    "logGroupName": self.log_group,
                    "logStreamName": self.log_stream,
                    "logEvents": [
                        {
                            "timestamp": int(datetime.now(timezone.utc).timestamp() * 1000),
                            "message": serialized,
                        }
                    ],
                }
                if self._sequence_token:
                    kwargs["sequenceToken"] = self._sequence_token
                resp = self._logs_client.put_log_events(**kwargs)
                self._sequence_token = resp.get("nextSequenceToken")
            except (BotoCoreError, ClientError, Exception) as exc:
                self.logger.error(
                    json.dumps(
                        {
                            "timestamp": self._now(),
                            "level": "ERROR",
                            "event": "CLOUDWATCH_LOG_PUSH_FAILED",
                            "message": str(exc),
                        }
                    )
                )

    def put_metric(self, metric_name: str, value: float = 1.0, unit: str = "Count") -> None:
        """Emit an operational metric locally and, in AWS mode, to Amazon CloudWatch."""
        self.log_event(
            "INFO",
            "METRIC",
            f"{metric_name}={value} ({unit})",
            {"metric_name": metric_name, "value": value, "unit": unit},
        )
        if self.aws_mode and self._cw_client:
            try:
                self._cw_client.put_metric_data(
                    Namespace=self.namespace,
                    MetricData=[
                        {
                            "MetricName": metric_name,
                            "Value": float(value),
                            "Unit": unit,
                            "Timestamp": datetime.now(timezone.utc),
                        }
                    ],
                )
            except (BotoCoreError, ClientError, Exception) as exc:
                self.logger.error(
                    json.dumps(
                        {
                            "timestamp": self._now(),
                            "level": "ERROR",
                            "event": "CLOUDWATCH_METRIC_FAILED",
                            "message": str(exc),
                        }
                    )
                )

    def get_recent_logs(self, limit: int = 15) -> list[dict]:
        """Read recent structured events from the local monitor log for Admin inspection."""
        if not os.path.exists(Config.LOCAL_MONITOR_LOG):
            return []
        try:
            with open(Config.LOCAL_MONITOR_LOG, "r", encoding="utf-8") as fh:
                lines = fh.readlines()[-limit:]
            parsed = []
            for line in reversed(lines):
                line = line.strip()
                if not line:
                    continue
                try:
                    parsed.append(json.loads(line))
                except json.JSONDecodeError:
                    parsed.append({"timestamp": "", "level": "INFO", "event": "RAW", "message": line})
            return parsed
        except OSError:
            return []

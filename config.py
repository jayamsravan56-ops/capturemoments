"""
Application configuration for CaptureMoments.

Supports two explicit operating modes controlled by the APP_MODE environment variable:
- LOCAL: Uses SQLite, local notification logging, and local file monitoring (no AWS account required).
- AWS:   Uses Amazon DynamoDB, Amazon SNS, and Amazon CloudWatch via boto3 and EC2 IAM roles.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


class Config:
    """Base configuration loaded from environment variables with safe local defaults."""

    APP_NAME = "CaptureMoments"
    APP_MODE = os.getenv("APP_MODE", "LOCAL").strip().upper()
    if APP_MODE not in ("LOCAL", "AWS"):
        APP_MODE = "LOCAL"

    # Security & Session Settings
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-local-capturemoments-secret-key-change-in-prod")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "False").lower() == "true"
    REMEMBER_COOKIE_DAYS = 14

    # Server Settings
    HOST = os.getenv("HOST", "127.0.0.1")
    PORT = int(os.getenv("PORT", "5000"))
    DEBUG = os.getenv("FLASK_DEBUG", "True").lower() == "true"

    # Local Mode Paths
    INSTANCE_DIR = BASE_DIR / "instance"
    SQLITE_DB_PATH = str(BASE_DIR / os.getenv("SQLITE_DB_PATH", "instance/capturemoments.db"))
    LOCAL_NOTIFICATION_LOG = str(BASE_DIR / os.getenv("LOCAL_NOTIFICATION_LOG", "instance/local_notifications.log"))
    LOCAL_MONITOR_LOG = str(BASE_DIR / os.getenv("LOCAL_MONITOR_LOG", "instance/app_monitor.log"))

    # AWS Mode Settings (IAM Role on EC2 is used; never hardcode access keys)
    AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
    DYNAMODB_USERS_TABLE = os.getenv("DYNAMODB_USERS_TABLE", "CaptureMoments_Users")
    DYNAMODB_PHOTOGRAPHERS_TABLE = os.getenv("DYNAMODB_PHOTOGRAPHERS_TABLE", "CaptureMoments_Photographers")
    DYNAMODB_BOOKINGS_TABLE = os.getenv("DYNAMODB_BOOKINGS_TABLE", "CaptureMoments_Bookings")
    DYNAMODB_AVAILABILITY_TABLE = os.getenv("DYNAMODB_AVAILABILITY_TABLE", "CaptureMoments_Availability")

    SNS_TOPIC_ARN = os.getenv("SNS_TOPIC_ARN", "")

    CLOUDWATCH_LOG_GROUP = os.getenv("CLOUDWATCH_LOG_GROUP", "/capturemoments/application")
    CLOUDWATCH_LOG_STREAM = os.getenv("CLOUDWATCH_LOG_STREAM", "flask-web-app")
    CLOUDWATCH_NAMESPACE = os.getenv("CLOUDWATCH_NAMESPACE", "CaptureMoments/WebApp")

    # Domain Constants
    STANDARD_TIME_SLOTS = [
        "09:00 AM - 12:00 PM",
        "01:00 PM - 04:00 PM",
        "05:00 PM - 08:00 PM",
    ]

    PHOTOGRAPHY_CATEGORIES = [
        "Wedding",
        "Portrait",
        "Commercial",
        "Event",
        "Fashion",
        "Wildlife & Nature",
        "Architecture",
        "Maternity & Family",
        "Beach Shoot",
        "Ladies Special",
    ]

    GENERAL_EVENT_TYPES = [
        "Wedding",
        "Portrait",
        "Commercial",
        "Event",
        "Fashion",
        "Wildlife & Nature",
        "Maternity & Family",
        "Beach Shoot",
        "Ladies Special",
    ]

    ARCHITECTURE_PROJECT_TYPES = [
        "Residential Villa & Home",
        "Temple & Heritage Mandapam",
        "Luxury Resort & Hotel",
        "Commercial Building & Office",
        "Interior Design & Twilight",
        "Real Estate Showcase",
    ]

    PAYMENT_METHODS = [
        "UPI (GPay / PhonePe / Paytm)",
        "Credit / Debit Card",
        "Net Banking / NEFT",
        "Pay at Venue / Cash",
    ]

    BOOKING_STATUSES = ["Pending", "Confirmed", "Completed", "Cancelled"]

    @classmethod
    def is_aws_mode(cls) -> bool:
        return cls.APP_MODE == "AWS"

    @classmethod
    def mode_details(cls) -> dict:
        if cls.is_aws_mode():
            return {
                "mode": "AWS",
                "database": f"Amazon DynamoDB ({cls.AWS_REGION})",
                "notifications": "Amazon SNS" if cls.SNS_TOPIC_ARN else "Amazon SNS (Topic ARN not configured)",
                "monitoring": f"Amazon CloudWatch ({cls.CLOUDWATCH_LOG_GROUP})",
                "is_local": False,
            }
        return {
            "mode": "LOCAL",
            "database": "Local SQLite Fallback (instance/capturemoments.db)",
            "notifications": "Local Notification Log (No AWS SNS connected)",
            "monitoring": "Local File & Console Monitor (No AWS CloudWatch connected)",
            "is_local": True,
        }

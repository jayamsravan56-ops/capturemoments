# CaptureMoments – Complete Project Documentation

## 1. Project Introduction
**CaptureMoments** is a cloud-enabled photographer booking and studio reservation web platform developed using Python Flask, HTML5, CSS3, JavaScript, Bootstrap 5, and Amazon Web Services (AWS) via Boto3. It connects clients seeking wedding, portrait, commercial, fashion, architectural, event, wildlife, and family photography with vetted photographers while enforcing conflict-free scheduling and automated status notifications.

## 2. Problem Statement
Traditional photographer booking relies heavily on manual phone calls, fragmented social media messages, static spreadsheets, and unverified calendar checks. This causes double-booking conflicts, unclear package pricing, delayed confirmations, and zero centralized tracking for studio administrators.

## 3. Project Objectives
- Provide a unified, responsive web interface to browse photographers, compare packages, and check real-time 14-day slot availability.
- Enforce atomic server-side validation so two clients cannot reserve the same photographer on the same date and time slot.
- Implement secure role-based authentication (`client` and `admin`) with hashed passwords and protected session cookies.
- Integrate Amazon DynamoDB, Amazon SNS, AWS IAM, Amazon EC2, and Amazon CloudWatch using Boto3.
- Support a full **LOCAL Mode** fallback (SQLite + local logs) so developers can run, test, and verify every workflow offline on Windows before deploying to AWS.

## 4. Proposed System
CaptureMoments abstracts persistence, notifications, and monitoring behind a clean service layer (`services/`):
- **Clients** register, sign in, filter photographers, inspect 14-day schedules, book sessions with instant pricing calculations, cancel reservations, and manage their profile.
- **Administrators** monitor KPIs, add/edit/delete photographers, block or open individual time slots, confirm/complete/cancel bookings, manage customer account states, and inspect notification & monitoring logs.

## 5. Existing System
Existing manual workflows lack:
- Centralized searchable portfolios with standardized package tiers.
- Transactional slot locking to eliminate double bookings.
- Automated event-driven email notifications upon booking creation or status updates.
- Cloud scalability and centralized observability.

## 6. System Requirements
### Functional Requirements
- User registration, login, logout, remember-me, profile edit, and password change.
- Photographer search and multi-criteria filtering (keyword, specialization, city, max price, availability).
- Interactive 14-day availability calendar and AJAX slot verification API.
- Booking creation with server-side package price verification and duplicate-slot rejection.
- Booking cancellation and slot release.
- Role-based Admin Dashboard for customers, photographers, availability schedules, and booking statuses.

### Non-Functional Requirements
- Responsive layout across desktop, tablet, and mobile viewports.
- Secure password hashing (`werkzeug.security`), HTTP-only cookies, and zero hardcoded AWS credentials.
- Seamless mode switching (`APP_MODE=LOCAL` vs `APP_MODE=AWS`).

## 7. Software and Hardware Requirements
### Software
- Python 3.10+ (verified on Python 3.14)
- Flask 3.1+, Werkzeug, Boto3, python-dotenv, Gunicorn
- SQLite 3 (LOCAL mode) / Amazon DynamoDB (AWS mode)
- Modern web browser (Chrome, Edge, Firefox, Safari)

### Hardware
- **Local Development**: Dual-core CPU, 4 GB RAM, 500 MB free disk space (Windows 10/11 or Linux/macOS).
- **AWS Production**: Amazon EC2 `t3.small` or `t3.micro` (Amazon Linux 2023 / Ubuntu 24.04), 20 GB EBS gp3.

## 8. Technology Stack
| Layer | Local Mode | AWS Cloud Mode |
| --- | --- | --- |
| Frontend | HTML5, CSS3, Bootstrap 5, Vanilla JS | HTML5, CSS3, Bootstrap 5, Vanilla JS |
| Backend | Python Flask (`app.py`) | Python Flask + Gunicorn (`deployment/gunicorn_config.py`) |
| Database | SQLite (`instance/capturemoments.db`) | Amazon DynamoDB (4 Tables + GSIs) |
| Notifications | Local Notification Log + DB Table | Amazon SNS Email Topic |
| Monitoring | Rotating File Monitor (`instance/app_monitor.log`) | Amazon CloudWatch Logs & Metrics |
| Security | Werkzeug Hashing + Flask Sessions | Werkzeug Hashing + EC2 IAM Instance Role |

## 9. System Architecture
```mermaid
flowchart LR
    Client["Client / Admin Browser"] -->|HTTP/HTTPS| Flask["Flask Web App (app.py)"]
    Flask --> Auth["Session & Role Guards"]
    Flask --> DB["Database Service (services/database.py)"]
    Flask --> SNS["Notification Service (services/sns_service.py)"]
    Flask --> CW["Monitor Service (services/cloudwatch_service.py)"]
    DB -->|APP_MODE=LOCAL| SQLite["SQLite (instance/capturemoments.db)"]
    DB -->|APP_MODE=AWS| DDB["Amazon DynamoDB"]
    SNS -->|APP_MODE=LOCAL| NLog["Local Notification Log"]
    SNS -->|APP_MODE=AWS| AWSSNS["Amazon SNS Topic"]
    CW -->|APP_MODE=LOCAL| MLog["Local Monitor Log"]
    CW -->|APP_MODE=AWS| AWSCW["Amazon CloudWatch"]
```

## 10. AWS Architecture
```mermaid
flowchart TD
    User["End Users"] -->|HTTPS :443 / HTTP :80| SG["EC2 Security Group"]
    SG --> Nginx["Nginx Reverse Proxy"]
    Nginx --> Gunicorn["Gunicorn WSGI + Flask App"]
    EC2Role["AWS IAM Instance Role"] -.->|Least-Privilege Auth| Gunicorn
    Gunicorn -->|Boto3| Dynamo["Amazon DynamoDB (Users, Photographers, Bookings, Availability)"]
    Gunicorn -->|Boto3| SNS["Amazon SNS (Email Notifications)"]
    Gunicorn -->|Boto3| CW["Amazon CloudWatch (Logs & Custom Metrics)"]
```

## 11. Database Design
The relational (SQLite) and NoSQL (DynamoDB) schemas mirror four core entities: **Users**, **Photographers**, **Bookings**, and **Availability**, supplemented by local notification and contact logs. Detailed schemas are documented in [database_design.md](database_design.md).

## 12. DynamoDB Table Structure
- `CaptureMoments_Users`: PK `user_id`, GSI `EmailIndex` on `email`.
- `CaptureMoments_Photographers`: PK `photographer_id`.
- `CaptureMoments_Bookings`: PK `booking_id`, GSIs `UserBookingsIndex` (`user_id`) and `PhotographerBookingsIndex` (`photographer_id`).
- `CaptureMoments_Availability`: PK `photographer_id`, SK `slot_key` (`YYYY-MM-DD#TimeSlot`).

## 13. SNS Notification Workflow
```mermaid
sequenceDiagram
    participant U as Client / Admin
    participant F as Flask Route
    participant D as Database Service
    participant S as SNS Service
    U->>F: Create / Confirm / Cancel Booking
    F->>D: Persist booking & update slot lock
    D-->>F: Saved booking record
    F->>S: send_booking_notification(event_type, booking)
    alt APP_MODE == AWS
        S->>AWS_SNS: sns.publish(TopicArn, Subject, Message)
    else APP_MODE == LOCAL
        S->>LocalLog: Record in SQLite notifications & local_notifications.log
    end
    F-->>U: Flash confirmation with delivery status
```

## 14. IAM Security Configuration
EC2 instances receive an IAM Instance Profile containing least-privilege permissions scoped strictly to the four `CaptureMoments_*` DynamoDB tables (and their indexes), the designated SNS topic ARN, and the `/capturemoments/application` CloudWatch log group/metric namespace. No access keys are stored in source files or `.env`.

## 15. EC2 Deployment Process
Provisioning uses `deployment/ec2_setup.sh` and `deployment/gunicorn_config.py` behind Nginx and systemd. Full commands are listed in [deployment_guide.md](deployment_guide.md).

## 16. CloudWatch Monitoring
`CloudWatchService` records startup events, registration counts, login failures, booking creations, cancellations, status transitions, and HTTP 5xx error traces. In LOCAL mode, these appear in the Admin Dashboard monitoring panel and `instance/app_monitor.log`.

## 17. Application Modules
- `config.py`: Dual-mode configuration & domain constants.
- `models/local_models.py`: SQLite DDL and 18-photographer sample dataset.
- `services/database.py`: Unified `SQLiteBackend` and `DynamoDBBackend`.
- `services/sns_service.py`: Event notification wrapper.
- `services/cloudwatch_service.py`: Structured logger & custom metrics wrapper.
- `app.py`: All web routes, REST availability API, auth decorators, and error handlers.

## 18. Testing and Validation
Automated integration testing covers registration, login/logout, invalid credentials, photographer search & filtering, booking creation, duplicate-booking rejection (`HTTP 409`), booking cancellation with slot release, admin role enforcement (`HTTP 403`), SQLite persistence across restarts, and SNS/CloudWatch local fallback logging.

## 19. Advantages
- Eliminates double-booking errors through transactional slot locking.
- Transparent local execution without cloud costs during development and academic/client demos.
- Instant cloud readiness via `APP_MODE=AWS` without altering application business logic.

## 20. Limitations
- Local mode uses a single-file SQLite database (not suitable for multi-instance horizontal scaling; use AWS DynamoDB mode for multi-node production).
- Payment gateway checkout is simulated as booking total estimation rather than live card charging.

## 21. Future Enhancements
- Amazon S3 + CloudFront CDN uploads for photographer RAW/JPEG portfolio galleries.
- Stripe payment integration for booking deposits.
- Amazon Cognito MFA and social sign-in.
- Automated reminder cron via AWS EventBridge + Lambda 24 hours before a session.

## 22. Conclusion
CaptureMoments demonstrates a complete, production-structured cloud web application that balances refined commercial UI/UX with robust backend validation, dual-mode database abstraction, and AWS best practices.

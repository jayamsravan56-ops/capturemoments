# CaptureMoments – AWS-Powered Photographer Booking System

CaptureMoments is a full-stack Python Flask web application for discovering, evaluating, and reserving professional photographers. It supports seamless switching between **LOCAL Mode** (SQLite + local logs, zero AWS account required) and **AWS Cloud Mode** (Amazon DynamoDB, Amazon SNS, Amazon EC2, AWS IAM, and Amazon CloudWatch).

## Key Features

- **Public Showcase & Search**: Editorial landing page, 8 photography categories, 18 curated sample photographers, multi-filter search (keyword, specialization, city, max base price, availability), and portfolio galleries.
- **Live Availability & Conflict Prevention**: 14-day interactive availability calendar per photographer, live AJAX slot verification, and transactional duplicate-booking prevention.
- **Role-Based Authentication**: Secure user registration, login/logout, password visibility toggle, remember-me sessions, `werkzeug.security` password hashing, and protected client/admin routes.
- **Client Portal**: Interactive booking page with dynamic package pricing, My Bookings dashboard with cancellation & slot release, and Profile management (info & password updates).
- **Admin Dashboard**: Live database KPIs (customers, photographers, bookings, pending/confirmed counts, revenue), customer suspension/activation, photographer CRUD, slot-level schedule management, booking status transitions, notification dispatch log, and application monitoring log.
- **Dual Operating Modes (`APP_MODE`)**:
  - `LOCAL`: Runs out-of-the-box on Windows/Linux using SQLite (`instance/capturemoments.db`) and local notification/monitoring logs, with a transparent UI banner indicating local fallback services are active.
  - `AWS`: Connects via `boto3` and an EC2 IAM Role (no hardcoded keys) to DynamoDB, SNS, and CloudWatch.

## Quick Start on Windows (LOCAL Mode)

```powershell
cd d:\capture
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

### Demo Credentials (Seeded Automatically)

- **Client**: `client@capturemoments.com` / `Client@123`
- **Admin**: `admin@capturemoments.com` / `Admin@123`

## Project Structure

- `app.py` — Flask routes, authentication decorators, validators, error handlers.
- `config.py` — Environment-driven configuration (`LOCAL` vs `AWS`).
- `models/local_models.py` — SQLite schema & realistic sample dataset (18 photographers, users, availability, bookings).
- `services/database.py` — Unified `SQLiteBackend` and `DynamoDBBackend`.
- `services/sns_service.py` — Amazon SNS & local notification dispatcher.
- `services/cloudwatch_service.py` — Amazon CloudWatch & local structured monitoring.
- `templates/` & `static/` — Bootstrap 5 + custom CSS/JS frontend and SVG assets.
- `deployment/` — Gunicorn config and EC2 Linux setup script.
- `docs/` — Complete technical documentation, Mermaid diagrams, AWS setup, and deployment guides.

# System & AWS Architecture

## High-Level Component Architecture

```mermaid
flowchart TB
    subgraph ClientTier["Presentation Layer (Bootstrap 5 + Custom CSS/JS)"]
        Pages["HTML5 Templates (15 Jinja2 Views)"]
        JS["booking.js / validation.js / main.js"]
    end

    subgraph AppTier["Application Layer (Python Flask)"]
        Routes["app.py Routes & Role Decorators"]
        Config["config.py (LOCAL vs AWS Switch)"]
    end

    subgraph ServiceTier["Service Abstraction Layer"]
        DBSvc["services/database.py"]
        SNSSvc["services/sns_service.py"]
        CWSvc["services/cloudwatch_service.py"]
    end

    subgraph LocalInfra["LOCAL Mode Infrastructure"]
        SQLite[("SQLite DB")]
        LocalLogs["Local Notification & Monitor Logs"]
    end

    subgraph AWSInfra["AWS Mode Infrastructure (IAM Role Auth)"]
        DDB[("Amazon DynamoDB")]
        SNS["Amazon SNS"]
        CW["Amazon CloudWatch"]
    end

    Pages --> Routes
    JS -->|/api/availability| Routes
    Routes --> Config
    Routes --> DBSvc
    Routes --> SNSSvc
    Routes --> CWSvc
    DBSvc -->|LOCAL| SQLite
    DBSvc -->|AWS| DDB
    SNSSvc -->|LOCAL| LocalLogs
    SNSSvc -->|AWS| SNS
    CWSvc -->|LOCAL| LocalLogs
    CWSvc -->|AWS| CW
```

## Booking & Duplicate-Prevention Sequence

```mermaid
sequenceDiagram
    actor Client
    participant Browser as booking.js
    participant Flask as app.py (/booking)
    participant DB as SQLite / DynamoDB
    participant SNS as SNSService

    Client->>Browser: Select photographer & date
    Browser->>Flask: GET /api/availability/<id>?date=YYYY-MM-DD
    Flask->>DB: Query active bookings & blocked slots
    DB-->>Browser: Return slot status + package pricing
    Client->>Flask: POST /booking (Submit form)
    Flask->>DB: Begin Transaction / TransactWriteItems
    alt Slot is free
        DB-->>Flask: Booking saved & Availability locked
        Flask->>SNS: Dispatch BOOKING_CREATED
        Flask-->>Client: Redirect to /my-bookings (Success)
    else Slot already booked or blocked
        DB-->>Flask: Raise ValueError (Conflict)
        Flask-->>Client: HTTP 409 + Duplicate booking prevented alert
    end
```

# Database Design (SQLite & Amazon DynamoDB)

## Entity-Relationship Overview

```mermaid
erDiagram
    USERS ||--o{ BOOKINGS : places
    PHOTOGRAPHERS ||--o{ BOOKINGS : fulfills
    PHOTOGRAPHERS ||--o{ AVAILABILITY : has
    BOOKINGS ||--o| AVAILABILITY : locks

    USERS {
        string user_id PK
        string full_name
        string email UK
        string phone
        string password_hash
        string role
        boolean is_active
    }

    PHOTOGRAPHERS {
        string photographer_id PK
        string name
        string location
        string specialization
        int experience_years
        float rating
        float base_price
        json packages
        json reviews
        boolean featured
        boolean is_available
    }

    AVAILABILITY {
        string photographer_id PK
        string slot_key SK
        string slot_date
        string time_slot
        boolean is_available
        string booking_id
    }

    BOOKINGS {
        string booking_id PK
        string user_id FK
        string photographer_id FK
        string event_type
        string event_date
        string time_slot
        string event_location
        string package_name
        float total_price
        string status
    }
```

## DynamoDB Table Specifications

| Table Name | Partition Key | Sort Key | Global Secondary Indexes | Purpose |
| --- | --- | --- | --- | --- |
| `CaptureMoments_Users` | `user_id` (S) | — | `EmailIndex` (`email`) | Client & Admin authentication records |
| `CaptureMoments_Photographers` | `photographer_id` (S) | — | — | Photographer profiles, packages, reviews |
| `CaptureMoments_Bookings` | `booking_id` (S) | — | `UserBookingsIndex` (`user_id`), `PhotographerBookingsIndex` (`photographer_id`) | Reservation records and status tracking |
| `CaptureMoments_Availability` | `photographer_id` (S) | `slot_key` (`date#slot`, S) | — | Slot locks and admin schedule overrides |

## Duplicate Booking Prevention Mechanism
1. **LOCAL Mode (SQLite)**: `create_booking()` acquires an immediate write lock (`BEGIN IMMEDIATE`), checks `bookings` for `(photographer_id, event_date, time_slot)` with `status IN ('Pending', 'Confirmed')`, verifies `availability.is_available != 0`, inserts the booking, and upserts the `availability` row atomically.
2. **AWS Mode (DynamoDB)**: `create_booking()` executes `client.transact_write_items` combining a conditional `Put` on `Bookings` (`attribute_not_exists(booking_id)`) and a conditional `Put` on `Availability` (`attribute_not_exists(booking_id) OR is_available = :true`). If a concurrent request reserves the slot first, DynamoDB raises `TransactionCanceledException` and the booking is rejected safely.

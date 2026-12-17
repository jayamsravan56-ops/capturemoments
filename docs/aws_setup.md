# AWS Setup Guide (DynamoDB, SNS, IAM, CloudWatch)

## 1. Create Least-Privilege IAM Role for EC2
1. Open **AWS Console > IAM > Policies > Create Policy** (JSON):
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "CaptureMomentsDynamoDBAccess",
      "Effect": "Allow",
      "Action": [
        "dynamodb:CreateTable",
        "dynamodb:DescribeTable",
        "dynamodb:ListTables",
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
        "dynamodb:DeleteItem",
        "dynamodb:Query",
        "dynamodb:Scan"
      ],
      "Resource": [
        "arn:aws:dynamodb:us-east-1:*:table/CaptureMoments_*",
        "arn:aws:dynamodb:us-east-1:*:table/CaptureMoments_*/index/*"
      ]
    },
    {
      "Sid": "CaptureMomentsSNSAccess",
      "Effect": "Allow",
      "Action": ["sns:Publish"],
      "Resource": "arn:aws:sns:us-east-1:*:CaptureMomentsNotifications"
    },
    {
      "Sid": "CaptureMomentsCloudWatchAccess",
      "Effect": "Allow",
      "Action": [
        "logs:CreateLogGroup",
        "logs:CreateLogStream",
        "logs:PutLogEvents",
        "cloudwatch:PutMetricData"
      ],
      "Resource": "*"
    }
  ]
}
```
2. Create an **IAM Role** for **EC2** (`CaptureMoments-EC2-Role`) and attach the policy above.
3. Attach `CaptureMoments-EC2-Role` to your EC2 instance (never place IAM access keys in `.env` or source code).

## 2. Create Amazon SNS Topic & Email Subscription
1. Open **Amazon SNS > Topics > Create topic** (`Standard`).
2. Name it `CaptureMomentsNotifications`.
3. Copy the Topic ARN into `.env` as `SNS_TOPIC_ARN`.
4. Create an **Email** subscription under the topic and confirm the subscription email sent to your inbox.

## 3. DynamoDB Automatic Provisioning
When `APP_MODE=AWS` starts for the first time, `DynamoDBBackend.ensure_dynamodb_tables()` automatically checks for the four tables (`CaptureMoments_Users`, `CaptureMoments_Photographers`, `CaptureMoments_Bookings`, `CaptureMoments_Availability`), creates any missing tables with `PAY_PER_REQUEST` billing and required GSIs, and seeds the 18 sample photographers and demo accounts if the table is empty.

## 4. CloudWatch Logs & Metrics
- Log Group: `/capturemoments/application`
- Log Stream: `flask-web-app`
- Custom Metrics Namespace: `CaptureMoments/WebApp` (`UserRegistered`, `AuthFailures`, `BookingCreated`, `BookingCancelled`, `BookingStatus_Confirmed`, `ContactInquirySubmitted`).

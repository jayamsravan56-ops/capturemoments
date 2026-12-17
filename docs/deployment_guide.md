# CaptureMoments Deployment & Run Guide

## Part A: Running Locally on Windows (LOCAL Mode)

1. Open **PowerShell** inside the project folder (`d:\capture`):
   ```powershell
   cd d:\capture
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   copy .env.example .env
   ```
2. Verify `.env` has `APP_MODE=LOCAL`.
3. Start the Flask development server:
   ```powershell
   python app.py
   ```
4. Visit `http://127.0.0.1:5000`.
   - SQLite database is auto-created and seeded at `instance/capturemoments.db`.
   - Notifications are saved to SQLite & `instance/local_notifications.log`.
   - Monitoring events are saved to `instance/app_monitor.log`.

---

## Part B: Deploying to Amazon EC2 (AWS Mode)

### 1. Launch EC2 Instance
- **AMI**: Amazon Linux 2023 or Ubuntu 24.04 LTS
- **Instance Type**: `t3.small` (or `t3.micro` for free tier)
- **IAM Instance Profile**: Attach `CaptureMoments-EC2-Role` (see [aws_setup.md](aws_setup.md))

### 2. Configure EC2 Security Group
| Type | Protocol | Port | Source | Purpose |
| --- | --- | --- | --- | --- |
| SSH | TCP | 22 | Your Admin IP | SSH Deployment |
| HTTP | TCP | 80 | `0.0.0.0/0` | Public Web Access (Nginx) |
| HTTPS | TCP | 443 | `0.0.0.0/0` | TLS Traffic (with ACM/Certbot) |

### 3. Deploy Application Files & Run Setup Script
```bash
sudo mkdir -p /opt/capturemoments
sudo chown -R ec2-user:ec2-user /opt/capturemoments
# Upload or git clone CaptureMoments into /opt/capturemoments
cd /opt/capturemoments
chmod +x deployment/ec2_setup.sh
./deployment/ec2_setup.sh
```

### 4. Configure Production `.env` on EC2
Edit `/opt/capturemoments/.env`:
```env
APP_MODE=AWS
FLASK_ENV=production
FLASK_DEBUG=False
SECRET_KEY=<generate-strong-64-char-random-string>
SESSION_COOKIE_SECURE=True
AWS_REGION=us-east-1
SNS_TOPIC_ARN=arn:aws:sns:us-east-1:<account-id>:CaptureMomentsNotifications
```
Restart the Gunicorn service:
```bash
sudo systemctl restart capturemoments
sudo systemctl status capturemoments
```

### 5. Configure Nginx Reverse Proxy
Create `/etc/nginx/conf.d/capturemoments.conf`:
```nginx
server {
    listen 80;
    server_name _;

    location /static/ {
        alias /opt/capturemoments/static/;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```
Reload Nginx:
```bash
sudo nginx -t && sudo systemctl enable --now nginx
```

### 6. Verify Health Endpoint
```bash
curl http://127.0.0.1:8000/health
```
Expected response confirms `"mode": "AWS"` and `"status": "healthy"`.

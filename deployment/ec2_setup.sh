#!/usr/bin/env bash
# ==============================================================================
# CaptureMoments - Amazon EC2 (Amazon Linux 2023 / Ubuntu) Setup Script
# Run on a fresh EC2 instance with an attached IAM Role (DynamoDB, SNS, CloudWatch)
# ==============================================================================
set -euo pipefail

APP_DIR="/opt/capturemoments"
APP_USER="${USER:-ec2-user}"

echo "[1/6] Updating system packages and installing Python 3, pip, git..."
if command -v dnf >/dev/null 2>&1; then
  sudo dnf update -y
  sudo dnf install -y python3 python3-pip git nginx
elif command -v apt-get >/dev/null 2>&1; then
  sudo apt-get update -y
  sudo apt-get install -y python3 python3-venv python3-pip git nginx
fi

echo "[2/6] Preparing application directory at ${APP_DIR}..."
sudo mkdir -p "${APP_DIR}"
sudo chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"

echo "[3/6] Creating virtual environment and installing dependencies..."
cd "${APP_DIR}"
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

echo "[4/6] Configuring environment file (.env)..."
if [ ! -f "${APP_DIR}/.env" ]; then
  cp "${APP_DIR}/.env.example" "${APP_DIR}/.env"
  echo "Created .env from .env.example. Update APP_MODE=AWS, SECRET_KEY, and SNS_TOPIC_ARN before starting."
fi

echo "[5/6] Installing systemd service for Gunicorn..."
sudo tee /etc/systemd/system/capturemoments.service >/dev/null <<EOF
[Unit]
Description=CaptureMoments Gunicorn Web Service
After=network.target

[Service]
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${APP_DIR}
Environment="PATH=${APP_DIR}/venv/bin"
EnvironmentFile=${APP_DIR}/.env
ExecStart=${APP_DIR}/venv/bin/gunicorn -c deployment/gunicorn_config.py app:app
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable capturemoments
sudo systemctl restart capturemoments

echo "[6/6] Setup complete. Check status with: sudo systemctl status capturemoments"

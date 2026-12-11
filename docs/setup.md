# Getting Started

## Quick start

1. Install Xcode with the iOS 18 or newer SDK on macOS.
2. Clone the repository: `git clone https://github.com/abhinav03ram/SetSync498.git`.
3. Open `ios/SetSync/SetSync.xcodeproj` in Xcode.
4. Select the SetSync Demo scheme for the self-contained fictional festival experience and choose an iPhone simulator.
5. Press Run (Command-R).

For a physical iPhone, select the connected device and configure Xcode signing if prompted. No production backend is deployed. The demo does not require external service credentials.

## Local backend (optional)

Use Python 3.12 and Xcode with iOS 18+ SDK. From repository root: `cp .env.example .env`, set a random token secret, then `./scripts/setup_backend.sh --seed`, `./scripts/run_backend.sh`, and `./scripts/test_backend.sh`. API: http://127.0.0.1:8000/docs. Assets: /assets. Seed password is demo-password for four example.com fictional users; do not seed production. Tests use temporary databases and a separate secret.

Open ios/SetSync/SetSync.xcodeproj and select iPhone 16 simulator. Default launch uses mock data. Add --api launch argument for real mode and set SETSYNC_API_BASE_URL in the Xcode scheme environment. Simulator defaults to http://127.0.0.1:8000; physical devices need an HTTPS host reachable from the phone. No silent network fallback. Local HTTP is allowed for local networking only.

Ubuntu EC2: install Python 3.12/venv and Caddy, create a setsync system user and /opt/setsync checkout, run setup without seed. Mount persistent EBS at /var/lib/setsync and chown it to setsync. Put SETSYNC_DATABASE_PATH=/var/lib/setsync/setsync.db, SETSYNC_ASSETS_PATH=/var/lib/setsync/assets and a strong secret in /etc/setsync.env (root-owned 0600). Install deploy/setsync.service in /etc/systemd/system, configure the example Caddyfile with your DNS name, then daemon-reload and enable/start both services. Allow public TCP 443 only; restrict SSH to administration IPs. Use Caddy DNS challenge for certificate issuance when port 80 is closed (install the appropriate DNS module and configure provider credentials). Do not expose 8000. Keep one worker.

Back up with Python sqlite3.Connection.backup to a timestamped file on a separate mounted backup volume; copy assets while writes are paused. Never copy a live .db alone under WAL. Protect backups and periodically restore into a fresh directory and run PRAGMA integrity_check and foreign_key_check. Restarting systemd must preserve /var/lib/setsync. Provisioning AWS is intentionally not performed.

import os
import sys
import time
import logging
import yaml
import psycopg2
import hvac

# ------------------------------------------------------------------
# 1. Load trusted connection settings from the config file
# ------------------------------------------------------------------
CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "config.yaml")

with open(CONFIG_PATH, "r") as f:
    config_from_file = yaml.safe_load(f)

ALLOWED_KEYS = {"host", "port", "database", "sslmode", "connect_timeout"}
safe_cfg = {k: v for k, v in config_from_file.items() if k in ALLOWED_KEYS}

# ------------------------------------------------------------------
# 2. Load OpenBao and runtime settings from environment variables
# ------------------------------------------------------------------
VAULT_ADDR = os.environ.get("VAULT_ADDR", "http://openbao:8200")
VAULT_ROLE_ID = os.environ.get("VAULT_ROLE_ID")
VAULT_SECRET_ID = os.environ.get("VAULT_SECRET_ID")
VAULT_SECRET_PATH = os.environ.get("VAULT_SECRET_PATH", "db-creds")
VAULT_SECRET_MOUNT = os.environ.get("VAULT_SECRET_MOUNT", "secret")

DB_HOST = os.environ.get("DB_HOST", safe_cfg["host"])
POLL_INTERVAL_SECONDS = int(os.environ.get("POLL_INTERVAL_SECONDS", "300"))
LOG_FILE = os.environ.get("LOG_FILE", "").strip()

# ------------------------------------------------------------------
# 3. Setup Logging (stdout for INFO/WARNING, stderr for ERROR+)
# ------------------------------------------------------------------
formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

stdout_handler = logging.StreamHandler(sys.stdout)
stdout_handler.setLevel(logging.INFO)
stdout_handler.addFilter(lambda record: record.levelno < logging.ERROR)
stdout_handler.setFormatter(formatter)

stderr_handler = logging.StreamHandler(sys.stderr)
stderr_handler.setLevel(logging.ERROR)
stderr_handler.setFormatter(formatter)

handlers = [stdout_handler, stderr_handler]

if LOG_FILE:
    file_handler = logging.FileHandler(LOG_FILE)
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)
    handlers.append(file_handler)

logging.basicConfig(level=logging.INFO, handlers=handlers)
log = logging.getLogger("pinger")

# ------------------------------------------------------------------
# 4. Fetch DB credentials from OpenBao via AppRole
# ------------------------------------------------------------------
def get_db_credentials():
    """Authenticate with OpenBao via AppRole and read DB credentials."""
    if not VAULT_ROLE_ID or not VAULT_SECRET_ID:
        raise ValueError("VAULT_ROLE_ID and VAULT_SECRET_ID must be set")

    client = hvac.Client(url=VAULT_ADDR, timeout=5)
    try:
        client.auth.approle.login(
            role_id=VAULT_ROLE_ID,
            secret_id=VAULT_SECRET_ID
        )
        if not client.is_authenticated():
            raise RuntimeError("Authentication with OpenBao failed")

        read_response = client.secrets.kv.v2.read_secret_version(
            path=VAULT_SECRET_PATH,
            mount_point=VAULT_SECRET_MOUNT
        )
        data = read_response["data"]["data"]
        username = data.get("username")
        password = data.get("password")
        if not username or not password:
            raise ValueError("Secret does not contain username or password")
        return username, password
    finally:
        client.token = None

# ------------------------------------------------------------------
# 5. Single check: fetch secret, connect, run SELECT VERSION()
# ------------------------------------------------------------------
def check_once() -> None:
    try:
        db_user, db_password = get_db_credentials()

        connection = psycopg2.connect(
            host=DB_HOST,
            port=safe_cfg["port"],
            dbname=safe_cfg["database"],
            sslmode=safe_cfg.get("sslmode", "prefer"),
            connect_timeout=safe_cfg.get("connect_timeout", 5),
            user=db_user,
            password=db_password,
        )

        with connection.cursor() as cursor:
            cursor.execute("SELECT VERSION();")
            row = cursor.fetchone()
        connection.close()

        version = row[0] if row else None

        if not version or "PostgreSQL" not in str(version):
            log.warning("Connected, but unexpected version response: %r", version)
        else:
            log.info("OK: %s", version)

    except Exception as exc:
        log.error("FAIL: %s: %s", type(exc).__name__, exc)

# ------------------------------------------------------------------
# 6. Main loop
# ------------------------------------------------------------------
def main() -> None:
    log.info("Pinger started. Interval = %s seconds", POLL_INTERVAL_SECONDS)
    while True:
        check_once()
        time.sleep(POLL_INTERVAL_SECONDS)

if __name__ == "__main__":
    main()
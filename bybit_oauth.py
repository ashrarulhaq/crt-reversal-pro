"""
Bybit OAuth integration for CRT Reversal Bot.

Handles OAuth authorization flow and credential management.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import config


OAUTH_JS_URL = "https://raw.githubusercontent.com/bybit-exchange/skills/main/modules/oauth.js"
OAUTH_JS_SHA256 = "dc49e997e805aeb1ca4d517b114dfa72a6bdb3f0d5b609c554d2e28c26515ec2"

# OAuth host mapping
OAUTH_HOSTS = {
    "mainnet": {
        "authorize": "https://www.bybit.com/oauth",
        "api_base": "https://api2.bybit.com",
        "token": "https://api2.bybit.com/oauth/v1/public/access_token",
        "refresh": "https://api2.bybit.com/oauth/v1/public/refresh_token",
        "ai_accounts": "https://api2.bybit.com/oauth/v1/resource/restrict/ai_accounts",
    },
    "testnet": {
        "authorize": "https://testnet.bybit.com/oauth",
        "api_base": "https://api2-testnet.bybit.com",
        "token": "https://api2-testnet.bybit.com/oauth/v1/public/access_token",
        "refresh": "https://api2-testnet.bybit.com/oauth/v1/public/refresh_token",
        "ai_accounts": "https://api2-testnet.bybit.com/oauth/v1/resource/restrict/ai_accounts",
    },
}


def get_skill_dir() -> Path:
    """Get the skill directory path."""
    return Path(__file__).parent


def get_oauth_js_path() -> Path:
    """Get the path to oauth.js."""
    return get_skill_dir() / "modules" / "oauth.js"


def get_credential_path() -> str:
    """Get the credential file path."""
    if config.BYBIT_CRED_DIR:
        return os.path.join(config.BYBIT_CRED_DIR, "oauth_token.json")

    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.join(os.path.expanduser("~"), "AppData", "Roaming"))
        return os.path.join(base, "bybit", "oauth_token.json")
    else:
        return os.path.join(os.path.expanduser("~"), ".bybit", "oauth_token.json")


def ensure_oauth_js() -> bool:
    """Ensure oauth.js exists and is valid."""
    oauth_js = get_oauth_js_path()

    if oauth_js.exists():
        return True

    # Download oauth.js
    try:
        import urllib.request
        import hashlib

        oauth_js.parent.mkdir(parents=True, exist_ok=True)

        # Download to temp file
        tmp_path = oauth_js.with_suffix(".tmp")
        urllib.request.urlretrieve(OAUTH_JS_URL, tmp_path)

        # Verify SHA256
        with open(tmp_path, "rb") as f:
            file_hash = hashlib.sha256(f.read()).hexdigest()

        if file_hash != OAUTH_JS_SHA256:
            tmp_path.unlink()
            print(f"[ERROR] oauth.js checksum mismatch: expected {OAUTH_JS_SHA256}, got {file_hash}")
            return False

        # Move to final location
        tmp_path.rename(oauth_js)
        print(f"[OK] oauth.js installed to {oauth_js}")
        return True

    except Exception as e:
        print(f"[ERROR] Failed to download oauth.js: {e}")
        return False


def load_credentials() -> dict | None:
    """Load saved credentials."""
    cred_path = get_credential_path()
    print(f"[DEBUG] Loading credentials from: {cred_path}")

    if not os.path.exists(cred_path):
        print(f"[DEBUG] Credential file does not exist")
        return None

    try:
        with open(cred_path, "r") as f:
            cred = json.load(f)

        print(f"[DEBUG] Credential keys: {list(cred.keys())}")
        print(f"[DEBUG] Has ai-account: {'ai-account' in cred}")

        # Check if token is expired
        import time
        now = int(time.time())
        created_at = cred.get("created_at", 0)
        expires_in = cred.get("expires_in", 0)
        print(f"[DEBUG] Token age: {now - created_at}s, expires_in: {expires_in}s")

        if now - created_at >= expires_in:
            print(f"[DEBUG] Token expired, attempting refresh")
            # Token expired, try to refresh
            if refresh_token(cred):
                return cred
            return None

        return cred
    except Exception as e:
        print(f"[ERROR] Failed to load credentials: {e}")
        return None


def refresh_token(cred: dict) -> bool:
    """Refresh the access token."""
    import urllib.request
    import time

    env = cred.get("env", config.BYBIT_ENV)
    host = OAUTH_HOSTS.get(env, OAUTH_HOSTS["mainnet"])

    refresh_tok = cred.get("refresh_token")
    if not refresh_tok:
        return False

    # Check if refresh token is expired
    now = int(time.time())
    if now - cred.get("created_at", 0) >= cred.get("refresh_token_expires_in", 2592000):
        return False

    try:
        data = urllib.parse.urlencode({
            "client_id": "ai-agent",
            "refresh_token": refresh_tok,
        }).encode()

        req = urllib.request.Request(
            host["refresh"],
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode())

        if result.get("retCode", -1) != 0:
            print(f"[ERROR] Token refresh failed: {result.get('retMsg')}")
            return False

        token_data = result.get("result", result)
        cred["access_token"] = token_data["access_token"]
        cred["refresh_token"] = token_data["refresh_token"]
        cred["created_at"] = int(time.time())
        cred["expires_in"] = token_data.get("expires_in", 86400)
        cred["refresh_token_expires_in"] = token_data.get("refresh_token_expires_in", 2592000)

        # Save updated credentials
        cred_path = get_credential_path()
        os.makedirs(os.path.dirname(cred_path), exist_ok=True)
        with open(cred_path, "w") as f:
            json.dump(cred, f, indent=2)

        return True

    except Exception as e:
        print(f"[ERROR] Token refresh failed: {e}")
        return False


def start_oauth_flow() -> dict:
    """Start the OAuth flow (headless mode)."""
    import subprocess

    if not ensure_oauth_js():
        return {"error": "Failed to install oauth.js"}

    oauth_js = get_oauth_js_path()
    env = config.BYBIT_ENV

    try:
        result = subprocess.run(
            ["node", str(oauth_js), "--headless", "--env", env],
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return {"error": f"OAuth initialization failed: {result.stderr}"}

        output = json.loads(result.stdout.strip().split("\n")[-1])
        return output

    except Exception as e:
        return {"error": f"Failed to start OAuth flow: {e}"}


def exchange_code(code: str, init_file: str, output_file: str) -> dict:
    """Exchange authorization code for tokens."""
    import subprocess

    if not ensure_oauth_js():
        return {"error": "Failed to install oauth.js"}

    oauth_js = get_oauth_js_path()
    env = config.BYBIT_ENV

    try:
        # First, save the manual code
        result = subprocess.run(
            ["node", str(oauth_js), "--manual-code", code, "--init-file", init_file, "--env", env],
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return {"error": f"Failed to save code: {result.stderr}"}

        code_result = json.loads(result.stdout.strip().split("\n")[-1])
        if not code_result.get("success"):
            return {"error": code_result.get("message", "Unknown error")}

        # Exchange for tokens
        result = subprocess.run(
            ["node", str(oauth_js), "--exchange", output_file, "--env", env],
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return {"error": f"Token exchange failed: {result.stderr}"}

        exchange_result = json.loads(result.stdout.strip().split("\n")[-1])

        if exchange_result.get("needs_sub_account_selection"):
            return {
                "success": True,
                "needs_sub_account_selection": True,
                "accounts": exchange_result.get("accounts", []),
                "can_create": exchange_result.get("can_create", False),
            }

        return exchange_result

    except Exception as e:
        return {"error": f"Code exchange failed: {e}"}


def select_sub_account(sub_member_id: str, output_file: str) -> dict:
    """Select a sub-account after OAuth authorization."""
    import subprocess

    oauth_js = get_oauth_js_path()
    env = config.BYBIT_ENV

    try:
        result = subprocess.run(
            ["node", str(oauth_js), "--exchange", output_file, "--env", env, "--sub-member-id", sub_member_id],
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return {"error": f"Sub-account selection failed: {result.stderr}"}

        return json.loads(result.stdout.strip().split("\n")[-1])

    except Exception as e:
        return {"error": f"Sub-account selection failed: {e}"}


def create_sub_account(output_file: str) -> dict:
    """Create a new AI sub-account."""
    import subprocess

    oauth_js = get_oauth_js_path()
    env = config.BYBIT_ENV

    try:
        result = subprocess.run(
            ["node", str(oauth_js), "--exchange", output_file, "--env", env, "--is-create"],
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return {"error": f"Sub-account creation failed: {result.stderr}"}

        return json.loads(result.stdout.strip().split("\n")[-1])

    except Exception as e:
        return {"error": f"Sub-account creation failed: {e}"}


def get_api_credentials() -> tuple[str, str] | None:
    """Get API credentials for Bybit trading."""
    cred = load_credentials()

    if not cred:
        print("[DEBUG] No credentials loaded")
        return None

    ai_account = cred.get("ai-account")
    if not ai_account:
        print("[DEBUG] No ai-account in credentials")
        print(f"[DEBUG] Available keys: {list(cred.keys())}")
        return None

    api_key = ai_account.get("api_key")
    api_secret = ai_account.get("api_secret")

    if not api_key or not api_secret:
        print("[DEBUG] Missing api_key or api_secret in ai-account")
        return None

    print(f"[DEBUG] Found API credentials: {api_key[:5]}...{api_key[-4:]}")
    return (api_key, api_secret)


def is_connected() -> bool:
    """Check if Bybit OAuth is connected."""
    creds = get_api_credentials()
    connected = creds is not None
    print(f"[DEBUG] is_connected: {connected}")
    return connected

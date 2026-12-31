"""Generate isolated wb2api-panel config + synthetic account files for Docker E2E.

Everything here is synthetic test data. No real WorkBuddy credential is read,
written or printed. Call with the output directory as argv[1].
"""
from __future__ import annotations

import json
import os
import sys
import time

PANEL_API_KEY = "wbmi-local-test-panel-key-3d9b6a72"
PANEL_CONFIG_TEMPLATE = {
    "listen": "0.0.0.0:7863",
    "api_key": PANEL_API_KEY,
    "auth_dir": "./auths",
    "state_file": "./data/state.json",
    "dns_servers": [],
    "update": {"auto_enabled": False},
    "accounts": {"reload_interval": "0s", "reload_delete_confirm": 2},
    "logging": {"request_archive_enabled": False, "panel_log_enabled": False},
    "schedule": {
        "checkin_enabled": False,
        "travel_enabled": False,
        "activity_enabled": False,
        "keepalive_enabled": False,
        "growth_enabled": False,
        "balance_refresh_enabled": False,
    },
    "global": {"enabled": True, "chat_base": "", "billing_base": ""},
    "cn": {"chat_base": "", "billing_base": ""},
    "upstream": {
        "timeout_seconds": 120,
        "header_timeout_seconds": 120,
        "idle_timeout_seconds": 300,
        "tls_fingerprint": "",
        "miora_media_enabled": True,
        "miora_image_timeout_seconds": 180,
        "conn_pool_per_credential": False,
        "device_token": "",
    },
    "features": {},
    "pool": {"reserve_credits": 0, "credit_floor": 0, "max_in_flight": 3, "max_in_flight_global": 2},
    "watchdog": {"enabled": False},
    "metrics": {"enabled": False},
    "admin": {"enabled": False, "audit_enabled": False},
}


def _account(uid: str, realm: str) -> dict:
    domain = "www.workbuddy.ai" if realm == "global" else "www.workbuddy.cn"
    return {
        "accessToken": f"synthetic-{realm}-token-not-a-real-credential",
        "refreshToken": f"synthetic-{realm}-refresh-not-a-real-credential",
        "expiresAt": int(time.time()) + 365 * 24 * 3600,
        "domain": domain,
        "uid": uid,
        "nickname": f"e2e-{realm}",
    }


def write_config(out_dir: str, upstream_base: str) -> dict:
    os.makedirs(os.path.join(out_dir, "auths"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "data"), exist_ok=True)
    cfg = json.loads(json.dumps(PANEL_CONFIG_TEMPLATE))
    cfg["cn"]["chat_base"] = upstream_base
    cfg["cn"]["billing_base"] = upstream_base
    cfg["global"]["chat_base"] = upstream_base
    cfg["global"]["billing_base"] = upstream_base
    ca_bundle = os.environ.get("WBMI_PANEL_CA_BUNDLE", "")
    if ca_bundle:
        # Inject the self-signed test CA into the Go HTTP client's root pool via
        # environment so mock HTTPS COS/legacy artifact URLs are verifiable.
        cfg["upstream"]["ca_bundle_file"] = ca_bundle
    with open(os.path.join(out_dir, "config.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    for uid, realm in (("e2e-cn-account-001", "cn"), ("e2e-global-account-001", "global")):
        with open(os.path.join(out_dir, "auths", f"workbuddy-{realm}.json"), "w", encoding="utf-8") as f:
            json.dump(_account(uid, realm), f, ensure_ascii=False, indent=2)
    return cfg


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: panel_config.py <output-dir> <upstream-base-url>", file=sys.stderr)
        return 2
    cfg = write_config(sys.argv[1], sys.argv[2])
    assert cfg["cn"]["chat_base"].startswith(("http://", "https://"))
    for realm in ("cn", "global"):
        path = os.path.join(sys.argv[1], "auths", f"workbuddy-{realm}.json")
        assert os.path.getsize(path) > 0
    print(json.dumps({"config": os.path.join(sys.argv[1], "config.json"), "listen": cfg["listen"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

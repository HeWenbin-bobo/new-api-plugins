"""Isolated Docker E2E harness for the wb2api Panel media work.

Starts mock Tencent upstream (miora + legacy /v2), an HTTPS mock COS host and a
real compiled wb2api-panel binary on a private Docker network, with a
self-signed test CA injected into the Panel container's trust store.

No real WorkBuddy credentials or paid calls are involved. Run-owned panel
configuration lives in `_upstream_refs/e2e-*` outside Git; New API state uses a
run-scoped Docker volume so Windows bind mounts cannot split SQLite state.
The real `new-api-slave` container is never touched.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
WORKSPACE = Path(os.environ.get("WBMI_E2E_WORKSPACE", r"F:\Claude\_upstream_refs"))
PANEL_REVISION = "803bdb71b4c72b5633501d68cad193a2323dcab8"
PANEL_SOURCE = Path(os.environ.get(
    "WBMI_PANEL_SOURCE", r"F:\Claude\workbuddy2api-panel-upstream-global-catalog"
))
NEWAPI_IMAGE = "calciumion/new-api@sha256:bfe5e40a3e03e2289857f2976ae91501c2af3f8710ae6e88bdc143d1f51241f4"
NEWAPI_REVISION = "6c4073c5522ea6324d5933aa2bce558573e1deda"
RUN_ID = os.environ.get("WBMI_E2E_RUN_ID", f"{os.getpid()}-{int(time.time())}")
RUN_PREFIX = f"wbmi-{RUN_ID}"
NETWORK = os.environ.get("WBMI_E2E_NETWORK", f"wbmi-net-{RUN_ID}")
NEWAPI_VOLUME = f"wbmi-newapi-data-{RUN_ID}"
COS_HOST = "cos.ap-hongkong.myqcloud.com"
COS_PORT = 443
COS_BASE_URL = f"https://{COS_HOST}"
LEGACY_VIDEO_HOST = "aigc-output-video-1326893053.cos.ap-guangzhou.myqcloud.com"
LEGACY_IMAGE_HOST = "aigc-output-image-1326893053.cos.ap-guangzhou.myqcloud.com"
PANEL_PORT = 17863
MOCKUP_PORT = 18080
MOCKCOS_PORT = 18443
PANEL_API_KEY = "wbmi-local-test-panel-key-3d9b6a72"
PANEL_BASE_URL = f"http://127.0.0.1:{PANEL_PORT}"
AUTH = {"Authorization": f"Bearer {PANEL_API_KEY}", "Content-Type": "application/json"}


def sh(*cmd: str, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    proc = subprocess.run(cmd, capture_output=capture, text=True, env=env)
    if check and proc.returncode != 0:
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stdout}\n{proc.stderr}")
    return proc


def ensure_network() -> None:
    if sh("docker", "network", "inspect", NETWORK, check=False).returncode != 0:
        sh("docker", "network", "create", NETWORK)


def ensure_certs(work: Path) -> Path:
    certs = work / "certs"
    if (certs / "ca.crt").exists() and (certs / "cos.crt").exists() and (certs / "cos.key").exists():
        return certs
    certs.mkdir(parents=True, exist_ok=True)
    sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30",
       "-keyout", str(certs / "ca.key"), "-out", str(certs / "ca.crt"),
       "-subj", "/CN=WBMI Local Test CA")
    sh("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", str(certs / "cos.key"),
       "-out", str(certs / "cos.csr"), "-subj", f"/CN={COS_HOST}")
    (certs / "cos.ext").write_text(
        "basicConstraints=CA:FALSE\n"
        "subjectAltName=DNS:cos.ap-hongkong.myqcloud.com,"
        "DNS:*.cos.ap-hongkong.myqcloud.com,DNS:*.myqcloud.com,"
        "DNS:cos.tj-global.qq.com,DNS:*.cos.tj-global.qq.com,"
        "DNS:aigc-output-video-1326893053.cos.ap-guangzhou.myqcloud.com,"
        "DNS:aigc-output-image-1326893053.cos.ap-guangzhou.myqcloud.com\n",
        encoding="utf-8",
    )
    sh("openssl", "x509", "-req", "-in", str(certs / "cos.csr"),
       "-CA", str(certs / "ca.crt"), "-CAkey", str(certs / "ca.key"),
       "-CAcreateserial", "-days", "30", "-extfile", str(certs / "cos.ext"),
       "-out", str(certs / "cos.crt"))
    return certs


def ensure_binary(work: Path) -> Path:
    revision = sh("git", "-C", str(PANEL_SOURCE), "rev-parse", "HEAD").stdout.strip()
    if revision != PANEL_REVISION:
        raise RuntimeError(f"Panel source revision mismatch: {revision} != {PANEL_REVISION}")
    dirty = sh("git", "-C", str(PANEL_SOURCE), "status", "--porcelain").stdout.strip()
    if dirty:
        raise RuntimeError("Panel source working tree is not clean")
    if not (PANEL_SOURCE / "cmd" / "server" / "main.go").is_file():
        raise RuntimeError(f"Panel build entrypoint is missing from the source checkout: {PANEL_SOURCE}")
    binary = WORKSPACE / "bin" / PANEL_REVISION / "wb2api"
    provenance = Path(str(binary) + ".provenance")
    expected_provenance = f"{PANEL_REVISION}\nsource=git-clean\nbuild=go-build-trimpath-cmd-server\n"
    if binary.exists() and provenance.is_file() and provenance.read_text(encoding="utf-8") == expected_provenance:
        return binary
    binary.parent.mkdir(parents=True, exist_ok=True)
    sh("docker", "run", "--rm", "-e", "GOPROXY=https://goproxy.cn,direct",
       "-v", f"{PANEL_SOURCE}:/src:ro",
       "-v", f"{binary.parent}:/out", "wb-gonode:1.26", "bash", "-c",
       "mkdir -p /tmp/work && cp -r /src/. /tmp/work/ && cd /tmp/work && "
       "go build -trimpath -o /out/wb2api ./cmd/server")
    if not binary.is_file():
        raise RuntimeError(f"missing {binary}")
    tmp_prov = Path(str(provenance) + ".tmp")
    tmp_prov.write_text(expected_provenance, encoding="utf-8")
    tmp_prov.replace(provenance)
    return binary


def container_name(role: str) -> str:
    return f"{RUN_PREFIX}-{role}"


def run_container(name: str, *args: str) -> None:
    # Never delete a pre-existing container implicitly. A name collision aborts
    # the run instead of destroying something another run or the user owns.
    existing = sh("docker", "ps", "-a", "--filter", f"name=^/{name}$", "--format", "{{.Names}}", check=False).stdout.strip()
    if existing:
        raise RuntimeError(f"container name already exists, refusing to replace it: {name}")
    sh("docker", "run", "-d", "--name", name, "--network", NETWORK, *args)


def start(reset: bool = True) -> dict:
    work = WORKSPACE / f"e2e-smoke-{RUN_ID}"
    if work.exists() and not reset:
        raise RuntimeError(f"run workdir already exists; choose another WBMI_E2E_RUN_ID or stop that run first: {work}")
    (work / "panel").mkdir(parents=True, exist_ok=True)
    sh(sys.executable, str(HERE / "panel_config.py"), str(work / "panel"), "http://mockup:8080")
    panel_cfg = json.loads((work / "panel" / "config.json").read_text(encoding="utf-8"))
    panel_cfg["auth_dir"] = "/run/auths"
    panel_cfg["state_file"] = "/run/data/state.json"
    (work / "panel" / "config.json").write_text(json.dumps(panel_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    ensure_network()
    certs = ensure_certs(work)
    binary = ensure_binary(work)
    cos_mount = [
        "-v", f"{HERE / 'mock_cos.py'}:/app/mock_cos.py:ro",
        "-v", f"{certs / 'cos.crt'}:/certs/cos.crt:ro",
        "-v", f"{certs / 'cos.key'}:/certs/cos.key:ro",
    ]
    run_container(container_name("mockcos"),
                  "--network-alias", "mockcos",
                  "--network-alias", COS_HOST,
                  "--network-alias", LEGACY_VIDEO_HOST,
                  "--network-alias", LEGACY_IMAGE_HOST,
                  "-p", f"127.0.0.1:{MOCKCOS_PORT}:{COS_PORT}",
                  "-e", f"MOCK_COS_PORT={COS_PORT}",
                  *cos_mount, "python:3.10-slim-bookworm", "python", "/app/mock_cos.py")
    run_container(container_name("mockup"),
                  "--network-alias", "mockup",
                  "-p", f"127.0.0.1:{MOCKUP_PORT}:8080",
                  "-e", f"MOCK_COS_BASE_URL={COS_BASE_URL}",
                  "-v", f"{HERE / 'mock_upstream.py'}:/app/mock_upstream.py:ro",
                  "python:3.10-slim-bookworm", "python", "/app/mock_upstream.py")
    run_container(container_name("panel"),
                  "-p", f"127.0.0.1:{PANEL_PORT}:7863",
                  "-w", "/run",
                  "-e", "WB2A_LISTEN=0.0.0.0:7863",
                  "-e", "SSL_CERT_FILE=/certs/ca.crt",
                  "-v", f"{binary}:/wb2api:ro",
                  "-v", f"{work / 'panel'}:/run",
                  "-v", f"{certs / 'ca.crt'}:/certs/ca.crt:ro",
                  "debian:bookworm-slim", "/wb2api", "-config", "/run/config.json")
    deadline = time.time() + 40
    while time.time() < deadline:
        try:
            import urllib.request

            req = urllib.request.Request(f"{PANEL_BASE_URL}/v1/models", headers={"Authorization": AUTH["Authorization"]})
            with urllib.request.urlopen(req, timeout=3) as resp:
                if resp.status == 200:
                    break
        except Exception:
            time.sleep(1)
    else:
        raise RuntimeError("panel did not become ready in time:\n" + sh("docker", "logs", container_name("panel"), check=False).stdout[-4000:])
    time.sleep(1)
    return {
        "panel_base_url": PANEL_BASE_URL,
        "panel_container": container_name("panel"),
        "panel_internal_url": f"http://{container_name('panel')}:7863",
        "network": NETWORK,
        "run_id": RUN_ID,
        "panel_api_key": PANEL_API_KEY,
        "cos_base_url": COS_BASE_URL,
        "mockup_url": f"http://127.0.0.1:{MOCKUP_PORT}",
        "mockcos_url": f"https://127.0.0.1:{MOCKCOS_PORT}",
        "ca_cert": str(work / "certs" / "ca.crt"),
        "workdir": str(work),
        "newapi_volume": NEWAPI_VOLUME,
    }


def stop() -> None:
    # Tear down only resources created by this exact run prefix, never by name
    # patterns that could match another deployment.
    for role in ("panel", "mockup", "mockcos", "newapi"):
        sh("docker", "rm", "-f", container_name(role), check=False)
    sh("docker", "network", "rm", NETWORK, check=False)
    sh("docker", "volume", "rm", NEWAPI_VOLUME, check=False)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "stop", "status", "logs"])
    args = parser.parse_args()
    if args.action == "start":
        info = start()
        print(json.dumps(info, indent=2))
    elif args.action == "stop":
        stop()
    elif args.action == "status":
        print(sh("docker", "ps", "--filter", f"network={NETWORK}", "--format", "{{.Names}} {{.Status}}").stdout)
    elif args.action == "logs":
        print(sh("docker", "logs", container_name("panel"), check=False).stdout[-12000:])
    return 0


def start_newapi(ca_cert: str, port: int = 13001) -> dict:
    """Start isolated New API with a run-owned volume and synthetic test quota."""
    existing = sh("docker", "volume", "inspect", NEWAPI_VOLUME, check=False)
    if existing.returncode == 0:
        raise RuntimeError(f"volume already exists, refusing to reuse it: {NEWAPI_VOLUME}")
    sh("docker", "volume", "create", NEWAPI_VOLUME)
    revision = sh(
        "docker", "image", "inspect", NEWAPI_IMAGE,
        "--format", '{{index .Config.Labels "org.opencontainers.image.revision"}}',
    ).stdout.strip()
    if revision != NEWAPI_REVISION:
        raise RuntimeError(f"New API image revision mismatch: {revision} != {NEWAPI_REVISION}")
    run_container(container_name("newapi"),
                  "-p", f"127.0.0.1:{port}:3000",
                  "-e", "SQL_DSN=",
                  "-e", "SESSION_SECRET=wbmi-local-session-secret-not-real",
                  "-e", "CRYPTO_SECRET=wbmi-local-crypto-secret-not-real",
                  "-e", f"FRONTEND_BASE_URL=http://127.0.0.1:{port}",
                  "-e", "SSL_CERT_FILE=/certs/ca.crt",
                  "-v", f"{NEWAPI_VOLUME}:/data",
                  "-v", f"{ca_cert}:/certs/ca.crt:ro",
                  NEWAPI_IMAGE)
    return {"base_url": f"http://127.0.0.1:{port}", "container": container_name("newapi"),
            "volume": NEWAPI_VOLUME}


def set_newapi_test_quota(quota: int = 10_000_000_000) -> None:
    """Adjust only the stopped run's volume; never use a shared deployment."""
    name = container_name("newapi")
    sh("docker", "stop", name)
    try:
        sh("docker", "run", "--rm", "-v", f"{NEWAPI_VOLUME}:/data",
           "python:3.10-slim-bookworm", "python", "-c",
           "import sqlite3; con=sqlite3.connect('/data/one-api.db'); "
           f"con.execute('UPDATE users SET quota=? WHERE username=?', ({int(quota)}, 'root')); "
           "assert con.total_changes == 1, con.total_changes; con.commit(); con.close()")
    finally:
        sh("docker", "start", name)


if __name__ == "__main__":
    raise SystemExit(main())

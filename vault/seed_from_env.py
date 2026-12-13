"""
One-time migration helper: reads credentials from an existing local .env file
(if present) and stores them inside the HashiCorp Vault container via HTTP API.
Runtime containers NEVER read .env.
"""

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Dict

import requests


def parse_env_file(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if v.startswith(("'", '"')) and len(v) >= 2 and v[-1] == v[0]:
            v = v[1:-1]
        elif " #" in v:
            v = v.split(" #", 1)[0].strip().strip("'\"")
        values[k] = v
    return values


def get_root_token(container: str) -> str:
    res = subprocess.run(
        ["docker", "exec", container, "cat", "/vault/keys/root.token"],
        capture_output=True,
        text=True,
        shell=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Could not read Vault root token: {res.stderr or res.stdout}")
    return res.stdout.strip()


def vault_put(addr: str, token: str, secret_path: str, data: Dict[str, str]) -> None:
    clean_path = secret_path.removeprefix("secret/").strip("/")
    resp = requests.post(
        f"{addr.rstrip('/')}/v1/secret/data/{clean_path}",
        headers={"X-Vault-Token": token},
        json={"data": data},
        timeout=10,
    )
    if resp.status_code not in (200, 204):
        raise RuntimeError(f"Failed writing {secret_path}: {resp.status_code} {resp.text}")


def main():
    parser = argparse.ArgumentParser(description="Seed Jinvexa Vault container from .env")
    parser.add_argument("--env-file", default=".env", help="Path to source .env file")
    parser.add_argument("--container", default="jinvexa-vault", help="Vault container name")
    parser.add_argument("--vault-addr", default="http://127.0.0.1:8200", help="Vault HTTP URL")
    parser.add_argument("--token", default=None, help="Vault token (optional)")
    args = parser.parse_args()

    vals = parse_env_file(Path(args.env_file))
    if not vals:
        print(f"No values found in {args.env_file}.")
        sys.exit(1)

    token = args.token or get_root_token(args.container)

    vault_put(args.vault_addr, token, "secret/jinvexa/mongodb", {
        "DB_USER": vals.get("DB_USER", ""),
        "DB_PASSWORD": vals.get("DB_PASSWORD", ""),
        "DB_CLUSTER": vals.get("DB_CLUSTER", ""),
        "DB_APP_NAME": vals.get("DB_APP_NAME", "Jinvexa"),
    })
    print("Seeded secret/jinvexa/mongodb into Vault.")

    ollama_host = vals.get("OLLAMA_HOST", "http://host.docker.internal:11434")
    if "localhost" in ollama_host or "127.0.0.1" in ollama_host:
        ollama_host = ollama_host.replace("localhost", "host.docker.internal").replace("127.0.0.1", "host.docker.internal")

    model = vals.get("OLLAMA_MODEL") or vals.get("MODEL") or "gemma4:31b-cloud"
    vault_put(args.vault_addr, token, "secret/jinvexa/ollama", {
        "OLLAMA_MODEL": model,
        "MODEL": model,
        "OLLAMA_HOST": ollama_host,
    })
    print("Seeded secret/jinvexa/ollama into Vault.")

    vault_put(args.vault_addr, token, "secret/jinvexa/storage", {
        "STORAGE_DIR": "/data/memory_storage",
        "STORAGE_TYPE": vals.get("STORAGE_TYPE", "mongodb"),
        "LEARN_FILES_DIR": "/data/learn_files",
        "PROFILES_DIR": "/data/profiles",
    })
    print("Seeded secret/jinvexa/storage into Vault.")


if __name__ == "__main__":
    main()

"""
Optional helper to seed Jinvexa credentials (MongoDB, NVIDIA NIM, GroqCloud, Storage)
into the HashiCorp Vault container via HTTP API. Runtime containers NEVER read .env.
"""

import argparse
import os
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
        k, v = k.strip(), v.strip()
        if v.startswith(("'", '"')) and len(v) >= 2 and v[-1] == v[0]:
            v = v[1:-1]
        elif " #" in v:
            v = v.split(" #", 1)[0].strip().strip("'\"")
        values[k] = v
    return values


def get_root_token(container: str) -> str:
    res = subprocess.run(
        f"docker exec {container} cat /vault/keys/root.token",
        capture_output=True, text=True, shell=True,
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
    parser = argparse.ArgumentParser(description="Seed Jinvexa Vault container secrets")
    parser.add_argument("--env-file", default=".env", help="Optional .env file to import")
    parser.add_argument("--nvidia-key", default=os.environ.get("NVIDIA_API_KEY", ""), help="NVIDIA NIM API key")
    parser.add_argument("--groq-key", default=os.environ.get("GROQ_API_KEY", ""), help="GroqCloud API key")
    parser.add_argument("--container", default="vault", help="Vault container name")
    parser.add_argument("--vault-addr", default="http://127.0.0.1:8200", help="Vault HTTP URL")
    parser.add_argument("--token", default=None, help="Vault token (optional)")
    args = parser.parse_args()

    vals = parse_env_file(Path(args.env_file))
    token = args.token or get_root_token(args.container)

    if vals.get("DB_USER") or vals.get("DB_PASSWORD"):
        vault_put(args.vault_addr, token, "secret/jinvexa/mongodb", {
            "DB_USER": vals.get("DB_USER", ""),
            "DB_PASSWORD": vals.get("DB_PASSWORD", ""),
            "DB_CLUSTER": vals.get("DB_CLUSTER", ""),
            "DB_APP_NAME": vals.get("DB_APP_NAME", "Jinvexa"),
        })
        print("Seeded secret/jinvexa/mongodb into Vault.")

    vault_put(args.vault_addr, token, "secret/jinvexa/llm", {
        "PRIMARY_PROVIDER": "nvidia",
        "NVIDIA_BASE_URL": vals.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
        "NVIDIA_API_KEY": args.nvidia_key or vals.get("NVIDIA_API_KEY", ""),
        "BACKUP_PROVIDER": "groq",
        "GROQ_BASE_URL": vals.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        "GROQ_API_KEY": args.groq_key or vals.get("GROQ_API_KEY", ""),
        "MODEL": vals.get("MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b"),
        "BACKUP_MODEL": vals.get("BACKUP_MODEL", "openai/gpt-oss-20b"),
        "VISION_MODEL": vals.get("VISION_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
    })
    print("Seeded secret/jinvexa/llm into Vault.")


if __name__ == "__main__":
    main()

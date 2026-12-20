"""
Helper to seed Jinvexa credentials (MongoDB, NVIDIA NIM, GroqCloud) into the
HashiCorp Vault container via `docker exec vault` (works even when port 8200
is internal-only on the Docker network). Runtime containers NEVER read .env.
"""

import argparse
import json
import os
import subprocess
from pathlib import Path
from typing import Dict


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


def vault_put_exec(container: str, secret_path: str, data: Dict[str, str]) -> None:
    clean_path = secret_path.removeprefix("secret/").strip("/")
    payload = json.dumps({"data": data})
    cmd = (
        f"docker exec -i {container} sh -c "
        f"'VAULT_ADDR=http://127.0.0.1:8200 "
        f"VAULT_TOKEN=$(cat /vault/keys/root.token) "
        f"vault kv put -format=json secret/{clean_path} -'"
    )
    res = subprocess.run(cmd, input=payload, capture_output=True, text=True, shell=True)
    # Fallback using JSON payload via HTTP inside vault container if CLI `-` differs
    if res.returncode != 0:
        http_cmd = (
            f"docker exec -i {container} sh -c "
            f"'curl -sf -X POST -H \"X-Vault-Token: $(cat /vault/keys/root.token)\" "
            f"-H \"Content-Type: application/json\" -d @- "
            f"http://127.0.0.1:8200/v1/secret/data/{clean_path}'"
        )
        res = subprocess.run(http_cmd, input=payload, capture_output=True, text=True, shell=True)
    if res.returncode != 0:
        raise RuntimeError(f"Failed writing {secret_path}: {res.stderr or res.stdout}")


def main():
    parser = argparse.ArgumentParser(description="Seed Jinvexa Vault container secrets")
    parser.add_argument("--env-file", default=".env", help="Optional .env file to import")
    parser.add_argument("--nvidia-key", default=os.environ.get("NVIDIA_API_KEY", ""), help="NVIDIA NIM API key")
    parser.add_argument("--groq-key", default=os.environ.get("GROQ_API_KEY", ""), help="GroqCloud API key")
    parser.add_argument("--container", default="vault", help="Vault container name")
    args = parser.parse_args()

    vals = parse_env_file(Path(args.env_file))

    if vals.get("DB_USER") or vals.get("DB_PASSWORD"):
        vault_put_exec(args.container, "secret/jinvexa/postgres", {
            "DB_HOST": vals.get("DB_HOST", "db"),
            "DB_PORT": vals.get("DB_PORT", "5432"),
            "DB_NAME": vals.get("DB_NAME", "jinvexa"),
            "DB_USER": vals.get("DB_USER", "jinvexa"),
            "DB_PASSWORD": vals.get("DB_PASSWORD", ""),
        })
        print("Seeded secret/jinvexa/postgres into Vault.")

    vault_put_exec(args.container, "secret/jinvexa/llm", {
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

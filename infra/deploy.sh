#!/usr/bin/env bash
# Deploy NightWatch to one Linux VM (Ubuntu or Debian, with ports 22, 80 and 443 open):
#
#   infra/deploy.sh ubuntu@203.0.113.7                    # -> https://203-0-113-7.sslip.io
#   infra/deploy.sh ubuntu@203.0.113.7 night.example.com  # a domain that already points at the VM
#
# Needs SSH access with a user that can sudo, and a filled-in .env on this machine. Safe to run again:
# the database and its password are kept. Every run restarts the engine, so not during the grading.
set -euo pipefail
cd "$(dirname "$0")/.."

target=${1:?usage: infra/deploy.sh user@vm-ip [domain]}
host=${target#*@}
domain=${2:-}
if [ -z "$domain" ]; then
  [[ $host =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "'$host' is not an IP address, so give the domain as well" >&2; exit 1; }
  domain="${host//./-}.sslip.io"
fi
[ -f .env ] || { echo "no .env here: copy .env.example to .env and fill it in" >&2; exit 1; }
from_env() { sed -n "s/^$1=//p" .env | tail -1 | tr -d '\r'; }

echo "1/4 Sending the code to $target"
git ls-files -z --cached --others --exclude-standard | COPYFILE_DISABLE=1 tar --null -czf - -T - |
  ssh "$target" 'mkdir -p nightwatch && tar -xzf - -C nightwatch'

echo "2/4 Sending the settings (over SSH, never on a command line)"
{
  echo "DOMAIN=$domain"
  for name in LLM_PROVIDER GEMINI_API_KEY ANTHROPIC_API_KEY LLM_MODEL LLM_FALLBACK_MODEL CONSOLE_TOKEN; do
    value=$(from_env "$name")
    [ -z "$value" ] || echo "$name=$value"
  done
} | ssh "$target" 'cd nightwatch && umask 077 && cat > .env.new &&
    { grep "^POSTGRES_PASSWORD=" .env 2>/dev/null || echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"; } >> .env.new &&
    mv .env.new .env'

echo "3/4 Building and starting (a few minutes the first time)"
ssh -t "$target" 'command -v docker >/dev/null || curl -fsSL https://get.docker.com | sudo sh
  cd nightwatch && sudo docker compose -f infra/docker-compose.yml --env-file .env up -d --build'

echo "4/4 Waiting for https://$domain"
for _ in $(seq 1 36); do
  curl -fsS --max-time 5 "https://$domain/health" >/dev/null 2>&1 && break
  sleep 5
done
curl -fsS --max-time 10 "https://$domain/health" || { echo "not answering yet. Look at: ssh $target 'cd nightwatch && sudo docker compose -f infra/docker-compose.yml logs --tail 50'" >&2; exit 1; }
echo

python=$(ls .venv-mac/bin/python .venv/bin/python 2>/dev/null | head -1 || true)
if [ -n "$python" ]; then
  "$python" backend/scripts/replay_night.py "https://$domain" backend/tests/data/night0.json
fi
echo "Submit: https://$domain    Console: https://$domain/console/"

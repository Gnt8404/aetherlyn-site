#!/bin/sh
# One-command deploy to Fly.io (always-on, persistent volume).
# Requirements: flyctl installed and `flyctl auth login` done, curl, python3 (or python).
# Usage:
#   sh deploy/fly.sh
#   FLY_APP=my-aetherlyn SITE_URL=https://my-aetherlyn.fly.dev sh deploy/fly.sh
set -eu

cd "$(dirname "$0")/.."

APP="${FLY_APP:-aetherlyn-site}"
REGION="${FLY_REGION:-fra}"
VOLUME="${FLY_VOLUME:-aetherlyn_data}"
SITE_URL="${SITE_URL:-https://${APP}.fly.dev}"
PYTHON="${PYTHON:-python3}"
command -v "$PYTHON" >/dev/null 2>&1 || PYTHON="python"

if ! command -v flyctl >/dev/null 2>&1; then
    echo "flyctl не найден. Установите: https://fly.io/docs/flyctl/install/ и выполните flyctl auth login" >&2
    exit 1
fi
if ! flyctl auth whoami >/dev/null 2>&1; then
    echo "Нужно войти: flyctl auth login" >&2
    exit 1
fi

echo "==> Приложение $APP (регион $REGION)"
if ! flyctl apps list | awk 'NR > 1 {print $1}' | grep -qx "$APP"; then
    flyctl apps create "$APP"
fi

echo "==> Постоянный диск $VOLUME (1 GB)"
if ! flyctl volumes list -a "$APP" | grep -q "$VOLUME"; then
    flyctl volumes create "$VOLUME" -a "$APP" -r "$REGION" -s 1 -y
fi

gen_secret() {
    "$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(48))'
}

EXISTING_SECRETS="$(flyctl secrets list -a "$APP" 2>/dev/null || true)"
has_secret() {
    printf '%s\n' "$EXISTING_SECRETS" | awk 'NR > 1 {print $1}' | grep -qx "$1"
}

echo "==> Секреты приложения"
if ! has_secret SECRET_KEY; then
    flyctl secrets set -a "$APP" "SECRET_KEY=$(gen_secret)"
fi
if [ -n "${BRIDGE_SECRET:-}" ]; then
    flyctl secrets set -a "$APP" "BRIDGE_SECRET=${BRIDGE_SECRET}"
elif ! has_secret BRIDGE_SECRET; then
    # Генерируем случайный секрет, чтобы API моста не работал с пустым ключом.
    # Значение не выводится в лог: задайте свой секрет командой fly secrets set
    # и продублируйте его в plugins/AetherlynBridge/config.yml (см. DEPLOY.md).
    flyctl secrets set -a "$APP" "BRIDGE_SECRET=$(gen_secret)"
fi
if ! has_secret SITE_URL; then
    flyctl secrets set -a "$APP" "SITE_URL=${SITE_URL}"
fi

echo "==> Сборка и запуск (fly deploy)"
flyctl deploy -a "$APP" --remote-only

echo "==> Проверка healthcheck"
if command -v curl >/dev/null 2>&1; then
    attempts=0
    while [ "$attempts" -lt 10 ]; do
        if curl -fsS --max-time 10 "${SITE_URL}/healthz"; then
            echo
            break
        fi
        attempts=$((attempts + 1))
        sleep 5
    done
fi

echo
echo "Сайт: ${SITE_URL}"
echo "Дальше, один раз: задайте секрет моста и продублируйте его в config.yml:"
echo "  flyctl secrets set BRIDGE_SECRET=<ваш-секрет> -a ${APP}"
echo "  plugins/AetherlynBridge/config.yml -> bridge-secret: <тот-же-секрет>"
echo "Проверьте, что в панели Fly у машины остаётся включённым режим без остановки (auto_stop_machines = off)."

#!/usr/bin/env bash
# Run only on an isolated CI runner. No real bank data or user credentials.
set -euo pipefail

work="$(mktemp -d)"
prefix="fints-ci-$$"
network="$prefix-network"
db="$prefix-db"
app="$prefix-app"
importer="$prefix-importer"
assets="files/docker/firefly-iii"
cleanup() {
    docker rm -f "$importer" "$app" "$db" >/dev/null 2>&1 || true
    docker network rm "$network" >/dev/null 2>&1 || true
    rm -rf "$work"
}
trap cleanup EXIT

echo 'Verify the exact source patch against the official importer image.'
docker pull docker.io/benkl/firefly-iii-fints-importer:latest
docker create --name "$importer" docker.io/benkl/firefly-iii-fints-importer:latest >/dev/null
test "$(python3 "$assets/patch-fints-bank.py" "$importer")" = needed
test "$(python3 "$assets/patch-fints-bank.py" "$importer" --apply)" = patched
test "$(python3 "$assets/patch-fints-bank.py" "$importer" --apply)" = unchanged
python3 - "$assets/fints-bank-patches.json" <<'PY' > "$work/targets"
import json
import sys
with open(sys.argv[1], encoding="utf-8") as file:
    for target in json.load(file):
        if target.endswith(".php"):
            print(target)
PY
while IFS= read -r target; do
    docker cp "$importer:$target" "$work/source.php"
    php -l "$work/source.php"
done < "$work/targets"

echo 'Start isolated Firefly III and MariaDB containers.'
docker network create "$network" >/dev/null
db_password="$(openssl rand -hex 24)"
root_password="$(openssl rand -hex 24)"
app_key="base64:$(openssl rand -base64 32)"
docker run -d --name "$db" --network "$network" --network-alias db \
    -e MARIADB_DATABASE=firefly -e MARIADB_USER=firefly \
    -e MARIADB_PASSWORD="$db_password" -e MARIADB_ROOT_PASSWORD="$root_password" \
    docker.io/library/mariadb:lts >/dev/null
ready=0
for _ in $(seq 1 90); do
    if docker exec "$db" mariadb-admin ping --silent -uroot "-p$root_password" >/dev/null 2>&1; then
        ready=1
        break
    fi
    sleep 2
done
test "$ready" = 1

docker run -d --name "$app" --network "$network" -p 127.0.0.1:18080:8080 \
    -e APP_ENV=production -e APP_DEBUG=false -e APP_KEY="$app_key" \
    -e APP_URL=http://127.0.0.1:18080 -e DB_CONNECTION=mysql \
    -e DB_HOST=db -e DB_PORT=3306 -e DB_DATABASE=firefly -e DB_USERNAME=firefly \
    -e DB_PASSWORD="$db_password" -e QUEUE_CONNECTION=sync -e MAIL_MAILER=log \
    fireflyiii/core:latest >/dev/null
ready=0
for _ in $(seq 1 150); do
    if curl -fsS --max-time 5 -c "$work/cookies" \
        http://127.0.0.1:18080/register > "$work/register.html" 2>/dev/null; then
        if grep -q 'name="_token"' "$work/register.html"; then
            ready=1
            break
        fi
    fi
    sleep 2
done
test "$ready" = 1

echo 'Register a disposable synthetic user and create a local API token.'
csrf="$(python3 - "$work/register.html" <<'PY'
from html.parser import HTMLParser
import sys

class TokenParser(HTMLParser):
    token = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("name") == "_token":
            self.token = attrs.get("value")

parser = TokenParser()
with open(sys.argv[1], encoding="utf-8") as file:
    parser.feed(file.read())
if not parser.token:
    raise SystemExit("Registration CSRF token unavailable")
print(parser.token)
PY
)"
password="$(openssl rand -hex 24)"
curl -fsS --max-time 30 -b "$work/cookies" -c "$work/cookies" \
    --data-urlencode "_token=$csrf" --data-urlencode 'email=fints-ci@example.invalid' \
    --data-urlencode "password=$password" --data-urlencode "password_confirmation=$password" \
    http://127.0.0.1:18080/register > /dev/null

echo "Initialize Passport personal access client."
docker exec "$app" php artisan passport:client --personal --name="FinTS CI personal access" --provider=users --no-interaction > "$work/passport.log" || { echo "Passport client creation failed"; exit 1; }
echo "Generate synthetic user token."

docker exec -i "$app" php <<'PHP'
<?php
require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$user = FireflyIII\User::where('email', 'fints-ci@example.invalid')->firstOrFail();
try {
    $token = $user->createToken('fints-ci')->accessToken;
    if (!is_string($token) || $token === '') {
        throw new RuntimeException('Empty token');
    }
    file_put_contents('/tmp/fints-ci-token', $token, LOCK_EX);
    chmod('/tmp/fints-ci-token', 0600);
} catch (Throwable $error) {
    fwrite(STDERR, 'Synthetic token generation failed: ' . get_class($error) . PHP_EOL);
    exit(1);
}
PHP
token="$(docker exec "$app" cat /tmp/fints-ci-token)"
docker exec "$app" rm /tmp/fints-ci-token
test -n "$token" || { echo "Token file was empty"; exit 1; }
echo "::add-mask::$token"
docker cp "$assets/fints-bank-snapshot.php" "$app:/tmp/fints-bank-snapshot.php"
docker cp tests/fixtures/fints-live-api.php "$app:/tmp/fints-live-api.php"
echo 'Exercise the actual Firefly transaction API and verify the calculated ledger balance.'
docker exec -e FINTS_TEST_TOKEN="$token" "$app" php /tmp/fints-live-api.php /tmp/fints-bank-snapshot.php

echo 'Run the actual patched importer, including booked submission, duplicate handling, and rendered completion.'
docker start "$importer" >/dev/null
docker network connect "$network" "$importer"
docker cp tests/fixtures/fints-importer-flow.php "$importer:/tmp/fints-importer-flow.php"
docker exec -e FINTS_TEST_TOKEN="$token" -e FINTS_TEST_APP="$app" "$importer" php /tmp/fints-importer-flow.php

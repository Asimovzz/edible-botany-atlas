#!/usr/bin/env bash
set -Eeuo pipefail

release=/tmp/edible-botany-release.tar.gz
app=/opt/edible-botany

test -s "$release"
if [ -e "$app" ] || [ -e /etc/systemd/system/edible-botany.service ]; then
    echo "Refusing to overwrite an existing edible-botany deployment." >&2
    exit 20
fi
if getent passwd ediblebotany >/dev/null; then
    echo "Refusing to reuse an existing ediblebotany account." >&2
    exit 21
fi

useradd --system --home-dir /var/lib/edible-botany --shell /usr/sbin/nologin --user-group ediblebotany
install -d -o root -g root -m 0755 "$app"
install -d -o ediblebotany -g ediblebotany -m 0700 /var/lib/edible-botany
install -d -o root -g root -m 0755 /etc/edible-botany
tar -xzf "$release" -C "$app" --no-same-owner
chown -R root:root "$app"
chmod -R go-w "$app"

python3 -m venv "$app/.venv"
"$app/.venv/bin/pip" install --disable-pip-version-check --no-cache-dir -r "$app/requirements.txt"

install -o root -g root -m 0644 /tmp/edible-botany.service /etc/systemd/system/edible-botany.service
install -o root -g root -m 0644 /tmp/nginx-limits.conf /etc/nginx/conf.d/edible-botany-limits.conf
install -o root -g root -m 0644 /tmp/nginx-site.conf /etc/nginx/sites-available/edible-botany
ln -s /etc/nginx/sites-available/edible-botany /etc/nginx/sites-enabled/edible-botany

nginx -t
systemctl daemon-reload
systemctl enable --now edible-botany.service
systemctl reload nginx

systemctl is-active --quiet edible-botany.service
systemctl is-active --quiet nginx.service
for attempt in $(seq 1 20); do
    if curl --fail --silent --output /dev/null http://127.0.0.1:8000/api/plants; then
        break
    fi
    sleep 1
done
curl --fail --silent --show-error --output /dev/null http://127.0.0.1:8000/api/plants
curl --fail --silent --show-error --output /dev/null -H 'Host: ediblebotany.icu' http://127.0.0.1/
echo "Deployment installed. API and Nginx local checks passed."

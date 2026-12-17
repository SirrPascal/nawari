#!/bin/bash
# Run once from a trusted release directory on the server.
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[[ $EUID == 0 && $(hostname -s) == mon-grafana01 ]]
id gh-runner >/dev/null
if ! id nawari-deploy >/dev/null 2>&1; then
  useradd --system --user-group --shell /usr/sbin/nologin --no-create-home nawari-deploy
fi
[[ $(id -Gn nawari-deploy) == nawari-deploy && $(id -u nawari-deploy) != 0 ]]
[[ $(getent passwd nawari-deploy | cut -d: -f7) == /usr/sbin/nologin ]]
install -d -o root -g nawari-deploy -m 0750 /etc/nawari-deploy
install -d -o nawari-deploy -g nawari-deploy -m 0700 /var/lib/nawari-deploy
base=/usr/local/lib/nawari-delivery
install -d -o root -g root -m 0755 "$base" "$base/scripts" "$base/scripts/deploy"
install -m 0644 scripts/deploy/{release,dubai,core,production}.py "$base/scripts/deploy/"
install -m 0755 scripts/deploy/launch.sh /usr/local/bin/nawari-release
install -m 0755 scripts/deploy/core_image.sh /usr/local/bin/nawari-core-image
visudo -cf deploy/security/sudoers_nawari_deploy
install -m 0440 deploy/security/sudoers_nawari_deploy /etc/sudoers.d/nawari-deploy
echo 'Controller installed. Supply the site file, TLS CA and reusable service tokens through the protected store.'

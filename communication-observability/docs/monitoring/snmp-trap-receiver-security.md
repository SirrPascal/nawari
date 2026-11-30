# SNMP trap receiver security and release procedure

**Status:** version-controlled configuration complete; production validation pending

**Production:** unchanged

## Configuration boundary

The versioned `snmptrapd.conf` contains only listeners, process settings, the
Zabbix handler, and output formatting. It does not enable SNMPv1/v2c community
authentication and does not contain USM passphrases.

Production Compose mounts four read-only secret files:

- `AVAYA_SBCE_SNMP_AUTH_SECRET_FILE`
- `AVAYA_SBCE_SNMP_PRIV_SECRET_FILE`
- `AVAYA_SMGR_SNMP_AUTH_SECRET_FILE`
- `AVAYA_SMGR_SNMP_PRIV_SECRET_FILE`

Each host-side variable must name a readable file containing one passphrase.
The container receives only `/run/secrets/...` paths. The entrypoint validates
all four files and renders a mode `0600` runtime configuration under `/tmp`.
It loads only that controlled file with `snmptrapd -C`.

`AVAYA_SBCE_ENGINE_ID_131` remains optional until the authoritative engine ID
is verified. Known engine IDs are device identifiers, not credentials.

## Pre-deployment validation

1. Create the four secret files outside the repository and restrict access to
   the deployment operators and the container runtime.
2. Set their absolute paths in the deployment environment.
3. Run merged Compose validation. A missing variable must stop interpolation
   with a message naming the missing `*_SECRET_FILE` variable.
4. Run the entrypoint with `--validate-config` in an isolated container and
   confirm that it verifies the executable trap handler, renders exactly one
   handler directive, and reports success without printing passphrases.
5. Verify valid SNMPv3 `authPriv` traps and rejection of unauthenticated or
   incorrectly authenticated traffic using a temporary spool.
6. Verify source identity, reception time, payload preservation, and Zabbix
   host attribution before operational acceptance.

## Credential rotation required before production acceptance

The pre-remediation workspace contained literal legacy community values and
default/fallback SNMPv3 passphrases in untracked configuration, scripts, or
operational notes. Treat any value that was deployed or shared as exposed.
Before rollout, the authorized administrator must:

1. determine which values are active on devices and receivers;
2. create unique replacement SNMPv3 `authPriv` credentials;
3. update devices and the four runtime secret files through the approved
   change window;
4. revoke legacy/default communities and old USM credentials;
5. verify trap delivery and polling independently; and
6. record rotation evidence without recording credential values.

A token-shaped Zabbix API fallback and a standard Zabbix password fallback
also exist in reconciliation code. If either has ever been active, revoke and
replace it through the same authorized credential-management process. This
repository change does not rotate or deploy any production credential.

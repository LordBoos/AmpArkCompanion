# AMP ARK Companion

A modified AMP template for ARK: Survival Ascended, plus a web application (FastAPI) that runs next to AMP.
The app manages CurseForge mods, Game.ini overrides (stack sizes, crafting, NPC replacements),
update checks and creature stats. The application code is in `app/`; notes on the AMP API are in `docs/amp-api-notes.md`.

The item and creature lists (`app/data/`) come from ark.wiki.gg, license CC BY-SA 4.0; import with `python tools/import_wiki.py` in `app/`.
The lists may contain items that exist only in ARK: Survival Evolved (ASE) and not in ASA.

## 1. Template in AMP (ADS)

1. In ADS open Configuration – Instance Deployment and add `LordBoos/AmpArkCompanion:main` to the template repository list.
2. Click "Fetch latest".
3. Create an instance from the "ARK: Survival Ascended (Companion)" template (Instances – New Instance), set the ports and let the installation finish (SteamCMD, tens of GB).

The template is generated from the official `ark-sa` (`CubeCoders/AMPTemplates`):

```
python template/generate.py --upstream <path to ark-sa> --out . --companion-url https://ark.example.cz --raw-base <raw URL of the repo>
```

`--companion-url` is the address at which the app is reachable from the AMP host (see the reverse proxy section below). After a change, push the generated files; AMP pulls them when it updates templates.

Updating existing instances after a template change:

1. Push the regenerated files, then in ADS click "Fetch latest" (`ADSModule/RefreshRemoteConfigStores`). This only updates the template store in ADS, not the instances.
2. Refresh each instance's configuration from the store (ADS UI: refresh the instance configuration; API `ADSModule/RefreshInstanceConfig {InstanceId}`). It replaces the instance's `configmanifest.json` and the template part of `GenericModule.kvp` (for example `Meta.URL`, update stages) and keeps the values of the settings (verified on throwaway instances: stale field descriptions, `Meta.URL` and the prestart URL in `App.UpdateSources` were replaced by the store version, a text field and a list field kept their values).
3. Instances created from the repository under its old name `LordBoos/amp-ark-companion` cannot be refreshed: ADS stores the origin as `LordBoos-amp-ark-companion-main`, cannot split it into owner, repository and branch, and fails with `No meta configuration manifest data is available for this instance. Origin Name: --main/ark-sa-companion.kvp`. For such an instance either create a new one, or update it by hand as the `amp` user with the instance process stopped: copy `ark-sa-companionconfig.json` from `ADS01/Plugins/ADSModule/DeploymentTemplates/LordBoos-AmpArkCompanion-main/` over the instance's `configmanifest.json`, and change the template keys in the instance's `GenericModule.kvp` (at least the `Companion Prestart Download` URL in `App.UpdateSources`, which still points to the old repository and only works through GitHub's redirect). Then start the instance process again. (Verified on ARK Test for the prestart URL: the edit survives restarts of the instance process.)

Notes on template behavior:

- The "Companion Prestart Download" stage has `SkipOnFailure=false`: a GitHub outage blocks both the update and the instance start. This is intentional (without current scripts the start should not proceed).
- Only the Linux prestart script merges overrides and mod settings into `Game.ini` / `GameUserSettings.ini`. Windows AMP hosts are not merged.
- From the overrides fields the prestart script takes only the lines `ConfigOverrideItemMaxQuantity`, `ConfigOverrideItemCraftingCosts` and `NPCReplacements`; everything else is ignored. It remembers the mod sections it inserted in `companion/.merged-gus` and `companion/.merged-game` of the instance and removes them from the ini on the next start once they are gone from the field. It never takes over sections managed by AMP (`[ServerSettings]`, `[SessionSettings]`, `[/Script/ShooterGame.ShooterGameMode]` ...) from the mod fields.
- Default values of the stat fields (`DefaultValue`) follow ark.wiki.gg (the `STAT_DEFAULTS` table in `app/companion/overrides.py`): tamed creatures have 0.2 / 0.17 per level for health and melee damage, `_Add` 0.14 and `_Affinity` 0.44; everything else (including all `PlayerBaseStatMultipliers`) is 1. Per-level multipliers have a minimum of 0.01 (the game treats 0 as 1.0).
- Mod settings: if you leave the section name empty and the first line of the text is `[Name]`, the app takes the name from it.

## 2. Service user and role in AMP

Background jobs (update checks, automatic restart) run as a service user; interactive actions run as the logged-in user, who therefore needs the same permissions.

1. In AMP create a role (e.g. `ark-companion`) and a user `ark-companion` with that role; store the password in `companion.env`.
2. Role permissions (derived from the calls in `app/companion/amp.py` and `docs/amp-api-notes.md`; look up the exact node names in the role's permission list, or in `Core/GetAPISpec`):

| Need | Call | Permission |
| --- | --- | --- |
| List instances | `ADSModule/GetInstances` | `Instances.<InstanceId>.Manage` (verified: without it the instance is not listed) |
| Access instances through ADS | `ADSModule/ManageInstance`, `ADSModule/Servers/<id>/API/...` | `Instances.<InstanceId>.Manage` (verified) |
| Read and write settings | `Core/GetSettingsSpec`, `Core/SetConfigs` | `<InstanceId>.Settings.Meta.GenericModule.<FieldName>` for each field the app uses: `modslist`, `passivemodslist`, `disabledmodslist`, `mods`, `passivemods`, `modsettingsgus`, `modsettingsgame`, `stacks`, `crafting`, `npc` and the 72 stat fields (`PlayerBaseStatMultipliers[0..11]`, `PerLevelStatsMultiplier_*[0..11]`) (verified) |
| Console (warnings to chat) | `Core/SendConsoleMessage` | `<InstanceId>.Core.AppManagement.SendConsoleInput` |
| Restart | `Core/Restart` | `<InstanceId>.Core.AppManagement.RestartApplication` |
| Recover a hung restart: start after the exit | `Core/Start` | `<InstanceId>.Core.AppManagement.StartApplication` (verified) |
| Recover a hung restart: last resort | `Core/Kill` | `<InstanceId>.Core.AppManagement.StopApplication` (verified) |
| Recover a hung restart: RCON admin password | `Core/GetSettingsSpec` | `<InstanceId>.Settings.GenericModule.App.RemoteAdminPassword` (verified: the value comes back in clear text) |
| Check the right to restart | `Core/CurrentSessionHasPermission` | none (verified) |
| Status and uptime | `Core/GetStatus` | none (verified) |
| Read files | `FileManagerPlugin/ReadFileChunk` | `<InstanceId>.FileManager.FileManager.DownloadFiles` (verified) |

The service user performs the restart, its cancellation and the change of update settings, but the app first checks that the logged-in user has `Core.AppManagement.RestartApplication` on the instance (otherwise 403). If AMP gives no answer, the action is allowed and a warning is written to the log.

### Recovery of a hung restart

AMP's `Core/Restart` sometimes never reaches ASA: AMP's own RCON link is dead, AMP stays in Restarting (or Stopping) and the server keeps running without a save (see `docs/amp-api-notes.md`). The app verifies every restart (running again with a reset uptime within 5 minutes). If it is not confirmed and AMP is still in Restarting / Stopping, or the server still runs with the old uptime, the app recovers it on its own:

1. Connects with its own Source RCON client to the instance's RCON port (the "RCON Port" entry of `Core/GetStatus`) with the admin password from `App.RemoteAdminPassword`, sends `SaveWorld` and waits for the reply (up to 2 minutes), then `DoExit` (ASA saves again and exits).
2. Waits up to 3 minutes for the process to exit. If AMP then starts the server by itself (it does after a hung restart and after an exit it did not ask for), the app only verifies it; if the server is stopped, it calls `Core/Start` and verifies the uptime reset.
3. Only if RCON fails (no password, connection refused, wrong password) or ASA does not exit in time: `Core/Kill` (unsaved progress since the last save may be lost), then `Core/Start`.

A server that ends up stopped or failed (someone stopped it, or it crashed at start) is not treated as a hang: the app only logs a warning. Every step is logged at WARNING level (`journalctl --user -u ark-companion`, never with the password) and the last step is shown under the restart button ("Poslední restart: ...").

The password is read from AMP at the time of the recovery, so there is nothing to configure: grant the role the three nodes above. With "Use random password" enabled AMP keeps the generated password in the same setting (verified: it matches the running server). RCON is reached at the host of `AMP_URL` (ASA listens on all interfaces of the AMP host); set `RCON_HOST` in `companion.env` if the instances run elsewhere, for example on another ADS target.

The role must have access to all ARK instances from this template. The app reports missing permissions as a permission error (no retry).

Verified on AMP 2.8.0.12: instance permissions are stored in the ADS role prefixed with the instance ID (`<InstanceId>.<node>`), so every new ARK instance needs its own set of nodes. A wildcard such as `<InstanceId>.Settings.Meta.GenericModule.*` should work as well (not tested), but it covers every ARK setting, passwords included.

## 3. CurseForge key

Create the key at https://console.curseforge.com (API keys). The app only calls the metadata API (`gameId` 83374); mods are downloaded exclusively by the ASA server itself. The key belongs only in `companion.env`, never in the repo.

## 4. Deploying the app (rootless podman, quadlet)

On the host (VM 103) as user `lordboos`:

```
git clone https://github.com/LordBoos/AmpArkCompanion && cd AmpArkCompanion
podman build -f Containerfile -t localhost/ark-companion:latest .

mkdir -p /mnt/storage/ark-companion/data
cp deploy/companion.env.example /mnt/storage/ark-companion/companion.env
chmod 600 /mnt/storage/ark-companion/companion.env
podman unshare chown 10001:10001 /mnt/storage/ark-companion/data   # data/ only, owned by the user inside the container
$EDITOR /mnt/storage/ark-companion/companion.env      # password, CurseForge key

mkdir -p ~/.config/containers/systemd
cp deploy/ark-companion.container ~/.config/containers/systemd/
loginctl enable-linger lordboos                        # start at boot without a login (once, as root or lordboos)
systemctl --user daemon-reload
systemctl --user start ark-companion
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.0.103:8090/   # 200
```

- `AMP_URL`: inside a rootless container `127.0.0.1` points to the container itself. Use the host IP (`http://192.168.0.103:8080`) or `http://host.containers.internal:8080`.
- Layout: `/mnt/storage/ark-companion/companion.env` (owned by `lordboos`, 600) and `/mnt/storage/ark-companion/data/` (mounted as `/data`, owned by UID 10001 via `podman unshare chown`, once). The env file sits outside the mounted directory, so `lordboos` can still read and edit it. No `:U` or `:Z` in `Volume=` (Debian, no SELinux).
- Logs: `journalctl --user -u ark-companion`.
- `RCON_HOST` (optional): where the app reaches the instances' RCON ports for the recovery of a hung restart (section 2). Defaults to the host of `AMP_URL`.
- Without `AMP_URL`, `AMP_SERVICE_USER`, `AMP_SERVICE_PASSWORD` or `CURSEFORGE_API_KEY` the app exits at startup with an error (listing what is missing).
- The app must run with a single uvicorn worker (locks and sessions are in-process only); do not scale it or add `--workers`.

## 5. Updating the app

```
cd AmpArkCompanion && git pull
podman build -f Containerfile -t localhost/ark-companion:latest .
systemctl --user restart ark-companion
```

The data in `/mnt/storage/ark-companion/data` is kept.

## 6. Reverse proxy

The app listens on HTTP `:8090`. For access from outside (and for the template's `--companion-url`), add a proxy host with HTTPS pointing to `192.168.0.103:8090` in your proxy manager. Login uses AMP accounts, so never expose the app without HTTPS.

The container runs uvicorn with `--proxy-headers --forwarded-allow-ips=*`: the proxy must send `X-Forwarded-Proto: https` (Nginx Proxy Manager does this on its own), and the session cookie then gets the `Secure` flag. With direct HTTP access on `:8090` the cookie has no `Secure` flag.

## 7. Migrating a server from ASA Dedicated Manager

See `docs/migrating-from-asadm.md`: what to collect from the old server, the field mapping, seeding the
original ini files, copying the world and cluster data, verification, and the traps found in a real migration.

## Data license

`app/data/` comes from ark.wiki.gg, CC BY-SA 4.0.

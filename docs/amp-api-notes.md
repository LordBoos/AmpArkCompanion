# Notes on the AMP API (ADS, Advanced edition 2.8.0.12)

Found by discovery against a live ADS (read-only calls only; live instances were not modified). Instance IDs are omitted from this document.
Items marked **UNVERIFIED** could not be verified because no instance of the template and no running Generic instance was available (all existing instances were stopped). They are checked in the E2E task.
Items marked **VERIFIED (E2E)** were confirmed on 2026-12-22 on the "ARK Test" instance created from the template (the instance process was running, ASA was not started).

## General

- `POST {ADS}/API/<Module>/<Method>`, JSON body, header `Accept: text/javascript`. Parameters are body keys; the session goes in the body as `SESSIONID`. ADS 2.8 logs this as deprecated ("pass session ID in the Authorization header as a Bearer token"), but it works.
- Errors arrive with **HTTP 200** and a body `{"Title","Message","StackTrace"}` (`Message` may be `null`). Two values matter:
  - `Title == "Unauthorized Access"`: invalid / expired session (`AmpAuthError`), or a missing permission (`AmpPermissionError`); see "Error classification" below for how to tell them apart.
  - `Title == "Instance Unavailable"` (stopped instance, the proxy has nowhere to call) → `AmpInstanceUnavailable`.
- Full specification: `POST /API/Core/GetAPISpec` (modules `Core`, `ADSModule`, `FileManagerPlugin`, ...; methods list parameter names and types and the required permissions).

## Login / logout

`Core/Login` `{username, password, token: "", rememberMe: false}` →
`{"result": 10, "success": true, "sessionID": "...", "permissions": [...], "userInfo": {...}}`.
Wrong password: `{"result": 0, "success": false, "sessionID": null, ...}` (HTTP 200). `Core/Logout` returns an empty body.

## Proxy to an instance

Calling an instance through ADS: `/API/ADSModule/Servers/<InstanceID>/API/<Module>/<Method>`. Works only for a running instance process (otherwise "Instance Unavailable").

**VERIFIED (E2E): the instance does not accept an ADS session** (even a super admin is `Anonymous` on the instance → `Unauthorized Access … requires the Session.Exists permission`, both in the body and in the Bearer header). An instance session is obtained the way the ADS UI does it:

1. `ADSModule/ManageInstance {InstanceId}` (ADS session) → `{"Status": true, "Result": "<token GUID>"}`. Stopped instance: `{"Status": false, "Reason": "The specified instance is not running"}`; without `Instances.<id>.Manage`: `{"Status": false, "Reason": "You do not have permission to manage this instance"}`.
2. `ADSModule/Servers/<id>/API/Core/Login {username, password: "", token: "<token>", rememberMe: false}` (ADS session in the body) → `{"success": true, "sessionID": ...}`.
3. Further proxy calls use this `sessionID`. The instance session does not survive a restart of the instance process (Session.Exists again).

## Listing instances and recognizing the template

`ADSModule/GetInstances` → list of targets `[{"AvailableInstances": [ {...}, ... ]}]`. An instance item has, among others: `InstanceID`, `InstanceName`, `FriendlyName`, `Module` (`ADS` / `GenericModule`), `Running` (the instance process is running), `AppState` (application state; `0` stopped, `-1` unknown, `10` starting, `20` Ready), `DeploymentArgs` (dictionary).

**Recognizing the `ark-sa-companion` template** (`DeploymentArgs` contains a copy of `Meta.*` from the template kvp):

1. Primarily `DeploymentArgs["GenericModule.Meta.AppConfigId"] == d17783b1-085c-4053-91c7-8599005ea3b5` (our fixed GUID from the generator). Verified on existing instances that the key exists and carries the `Meta.AppConfigId` kvp (e.g. Palworld has its own GUID).
2. Fallback: `DeploymentArgs["GenericModule.Meta.ConfigManifest"] == "ark-sa-companionconfig.json"` (unique file name with the template prefix).
3. Further fallback (not used in code): `GenericModule.Meta.DisplayName`.

**VERIFIED (E2E):** an instance created from our template has both keys in `DeploymentArgs` (`AppConfigId` and `ConfigManifest`). The client returns the instance when 1 or 2 holds.

`Running` alone does not say whether the game is running, hence `Instance.running = Running and AppState in {10, 20}`.

Related ADS methods (read-only): `ADSModule/GetInstanceLiveSettings {instanceId}` (kvp settings `GenericModule.App.*`, `.Meta.*`, `.Console.*`, ... works for a stopped instance too, but does **not** contain the config manifest field values), `ADSModule/GetSupportedApplications` (template catalog including the stock `ARK: Survival Ascended`).

## Settings (config manifest fields)

`Core/GetSettingsSpec` (through the instance proxy) returns `{category: [item, ...]}`; an item is `{"Name","Category","Node","CurrentValue","ValType","EnumValues","InputType",...}`. On ADS itself (verified) nodes look like `EmailSenderPlugin.SMTP.Host` and so on.

**VERIFIED (E2E):** manifest field nodes look like `Meta.GenericModule.<FieldName>`, square brackets included (`Meta.GenericModule.PlayerBaseStatMultipliers[0]`). The spec returns only the fields for which the user has the `Settings.Meta.GenericModule.<FieldName>` permission. The client therefore does **not guess the node from a fixed prefix**: it maps the last part of `Node` (case-insensitive) from `GetSettingsSpec` to `FieldName` and uses the real `Node` from the spec for writes. A field missing from the spec raises `AmpError` (nothing is written).

- Read: the `CurrentValue` from the spec; a list field is joined with `\n` lines. **VERIFIED (E2E):** a list field (`InputType: list`, `ValType: List<string>`) returns `CurrentValue` as a JSON array.
- Write: `Core/SetConfigs {"data": {"<Node>": "<value>", ...}}` → `true`. Restart requirements: `RequiresRestart` in the spec. Field without permission: a bare `false`.
- **VERIFIED (E2E): list fields are written as a string containing a JSON array** (`"[\"a=1\",\"b=2\"]"`); a string with `\n` is rejected by AMP (`Json Reader: Unexpected character …`). The same applies to `List<String>` ADS settings (`ADSModule.ADS.ConfigurationRepositories`). A listfile `./companion/x.txt` is created in `{{$FullInstanceDir}}companion/`.
- The checkboxes `mods` and `passivemods` have `EnumValues` with the keys `"True"` / `"False"` in the template, so the app writes exactly `"True"` / `"False"`. **VERIFIED (E2E):** `SetConfigs` accepts this form; the checkbox `CurrentValue` is then the **mapped value** (`"-mods={{modslist}} "` for True, `""` for False), not the key. Substitution into the command line is verified by an ASA start.

## Reading a file

`FileManagerPlugin/ReadFileChunk {Filename, Offset, ChunkSize}` → `ActionResult<String>`. **VERIFIED (E2E):** `Result` is **base64 of the raw bytes**, `Offset`/`ChunkSize` are in bytes, past the end of the file `{"Status": true, "Result": ""}`, a nonexistent file `{"Status": false, "Result": null, "Reason": "File not found."}`. Root = `FileManager.BasePath` = `./ark-sa/2430930/` (App.BaseDirectory), i.e. `ShooterGame/Saved/Config/WindowsServer/Game.ini`; files outside it (`companion/`, `AMPConfig.conf`) are not reachable through the FileManager. Permission `FileManager.FileManager.DownloadFiles`. Verified alternative source: the root `FileManagerPlugin/GetDirectoryListing {Dir}` on ADS lists the virtual folders of every instance (`<InstanceName>/...`), stopped instances included; it can be used as a fallback for reading files of a stopped instance. Other methods: `GetFileChunk {Filename, Position, Length}`, `GetDirectoryListing` (items `{Filename, IsDirectory, SizeBytes, Modified, ...}`).

## Console, restart, status

- `Core/SendConsoleMessage {message}` → empty body (permission `Core.AppManagement.SendConsoleInput`). For ARK it goes through RCON (`AdminMethod=SourceRCON`).
- `Core/CurrentSessionHasPermission {PermissionNode}` → `Boolean` (per the community `GetAPISpec` dump, the ampapi-spec project). Called through the instance proxy with the logged-in user's session; AMP evaluates wildcards and negative permissions. The app uses it to check `Core.AppManagement.RestartApplication` before a restart, a restart cancellation and a policy change (which then run under the service account). `false` or `Unauthorized Access` → 403; expired session → 401; any other error, a stopped instance or a non-bool response → the action is allowed and a warning is logged. **VERIFIED (E2E):** with an instance session it returns a bare `true` / `false` (service account with `<id>.Core.AppManagement.RestartApplication` → `true`, `StopApplication` → `false`); requires no permission.
- `Core/Restart` → `ActionResult` (permission `Core.AppManagement.RestartApplication`). **VERIFIED (E2E, ASA running):** through the ADS proxy it answers at once with `{"Status": true, ...}`; it does not block like `Core/Start`. `Status: true` only means AMP accepted the request: AMP then sends the exit command (`DoExit`) over RCON, the instance goes to State 30 (Restarting), 10 (Starting) and 20 (Ready). If AMP's RCON connection is silently dead, AMP logs `RCON is not connected`, ASA never gets `DoExit` and the instance stays in State 30 indefinitely (the same for `Core/Stop` in State 40); `Core/Kill` recovers it (no world save). Seen in 5 of 9 server runs (4 on a small test instance, 1 on a large modded one); no reliable predictor found (it also happened after AMP had logged `Source RCON failed to login` and reconnected), cause not confirmed.
- **Proxy timeout (VERIFIED for `Core/Start`):** a call through the ADS proxy that starts the application blocks about 30 s and then returns `{"Title": "Instance Unavailable", ...}` (ADS hits its own 30 s HTTP timeout) although the start really happens. The client calls Restart with a 30 s connect / 45 s read timeout and treats `Instance Unavailable` and a read timeout of the Restart POST itself as "restart requested, outcome unknown" (`restart()` returns `False`). Either way the update countdown then polls `Core/GetStatus` for up to 5 min until the server runs with a reset `Uptime` (start time after the request) and never issues a second restart; if AMP is still in State 30/40 (or the server still runs with the old uptime) it recovers via its own RCON (README section 2).
- **Hang recovery facts (VERIFIED E2E on AMP 2.8.0.12):**
  - `Core/GetStatus` → `Ports` lists the instance ports by the template's names (`{"Name": "RCON Port", "Port": 27312, ...}`), no permission needed.
  - `GenericModule.App.RemoteAdminPassword` is returned by `Core/GetSettingsSpec` in **clear text** to a role holding `<id>.Settings.GenericModule.App.RemoteAdminPassword` (without it the item is missing). With `App.UseRandomAdminPassword=True` AMP keeps the generated password in this setting: its hash matched the `?ServerAdminPassword=` of the running process.
  - `Core/Start` needs `Core.AppManagement.StartApplication`; `Core/Kill` (and `Core/Stop`) need `Core.AppManagement.StopApplication` (`GetAPISpec`).
  - ASA exits after RCON `DoExit` within ~25 s after saving (`World Save Complete`, `Closing by request`). What AMP does next depends on its state: in State 30 (hung restart) it continues the restart itself (State 10, uptime reset); in State 20 it logs `The application stopped unexpectedly. Exit code 0` and starts the server again by itself. After an OOM kill (exit code 137) it stays in State 100 without a retry. After `Core/Kill` it shows State 0 and does not start the server.
  - The hang was reproduced by dropping AMP's loopback packets to the RCON port (`nft ... ip daddr 127.0.0.1 tcp dport <rcon> drop`): AMP logs `failed to read packet length`, then `RCON is not connected` every 5 s for ~45 s, and then stays in State 30 for good. With a TCP reset instead of a drop (connection refused) AMP does not hang: after 60 s it logs `The stop command could not be delivered (RCON did not become available within 60 seconds). Terminating...` and kills the process (no save).
  - A rootless podman container on the AMP host reaches the RCON port at the host's LAN IP (ASA binds all interfaces).
- `Core/SendConsoleMessage` is sent to ASA as ASCII: non-ASCII characters arrive as `?` (VERIFIED: ASA log shows `?` for Czech diacritics and the en dash). Raw UTF-8 sent by another RCON client is garbled too, so the app folds `ServerChat` text to ASCII.
- `Core/GetStatus` (verified on ADS): `{"State": <number>, "Uptime": "d:hh:mm:ss", "Metrics": {...}, "Ports": [...]}`. `State` is numeric (`0` Stopped, `10` Starting, `20` Ready, ...). Start time = now minus `Uptime`. **VERIFIED (E2E):** application stopped (instance process running) → `{"State": 0, "Uptime": "0:00:00:00", "Metrics", "Ports"}`; for a non-running state the client returns `started_at=None`.

Set, restart, console and start/stop were exercised against a test instance (VERIFIED where marked above); update was not called against live instances, its shape comes from `GetAPISpec` and it is covered only by respx mocks.

## Error classification and re-login

- `Unauthorized Access` with a message containing `Session.Exists` (or HTTP 401) = expired / invalid session → `AmpAuthError`. The caller logs in again **at most once** and repeats the call.
- Other `Unauthorized Access` (a specific permission is missing) or HTTP 403 → `AmpPermissionError`; logging in again does not help, must not be retried.
- `Instance Unavailable` → `AmpInstanceUnavailable`: `get_status` maps it to `InstanceStatus(False, None)`, `read_file` propagates it (a stopped instance is not "file does not exist"). `read_file` returns `None` only on `Status: false` for the first chunk (**VERIFIED (E2E):** missing file = `Status: false`, `Reason: "File not found."`).
- A 200 response without valid JSON → `AmpError`.
- Instance session: after `Session.Exists` from an instance the client renews the instance session once (ManageInstance + Login) and repeats the call; only then `AmpAuthError`.
- A manifest field is looked up by the last part of `Node`; on a collision the `Meta.GenericModule.*` / `GenericModule.*` node wins, otherwise `AmpError`.

## Templates, instances and permissions in ADS (VERIFIED E2E)

- The template repository must have a `manifest.json` in its root (`{"id": "<own GUID>", "repotype": "AppTemplates", ...}`), otherwise ADS clones it but does not add the templates to the catalog. Repositories: `Core/SetConfig {"node": "ADSModule.ADS.ConfigurationRepositories", "value": "<JSON array>"}`, fetch with `ADSModule/RefreshRemoteConfigStores {force: true}`, then `ADSModule/RefreshAppCache`.
- `ADSModule/CreateInstance`: the default `ADSModule.Defaults.DefaultPostCreate` is 4 (Update and Start Always); `PostCreate: 0` = Do Nothing (`AMP.AppStartupMode=DoNothing`). `FriendlyName` is not applied, set it via `UpdateInstanceInfo`. `AutoConfigure` assigns ports whose numbers coincide with ports of stopped instances of a different protocol, so check them; change with `ADSModule/SetInstanceNetworkInfo`.
- `ADSModule/RefreshInstanceConfig {InstanceId}` rebuilds the instance configuration from the ADS template store (`configmanifest.json`, template keys in `GenericModule.kvp`) and keeps setting values. ADS resolves the store from the instance's origin `<owner>-<repo>-<branch>`; changing `Meta.OriginalSource` in the instance kvp has no effect (ADS even rewrote it to `--main` on the next reconfigure), so it most likely uses `DeploymentArgs["GenericModule.Meta.OriginalSource"]` from its registry `/home/amp/.ampdata/instances.json` (inferred, not proven). A repository name containing dashes (`LordBoos-amp-ark-companion-main`) resolves to `--main` and the call fails with `No meta configuration manifest data is available for this instance. Origin Name: --main/<kvp>`; with `LordBoos-AmpArkCompanion-main` it works (ADS log "Refreshing instance config for <name> with source LordBoos-AmpArkCompanion-main"; manifest, `Meta.URL` and `App.UpdateSources` refreshed, setting values kept).
- Right after `UpdateInstanceInfo` ADS runs the instance once with `-configonly` and briefly reports it as running; a `StartInstance` in that window answers "already running" and does nothing. Call `StartInstance` again once the reconfigure task has finished.
- Container memory limit: `ADSModule/UpdateInstanceInfo` with `ContainerMemory` (MB), `ContainerSwap` and `MemoryPolicy: 200` (Restrict, `--memory`); 100 = Reserve, 0 = no policy (the limit is not passed to podman).
- Roles: access to an instance = ADS node `Instances.<InstanceId>.Manage`; permissions inside the instance are written in the ADS role prefixed with the instance ID `<InstanceId>.<node>` (e.g. `<id>.Core.AppManagement.RestartApplication`, `<id>.Settings.Meta.GenericModule.modslist`). `Core/SetAMPRolePermission {RoleId, PermissionNode, Enabled: true}`.
- `ADSModule/UpdateInstanceInfo` also takes `CustomMountBindings` (`{"<host path>": "<container path>"}`, stored as `CustomMountBinds` in the ADS instance registry and listed by `GetInstances`); podman adds it as an extra bind mount when the instance process starts (VERIFIED E2E: a directory of another instance mounted under `/AMP/...` was visible in the container).
- `ADSModule/CreateInstance` with `AutoConfigure: false` keeps `PortNumber` but leaves the instance without ADS login (`Login.UseAuthServer=False`); `ManageInstance` still returns a token, the instance login with it fails (`success: false`). With `AutoConfigure: true` ADS picks the web port itself and may reuse ports of stopped or deleted instances. `ampinstmgr --RebindInstance` refuses to change the web port while ADS runs.

## Backups and schedules (VERIFIED E2E)

- `LocalFileBackupPlugin/TakeBackup {Title, Description, Sticky, Local, S3}` → `RunningTask`; `GetBackups` lists `{Id, Name, TotalSizeBytes, CompressedSizeBytes, StoredLocally, StoredRemotely, ...}`; `UploadToS3 {BackupId}`, `DeleteLocalBackup {BackupId}`. Progress and failures appear in `Core/GetTasks` (failed tasks stay listed with `State: 3` and the reason in `StateMessage`).
- Backup origin is `App.BaseDirectory` (`ark-sa/2430930/`), minus `backupExclusionsAuto.conf`; the instance root (kvp files, `companion/`) is not included, and a directory bind-mounted into the origin is skipped.
- S3 settings are `LocalFileBackupPlugin.Cloud.*` (`ReplaceS3Policy` accepts the kvp name, e.g. `KeepDeleting`, and reads back as its index). The keys are `Password` fields: stored encrypted per instance, and `GetSettingsSpec` does not return the plain value. A missing bucket fails the upload with "The S3 bucket '<name>' does not exist"; AMP does not create it.
- Scheduler: `Core/GetScheduleData` (`AvailableMethods` with parameter descriptions, `PopulatedTriggers`), `Core/EditIntervalTrigger {Id, months, days, hours, minutes, daysOfMonth, description}`, `Core/EditTask {TriggerID, TaskID, ParameterMapping}`, `Core/SetTriggerEnabled {Id, Enabled}`. The stored result is `scheduleTimes.json` in the instance directory. For this template `TakeBackup` carries the notice that live backups are unsupported: with `BackupWhileRunning=false` AMP stops the application for the backup.


# Migrating a server from ASA Dedicated Manager

How to move an existing ARK: Survival Ascended server managed by ASA Dedicated Manager (ASADM, Windows)
into an AMP instance created from the "ARK: Survival Ascended (Companion)" template on a Linux AMP host,
without losing settings, the world, players, tribes or cluster data. Done on AMP 2.8.0.12 with two real
servers of one cluster (about 330 settings each, 30 and 27 mods). Verified for both: every setting and the command
line by a key-by-key diff, the copied files by hash, and one full boot (world, profiles and tribes loaded, world
saved, RCON with the original admin password). Not verified: players joining, cluster transfers. The traps below
were all hit in practice.

## 0. What you need from the old server

Read only; do not start, stop or modify the old server while you collect this.

- `ShooterGame/Saved/Config/WindowsServer/GameUserSettings.ini` and `Game.ini` (Engine.ini is game-generated; you do not need it).
- `ShooterGame/Saved/SavedArks/<Map>/` (world `.ark`, `.arkprofile`, `.arktribe` and their backups).
- `ShooterGame/Saved/SaveGames/` (mod save data).
- The cluster directory (ASADM's `-ClusterDirOverride=...`), usually `<cluster dir>/clusters/<clusterid>/`.
- The command line that really ran. Take it from the start of the newest `ShooterGame/Saved/Logs/ShooterGame.log`
  (`Commandline: ...`), not from the ASADM profile: it is what ASA actually got, with the active mod order,
  `-clusterid`, `-NoBattlEye`, `-ForceRespawnDinos` and so on.
- The ASADM-only features you use (backups, restart schedule and warning times, auto-update). AMP has its own
  counterparts; they are not converted (see section 6).

Copy everything to a staging directory and compare hashes before you work with it. Stop the old server first
(or copy right after a world save) so the `.ark` file is consistent.

## 1. Create the instance

1. Create an instance from the template on a data disk (not the root disk); world plus ASA is about 20 GB.
   Keep `AutoConfigure` on (trap 12).
2. Pick ports that do not collide with other instances (game, RCON, and the AMP web/SFTP ports of the instance).
   `AutoConfigure` happily hands out ports that a stopped or just deleted instance used, so check them and change
   game, RCON and SFTP ports with `ADSModule/SetInstanceNetworkInfo`. The AMP web port can only be changed with
   `ampinstmgr --RebindInstance` while ADS is stopped, so if it collides, delete the fresh instance and create it again.
   If players connect by IP and port, either reuse the old game port or change the router forwarding at cutover.
3. Set the container memory limit (MemoryPolicy Restrict) with headroom. ASA under Wine needs noticeably more than
   on Windows: a modded map that used about 17.5 GB on Windows was OOM-killed at a 20 GiB container limit while
   still loading the world; with a higher limit it reported 20.5 GB at "completed startup" and settled at about
   19 GB with no players. A second server of the same size peaked at 21.0 GB (AMP metric) under a 24 GiB limit.
   Leave several GB above that for players and saves, and make sure the host has it: two such servers need about
   40 GB on their own. `ADSModule/UpdateInstanceInfo` has no optional parameters; always send the full current set
   (read it from `GetInstances`) and read `memory.max` of the container back, the limit has been found reset.
4. Let the installation finish (SteamCMD, about 15 GB). Do **not** start ASA yet (see trap 4).

## 2. Field mapping

The template's config manifest maps each field to an ini key through `ParamFieldName` (`Section.Key`) and
`ConfigTarget` (`GameUserSettings` / `Game`). Map every key of the old ini files to the field whose
`ParamFieldName` matches (compare case-insensitively), then write all values with `Core/SetConfigs` and read
them back with `Core/GetSettingsSpec` (`CurrentValue`).

| Old server | AMP field / setting |
| --- | --- |
| GUS `[ServerSettings]`, `[SessionSettings] SessionName`, `[MessageOfTheDay]` keys | the field with the matching `ParamFieldName` (copy values verbatim, do not reformat numbers) |
| Game.ini `[/Script/ShooterGame.ShooterGameMode]` keys, including the stat multipliers | the field with the matching `ParamFieldName` |
| Map (first part of the command line) | `Map` |
| `-mods=...` | `mods=True` and `modslist` (keep the order) |
| passive mods | `passivemods`, `passivemodslist` |
| `-NoBattlEye` | `BattlEye` |
| `-ForceRespawnDinos`, `-ForceAllowCaveFlyers`, `-ServerPlatform=...`, `-WinLiveMaxPlayers=...` | the field of the same name |
| `-clusterid=...` / `-ClusterDirOverride=...` | `EnableCluster=True`, `clusterID`, `ClusterDirOverride=Z:\AMP\ark-sa\2430930\ShooterGame\Saved\Cluster` (inside the backup origin, section 7) |
| `-NoGameAnalytics` (absent) | `NoGameAnalytics=False` (the template default differs) |
| `ConfigOverrideItemMaxQuantity` lines | `stacks` (companion app, one line per item) |
| `ConfigOverrideItemCraftingCosts` lines | `crafting` |
| `NPCReplacements` lines | `npc` |
| mod and map sections in GUS (e.g. `[SomeMod]`) | `modsettingsgus` (sections verbatim, in file order) |
| mod sections in Game.ini | `modsettingsgame` |
| `ServerPassword`, `SpectatorPassword` | their fields |
| `ServerAdminPassword` | `App.RemoteAdminPassword` in the instance kvp with `App.UseRandomAdminPassword=False` (the template has no field; AMP puts it on the command line and uses it for RCON) |
| keys with no template field | keep them by seeding the original ini files (section 3) |

Notes:

- The upstream template has two fields with the same `FieldName` for about 22 multipliers (one written to GUS,
  one `IncludeInCommandLine`, e.g. `TamingSpeedMultiplier`). AMP stores one value and emits it in both places.
- For fields whose `ConfigTarget` ends in `Quoted`, AMP adds the quotes itself. Strip the quotes from the old
  value (`BanListURL="http://..."` → `http://...`), otherwise the ini gets `""http://...""`.
- The template adds `?listen`, `-culture=en` and `-servergamelog` to the command line. That is expected.
- Passwords: `GetSettingsSpec` does not return their values; verify them by comparing hashes of the generated ini
  and the command line with the old ones. Never print them.

## 3. Seeding the original ini files

AMP merges its fields into an existing ini and leaves unknown keys alone, so copying the original
`GameUserSettings.ini` and `Game.ini` into `ShooterGame/Saved/Config/WindowsServer/` before the first start keeps
the keys the template has no field for (for example `ClampItemStats`, `TribeMergeAllowed`,
`MaxPlatformSaddleStructureLimit`). Before seeding, **rewrite section names and keys to the template's spelling**
(trap 1), and handle the UTF-8 BOM at the start of the file when you edit it.

## 4. Copying the data

Copy into the instance (as the AMP user; directories 755, files 644):

- `SavedArks/<Map>/` → `<instance>/ark-sa/2430930/ShooterGame/Saved/SavedArks/<Map>/`
- `SaveGames/` → `<instance>/ark-sa/2430930/ShooterGame/Saved/SaveGames/`
- the cluster's `clusters/` → `<instance>/ark-sa/2430930/ShooterGame/Saved/Cluster/clusters/` (inside the container
  this is `Z:\AMP\ark-sa\2430930\ShooterGame\Saved\Cluster`: the container mounts the instance at `/AMP` and Wine
  maps `Z:` to `/`). A cluster directory at the instance root (`<instance>/cluster`) works too, but is not backed up.

If anything already exists there (trap 4), move it away first. Compare hashes after the copy.

### A second server in the same cluster

Each AMP container sees only its own instance directory, so the same `ClusterDirOverride` in two instances points at
two different, unconnected cluster directories. Keep the cluster data in one instance and mount it into the other:

1. Put the cluster directory of the first instance under the game directory, e.g.
   `<instance1>/ark-sa/2430930/ShooterGame/Saved/Cluster` (`ClusterDirOverride=Z:\AMP\ark-sa\2430930\ShooterGame\Saved\Cluster`).
   That is inside the AMP backup origin, so the cluster is part of that instance's backups (section 7).
2. On the second instance set `CustomMountBindings` in `ADSModule/UpdateInstanceInfo` to
   `{"<instance1 host path>/ark-sa/2430930/ShooterGame/Saved/Cluster": "/AMP/ark-sa/2430930/ShooterGame/Saved/Cluster"}`
   and use the same `ClusterDirOverride` and `clusterID`. Restart its instance process and check from inside the
   container (`podman exec AMP_<name> ls ...`) that the files are there. Podman creates the mount point directories
   owned by a sub-UID; give them back to the AMP user (`chown amp:amp`) before the installation writes there.
3. The second instance's AMP backup does not descend into the mounted directory, so the cluster is backed up once,
   with the instance that owns it. Not tested: whether restoring the second instance with `DeleteExistingData`
   touches the mounted directory (the mount is read-write), so stop and check before such a restore.
   The second instance also cannot start while the first instance's cluster directory is missing or moved.

Copy cluster files from the old server only if they are newer than what is already there.

## 5. Verifying

Stop the instance process before comparing; AMP writes the ini files on start. Then diff the generated ini files
and the command line (from the new `ShooterGame.log`) against the originals key by key, case-insensitively,
with passwords compared by hash. Expected differences: ports, the cluster path, template defaults for keys the old
files did not have, and float formatting written by ASA itself (`0.8` → `0.800000012`). ASA also rewrites the
client sections of GUS (`[ScalabilityGroups]`, `[/Script/Engine.GameUserSettings]` ...) on shutdown; ignore them.

Then do one full boot with a test session name, watch memory, check that the world, players and tribes are
there, and restore the session name.

## 6. Traps

1. **AMP's ini merge is case-sensitive.** ASADM (and ASA) write some names in other cases than the template, e.g.
   `[/script/shootergame.shootergamemode]`, `serverPVE`, `globalVoiceChat`, `AllowCaveBuildingPvE`,
   `noTributeDownloads`. AMP does not recognize them and appends its own key, so the ini ends up with duplicate
   keys and the game may read the old value. Normalize the seeded files to the template's spelling.
2. **ASA rewrites some keys on shutdown**, e.g. `UseCharacterTracker` → `usecharactertracker`. Combined with
   trap 1 the template key was appended again on every start; the template now uses ASA's spelling (verified:
   no new line after a full start/stop cycle). An ini written before that fix keeps the extra
   `usecharactertracker` lines; with the instance stopped, remove all but one.
3. **Quoted targets** double the quotes if you copy quoted values (section 2).
4. **A "short" test start saves a fresh world.** `Core/Start` through the ADS proxy blocks about 30 s, and ASA
   gets far enough in about 90 s to create and save a new `<Map>.ark` and mod SaveGames; the stop then saves
   them. Copy the world before the first start, or move the generated files away before copying.
5. **ASA rewrites the world when it loads it** (`<Map>.ark` and `<Map>_AntiCorruptionBackup.bak`). If a boot fails,
   restore both from staging before the next attempt.
6. **Memory under Wine** is well above the Windows figure (section 1). The container limit kills the whole
   server (`CONSTRAINT_MEMCG` in the kernel log), so do the first boot with a watchdog on the host's free memory.
7. **Non-ASCII chat.** AMP sends RCON commands as ASCII (anything else becomes `?`) and ASA garbles raw UTF-8,
   so diacritics in `ServerChat` do not survive (verified; other text sent over RCON most likely behaves the
   same). The companion app folds its restart warnings to ASCII.
8. **Restart and stop can hang.** If AMP's RCON connection is silently dead, `Core/Restart` / `Core/Stop` send
   `DoExit` nowhere: AMP logs `RCON is not connected` and stays in Restarting / Stopping, and earlier
   `ServerChat` warnings were never delivered either. It happened in about half of the runs, on both a small and
   the migrated server, with no reliable predictor found (cause not confirmed, AMP's RCON plugin is closed
   source). Recover with `Core/Kill` (no world save) or by sending `DoExit` over your own RCON client (saves).
   The companion app verifies every restart by the uptime reset and, when AMP hangs, recovers it itself with
   `SaveWorld` + `DoExit` over its own RCON client (`Core/Kill` only as the last resort), see README section 2.
9. **The companion's service account** sees only instances its role covers: add `Instances.<id>.Manage` and the
   per-instance nodes (README, section 2) for the new instance, otherwise update checks and automatic restarts skip it.
10. **ASADM features with no automatic counterpart:** backups (AMP schedule and backup plugin, section 7),
    restart warning times (companion policy `warn_minutes`), scheduled restarts and auto-update (AMP schedule).
    Set them up by hand.
11. **`NPCReplacements` with double parentheses** (`((FromClassName=..., ToClassName=...))`, as ASADM writes it) is
    kept verbatim; the companion shows it as unparsed. Check in game that the replacement works, or rewrite it to the
    usual single-parenthesis form.
12. **`CreateInstance` with `AutoConfigure: false`** leaves the instance unlinked from ADS logins
    (`Login.UseAuthServer=False`, empty `Login.AuthServerURL`): `ManageInstance` returns a token, but the login
    into the instance fails, so neither the ADS UI nor the companion can manage it. Delete it and create it again
    with `AutoConfigure: true`; `PortNumber` is then chosen by ADS.
13. **S3 keys cannot be copied between instances.** AMP encrypts them in the instance's
    `LocalFileBackupPlugin.kvp` with a per-instance key (`Security.EncIV` in `AMPConfig.conf`); a copied value
    decrypts to garbage. Enter the plain keys through the UI or `Core/SetConfigs`.

## 7. Backups to S3

What an AMP backup of this template contains (measured): the backup origin is the game directory
`ark-sa/2430930/`. The automatic exclusions (`backupExclusionsAuto.conf`, built from the Steam manifests) leave out
the game files, and the Wine prefix, SteamCMD and the AMP files are outside the origin. What remains is
`ShooterGame/Saved` (world, profiles, tribes, SaveGames, ini files, logs, a cluster directory placed there) and the
downloaded mods (`ShooterGame/Binaries/Win64/ShooterGame/Mods`). For a 140 MB world that was 3.4–3.6 GB
uncompressed and about 0.6 GB as zip; about 90 % of it are ASA's own timestamped world copies
(`<Map>_<date>.ark`, `*.arkrbf`). ASA keeps a fixed number of them (20 `.ark` and 4 `.arkrbf` in both migrated
instances after several boots), so the size stays about the same; at that size no extra exclusions are needed.
Excluding the copies would cut the backup to a fraction but loses them as rollback points. Not in the backup: the AMP settings of the
instance (`GenericModule.kvp` with all field values, the kvp files of the plugins) and anything else at the
instance root, such as `companion/` or a cluster directory left at `/AMP/cluster`.

Setting it up:

1. `LocalFileBackupPlugin.Cloud.*`: `UseS3Storage`, service URL, bucket, keys (trap 13), retention
   (`S3MaxBackupCount`, `ReplaceS3Policy`). The bucket must exist; AMP does not create it. Some S3 gateways refuse
   bucket names with capitals in `CreateBucket` although they serve existing ones (rclone's `serve s3`); create
   such a bucket as a directory in the gateway's backend.
2. The template ships a disabled "Hourly Backup" trigger. Edit it with `Core/EditIntervalTrigger` (time),
   `Core/EditTask` (`TakeBackup` with `Local`, `S3`, `Sticky`, `DirtyOnly`, `BackupWhileRunning`,
   `RestartEvenIfNotRunning`) and enable it with `Core/SetTriggerEnabled`. Schedules run inside the instance
   process: the instance (not ASA) must be running for them to fire.
3. Take one backup by hand (`LocalFileBackupPlugin/TakeBackup` with `S3: true`) and check it in the bucket.

ASA has no live-backup support in AMP: with `BackupWhileRunning=false` AMP stops the server, backs it up and starts
it again, which goes through the same RCON stop that can hang (trap 8). A stopped server is backed up without a
stop. With `RestartEvenIfNotRunning=false` the backup never starts a stopped server.

Restoring: on the same instance, stop ASA and use `RestoreBackup` (a backup kept only in S3 is fetched with
`DownloadFromS3` first); this brings back the world, profiles, tribes, SaveGames, ini files and mods. The game files
and the Wine prefix come from an update (`Core/UpdateApplication`: SteamCMD download and "Initialise Wine"). On a new
instance the AMP settings must be set again first (section 2), because AMP writes its field values over the
restored ini files when the server starts.


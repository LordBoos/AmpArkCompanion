# Migrating a server from ASA Dedicated Manager

How to move an existing ARK: Survival Ascended server managed by ASA Dedicated Manager (ASADM, Windows)
into an AMP instance created from the "ARK: Survival Ascended (Companion)" template on a Linux AMP host,
without losing settings, the world, players, tribes or cluster data. Done once on AMP 2.8.0.12 with a real
server (about 330 settings, 30 mods, a cluster). Verified: every setting and the command line by a key-by-key
diff, the copied files by hash, and one full boot (world, profiles and tribes loaded, world saved, RCON with the
original admin password). Not verified: players joining, cluster transfers. The traps below were all hit in practice.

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
2. Pick ports that do not collide with other instances (game, RCON, and the AMP web/SFTP ports of the instance).
   If players connect by IP and port, either reuse the old game port or change the router forwarding at cutover.
3. Set the container memory limit (MemoryPolicy Restrict) with headroom. ASA under Wine needs noticeably more than
   on Windows: a modded map that used about 17.5 GB on Windows was OOM-killed at a 20 GiB container limit while
   still loading the world; with a higher limit it reported 20.5 GB at "completed startup" and settled at about
   19 GB with no players. Leave several GB above that for players and saves, and make sure the host has it.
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
| `-clusterid=...` / `-ClusterDirOverride=...` | `EnableCluster=True`, `clusterID`, `ClusterDirOverride=Z:\AMP\cluster` |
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
- the cluster's `clusters/` → `<instance>/cluster/clusters/` (inside the container this is `Z:\AMP\cluster`:
  the container mounts the instance at `/AMP` and Wine maps `Z:` to `/`)

If anything already exists there (trap 4), move it away first. Compare hashes after the copy.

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
10. **ASADM features with no automatic counterpart:** backups (use AMP schedules and the backup plugin),
    restart warning times (companion policy `warn_minutes`), scheduled restarts and auto-update (AMP schedule).
    Set them up by hand.
11. **`NPCReplacements` with double parentheses** (`((FromClassName=..., ToClassName=...))`, as ASADM writes it) is
    kept verbatim; the companion shows it as unparsed. Check in game that the replacement works, or rewrite it to the
    usual single-parenthesis form.

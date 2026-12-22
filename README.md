# AMP ARK Companion

Upravená AMP šablona pro ARK: Survival Ascended a webová aplikace (FastAPI) vedle AMP.
Aplikace spravuje módy z CurseForge, Game.ini overrides (stacky, crafting, náhrady NPC),
kontrolu aktualizací a statistiky tvorů. Kód aplikace je v `app/`, poznámky k AMP API v `docs/amp-api-notes.md`.

Seznamy itemů a tvorů (`app/data/`) pocházejí z ark.wiki.gg, licence CC BY-SA 4.0; import: `python tools/import_wiki.py` v `app/`.
Seznamy mohou obsahovat položky jen z ARK: Survival Evolved (ASE), které v ASA neexistují.

## 1. Šablona v AMP (ADS)

1. V ADS otevři Configuration – Instance Deployment a v seznamu repozitářů šablon přidej `LordBoos/amp-ark-companion:main`.
2. Klikni na "Fetch latest".
3. Založ instanci ze šablony "ARK: Survival Ascended (Companion)" (Instances – New Instance), nastav porty a nech proběhnout instalaci (SteamCMD, desítky GB).

Šablona se generuje z oficiální `ark-sa` (`CubeCoders/AMPTemplates`):

```
python template/generate.py --upstream <cesta k ark-sa> --out . --companion-url https://ark.example.cz --raw-base <raw URL repa>
```

`--companion-url` je adresa, na které je aplikace dostupná z AMP hostitele (viz reverzní proxy níže). Po změně vygenerované soubory pushni, AMP je stáhne při aktualizaci šablon.

Poznámky ke chování šablony:

- Stage "Companion Prestart Download" má `SkipOnFailure=false`: výpadek GitHubu zablokuje aktualizaci i start instance. Je to záměr (bez aktuálních skriptů by se start neměl provést).
- Overrides a nastavení módů slučuje do `Game.ini` / `GameUserSettings.ini` pouze linuxový prestart skript. Windows hostitelé AMP se nesloučí.
- Z polí overrides bere prestart jen řádky `ConfigOverrideItemMaxQuantity`, `ConfigOverrideItemCraftingCosts` a `NPCReplacements`, ostatní ignoruje. Sekce módů, které vložil, si pamatuje v `companion/.merged-gus` a `companion/.merged-game` instance a po odebrání z pole je při dalším startu z ini smaže. Sekce spravované AMP (`[ServerSettings]`, `[SessionSettings]`, `[/Script/ShooterGame.ShooterGameMode]` ...) z polí módů nikdy nepřevezme.
- Výchozí hodnoty polí statistik (`DefaultValue`) jsou podle ark.wiki.gg (tabulka `STAT_DEFAULTS` v `app/companion/overrides.py`): ochočení tvorové mají u zdraví a útoku za level 0.2 / 0.17, `_Add` 0.14 a `_Affinity` 0.44, ostatní (včetně všech `PlayerBaseStatMultipliers`) 1. Násobiče za level mají minimum 0.01 (0 hra bere jako 1.0).
- Nastavení módu: když necháš název sekce prázdný a první řádek textu je `[Název]`, aplikace název převezme z něj.

## 2. Servisní uživatel a role v AMP

Úlohy na pozadí (kontrola aktualizací, automatický restart) běží pod servisním uživatelem; interaktivní akce pod přihlášeným uživatelem, ten tedy potřebuje stejná oprávnění.

1. V AMP vytvoř roli (např. `ark-companion`) a uživatele `ark-companion` s touto rolí; heslo uložíš do `companion.env`.
2. Oprávnění role (odvozeno z volání v `app/companion/amp.py` a `docs/amp-api-notes.md`; přesné názvy uzlů dohledej v seznamu oprávnění role, případně v `Core/GetAPISpec`):

| Potřeba | Volání | Oprávnění |
| --- | --- | --- |
| Výpis instancí | `ADSModule/GetInstances` | `Instances.<InstanceId>.Manage` (verified: without it the instance is not listed) |
| Přístup k instancím přes ADS | `ADSModule/ManageInstance`, `ADSModule/Servers/<id>/API/...` | `Instances.<InstanceId>.Manage` (verified) |
| Čtení a zápis nastavení | `Core/GetSettingsSpec`, `Core/SetConfigs` | `<InstanceId>.Settings.Meta.GenericModule.<FieldName>` for each field the app uses: `modslist`, `passivemodslist`, `disabledmodslist`, `mods`, `passivemods`, `modsettingsgus`, `modsettingsgame`, `stacks`, `crafting`, `npc` and the 72 stat fields (`PlayerBaseStatMultipliers[0..11]`, `PerLevelStatsMultiplier_*[0..11]`) (verified) |
| Konzole (varování do chatu) | `Core/SendConsoleMessage` | `<InstanceId>.Core.AppManagement.SendConsoleInput` |
| Restart | `Core/Restart` | `<InstanceId>.Core.AppManagement.RestartApplication` |
| Kontrola práva na restart | `Core/CurrentSessionHasPermission` | none (verified) |
| Stav a uptime | `Core/GetStatus` | none (verified) |
| Čtení souborů | `FileManagerPlugin/ReadFileChunk` | `<InstanceId>.FileManager.FileManager.DownloadFiles` (verified) |

Restart, jeho zrušení a změnu nastavení aktualizací provádí servisní uživatel, aplikace ale předem ověří, že přihlášený uživatel má na instanci `Core.AppManagement.RestartApplication` (jinak 403). Když AMP odpověď nedá, akce se povolí a zapíše se varování do logu.

Role musí mít přístup ke všem ARK instancím z této šablony. Chybějící oprávnění aplikace hlásí jako chybu oprávnění (bez opakování).

Verified on AMP 2.8.0.12: instance permissions are stored in the ADS role prefixed with the instance ID (`<InstanceId>.<node>`), so every new ARK instance needs its own set of nodes. A wildcard such as `<InstanceId>.Settings.Meta.GenericModule.*` should work as well (not tested), but it covers every ARK setting, passwords included.

## 3. Klíč CurseForge

Klíč se zakládá na https://console.curseforge.com (API keys). Aplikace volá jen metadata (`gameId` 83374); módy se stahují výhradně na straně ASA serveru. Klíč patří jen do `companion.env`, nikdy do repa.

## 4. Nasazení aplikace (rootless podman, quadlet)

Na hostiteli (VM 103) pod uživatelem `lordboos`:

```
git clone https://github.com/LordBoos/amp-ark-companion && cd amp-ark-companion
podman build -f Containerfile -t localhost/ark-companion:latest .

mkdir -p /mnt/storage/ark-companion/data
cp deploy/companion.env.example /mnt/storage/ark-companion/companion.env
chmod 600 /mnt/storage/ark-companion/companion.env
podman unshare chown 10001:10001 /mnt/storage/ark-companion/data   # jen data/, vlastník pro uživatele v kontejneru
$EDITOR /mnt/storage/ark-companion/companion.env      # heslo, CurseForge klíč

mkdir -p ~/.config/containers/systemd
cp deploy/ark-companion.container ~/.config/containers/systemd/
loginctl enable-linger lordboos                        # start po bootu bez přihlášení (jednou, jako root nebo lordboos)
systemctl --user daemon-reload
systemctl --user start ark-companion
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.0.103:8090/   # 200
```

- `AMP_URL`: z rootless kontejneru ukazuje `127.0.0.1` na samotný kontejner. Použij IP hostitele (`http://192.168.0.103:8080`) nebo `http://host.containers.internal:8080`.
- Rozložení: `/mnt/storage/ark-companion/companion.env` (vlastník `lordboos`, 600) a `/mnt/storage/ark-companion/data/` (mountuje se jako `/data`, vlastník UID 10001 přes `podman unshare chown`, jednou). Env soubor je mimo mountovaný adresář, takže ho `lordboos` dál čte i upravuje. Bez `:U` ani `:Z` ve `Volume=` (Debian, bez SELinuxu).
- Logy: `journalctl --user -u ark-companion`.
- Bez `AMP_URL`, `AMP_SERVICE_USER`, `AMP_SERVICE_PASSWORD` nebo `CURSEFORGE_API_KEY` aplikace hned při startu skončí s chybou (vypíše, co chybí).
- Aplikace musí běžet s jediným workerem uvicornu (zámky a session jsou jen v procesu); neškáluj ani nepřidávej `--workers`.

## 5. Aktualizace aplikace

```
cd amp-ark-companion && git pull
podman build -f Containerfile -t localhost/ark-companion:latest .
systemctl --user restart ark-companion
```

Data v `/mnt/storage/ark-companion/data` zůstávají.

## 6. Reverzní proxy

Aplikace poslouchá na HTTP `:8090`. Pro přístup zvenku (a pro `--companion-url` šablony) přidej v proxy manageru proxy host s HTTPS na `192.168.0.103:8090`. Přihlašování je přes AMP účty, proto nikdy nevystavuj aplikaci bez HTTPS.

Kontejner spouští uvicorn s `--proxy-headers --forwarded-allow-ips=*`: proxy musí posílat `X-Forwarded-Proto: https` (Nginx Proxy Manager to dělá sám) a session cookie pak dostane příznak `Secure`. Při přímém přístupu přes HTTP `:8090` cookie `Secure` nemá.

## Licence dat

`app/data/` pochází z ark.wiki.gg, CC BY-SA 4.0.

# Poznámky k AMP API (ADS, edice Advanced 2.8.0.12)

Zjištěno discovery proti živému ADS (pouze čtecí volání; živé instance se nijak neměnily). Hodnoty ID jsou v dokumentu vynechány.
Položky označené **NEOVĚŘENO** se nepodařilo ověřit, protože žádná instance šablony ani žádná běžící Generic instance nebyla dostupná (všechny existující instance byly zastavené). Ověří se v E2E úloze.
Body označené **OVĚŘENO (E2E)** byly potvrzeny 2026-12-22 na instanci „ARK Test“ ze šablony (proces instance běžel, ASA nespuštěna).

## Obecně

- `POST {ADS}/API/<Modul>/<Metoda>`, tělo JSON, hlavička `Accept: text/javascript`. Parametry jsou klíče těla; session jde jako `SESSIONID` v těle. ADS 2.8 to loguje jako zastaralé („pass session ID in the Authorization header as a Bearer token“), ale funguje.
- Chyby přicházejí s **HTTP 200** a tělem `{"Title","Message","StackTrace"}` (`Message` může být `null`). Pozor na dvě hodnoty:
  - `Title == "Unauthorized Access"`: neplatná / vypršelá session (`AmpAuthError`), nebo chybějící oprávnění (`AmpPermissionError`); rozlišení viz „Rozlišení chyb“ níže.
  - `Title == "Instance Unavailable"` (zastavená instance, proxy nemá kam volat) → `AmpInstanceUnavailable`.
- Úplná specifikace: `POST /API/Core/GetAPISpec` (moduly `Core`, `ADSModule`, `FileManagerPlugin`, ...; u metod jsou názvy a typy parametrů a požadovaná oprávnění).

## Login / logout

`Core/Login` `{username, password, token: "", rememberMe: false}` →
`{"result": 10, "success": true, "sessionID": "...", "permissions": [...], "userInfo": {...}}`.
Špatné heslo: `{"result": 0, "success": false, "sessionID": null, ...}` (HTTP 200). `Core/Logout` vrací prázdné tělo.

## Proxy na instanci

Volání instance přes ADS: `/API/ADSModule/Servers/<InstanceID>/API/<Modul>/<Metoda>`. Funguje jen pro běžící proces instance (jinak "Instance Unavailable").

**OVĚŘENO (E2E): session z ADS instance nepřijme** (i super admin je na instanci `Anonymous` → `Unauthorized Access … requires the Session.Exists permission`, v těle i v hlavičce Bearer). Session instance se získá jako v ADS UI:

1. `ADSModule/ManageInstance {InstanceId}` (session ADS) → `{"Status": true, "Result": "<token GUID>"}`. Zastavená instance: `{"Status": false, "Reason": "The specified instance is not running"}`; bez `Instances.<id>.Manage`: `{"Status": false, "Reason": "You do not have permission to manage this instance"}`.
2. `ADSModule/Servers/<id>/API/Core/Login {username, password: "", token: "<token>", rememberMe: false}` (session ADS v těle) → `{"success": true, "sessionID": ...}`.
3. Další volání proxy s touto `sessionID`. Session instance nepřežije restart procesu instance (pak opět Session.Exists).

## Výpis instancí a rozpoznání šablony

`ADSModule/GetInstances` → seznam cílů `[{"AvailableInstances": [ {...}, ... ]}]`. Položka instance mj.: `InstanceID`, `InstanceName`, `FriendlyName`, `Module` (`ADS` / `GenericModule`), `Running` (běží proces instance), `AppState` (stav aplikace; `0` zastavená, `-1` neznámý, `10` startuje, `20` Ready), `DeploymentArgs` (slovník).

**Rozpoznání šablony `ark-sa-companion`** (`DeploymentArgs` obsahuje kopii `Meta.*` z kvp šablony):

1. Primárně `DeploymentArgs["GenericModule.Meta.AppConfigId"] == d17783b1-085c-4053-91c7-8599005ea3b5` (náš pevný GUID z generátoru). Ověřeno na existujících instancích, že klíč existuje a nese `Meta.AppConfigId` kvp (např. Palworld má vlastní GUID).
2. Záloha: `DeploymentArgs["GenericModule.Meta.ConfigManifest"] == "ark-sa-companionconfig.json"` (jedinečný název souboru s prefixem šablony).
3. Další záloha (nepoužito v kódu): `GenericModule.Meta.DisplayName`.

**OVĚŘENO (E2E):** instance vytvořená z naší šablony má v `DeploymentArgs` oba klíče (`AppConfigId` i `ConfigManifest`). Klient vrací instanci, když platí 1 nebo 2.

`Running` samo neříká, jestli běží hra, proto `Instance.running = Running and AppState in {10, 20}`.

Související ADS metody (čtecí): `ADSModule/GetInstanceLiveSettings {instanceId}` (kvp nastavení `GenericModule.App.*`, `.Meta.*`, `.Console.*`, ... funguje i pro zastavenou instanci, ale **neobsahuje** hodnoty polí z config manifestu), `ADSModule/GetSupportedApplications` (katalog šablon včetně stock `ARK: Survival Ascended`).

## Nastavení (pole config manifestu)

`Core/GetSettingsSpec` (přes proxy instance) vrací `{kategorie: [položka, ...]}`; položka: `{"Name","Category","Node","CurrentValue","ValType","EnumValues","InputType",...}`. Na ADS samotném (ověřeno) mají uzly tvar `EmailSenderPlugin.SMTP.Host` apod.

**OVĚŘENO (E2E):** uzly polí manifestu mají tvar `Meta.GenericModule.<FieldName>` včetně hranatých závorek (`Meta.GenericModule.PlayerBaseStatMultipliers[0]`). Spec vrací jen pole, na která má uživatel oprávnění `Settings.Meta.GenericModule.<FieldName>`. Klient proto uzel **nehádá z pevného prefixu**: z `GetSettingsSpec` si namapuje poslední část `Node` (bez ohledu na velikost písmen) na `FieldName` a pro zápis použije skutečný `Node` ze specifikace. Pole, které spec neobsahuje, způsobí `AmpError` (nezapíše se nic).

- Čtení: hodnota `CurrentValue` ze spec; pole (list) se spojí řádky `\n`. **OVĚŘENO (E2E):** list pole (`InputType: list`, `ValType: List<string>`) vrací `CurrentValue` jako JSON pole.
- Zápis: `Core/SetConfigs {"data": {"<Node>": "<hodnota>", ...}}` → `true`. Požadavky na restart: `RequiresRestart` ve spec. Pole bez oprávnění: holé `false`.
- **OVĚŘENO (E2E): list pole se zapisují jako řetězec s JSON polem** (`"[\"a=1\",\"b=2\"]"`); řetězec s `\n` AMP odmítne (`Json Reader: Unexpected character …`). Totéž platí pro `List<String>` nastavení ADS (`ADSModule.ADS.ConfigurationRepositories`). Listfile `./companion/x.txt` vzniká v `{{$FullInstanceDir}}companion/`.
- Checkboxy `mods` a `passivemods` mají v šabloně `EnumValues` s klíči `"True"` / `"False"`, aplikace proto zapisuje přesně `"True"` / `"False"`. **OVĚŘENO (E2E):** `SetConfigs` tvar přijme; `CurrentValue` checkboxu je pak **namapovaná hodnota** (`"-mods={{modslist}} "` pro True, `""` pro False), ne klíč. Dosazení do příkazové řádky ověří start ASA.

## Čtení souboru

`FileManagerPlugin/ReadFileChunk {Filename, Offset, ChunkSize}` → `ActionResult<String>`. **OVĚŘENO (E2E):** `Result` je **base64 surových bajtů**, `Offset`/`ChunkSize` v bajtech, za koncem souboru `{"Status": true, "Result": ""}`, neexistující soubor `{"Status": false, "Result": null, "Reason": "File not found."}`. Kořen = `FileManager.BasePath` = `./ark-sa/2430930/` (App.BaseDirectory), tedy `ShooterGame/Saved/Config/WindowsServer/Game.ini`; soubory mimo (`companion/`, `AMPConfig.conf`) přes FileManager dostupné nejsou. Oprávnění `FileManager.FileManager.DownloadFiles`. Ověřený alternativní zdroj: kořenový `FileManagerPlugin/GetDirectoryListing {Dir}` na ADS vypisuje virtuální složky každé instance (`<InstanceName>/...`) i pro zastavené instance; dá se použít jako záloha pro čtení souborů zastavené instance. Další metody: `GetFileChunk {Filename, Position, Length}`, `GetDirectoryListing` (položky `{Filename, IsDirectory, SizeBytes, Modified, ...}`).

## Konzole, restart, stav

- `Core/SendConsoleMessage {message}` → prázdné tělo (oprávnění `Core.AppManagement.SendConsoleInput`). Pro ARK jde přes RCON (`AdminMethod=SourceRCON`).
- `Core/CurrentSessionHasPermission {PermissionNode}` → `Boolean` (podle komunitního výpisu `GetAPISpec`, projekt ampapi-spec). Volá se přes proxy instance se session přihlášeného uživatele; wildcardy a záporná oprávnění vyhodnocuje AMP. Aplikace tím ověřuje `Core.AppManagement.RestartApplication` před restartem, zrušením restartu a změnou policy (ty pak běží pod servisním účtem). `false` nebo `Unauthorized Access` → 403; vypršelá session → 401; jiná chyba, zastavená instance nebo odpověď jiná než bool → akce povolena a varování v logu. **OVĚŘENO (E2E):** se session instance vrací holé `true` / `false` (servisní účet s `<id>.Core.AppManagement.RestartApplication` → `true`, `StopApplication` → `false`); žádné oprávnění nevyžaduje.
- `Core/Restart` → `ActionResult` (`{"Status": bool, "Reason", "Result"}`; oprávnění `Core.AppManagement.RestartApplication`). **NEOVĚŘENO** tvar (podle typu; ověří etapa se startem ASA).
- `Core/GetStatus` (ověřeno na ADS): `{"State": <číslo>, "Uptime": "d:hh:mm:ss", "Metrics": {...}, "Ports": [...]}`. `State` je číselný (`0` Stopped, `10` Starting, `20` Ready, ...). Čas startu = teď minus `Uptime`. **OVĚŘENO (E2E):** zastavená aplikace (proces instance běží) → `{"State": 0, "Uptime": "0:00:00:00", "Metrics", "Ports"}`; klient pro neběžící stav vrací `started_at=None`.

Mutační metody (set, restart, console, start/stop, update) se proti živým instancím nevolaly; jejich tvar je z `GetAPISpec` a jsou pokryté jen respx mocky.

## Rozlišení chyb a opakované přihlášení

- `Unauthorized Access` se zprávou obsahující `Session.Exists` (nebo HTTP 401) = vypršelá / neplatná session → `AmpAuthError`. Volající se přihlásí znovu **nejvýše jednou** a volání zopakuje.
- Jiné `Unauthorized Access` (chybí konkrétní oprávnění) nebo HTTP 403 → `AmpPermissionError`; opakované přihlášení nepomůže, nesmí se opakovat.
- `Instance Unavailable` → `AmpInstanceUnavailable`: `get_status` ho mapuje na `InstanceStatus(False, None)`, `read_file` ho propaguje (zastavená instance není "soubor neexistuje"). `read_file` vrací `None` jen při `Status: false` na prvním chunku (**OVĚŘENO (E2E):** chybějící soubor = `Status: false`, `Reason: "File not found."`).
- Odpověď 200 bez platného JSON → `AmpError`.
- Session instance: po `Session.Exists` z instance klient jednou obnoví session instance (ManageInstance + Login) a volání zopakuje; teprve pak `AmpAuthError`.
- Pole manifestu se hledá podle poslední části `Node`; při kolizi vyhrává uzel `Meta.GenericModule.*` / `GenericModule.*`, jinak `AmpError`.

## Šablony, instance a oprávnění v ADS (OVĚŘENO E2E)

- Repozitář šablon musí mít v kořeni `manifest.json` (`{"id": "<vlastní GUID>", "repotype": "AppTemplates", ...}`), jinak ho ADS naklonuje, ale šablony do katalogu nezařadí. Repozitáře: `Core/SetConfig {"node": "ADSModule.ADS.ConfigurationRepositories", "value": "<JSON pole>"}`, fetch `ADSModule/RefreshRemoteConfigStores {force: true}`, pak `ADSModule/RefreshAppCache`.
- `ADSModule/CreateInstance`: výchozí `ADSModule.Defaults.DefaultPostCreate` je 4 (Update and Start Always); `PostCreate: 0` = Do Nothing (`AMP.AppStartupMode=DoNothing`). `FriendlyName` se nepropíše, nastavit přes `UpdateInstanceInfo`. `AutoConfigure` přidělí porty, které se číslem kryjí s porty zastavených instancí jiného protokolu, kontrolovat; změna `ADSModule/SetInstanceNetworkInfo`.
- Limit paměti kontejneru: `ADSModule/UpdateInstanceInfo` s `ContainerMemory` (MB), `ContainerSwap` a `MemoryPolicy: 200` (Restrict, `--memory`); 100 = Reserve, 0 = bez politiky (limit se do podmanu nepředá).
- Role: přístup k instanci = ADS uzel `Instances.<InstanceId>.Manage`; oprávnění uvnitř instance se v ADS roli zapisují s prefixem ID instance `<InstanceId>.<uzel>` (např. `<id>.Core.AppManagement.RestartApplication`, `<id>.Settings.Meta.GenericModule.modslist`). `Core/SetAMPRolePermission {RoleId, PermissionNode, Enabled: true}`.

# Poznámky k AMP API (ADS, edice Advanced 2.8.0.12)

Zjištěno discovery proti živému ADS (pouze čtecí volání; živé instance se nijak neměnily). Hodnoty ID jsou v dokumentu vynechány.
Položky označené **NEOVĚŘENO** se nepodařilo ověřit, protože žádná instance šablony ani žádná běžící Generic instance nebyla dostupná (všechny existující instance byly zastavené). Ověří se v E2E úloze.

## Obecně

- `POST {ADS}/API/<Modul>/<Metoda>`, tělo JSON, hlavička `Accept: text/javascript`. Parametry jsou klíče těla; session jde jako `SESSIONID` v těle.
- Chyby přicházejí s **HTTP 200** a tělem `{"Title","Message","StackTrace"}`. Pozor na dvě hodnoty:
  - `Title == "Unauthorized Access"` (neplatná / vypršelá session, nebo chybějící oprávnění) → klient vyhazuje `AmpAuthError`.
  - `Title == "Instance Unavailable"` (zastavená instance, proxy nemá kam volat) → `AmpError`.
- Úplná specifikace: `POST /API/Core/GetAPISpec` (moduly `Core`, `ADSModule`, `FileManagerPlugin`, ...; u metod jsou názvy a typy parametrů a požadovaná oprávnění).

## Login / logout

`Core/Login` `{username, password, token: "", rememberMe: false}` →
`{"result": 10, "success": true, "sessionID": "...", "permissions": [...], "userInfo": {...}}`.
Špatné heslo: `{"result": 0, "success": false, "sessionID": null, ...}` (HTTP 200). `Core/Logout` vrací prázdné tělo.

## Proxy na instanci

Volání instance přes ADS: `/API/ADSModule/Servers/<InstanceID>/API/<Modul>/<Metoda>` se stejným tělem (včetně `SESSIONID`). Funguje jen pro běžící instanci (jinak "Instance Unavailable").

## Výpis instancí a rozpoznání šablony

`ADSModule/GetInstances` → seznam cílů `[{"AvailableInstances": [ {...}, ... ]}]`. Položka instance mj.: `InstanceID`, `InstanceName`, `FriendlyName`, `Module` (`ADS` / `GenericModule`), `Running` (běží proces instance), `AppState` (stav aplikace; `0` zastavená, `-1` neznámý, `10` startuje, `20` Ready), `DeploymentArgs` (slovník).

**Rozpoznání šablony `ark-sa-companion`** (`DeploymentArgs` obsahuje kopii `Meta.*` z kvp šablony):

1. Primárně `DeploymentArgs["GenericModule.Meta.AppConfigId"] == d17783b1-085c-4053-91c7-8599005ea3b5` (náš pevný GUID z generátoru). Ověřeno na existujících instancích, že klíč existuje a nese `Meta.AppConfigId` kvp (např. Palworld má vlastní GUID).
2. Záloha: `DeploymentArgs["GenericModule.Meta.ConfigManifest"] == "ark-sa-companionconfig.json"` (jedinečný název souboru s prefixem šablony).
3. Další záloha (nepoužito v kódu): `GenericModule.Meta.DisplayName`.

**NEOVĚŘENO v E2E:** že instance vytvořená z naší šablony má v `DeploymentArgs` právě tyto klíče (u cizích šablon ano). Klient vrací instanci, když platí 1 nebo 2.

`Running` samo neříká, jestli běží hra, proto `Instance.running = Running and AppState in {10, 20}`.

Související ADS metody (čtecí): `ADSModule/GetInstanceLiveSettings {instanceId}` (kvp nastavení `GenericModule.App.*`, `.Meta.*`, `.Console.*`, ... funguje i pro zastavenou instanci, ale **neobsahuje** hodnoty polí z config manifestu), `ADSModule/GetSupportedApplications` (katalog šablon včetně stock `ARK: Survival Ascended`).

## Nastavení (pole config manifestu)

`Core/GetSettingsSpec` (přes proxy instance) vrací `{kategorie: [položka, ...]}`; položka: `{"Name","Category","Node","CurrentValue","ValType","EnumValues","InputType",...}`. Na ADS samotném (ověřeno) mají uzly tvar `EmailSenderPlugin.SMTP.Host` apod.

**NEOVĚŘENO:** přesný prefix uzlů pro pole Generic modulu (předpoklad `Meta.GenericModule.<FieldName>`; pole manifestu se v `GetInstanceLiveSettings` neobjevují). Klient proto uzel **nehádá z pevného prefixu**: z `GetSettingsSpec` si namapuje poslední část `Node` (bez ohledu na velikost písmen) na `FieldName` a pro zápis použije skutečný `Node` ze specifikace. Pole, které spec neobsahuje, způsobí `AmpError` (nezapíše se nic).

- Čtení: hodnota `CurrentValue` ze spec; bool se převádí na `"true"` / `"false"`.
- Zápis: `Core/SetConfigs {"data": {"<Node>": "<hodnota>", ...}}` → `true`. Požadavky na restart: `RequiresRestart` ve spec.

## Čtení souboru

`FileManagerPlugin/ReadFileChunk {Filename, Offset, ChunkSize}` → `ActionResult<String>`, předpoklad `{"Status": true, "Result": "<text>"}`; cesta relativně ke kořeni instance (základ `FileManagerPlugin.FileManager.BasePath`). **NEOVĚŘENO:** tvar odpovědi a chování pro neexistující soubor (klient bere `Status:false` i `AmpError` při prvním chunku jako `None`). Ověřený alternativní zdroj: kořenový `FileManagerPlugin/GetDirectoryListing {Dir}` na ADS vypisuje virtuální složky každé instance (`<InstanceName>/...`) i pro zastavené instance; dá se použít jako záloha pro čtení souborů zastavené instance. Další metody: `GetFileChunk {Filename, Position, Length}`, `GetDirectoryListing` (položky `{Filename, IsDirectory, SizeBytes, Modified, ...}`).

## Konzole, restart, stav

- `Core/SendConsoleMessage {message}` → prázdné tělo (oprávnění `Core.AppManagement.SendConsoleInput`). Pro ARK jde přes RCON (`AdminMethod=SourceRCON`).
- `Core/Restart` → `ActionResult` (`{"Status": bool, "Reason", "Result"}`; oprávnění `Core.AppManagement.RestartApplication`). **NEOVĚŘENO** tvar (podle typu).
- `Core/GetStatus` (ověřeno na ADS): `{"State": <číslo>, "Uptime": "d:hh:mm:ss", "Metrics": {...}, "Ports": [...]}`. `State` je číselný (`0` Stopped, `10` Starting, `20` Ready, ...). Čas startu = teď minus `Uptime`. `Uptime` pro zastavenou instanci: předpokládá se nula (**NEOVĚŘENO**); klient pro neběžící stav vrací `started_at=None`.

Mutační metody (set, restart, console, start/stop, update) se proti živým instancím nevolaly; jejich tvar je z `GetAPISpec` a jsou pokryté jen respx mocky.

## Rozlišení chyb a opakované přihlášení

- `Unauthorized Access` se zprávou obsahující `Session.Exists` (nebo HTTP 401) = vypršelá / neplatná session → `AmpAuthError`. Volající se přihlásí znovu **nejvýše jednou** a volání zopakuje.
- Jiné `Unauthorized Access` (chybí konkrétní oprávnění) nebo HTTP 403 → `AmpPermissionError`; opakované přihlášení nepomůže, nesmí se opakovat.
- `Instance Unavailable` → `AmpInstanceUnavailable`: `get_status` ho mapuje na `InstanceStatus(False, None)`, `read_file` ho propaguje (zastavená instance není "soubor neexistuje"). `read_file` vrací `None` jen při `Status: false` na prvním chunku (**NEOVĚŘENO** tvar pro chybějící soubor).
- Odpověď 200 bez platného JSON → `AmpError`.
- Pole manifestu se hledá podle poslední části `Node`; při kolizi vyhrává uzel `Meta.GenericModule.*` / `GenericModule.*`, jinak `AmpError`.

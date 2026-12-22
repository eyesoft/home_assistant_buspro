# Buspro: analyse og anbefalte endringer

Dato: 21.12.2026. Basert på lokale filer i `custom_components/buspro`. Ingen kode er endret eller kjørt; funnene kommer fra kodelesing.

## 1. Feil i dagens kode (rettes først)

| # | Hvor | Problem | Konsekvens | Rettelse |
|---|------|---------|------------|----------|
| 1 | `climate.py:240` | `HVACAction.Heat` finnes ikke (skal være `HEATING`) | Termostat uten `relay_address` feiler når den er på | Bytt til `HVACAction.HEATING` |
| 2 | `pybuspro/devices/sensor.py:46` | Heltall fra telegrammet sammenlignes med `SuccessOrFailure.Success` (enum med `bytes`), alltid `False` | Svar på `ReadSensorStatus` oppdaterer aldri HA. Lux fra svaret lagres aldri. Verdier kommer kun via broadcast | Sammenlign med `0xF8`, eller dropp sjekken. Samme feil i `devices/climate.py:62` (uten praktisk effekt) |
| 3 | `pybuspro/devices/sensor.py:112` | `self._channel_number <= ...` når `_channel_number` er `None` | `TypeError` når en enhet med sensor også svarer med kanalstatus. Resten av callbackene for telegrammet hoppes over | Sjekk `is not None` først |
| 4 | `pybuspro/devices/sensor.py:215` | `device_identifier` inneholder ikke sensortype | `motion`, `dry_contact_1` og `dry_contact_2` på samme adresse får lik `unique_id`; HA oppretter bare den første | Ta med sensortype, og migrer eksisterende ID-er i entity registry så historikk beholdes |
| 5 | `__init__.py:141` + `helpers/telegram_helper.py:114` | `send_message` sender `operate_code` som liste, men koden kaller `.value` | Tjenesten `buspro.send_message` feiler alltid | Godta `bytes` i `build_send_buffer` |
| 6 | `helpers/telegram_helper.py:52` + `buspro.py:80` | Ugyldig pakke (CRC, feil format) gir `None`, som sendes videre til callback | `AttributeError` ved hver slik pakke | Returner tidlig ved `None` |
| 7 | `buspro.py:86` + `devices/climate.py:78` | Callback fjernes fra listen mens listen itereres | Neste enhets callback hoppes over | Iterer over en kopi |
| 8 | `devices/climate.py:127` | Skriving venter på neste statussvar, uten timeout | Går svaret tapt, blir kommandoen liggende og sendes ved en senere avlesning. Flere kan hope seg opp | Vent på svar med timeout og retry; én ventende kommando per enhet |
| 9 | `__init__.py:152` | Hvert kall til `set_universal_switch` lager et nytt objekt som registrerer en callback for alltid og sender en ekstra statusforespørsel | Minnelekkasje og unødig busstrafikk | Send kommandoen uten å registrere enhet |
| 10 | `climate.py:295` | `HDL_TO_HA_PRESET[self._mode]` når mode er `None` eller 5 (Timer) | `KeyError` ved temperaturendring | Bruk `.get()` og håndter Timer |
| 11 | `binary_sensor.py:88`, `sensor.py:36` | `scan_interval` per enhet brukes ikke som intervall (lokal variabel / fast 2 min). Polling virker bare for `universal_switch` blant binærsensorene | Konfigurasjonen gjør ikke det den ser ut til | Egen timer per enhet (`async_track_time_interval`) eller en felles koordinator |
| 12 | `devices/universal_switch.py:30, 45` | Bruker `<=` i stedet for `==`; `is_on` sammenligner heltall med enum | Feil status. Latent: klassen brukes i dag bare for å sende | Rett sammenligningene |

Bør verifiseres mot utstyret:
- `devices/sensor.py:47`: lux beregnes som `high + low`. Med to byte er det normale `high * 256 + low`, så verdier over 255 kan bli feil.

## 2. Frister i Home Assistant

| Frist | Hva | Hvor | Tiltak |
|-------|-----|------|--------|
| Logger advarsel fra 2026.11, **slutter å virke 2027.11** | Climate: `current_temperature`, `target_temperature`, `temperature_unit` får `native_`-prefiks ([blogg](https://contributors.home-assistant.io/blog/2026/10/08/climate-native-temperature/)) | `climate.py:183-199` | Gi egenskapene nye navn |
| **Fjernes 2027.5** | `CONN_CLASS_CLOUD_POLL` ([kilde](https://raw.githubusercontent.com/home-assistant/core/dev/homeassistant/config_entries.py)) | `config_flow.py:29` | Slett linjen. Ellers kan config flow slutte å laste |
| Fjernes 2028.2 | Gamle `ATTR_*`/`SERVICE_*`-konstanter i plattformene ([blogg](https://contributors.home-assistant.io/blog/2026/12/18/platform-constants/)) | trolig `ATTR_BRIGHTNESS` i `light.py` | Bytt til enum når HA-versjonen din har dem |

`HVACAction`, `HVACMode` og `ColorMode` er allerede i bruk. Mired-fjerningen i light berører deg ikke.

## 3. Moderne HA-praksis

### Entiteter
- Registrer callbacks i `async_added_to_hass` og fjern dem i `async_will_remove_from_hass`, ikke i `__init__`. I dag kan et tidlig telegram kalle `async_write_ha_state` før entiteten er lagt til.
- `sensor.py`: arv fra `SensorEntity`; bruk `native_value`, `native_unit_of_measurement`, `SensorDeviceClass`, `SensorStateClass`. `state_class` ligger nå som vanlig attributt.
- `binary_sensor.py`: standard `device_class` er strengen `"None"`. Bruk `None` og `BinarySensorDeviceClass`.
- Bruk `_attr_*` i stedet for `@property` der verdien er fast.
- Legg til `device_info` (én HA-enhet per buspro-adresse) og `_attr_has_entity_name`. Vær obs: dette kan påvirke navn på nye entiteter.
- `available` bør gjenspeile om gatewayen faktisk svarer. `connected` settes til `True` selv når socket-oppsettet feiler.
- `climate.py`: fjern `_enable_turn_on_off_backwards_compatibility`; sett `PRESET_MODE` bare når `preset_modes` er konfigurert.
- `light.py`: `brightness` skal være heltall 1-255. Lav verdi rundes i dag ned til 0 (av). Ber man om 100 % mens lyset er av, brukes forrige nivå i stedet.
- `sensor.py`: `temperature`/`brightness` returnerer 0 når verdien er ukjent. Returner `None`, så unngår du falske nuller og `!= 0`-unntaket for offset.

### Oppsett og struktur
- `async_setup` og `async_setup_entry` oppretter hver sin `BusproModule` under samme nøkkel. Har du både YAML og UI-oppføring, åpnes to sockets og den ene overskrives. Velg én kilde (helst config entry, med import av YAML-verdiene).
- Mangler `async_unload_entry`, så integrasjonen kan ikke lastes på nytt.
- Bruk `entry.runtime_data` i stedet for `hass.data`.
- Kast `ConfigEntryNotReady` når tilkoblingen feiler.
- Flytt importene inne i funksjoner til toppen av filene (HA varsler om blokkerende import i event loop).
- Bytt `from ..buspro import DATA_BUSPRO` med `from . import ...` / `from .const import ...`, og samle konstantene i `const.py`.

### Config flow
- Valider at porten kan åpnes før oppføringen lagres.
- Hindre duplikater (`single_config_entry: true` i manifestet).
- Legg til reconfigure-steg for IP og port.
- Fjern ubrukte importer (`aiohttp`, `requests`, `json` m.fl.).

### Tjenester
- `services.yaml` er tom: legg til felter og selectors, og beskrivelser i `strings.json`/`translations`.
- Registrer tjenestene i `async_setup`.
- Valider lengden på `address` og `scene_address` (nøyaktig 2) og verdiområdet 0-255.

### Manifest og pakking
- `iot_class` bør være `local_push`.
- Legg til `integration_type: "hub"` og `loggers`.
- Fjern tomme `ssdp`, `zeroconf`, `homekit`.
- Legg ikonet i `brand/icon.png` (støttet fra 2026.3).
- Sjekk at repoet har `hacs.json`, og legg til GitHub Actions med `hassfest` og HACS-validering.

### YAML-plattformene
`light: - platform: buspro` osv. virker fortsatt. Flytting til UI-konfigurasjon (f.eks. config subentries for enheter) er en større jobb og ikke nødvendig for stabil drift.

## 4. pybuspro-biblioteket

### Robusthet
- **Sendekø:** alle enheter spør om status samtidig etter oppstart. UDP har ingen garanti, så legg inn en kø med liten pause mellom pakkene, og slå sammen like forespørsler (én `ReadStatusOfChannels` per modul, ikke per kanal).
- **Gjenoppkobling:** `connection_lost` bare logges.
- **Lengdesjekk** på `payload` før indeksering. Ett kort telegram gir `IndexError` og stopper de øvrige callbackene.
- **Isoler callbacks** med `try/except`.
- **Tasks:** `asyncio.ensure_future` uten å holde referanse. Bruk `hass.async_create_background_task` (eller et sett med referanser), og avbryt dem ved stopp.
- **Avsender-IP** er hardkodet til `192.168.1.15` (`telegram_helper.py:74`). Bruk faktisk lokal IP.

### Opprydding
- `print()` → `_LOGGER`.
- `logging.getLogger("buspro.log")` → `getLogger(__name__)`, så loggnivå kan styres for `custom_components.buspro`.
- Fjern `Buspro.__del__`, `StateUpdater`/`sync()`, `_loop_until_sigint`-rester og utkommentert C#-kode i `enums.py`.
- Slå sammen `Light` og `Switch` (nesten lik logikk).

### Design
- Parse telegrammer til `dataclass`-er per operasjonskode i stedet for `payload[n]` spredt i enhetsklassene.
- Ukjent operasjonskode blir `None`; ta vare på råverdien for feilsøking.
- Typehints og `IntEnum` der verdiene sammenlignes med heltall.
- Vurder å publisere biblioteket på PyPI og liste det i `requirements`. Det er et krav for HA core, ikke for en custom component.
- **Tester:** enhetstester for CRC, parsing og bygging av telegrammer med ekte pakker fra bussen. Gjør dette før større omskriving.

## Foreslått rekkefølge

1. Feil 1-7, 9 og 10 (små, avgrensede endringer). Feil 4 sammen med migrering av ID-er.
2. Fristene: climate `native_*` og `CONN_CLASS`.
3. Entitetene: `SensorEntity`, `async_added_to_hass`, tilgjengelighet.
4. Biblioteket: tester, sendekø, retry (feil 8), logging.
5. Oppsett: config entry, unload, reconfigure, `device_info`.

# Endringer i 1.7.0 (gren `modernize-2026`)

Utgangspunkt: `main` (commit 3666470). Analysen bak endringene ligger i [ANALYSE.md](ANALYSE.md).

## Installasjon i Home Assistant

Kopier hele mappen `custom_components/buspro` over den eksisterende, og start HA på nytt. Slett gamle `__pycache__`-mapper hvis du vil være på den sikre siden. Ingen endringer i `configuration.yaml` er nødvendig.

## Rettede feil

| Hva | Fil |
|-----|-----|
| `HVACAction.Heat` (finnes ikke) → `HEATING` | `climate.py` |
| Svar på `ReadSensorStatus` oppdaterte aldri HA (sammenligning med enum). Nå oppdateres temperatur, lux og bevegelse | `pybuspro/devices/sensor.py` |
| `TypeError` når sensor uten kanalnummer fikk kanalstatus | `pybuspro/devices/sensor.py` |
| Samme `unique_id` for `motion`, `dry_contact_1` og `dry_contact_2` på samme adresse | `binary_sensor.py` |
| Tjenesten `buspro.send_message` feilet alltid | `pybuspro/helpers/telegram_helper.py` |
| Pakke med feil CRC ga `AttributeError` | `pybuspro/buspro.py`, `network_interface.py` |
| Callback som meldte seg av under utsendelse fikk neste enhet til å hoppe over telegrammet | `pybuspro/buspro.py` |
| En feilende callback stoppet levering til alle andre enheter | `pybuspro/buspro.py` |
| Climate: kommando uten svar lå igjen og ble sendt senere. Nå forkastes den etter 10 s, og flere endringer slås sammen | `pybuspro/devices/climate.py` |
| `set_universal_switch` lekket en callback per kall | `__init__.py`, `devices/universal_switch.py` |
| Universalbryter: `<=` i stedet for `==`, og `is_on` sammenlignet tall med enum | `devices/universal_switch.py` |
| Climate: `KeyError` ved temperaturendring i Timer-modus | `climate.py` |
| `scan_interval` per enhet ble ignorert | `entity.py`, `sensor.py`, `binary_sensor.py` |
| Lys: lav lysstyrke ble rundet ned til 0 (av); eksplisitt 100 % ble erstattet av forrige nivå | `light.py` |

## Frister i Home Assistant

- `CONN_CLASS_CLOUD_POLL` fjernet fra config flow (fjernes i HA 2027.5).
- Climate bruker `native_*`-egenskaper fra HA 2026.11 og de gamle navnene på eldre versjoner (velges automatisk).

## Strukturendringer

- **Entiteter:** felles basisklasse i `entity.py`. Callbacks registreres i `async_added_to_hass` og fjernes igjen. Entitetene blir `unavailable` hvis forbindelsen stenges.
- **`sensor.py`:** bruker `SensorEntity` med `device_class` og `state_class` som egenskaper.
- **`binary_sensor.py`:** `device_class` `"None"` tolkes som ikke satt. Ugyldige verdier gir en advarsel.
- **Oppsett:** `async_unload_entry` og `reconfigure`-steg er lagt til. Én konfigurasjonsoppføring tillates. Hvis `buspro:` finnes i YAML, vinner den og UI-oppføringen avvises med melding.
- **Tilkobling:** feiler socket-oppsettet, gir oppføringen `ConfigEntryNotReady` (HA prøver igjen), og YAML-oppsett logger en feil. Før ble `connected` satt til sann uansett.
- **Tjenester:** registreres i `async_setup`, med validering (adresse = to byte 0-255), `services.yaml` og oversettelser.
- **`manifest.json`:** `iot_class: local_push`, `integration_type: hub`, `single_config_entry`, `loggers`, versjon 1.7.0.
- **pybuspro:** logger under `custom_components.buspro.pybuspro` (styres med `logger:` i HA), `print()` fjernet, bakgrunnsoppgaver spores og avbrytes ved stopp, `Buspro.__del__` og ubrukt `StateUpdater` fjernet, kort pakke avvises før parsing.
- **Tester:** `tests/test_pybuspro.py` (14 tester av biblioteket, uten HA) og `tests/test_integration.py` (5 tester som kjører integrasjonen i en ekte HA-kjerne). Biblioteket: `py -3 -m unittest discover -s tests -k Tests`. Alle 19: Linux/Docker med `pip install pytest-homeassistant-custom-component`, deretter `python -m pytest` (HA-testrammeverket virker ikke på Windows). Kjørt grønt mot HA 2026.10.4. Mot 2026.12.3 ble modulene importert og entitetene bygget (ny `native_*`-sti bekreftet), men testrammeverket støtter ikke den versjonen ennå.

## Atferd å se etter når du tester

1. **Sensorer:** temperatur og lux fra `ReadSensorStatus`-svar vises nå. Før kom verdiene bare via broadcast. Sjekk at verdiene stemmer.
2. **Offset på temperatur** legges nå også til når temperaturen er 0 (før ble 0 hoppet over).
3. **Binærsensorer med lik adresse:** den første av `motion`/`dry_contact_1`/`dry_contact_2` beholder gammel `unique_id`; de neste får `-<type>` og dukker opp som **nye entiteter** (de fantes aldri før).
4. **`scan_interval`** på sensorer og binærsensorer er nå et antall sekunder per enhet, og alle binærsensortyper spørres, ikke bare `universal_switch`. Har du satt verdier du ikke har merket noe til, kan trafikken øke.
5. **Climate:** `hvac_action` er `HEATING` når varmen er på og ingen `relay_address` er satt (før: krasj).
6. **Reload av oppføringen** (Innstillinger → Enheter) kobler til på nytt, men enhetene leser ikke status på nytt. Verdier kommer ved neste melding fra bussen.

## Ikke gjort / bør vurderes senere

- Lux beregnes fortsatt som `high + low` (`pybuspro/devices/sensor.py`). Med to byte er `high * 256 + low` normalt, så verdier over 255 kan være feil. Må måles mot utstyret.
- Enhetsenheten `lux` er ikke gyldig enhet for `illuminance` i nyere HA (`lx`). Endring ville bryte langtidsstatistikk, så den er latt stå.
- `ATTR_BRIGHTNESS` fra light kan være markert utdatert (fjernes tidligst 2028.2).
- `device_info` / `has_entity_name` er ikke innført, siden det endrer navn og enhetsgruppering.
- Sendekø og gjenoppkobling i pybuspro, hardkodet avsender-IP `192.168.1.15`, og `ReadDryContactStatus` for `dry_contact` (krever `device="dry_contact"`).
- Brandbilder (`brand/icon.png`) og GitHub Actions for hassfest/HACS.
- Ikke prøvd mot en kjørende HA-instans med ekte gateway og enheter. Det gjenstår for deg.

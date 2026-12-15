# Magic Timer

Home Assistant custom integration source. Install the `custom_components/magic_timer/` directory under Home Assistant's `config/custom_components/` directory, then add **Magic Timer** through the UI.

Timer data is stored through Home Assistant's storage helper. This repository contains manually copied source; it has not been installed or run in Home Assistant.

## Installation via HACS

1. In Home Assistant open **HACS → Integrations → ⋮ (top right) → Custom repositories**.
2. Enter the repository URL `https://github.com/michaelberg79/magic-timer`, choose category **Integration**, and click **Add**.
3. Search for **MagicTimer** in HACS, open it, and click **Download**.
4. Restart Home Assistant.
5. Go to **Settings → Devices & services → Add integration**, search for **Magic Timer**, and add it.

Manual installation is also possible: copy `custom_components/magic_timer/` into `config/custom_components/` and restart Home Assistant.

## Services

- `magic_timer.add_timer`: create a timer with `duration` (`HH:MM:SS`, `MM:SS`, or minutes as a string of digits), `message`, and optional `area`.
- `magic_timer.list_timers`: call with `return_response=True` to receive a structured response containing `message`, `count`, and `timers`. Each timer has a stable `id`, `message`, `area`, `start_time`, and `end_time` (ISO 8601 strings).
- `magic_timer.delete_timer`: delete exactly one timer by required `timer_id`, copied from the list response. Empty and unknown IDs produce a clear Home Assistant service error. There is no bulk-delete service.

Example using the Home Assistant Python API:

```python
result = await hass.services.async_call(
    "magic_timer", "list_timers", {}, return_response=True
)
# result["timers"] contains the active timer records
await hass.services.async_call(
    "magic_timer", "delete_timer", {"timer_id": result["timers"][0]["id"]}
)
```

Legacy stored timers without an ID receive one during integration startup, and the migration is persisted. IDs remain stable across subsequent restarts.

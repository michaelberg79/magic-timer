"""Dependency-free unit tests for the integration's Home Assistant services.

A tiny Home Assistant/voluptuous shim exercises the registered handlers without
requiring a Home Assistant installation or running instance.
"""
from __future__ import annotations

import asyncio
import importlib
import sys
import types
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from types import SimpleNamespace


class FakeInvalid(Exception):
    pass


class Marker:
    def __init__(self, key):
        self.key = key

    def __hash__(self):
        return hash((type(self), self.key))

    def __eq__(self, other):
        return type(other) is type(self) and self.key == other.key


def install_test_shims():
    vol = types.ModuleType("voluptuous")
    vol.Invalid = FakeInvalid
    vol.Required = lambda key: Marker(key)
    vol.Optional = lambda key: Marker(key)

    class All:
        def __init__(self, *validators):
            self.validators = validators

        def __call__(self, value):
            for validator in self.validators:
                value = validator(value)
            return value

    class Schema:
        def __init__(self, schema):
            self.schema = schema

        def __call__(self, data):
            result = dict(data)
            for marker, validator in self.schema.items():
                key = marker.key if isinstance(marker, Marker) else marker
                required = isinstance(marker, Marker) and type(marker) is type(vol.Required(""))
                if key not in result:
                    if required:
                        raise FakeInvalid(f"required key {key!r} is missing")
                    continue
                if isinstance(validator, All):
                    result[key] = validator(result[key])
                elif callable(validator):
                    result[key] = validator(result[key])
            return result

    vol.All = All
    vol.Schema = Schema
    sys.modules["voluptuous"] = vol

    def package(name):
        mod = types.ModuleType(name)
        mod.__path__ = []
        sys.modules[name] = mod
        return mod

    ha = package("homeassistant")
    util = package("homeassistant.util")
    dt = types.ModuleType("homeassistant.util.dt")
    dt.utcnow = lambda: datetime.now(timezone.utc)
    dt.parse_datetime = lambda value: datetime.fromisoformat(value) if value else None
    util.dt = dt
    sys.modules["homeassistant.util.dt"] = dt

    config_entries = types.ModuleType("homeassistant.config_entries")
    config_entries.ConfigEntry = object
    sys.modules["homeassistant.config_entries"] = config_entries

    core = types.ModuleType("homeassistant.core")

    class SupportsResponse(Enum):
        NONE = "none"
        OPTIONAL = "optional"
        ONLY = "only"

    class HomeAssistantError(Exception):
        pass

    core.HomeAssistant = object
    core.HomeAssistantError = HomeAssistantError
    core.SupportsResponse = SupportsResponse
    sys.modules["homeassistant.core"] = core

    helpers = package("homeassistant.helpers")
    cv = types.SimpleNamespace(string=lambda value: value if isinstance(value, str) else (_ for _ in ()).throw(FakeInvalid("expected string")))
    helpers.config_validation = cv
    for name in ("area_registry", "device_registry", "entity_registry"):
        module = types.ModuleType(f"homeassistant.helpers.{name}")
        module.async_get = lambda hass, attr=name: getattr(hass, attr)
        setattr(helpers, name, module)
        sys.modules[module.__name__] = module
    intent = types.ModuleType("homeassistant.helpers.intent")
    intent.IntentHandler = type("IntentHandler", (), {})
    intent.Intent = object
    intent.IntentResponse = object
    intent.IntentHandleError = type("IntentHandleError", (Exception,), {})
    intent.async_register = lambda hass, handler: None
    helpers.intent = intent
    sys.modules[intent.__name__] = intent
    event = types.ModuleType("homeassistant.helpers.event")
    event.async_track_point_in_time = lambda hass, callback, when: (lambda: None)
    sys.modules[event.__name__] = event

    storage = types.ModuleType("homeassistant.helpers.storage")

    class Store:
        def __init__(self, hass, version, key):
            self.hass = hass

        async def async_load(self):
            return deepcopy(self.hass._stored)

        async def async_save(self, value):
            self.hass._stored = deepcopy(value)

    storage.Store = Store
    sys.modules[storage.__name__] = storage
    ha.util = util
    ha.config_entries = config_entries
    ha.core = core
    ha.helpers = helpers
    return SupportsResponse, HomeAssistantError, FakeInvalid


SupportsResponse, HomeAssistantError, FakeInvalid = install_test_shims()
MODULE_PATH = Path(__file__).parents[1] / "custom_components" / "magic_timer"
sys.path.insert(0, str(MODULE_PATH.parent))
integration = importlib.import_module("magic_timer")


class FakeAreaRegistry:
    def async_get_or_create(self, name):
        return SimpleNamespace(id=name)


class FakeEntityRegistry:
    def async_get_or_create(self, **kwargs):
        return None

    def async_update_entity(self, *args, **kwargs):
        return None


class FakeServices:
    def __init__(self):
        self.handlers = {}

    def async_register(self, domain, service, handler, schema=None, supports_response=SupportsResponse.NONE):
        self.handlers[(domain, service)] = (handler, schema, supports_response)

    def async_remove(self, domain, service):
        self.handlers.pop((domain, service), None)

    async def async_call(self, domain, service, data=None, *, return_response=False):
        handler, schema, response_mode = self.handlers[(domain, service)]
        if return_response and response_mode is SupportsResponse.NONE:
            raise AssertionError("service does not declare response support")
        call_data = schema(data or {}) if schema else (data or {})
        result = await handler(SimpleNamespace(data=call_data))
        return result if return_response else None


class MagicTimerServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hass = SimpleNamespace(
            data={},
            services=FakeServices(),
            area_registry=FakeAreaRegistry(),
            entity_registry=FakeEntityRegistry(),
            _stored=[],
            bus=SimpleNamespace(async_fire=lambda *args, **kwargs: None),
        )
        entry = SimpleNamespace(data={}, options={})
        self.assertTrue(await integration.async_setup_entry(self.hass, entry))

    async def test_list_response_is_available_with_return_response(self):
        timer = {
            "id": "stable-id",
            "start_time": "2026-12-15T10:00:00+00:00",
            "end_time": "2026-12-15T10:05:00+00:00",
            "message": "Tea",
            "area": "Kitchen",
        }
        self.hass.data["magic_timer"]["active_timers"][timer["id"]] = timer

        response = await self.hass.services.async_call(
            "magic_timer", "list_timers", {}, return_response=True
        )

        self.assertEqual(response["count"], 1)
        self.assertIn("1 active timer", response["message"])
        self.assertEqual(response["timers"], [timer])
        self.assertEqual(
            self.hass.services.handlers[("magic_timer", "list_timers")][2],
            SupportsResponse.ONLY,
        )

    async def test_list_empty(self):
        response = await self.hass.services.async_call(
            "magic_timer", "list_timers", {}, return_response=True
        )
        self.assertEqual(response["count"], 0)
        self.assertEqual(response["timers"], [])
        self.assertEqual(response["message"], "0 active timers.")

    async def test_delete_one_by_stable_id_and_persist(self):
        timer = {"id": "remove-me", "message": "Tea", "area": "Kitchen", "start_time": "start", "end_time": "end"}
        kept = {"id": "keep-me", "message": "Cake", "area": "Kitchen", "start_time": "start", "end_time": "later"}
        active = self.hass.data["magic_timer"]["active_timers"]
        active.update({timer["id"]: timer, kept["id"]: kept})
        cancelled = []
        self.hass.data["magic_timer"]["scheduled_timers"][timer["id"]] = lambda: cancelled.append(True)

        response = await self.hass.services.async_call(
            "magic_timer", "delete_timer", {"timer_id": timer["id"]},
            return_response=True,
        )

        self.assertEqual(response["timer_id"], timer["id"])
        self.assertIn("deleted", response["message"])
        self.assertEqual(active, {kept["id"]: kept})
        self.assertEqual(self.hass._stored, [kept])
        self.assertEqual(cancelled, [True])

    async def test_unknown_id_is_a_clear_service_error(self):
        with self.assertRaisesRegex(HomeAssistantError, "No active Magic Timer found"):
            await self.hass.services.async_call(
                "magic_timer", "delete_timer", {"timer_id": "missing"}
            )

    async def test_empty_id_fails_validation(self):
        with self.assertRaisesRegex(FakeInvalid, "must not be empty"):
            await self.hass.services.async_call(
                "magic_timer", "delete_timer", {"timer_id": "   "}
            )

    async def test_unload_cancels_scheduled_timer_callbacks(self):
        cancelled = []
        scheduled = self.hass.data["magic_timer"]["scheduled_timers"]
        scheduled["timer-id"] = lambda: cancelled.append(True)

        await integration.async_unload_entry(self.hass, SimpleNamespace())

        self.assertEqual(cancelled, [True])
        self.assertEqual(scheduled, {})

    async def test_legacy_timers_get_persisted_stable_ids(self):
        self.hass._stored = [{"start_time": "2099-01-01T00:00:00+00:00", "end_time": "2099-01-01T00:01:00+00:00", "message": "legacy", "area": "Global"}]
        await integration.async_unload_entry(self.hass, SimpleNamespace())
        self.hass.services = FakeServices()
        await integration.async_setup_entry(self.hass, SimpleNamespace(data={}, options={}))
        stored = self.hass._stored
        migrated_id = stored[0]["id"]
        self.assertTrue(migrated_id)
        self.assertIn(migrated_id, self.hass.data["magic_timer"]["active_timers"])

        await integration.async_unload_entry(self.hass, SimpleNamespace())
        self.hass.services = FakeServices()
        await integration.async_setup_entry(self.hass, SimpleNamespace(data={}, options={}))
        self.assertIn(migrated_id, self.hass.data["magic_timer"]["active_timers"])


if __name__ == "__main__":
    unittest.main()

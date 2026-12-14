"""What was eaten today: the meals' day sums in the ledger, and the sensors for them."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus
from zoneinfo import ZoneInfo

import pytest
from homeassistant.const import UnitOfMass
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_conversion import MassConverter

from custom_components.life_dashboard.history import Ledger, apply_payload
from custom_components.life_dashboard.nutrition import NUTRITION_SENSORS, nutrition_updates
from custom_components.life_dashboard.payload import NUTRIENTS, SENSOR_SPECS
from custom_components.life_dashboard.statistics import _DAY_UNITS, _NAMES, _UNIT_CLASSES

from .test_sensor import _post, entry, loaded  # noqa: F401  fixtures, used by name

AMSTERDAM = ZoneInfo("Europe/Amsterdam")


def _meal(uuid: str, end: str, **fields) -> dict:
    return {"uuid": uuid, "start_time": end, "end_time": end, **fields}


def _payload(*meals: dict, **extra) -> dict:
    return {
        "timestamp": "2026-11-18T12:00:00Z",
        "app_version": "1.30.1",
        "source": "health_connect",
        "nutrition": list(meals),
        **extra,
    }


def test_meals_sum_per_day_and_each_nutrient_on_its_own() -> None:
    ledger = Ledger()
    change = apply_payload(
        ledger,
        _payload(
            _meal(
                "a",
                "2026-11-18T07:30:00Z",
                calories=450.0,
                protein_grams=25.0,
                carbs_grams=60.0,
                fat_grams=12.0,
            ),
            # Only calories: the other three sums leave it out.
            _meal("b", "2026-11-18T11:00:00Z", calories=120.5),
            # 23:30 UTC is already the next day in Amsterdam.
            _meal("c", "2026-11-18T23:30:00Z", calories=200.0, protein_grams=10.0),
        ),
        tz=AMSTERDAM,
    )
    assert ledger.day_totals("nutrition_calories") == {"2026-11-18": 570.5, "2026-11-19": 200.0}
    assert ledger.day_totals("nutrition_protein") == {"2026-11-18": 25.0, "2026-11-19": 10.0}
    assert ledger.day_totals("nutrition_carbs") == {"2026-11-18": 60.0}
    assert ledger.day_totals("nutrition_fat") == {"2026-11-18": 12.0}
    assert set(change.day_keys) == {
        "nutrition_calories",
        "nutrition_protein",
        "nutrition_carbs",
        "nutrition_fat",
    }


def test_a_meal_sent_again_or_edited_replaces_its_own_share() -> None:
    ledger = Ledger()
    meal = _meal("a", "2026-11-18T07:30:00Z", calories=450.0, protein_grams=25.0)
    apply_payload(ledger, _payload(meal), tz=AMSTERDAM)
    apply_payload(ledger, _payload(meal), tz=AMSTERDAM)
    assert ledger.day_totals("nutrition_calories") == {"2026-11-18": 450.0}
    edited = {**meal, "calories": 500.0}
    apply_payload(ledger, _payload(edited), tz=AMSTERDAM)
    assert ledger.day_totals("nutrition_calories") == {"2026-11-18": 500.0}
    assert ledger.day_totals("nutrition_protein") == {"2026-11-18": 25.0}


def test_a_deleted_meal_leaves_all_four_sums() -> None:
    ledger = Ledger()
    apply_payload(
        ledger,
        _payload(
            _meal(
                "a",
                "2026-11-18T07:30:00Z",
                calories=450.0,
                protein_grams=25.0,
                carbs_grams=60.0,
                fat_grams=12.0,
            ),
            _meal("b", "2026-11-18T12:00:00Z", calories=300.0, fat_grams=8.0),
        ),
        tz=AMSTERDAM,
    )
    change = apply_payload(
        ledger,
        _payload(deleted_records=[{"type": "nutrition", "uuid": "a"}]),
        tz=AMSTERDAM,
    )
    assert ledger.day_totals("nutrition_calories") == {"2026-11-18": 300.0}
    assert ledger.day_totals("nutrition_fat") == {"2026-11-18": 8.0}
    # A day the meal left with nothing stays at 0, so its rows don't jump.
    assert ledger.day_totals("nutrition_protein") == {"2026-11-18": 0.0}
    assert ledger.day_totals("nutrition_carbs") == {"2026-11-18": 0.0}
    assert set(change.day_keys) == {
        "nutrition_calories",
        "nutrition_protein",
        "nutrition_carbs",
        "nutrition_fat",
    }


def test_unreadable_meals_are_skipped() -> None:
    ledger = Ledger()
    apply_payload(
        ledger,
        _payload(
            _meal("a", "not a time", calories=450.0),
            _meal("b", "2026-11-18T07:30:00Z", calories="lots"),
            {"calories": 100.0},
            "a meal",
        ),
        tz=AMSTERDAM,
    )
    assert ledger.day_totals("nutrition_calories") == {}


def test_updates_only_for_a_phone_that_sent_meals_and_zero_on_a_day_without() -> None:
    today = date(2026, 11, 18)
    sums: dict[str, dict[str, float]] = {}
    assert nutrition_updates(lambda key: sums.get(key, {}), today=today, tz=AMSTERDAM) == []

    sums = {"nutrition_calories": {"2026-11-17": 1800.0, "2026-11-18": 650.25}}
    updates = nutrition_updates(lambda key: sums.get(key, {}), today=today, tz=AMSTERDAM)
    assert [(u.key, u.value) for u in updates] == [("calories_eaten_today", 650.2)]
    assert updates[0].attributes == {"date": "2026-11-18"}
    assert updates[0].last_reset == datetime(2026, 11, 18, tzinfo=AMSTERDAM)

    # The next day: the sensors that exist read 0 instead of keeping yesterday.
    updates = nutrition_updates(
        lambda key: sums.get(key, {}),
        today=today + timedelta(days=1),
        tz=AMSTERDAM,
        known=frozenset({"calories_eaten_today", "protein_today"}),
    )
    assert [(u.key, u.value) for u in updates] == [
        ("calories_eaten_today", 0.0),
        ("protein_today", 0.0),
    ]


def test_every_sum_has_a_statistic_unit() -> None:
    for ledger_key in NUTRITION_SENSORS.values():
        assert ledger_key in _DAY_UNITS
        assert _UNIT_CLASSES[_DAY_UNITS[ledger_key]] in ("energy", "mass")


async def test_the_sensors_from_a_sync(
    hass: HomeAssistant,
    hass_client_no_auth,
    loaded,  # noqa: F811
    freezer,
) -> None:
    freezer.move_to(datetime(2026, 11, 18, 12, 0, tzinfo=UTC))
    client = await hass_client_no_auth()
    payload = _payload(
        _meal(
            "a",
            "2026-11-18T07:30:00Z",
            calories=450.0,
            protein_grams=25.0,
            carbs_grams=60.0,
            fat_grams=12.0,
        ),
        _meal(
            "b",
            "2026-11-18T11:00:00Z",
            calories=320.0,
            protein_grams=30.0,
            carbs_grams=5.0,
            fat_grams=18.0,
        ),
        # Yesterday's dinner counts for yesterday, not for today.
        _meal("c", "2026-11-17T18:00:00Z", calories=700.0, protein_grams=40.0),
    )
    assert await _post(client, payload) == HTTPStatus.OK
    await hass.async_block_till_done()

    eaten = hass.states.get("sensor.owen_s_pixel_calories_eaten_today")
    assert eaten.state == "770.0"
    assert eaten.attributes["unit_of_measurement"] == "kcal"
    assert eaten.attributes["date"] == "2026-11-18"
    assert "state_class" not in eaten.attributes
    assert hass.states.get("sensor.owen_s_pixel_protein_today").state == "55.0"
    assert hass.states.get("sensor.owen_s_pixel_carbs_today").state == "65.0"
    assert hass.states.get("sensor.owen_s_pixel_fat_today").state == "30.0"

    # A second sync with only a snack adds to the day; the meals before stay counted.
    assert (
        await _post(client, _payload(_meal("d", "2026-11-18T11:45:00Z", calories=80.0)))
        == HTTPStatus.OK
    )
    await hass.async_block_till_done()
    assert hass.states.get("sensor.owen_s_pixel_calories_eaten_today").state == "850.0"
    assert hass.states.get("sensor.owen_s_pixel_protein_today").state == "55.0"


# The nutrient keys of a meal in the protocol (spec/payload.md, Nutrition and mindfulness).
PROTOCOL_NUTRIENTS = (
    "energy_from_fat_kcal",
    "dietary_fibre_g",
    "sugars_g",
    "saturated_fat_g",
    "monounsaturated_fat_g",
    "polyunsaturated_fat_g",
    "unsaturated_fat_g",
    "trans_fat_g",
    "cholesterol_mg",
    "sodium_mg",
    "potassium_mg",
    "calcium_mg",
    "chloride_mg",
    "chromium_mcg",
    "copper_mg",
    "iodine_mcg",
    "iron_mg",
    "magnesium_mg",
    "manganese_mg",
    "molybdenum_mcg",
    "phosphorus_mg",
    "selenium_mcg",
    "zinc_mg",
    "vitamin_a_mcg",
    "vitamin_b6_mg",
    "vitamin_b12_mcg",
    "vitamin_c_mg",
    "vitamin_d_mcg",
    "vitamin_e_mg",
    "vitamin_k_mcg",
    "thiamin_mg",
    "riboflavin_mg",
    "niacin_mg",
    "pantothenic_acid_mg",
    "biotin_mcg",
    "folate_mcg",
    "folic_acid_mcg",
    "caffeine_mg",
)


def test_every_nutrient_of_the_protocol_has_a_sum_but_energy_from_fat() -> None:
    assert [n.meal_field for n in NUTRIENTS] == [
        key for key in PROTOCOL_NUTRIENTS if key != "energy_from_fat_kcal"
    ]
    suffix_units = {"g": "g", "mg": "mg", "mcg": UnitOfMass.MICROGRAMS}
    for nutrient in NUTRIENTS:
        assert nutrient.unit == suffix_units[nutrient.meal_field.rsplit("_", 1)[1]]
        spec = SENSOR_SPECS[nutrient.key]
        assert (spec.unit, spec.precision, spec.enabled) == (
            nutrient.unit,
            nutrient.precision,
            nutrient.enabled,
        )
        # Its statistic writes the history, so the recorder must not compile one as well.
        assert spec.state_class is None
        assert NUTRITION_SENSORS[nutrient.key] == nutrient.ledger_key
        assert _DAY_UNITS[nutrient.ledger_key] == nutrient.unit
        assert _NAMES[nutrient.ledger_key] == nutrient.statistic_name


def test_the_label_nutrients_are_on_and_the_vitamins_and_minerals_off() -> None:
    on = {n.key for n in NUTRIENTS if n.enabled}
    assert on == {
        "dietary_fibre_today",
        "sugars_today",
        "saturated_fat_today",
        "monounsaturated_fat_today",
        "polyunsaturated_fat_today",
        "trans_fat_today",
        "cholesterol_today",
        "sodium_today",
        "potassium_today",
        "caffeine_today",
    }


def test_mg_and_micrograms_are_mass_the_recorder_converts() -> None:
    """A statistics graph can then show sodium in g, or vitamin D in mg."""
    assert UnitOfMass.MICROGRAMS == "\u03bcg"
    for unit in ("mg", UnitOfMass.MICROGRAMS):
        assert _UNIT_CLASSES[unit] == MassConverter.UNIT_CLASS
        assert unit in MassConverter.VALID_UNITS


def test_the_nutrients_sum_per_day_and_a_meal_replaces_its_own_share() -> None:
    ledger = Ledger()
    change = apply_payload(
        ledger,
        _payload(
            _meal(
                "a",
                "2026-11-18T07:30:00Z",
                calories=450.0,
                dietary_fibre_g=6.2,
                sodium_mg=180.0,
                vitamin_d_mcg=2.5,
                # Not something eaten, so it has no sum.
                energy_from_fat_kcal=108.0,
            ),
            _meal("b", "2026-11-18T12:00:00Z", dietary_fibre_g=3.1, sodium_mg=420.0),
            # 23:30 UTC is already the next day in Amsterdam.
            _meal("c", "2026-11-18T23:30:00Z", sodium_mg=90.0),
            # A real zero is kept.
            _meal("d", "2026-11-18T13:00:00Z", trans_fat_g=0.0),
        ),
        tz=AMSTERDAM,
    )
    assert ledger.day_totals("nutrition_dietary_fibre") == pytest.approx({"2026-11-18": 9.3})
    assert ledger.day_totals("nutrition_sodium") == {"2026-11-18": 600.0, "2026-11-19": 90.0}
    assert ledger.day_totals("nutrition_vitamin_d") == {"2026-11-18": 2.5}
    assert ledger.day_totals("nutrition_trans_fat") == {"2026-11-18": 0.0}
    assert ledger.day_totals("nutrition_sugars") == {}
    assert not any("energy_from_fat" in key for key in change.day_keys)
    assert set(change.day_keys) == {
        "nutrition_calories",
        "nutrition_dietary_fibre",
        "nutrition_sodium",
        "nutrition_vitamin_d",
        "nutrition_trans_fat",
    }

    # Sent again, the meal counts once; edited, its new figures replace the old.
    edited = _meal("b", "2026-11-18T12:00:00Z", dietary_fibre_g=4.0, sodium_mg=400.0)
    apply_payload(ledger, _payload(edited, edited), tz=AMSTERDAM)
    assert ledger.day_totals("nutrition_dietary_fibre") == pytest.approx({"2026-11-18": 10.2})
    assert ledger.day_totals("nutrition_sodium") == {"2026-11-18": 580.0, "2026-11-19": 90.0}

    # Deleted, it leaves every sum it was in.
    apply_payload(
        ledger, _payload(deleted_records=[{"type": "nutrition", "uuid": "a"}]), tz=AMSTERDAM
    )
    assert ledger.day_totals("nutrition_dietary_fibre") == {"2026-11-18": 4.0}
    assert ledger.day_totals("nutrition_vitamin_d") == {"2026-11-18": 0.0}


def test_a_nutrient_gets_its_sensor_once_a_meal_carried_it() -> None:
    today = date(2026, 11, 18)
    ledger = Ledger()
    apply_payload(
        ledger,
        _payload(_meal("a", "2026-11-18T07:30:00Z", calories=450.0, protein_grams=25.0)),
        tz=AMSTERDAM,
    )
    updates = nutrition_updates(ledger.day_totals, today=today, tz=AMSTERDAM)
    # A meal without fiber or sodium makes no sensor for them.
    assert [u.key for u in updates] == ["calories_eaten_today", "protein_today"]

    apply_payload(
        ledger,
        _payload(_meal("b", "2026-11-18T12:00:00Z", dietary_fibre_g=6.25, sodium_mg=180.4)),
        tz=AMSTERDAM,
    )
    updates = {u.key: u for u in nutrition_updates(ledger.day_totals, today=today, tz=AMSTERDAM)}
    assert set(updates) == {
        "calories_eaten_today",
        "protein_today",
        "dietary_fibre_today",
        "sodium_today",
    }
    assert updates["dietary_fibre_today"].value == 6.2
    assert updates["sodium_today"].value == 180.4
    assert updates["sodium_today"].attributes == {"date": "2026-11-18"}
    assert updates["sodium_today"].last_reset == datetime(2026, 11, 18, tzinfo=AMSTERDAM)

    # The next day, without meals, they read 0.
    tomorrow = nutrition_updates(
        ledger.day_totals,
        today=today + timedelta(days=1),
        tz=AMSTERDAM,
        known=frozenset(updates),
    )
    assert {u.key: u.value for u in tomorrow} == dict.fromkeys(updates, 0.0)


async def test_the_nutrient_sensors_from_a_sync(
    hass: HomeAssistant,
    hass_client_no_auth,
    loaded,  # noqa: F811
    freezer,
    entity_registry: er.EntityRegistry,
) -> None:
    freezer.move_to(datetime(2026, 11, 18, 12, 0, tzinfo=UTC))
    client = await hass_client_no_auth()
    payload = _payload(
        _meal(
            "a",
            "2026-11-18T07:30:00Z",
            calories=450.0,
            dietary_fibre_g=6.2,
            sodium_mg=180.0,
            iron_mg=2.4,
        ),
        _meal("b", "2026-11-18T11:00:00Z", dietary_fibre_g=3.0, sodium_mg=420.0),
    )
    assert await _post(client, payload) == HTTPStatus.OK
    await hass.async_block_till_done()

    fiber = hass.states.get("sensor.owen_s_pixel_fiber_today")
    assert fiber.state == "9.2"
    assert fiber.attributes["unit_of_measurement"] == "g"
    assert "state_class" not in fiber.attributes
    sodium = hass.states.get("sensor.owen_s_pixel_sodium_today")
    assert (sodium.state, sodium.attributes["unit_of_measurement"]) == ("600.0", "mg")
    assert entity_registry.async_get("sensor.owen_s_pixel_fiber_today").disabled_by is None
    # Iron is there, but off until the user turns it on.
    iron = entity_registry.async_get("sensor.owen_s_pixel_iron_today")
    assert iron.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get("sensor.owen_s_pixel_iron_today") is None
    # Nothing for what no meal carried.
    assert hass.states.get("sensor.owen_s_pixel_sugars_today") is None
    assert entity_registry.async_get("sensor.owen_s_pixel_sugars_today") is None


def test_a_meal_sent_again_with_history_adds_its_nutrients_once() -> None:
    """A meal kept before the nutrients were known gets them from Send history."""
    ledger = Ledger()
    meal = _meal("a", "2026-11-18T07:30:00Z", calories=450.0)
    apply_payload(ledger, _payload(meal), tz=AMSTERDAM)
    again = {**meal, "dietary_fibre_g": 6.2, "sodium_mg": 180.0}
    for _ in range(2):
        apply_payload(ledger, _payload(again, backfill=True), tz=AMSTERDAM)
    assert ledger.day_totals("nutrition_calories") == {"2026-11-18": 450.0}
    assert ledger.day_totals("nutrition_dietary_fibre") == {"2026-11-18": 6.2}
    assert ledger.day_totals("nutrition_sodium") == {"2026-11-18": 180.0}

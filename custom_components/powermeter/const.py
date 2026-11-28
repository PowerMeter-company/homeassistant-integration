"""Constants for the PowerMeter integration."""

from datetime import timedelta

DOMAIN = "powermeter"
CONF_CONNECTION = "connection"
CONF_BASE_URL = "base_url"
CONF_THREE_PHASE = "three_phase"
CONF_MODEL = "model"
CONF_HAS_BATTERY = "has_battery"
CONNECTION_CLOUD = "cloud"
CONNECTION_LOCAL = "local"
CLOUD_BASE_URL = "https://api.powermeter.info"

MODEL_UNSPECIFIED = "unspecified"
MODELS = {
    MODEL_UNSPECIFIED: False,
    "home_edition": False,
    "green_edition": False,
    "home_trifase": False,
    "green_trifase": False,
    "professional_xl": True,
    "home_vision": True,
    "green_vision": True,
    "business": True,
    "green_business": True,
    "professional": True,
    "green_professional": True,
    "one": False,
    "trifase_domestico": False,
    "tre_linee_separate": True,
    "tre_linee_separate_green": False,
    "trifase_domestico_green": True,
}
MODEL_ALIASES = {
    "home_edition_v1": "home_edition",
    "home_edition_plus": "home_edition",
    "green_edition_v1": "green_edition",
    "green_edition_plus": "green_edition",
    "green_professional_xl": "green_professional",
    "professional_differenziatore": "professional",
    "professional_600": "professional",
    "green_professional_600": "green_professional",
}
UPDATE_INTERVAL = timedelta(seconds=30)
MAX_SAMPLE_AGE = 300
MAX_FUTURE_SKEW = 30

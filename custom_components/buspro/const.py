"""Constants for the HDL Buspro integration."""

DOMAIN = "buspro"
DATA_BUSPRO = DOMAIN

CONF_HOST = "host"
CONF_PORT = "port"
DEFAULT_PORT = 6000

SIGNAL_CONNECTION_CHANGED = f"{DOMAIN}_connection_changed"

DEFAULT_SCENE_NAME = "BUSPRO SCENE"
DEFAULT_SEND_MESSAGE_NAME = "BUSPRO MESSAGE"

SERVICE_BUSPRO_SEND_MESSAGE = "send_message"
SERVICE_BUSPRO_ACTIVATE_SCENE = "activate_scene"
SERVICE_BUSPRO_UNIVERSAL_SWITCH = "set_universal_switch"

SERVICE_BUSPRO_ATTR_OPERATE_CODE = "operate_code"
SERVICE_BUSPRO_ATTR_ADDRESS = "address"
SERVICE_BUSPRO_ATTR_PAYLOAD = "payload"
SERVICE_BUSPRO_ATTR_SCENE_ADDRESS = "scene_address"
SERVICE_BUSPRO_ATTR_SWITCH_NUMBER = "switch_number"
SERVICE_BUSPRO_ATTR_STATUS = "status"

# Entities imported from the YAML platforms are stored in the config entry options under this key,
# as {platform: [entity config, ...]}.
CONF_ENTITIES = "entities"
ISSUE_YAML_MIGRATED = "yaml_migrated"

# Entities added in the user interface (Settings > Devices & services > Buspro > Configure). Same layout as
# CONF_ENTITIES. They are kept apart so that the YAML import, which replaces CONF_ENTITIES, never removes them.
CONF_UI_ENTITIES = "ui_entities"

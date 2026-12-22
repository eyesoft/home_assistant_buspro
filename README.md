# HDL Buspro

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)

The HDL Buspro integration allows you to control your HDL Buspro system from Home Assistant.

## Installation
Under HACS -> Integrations, add custom repository "https://github.com/eyesoft/home_assistant_buspro/" with Category "Integration". Select the integration named "HDL Buspro" and download it.

Restart Home Assistant.

Go to Settings > Integrations and Add Integration "HDL Buspro". Type in IP address and port number of the gateway.

## Devices

Entities with the same `subnet.device` address (for example `1.74.1`, `1.74.2` and a sensor on `1.74`) belong to the same HDL module, and are shown as one device in Home Assistant. There is also a "Buspro gateway" device that the module devices are connected to.

The entities in your `configuration.yaml` are imported into the integration the first time Home Assistant starts with this version. Nothing needs to be changed: entity IDs, names and history are kept, and the entities are attached to their devices. A repair notice tells you which platforms were imported.

- The YAML is still read at every start, and replaces the imported entities of that platform. Edit the YAML, or remove the platform from it when you are done.
- Once a platform is removed from `configuration.yaml`, the imported entities stay.
- A device is named after the words its entity names have in common ("Stue taklys" and "Stue vegg" give "Stue (1.89)"), otherwise "Buspro 1.89". Rename it in Home Assistant if you like; the name you set is kept.
- A `buspro:` block with `host` and `port` in `configuration.yaml` is imported as the gateway if no gateway has been added in the UI.

### Adding, editing and removing entities in the user interface

Go to Settings > Devices & services > Buspro > Configure, choose *Add entity* and pick the type (light, switch, binary sensor, sensor or floor heating). Enter the address and a name; the entity is attached to the device for its `subnet.device`, which is created if it does not exist. *Edit entity* changes the name and settings of an entity (the address and type cannot be changed; remove the entity and add it again for that). *Remove entity* removes entities (a removed entity stays as unavailable in Home Assistant until you delete it there). Edit and remove work for all entities, both the ones added here and the ones imported from YAML.

Entities added in the user interface are kept apart from the YAML import, so they are never replaced by it. While a platform is still in `configuration.yaml`, the YAML replaces the imported entities of that platform at every start, so changes and removals of those are undone; remove the platform from the YAML to manage them in the user interface.

### Removing the YAML configuration

Once the entities have been imported, the YAML is no longer needed. To move over to managing everything in the user interface:

1. Restart Home Assistant once with this version and check that all entities and devices look right.
2. Keep a copy of your YAML files (for example `lights.yaml`) before deleting anything.
3. Remove one platform at a time (`light:`, `switch:`, ...) from `configuration.yaml`, restart, and check that the entities are still there. Remove the `buspro:` gateway block last.

Entity IDs, history and devices are kept, because the unique IDs are based on the addresses. From then on, use Settings > Devices & services > Buspro > Configure to add, edit and remove entities.

You can put the YAML back at any time. It is imported again at the next start and replaces the imported entities of that platform with what is in the file, so edits and removals you made to imported entities in the user interface are overwritten, and removed ones come back. Entities added in the user interface are not affected.

## Configuration

#### Light platform
   
To use your Buspro light in your installation, add the following to your configuration.yaml file: 

```yaml
light:
  - platform: buspro
    running_time: 3
    devices:
      1.89.1:
        name: Living Room Light
        running_time: 5
      1.89.2:
        name: Front Door Light
        dimmable: False
```
+ **running_time** _(int) (Optional)_: Default running time in seconds for all devices. Running time is 0 seconds if not set.
+ **devices** _(Required)_: A list of devices to set up
  + **X.X.X** _(Required)_: The address of the device on the format `<subnet ID>.<device ID>.<channel number>`
    + **name** _(string) (Required)_: The name of the device
    + **running_time** _(int) (Optional)_: The running time in seconds for the device. If omitted, the default running time for all devices is used.
    + **dimmable** _(boolean) (Optional)_: Is the device dimmable? Default is True. 

#### Switch platform

To use your Buspro switch in your installation, add the following to your configuration.yaml file: 

```yaml
switch:
  - platform: buspro
    devices:
      1.89.1:
        name: Living Room Switch
      1.89.2:
        name: Front Door Switch
```
+ **devices** _(Required)_: A list of devices to set up
  + **X.X.X** _(Required)_: The address of the device on the format `<subnet ID>.<device ID>.<channel number>`
    + **name** _(string) (Required)_: The name of the device

#### Sensor platform

To use your Buspro sensor in your installation, add the following to your configuration.yaml file: 

```yaml
sensor:
  - platform: buspro
    devices:
      - address: 1.74
        name: Living Room
        type: temperature
        unit_of_measurement: °C
        device_class: temperature
        device: dlp
      - address: 1.74
        name: Front Door
        type: illuminance
        unit_of_measurement: lux
```
+ **devices** _(Required)_: A list of devices to set up
  + **address** _(string) (Required)_: The address of the sensor device on the format `<subnet ID>.<device ID>`
  + **name** _(string) (Required)_: The name of the device
  + **type** _(string) (Required)_: Type of sensor to monitor. 
    + Available sensors: 
     + temperature
     + illuminance
  + **unit_of_measurement** _(string) (Optional)_: text to be displayed as unit of measurement
  + **device_class** _(string) (Optional)_: HASS device class e.g., "temperature" 
  (https://www.home-assistant.io/components/sensor/)
  + **device** _(string) (Optional)_: The type of sensor device:
    + dlp 

#### Binary sensor platform

To use your Buspro binary sensor in your installation, add the following to your configuration.yaml file: 

```yaml
binary_sensor:
  - platform: buspro
    devices:
      - address: 1.74
        name: Living Room
        type: motion
        device_class: motion
      - address: 1.74.100
        name: Front Door
        type: universal_switch
      - address: 1.75.3
        name: Kitchen switch
        type: single_channel
```
+ **devices** _(Required)_: A list of devices to set up
  + **address** _(string) (Required)_: The address of the sensor device on the format `<subnet ID>.<device ID>`. If 
  'type' = 'universal_switch' universal switch number must be appended to the address. 
  + **name** _(string) (Required)_: The name of the device
  + **type** _(string) (Required)_: Type of sensor to monitor. 
    + Available sensors: 
      + motion 
      + dry_contact_1 
      + dry_contact_2
      + universal_switch
      + single_channel
  + **device_class** _(string) (Optional)_: HASS device class e.g., "motion" 
  (https://www.home-assistant.io/components/binary_sensor/)

#### Climate platform

To use your Buspro panel climate control in your installation, add the following to your configuration.yaml file: 

```yaml
climate:
  - platform: buspro
    devices:
      - address: 1.74
        name: Living Room
        preset_modes: 
          - none
          - away
          - home
          - sleep
      - address: 1.74
        name: Front Door
```
+ **devices** _(Required)_: A list of devices to set up
  + **address** _(string) (Required)_: The address of the sensor device on the format `<subnet ID>.<device ID>`
  + **name** _(string) (Required)_: The name of the device
  + **preset_modes** _(list) (Optional)_: List of supported preset modes. Preset mode selection is disabled if not set. Possible values are shown in table below. Corresponding modes must be enabled in HDL (Floor Heating > Working Settings > Mode).
    
| HA preset mode | HDL mode |
|:--------------:|:--------:|
|      none      |  Normal  |
|      away      |   Away   |
|      home      |   Day    |
|     sleep      |  Night   |


---
## Services

#### Sending an arbitrary message:
```
Domain: buspro
Service: send_message
Service Data: {"address": [1,74], "operate_code": [4,78], "payload": [1,100,0,3]}
```
#### Activating a scene:
```
Domain: buspro
Service: activate_scene
Service Data: {"address": [1,74], "scene_address": [3,5]}
```
#### Setting an universal switch:
```
Domain: buspro
Service: set_universal_switch
Service Data: {"address": [1,74], "switch_number": 100, "status": 1}
```

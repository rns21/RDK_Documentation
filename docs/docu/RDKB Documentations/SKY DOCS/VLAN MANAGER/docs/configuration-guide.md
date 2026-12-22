# VLAN Manager Configuration Guide

VLAN Manager is configured by data, so a new WAN topology needs no platform-specific code change:

| Source                         | Controls                                                                           |
| ------------------------------ | ---------------------------------------------------------------------------------- |
| PSM keys                       | The VLAN and Link instances: VLAN ID, type, base interface, names, lower layers    |
| `vlan_manager_conf.json`       | JSON HAL client connection (HAL enabled only)                                      |
| `config/RdkVlanManager.xml`    | The TR-181 object tree                                                             |
| Build flags                    | HAL on/off and optional features: see [build variants](architecture/component-diagram.md#7-build-variants) |

---

## Configuration flow

```mermaid
flowchart LR
    SRC["VLAN source<br/>(factory default, VLAN discovery<br/>or boot-time configuration)"] -->|"writes"| PSM["PSM keys<br/>dmsb.vlanmanager.* / dmsb.ethlink.*"]
    PSM -->|"read at startup"| VM["VLAN Manager<br/>VLAN and Link tables"]
    WM["WAN Manager"] -->|"Enable=true"| VM
    VM -->|"creates interface"| LNX["Linux (ip link, brctl, tc) or HAL"]
    VM -->|"VlanStatus Up/Down"| WM
```

VLAN discovery and boot-time configuration are outside this repository. They only need to write the resolved `vlanid`, `tpid` and type to the per-entry PSM keys below.

> [!NOTE]
> VLAN Manager does not create anything at boot. It loads the entries and waits for `Enable=true`, which is normally set by WAN Manager.

> [!WARNING]
> **Configuration-specific:** setting `Enable` to the value it already has is ignored. If `dmsb.vlanmanager.<n>.VlanEnable` is `TRUE`, a later `Enable=true` from WAN Manager does nothing and the interface is never created. Keep `VlanEnable` `FALSE` for entries that WAN Manager enables.

---

## PSM keys

All keys are indexed by the 1-based instance number `<n>`. Loaded by `vlan_internal.c` and `ethernet_internal.c`.

### VLAN termination

| Key                                    | Description                                                                                       |
| -------------------------------------- | ------------------------------------------------------------------------------------------------- |
| `dmsb.vlanmanager.ifcount`             | Number of entries                                                                                 |
| `dmsb.vlanmanager.<n>.VlanEnable`      | `TRUE`/`FALSE` initial enable state (see the warning above)                                       |
| `dmsb.vlanmanager.<n>.alias`           | Instance alias (identifier). **Not** the Linux base interface                                     |
| `dmsb.vlanmanager.<n>.name`            | Linux interface name that is created                                                              |
| `dmsb.vlanmanager.<n>.lowerlayers`     | `Device.X_RDK_Ethernet.Link.<m>`: the Link that holds markings and creates untagged interfaces    |
| `dmsb.vlanmanager.<n>.vlanid`          | `> 0` tagged; `0` with type `5` tag-0; `<= 0` otherwise untagged                                  |
| `dmsb.vlanmanager.<n>.tpid`            | Tag protocol ID (`33024` = 0x8100, `34984` = 0x88a8). Used by the HAL only                        |
| `dmsb.vlanmanager.<n>.untaggedvlantype`| Type for `vlanid <= 0` (see below). Ignored when `vlanid > 0`. Default `0` if absent              |
| `dmsb.vlanmanager.<n>.baseinterface`   | Linux parent device (for example `eth0`)                                                          |
| `dmsb.vlanmanager.<n>.path`            | WAN Manager virtual interface path that receives `VlanStatus`                                     |

### Ethernet link

| Key                                | Description                                                                                          |
| ---------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `dmsb.ethlink.ifcount`             | Number of Link entries                                                                               |
| `dmsb.ethlink.<n>.Enable`          | Initial enable state                                                                                 |
| `dmsb.ethlink.<n>.alias`           | Instance alias. Must equal the WAN Manager interface name (`dmsb.wanmanager.if.<i>.Name`) to find the marking table |
| `dmsb.ethlink.<n>.name`            | Linux name of the untagged interface                                                                 |
| `dmsb.ethlink.<n>.lowerlayers`     | Lower layer path                                                                                     |
| `dmsb.ethlink.<n>.macoffset`       | Signed offset added to the base MAC                                                                  |
| `dmsb.ethlink.<n>.baseiface`       | Parent device of the untagged interface                                                              |
| `dmsb.ethlink.<n>.path`            | WAN Manager virtual interface path that receives `VlanStatus`                                        |

---

## Interface type selection

`vlanid` picks the class; `untaggedvlantype` refines the untagged class.

```mermaid
flowchart TD
    A["VLAN entry enabled"] --> B{"vlanid > 0<br/>or type == VlanTag0?"}
    B -->|"yes"| T["Tagged path (vlan_apis.c)<br/>ip link add type vlan id N"]
    B -->|"no"| U{"untaggedvlantype"}
    U -->|"0-4"| MV["macvlan, mode private / vepa / bridge / passthru / source"]
    U -->|"6"| BR["Linux bridge: brctl addbr, addif"]
    U -->|"7"| NO["nothing created"]
    MV --> EP["Untagged path (ethernet_apis.c)"]
    BR --> EP
```

| Value | Name              | Realisation (HAL disabled)                                 |
| ----- | ----------------- | ---------------------------------------------------------- |
| 0     | `MacvlanPrivate`  | `ip link add ... type macvlan mode private` (**default**)  |
| 1     | `MacvlanVepa`     | macvlan, mode `vepa`                                       |
| 2     | `MacvlanBridge`   | macvlan, mode `bridge`                                     |
| 3     | `MacvlanPassthru` | macvlan, mode `passthru`                                   |
| 4     | `MacvlanSource`   | macvlan, mode `source`                                     |
| 5     | `VlanTag0`        | 802.1Q VLAN with ID 0 (tagged path)                        |
| 6     | `Bridge`          | `brctl addbr` / `brctl addif` (needs Bridge Utils)         |
| 7     | `Tagged`          | Set automatically when `vlanid > 0`. Do not set for untagged |

### Decision guide

| Use case                                                         | Configuration                                |
| ---------------------------------------------------------------- | -------------------------------------------- |
| Operator delivers the WAN on a tagged VLAN                       | `vlanid > 0`                                 |
| Priority-tagged frames (VID 0, PCP set) with QoS                 | `vlanid 0`, type `5` (`VlanTag0`)            |
| Untagged WAN; a bridge to which more ports can be added later    | `vlanid -1`, type `6` (`Bridge`)             |
| Untagged WAN with its own MAC, isolated from other endpoints     | `vlanid -1`, type `0` (`MacvlanPrivate`)     |
| Several virtual endpoints that must talk to each other locally   | type `2` (`MacvlanBridge`)                   |
| Deployment behind a VEPA-capable switch (hairpin)                | type `1` (`MacvlanVepa`)                     |
| One endpoint that fully owns the base interface                  | type `3` (`MacvlanPassthru`)                 |
| Restrict to a fixed set of source MACs                           | type `4` (`MacvlanSource`)                   |

> [!TIP]
> **Recommended:** use `MacvlanPrivate` (default) for an untagged WAN unless a bridge is needed. It needs only `iproute2`; `Bridge` also needs the legacy `brctl` and `ifconfig` tools.

> [!NOTE]
> Only tagged and tag-0 interfaces carry a PCP value. Bridge and macvlan types cannot be marked by VLAN Manager. The MAC of every untagged type is the PAM base MAC plus `macoffset`.

---

## Examples

The values are illustrative. `path` assumes the unified WAN Manager model.

### 1. Tagged DATA VLAN 100 on `eth0`

```bash
# Link: holds the marking table (alias = WAN Manager interface name)
psmcli set dmsb.ethlink.ifcount 1
psmcli set dmsb.ethlink.1.Enable FALSE
psmcli set dmsb.ethlink.1.alias DATA
psmcli set dmsb.ethlink.1.name wanvlan100
psmcli set dmsb.ethlink.1.baseiface eth0
psmcli set dmsb.ethlink.1.macoffset 0
psmcli set dmsb.ethlink.1.path Device.X_RDK_WanManager.Interface.1.VirtualInterface.1

# VLAN entry
psmcli set dmsb.vlanmanager.ifcount 1
psmcli set dmsb.vlanmanager.1.VlanEnable FALSE
psmcli set dmsb.vlanmanager.1.alias DATA
psmcli set dmsb.vlanmanager.1.name wanvlan100
psmcli set dmsb.vlanmanager.1.lowerlayers Device.X_RDK_Ethernet.Link.1
psmcli set dmsb.vlanmanager.1.vlanid 100
psmcli set dmsb.vlanmanager.1.tpid 33024
psmcli set dmsb.vlanmanager.1.baseinterface eth0
psmcli set dmsb.vlanmanager.1.path Device.X_RDK_WanManager.Interface.1.VirtualInterface.1
```

On `Enable=true` VLAN Manager runs `ip link add link eth0 name wanvlan100 type vlan id 100`, brings it up, sets the MAC and the egress QoS map, then sends `VlanStatus=Up`.

### 2. VLAN tag-0 (priority tagged)

Same as example 1 with:

```bash
psmcli set dmsb.vlanmanager.1.vlanid 0
psmcli set dmsb.vlanmanager.1.untaggedvlantype 5   # VlanTag0
```

### 3. Untagged WAN on a Linux bridge

Give the Link and the VLAN entry the same name.

```bash
psmcli set dmsb.ethlink.1.name brwan
psmcli set dmsb.ethlink.1.baseiface eth0
psmcli set dmsb.vlanmanager.1.name brwan
psmcli set dmsb.vlanmanager.1.vlanid -1
psmcli set dmsb.vlanmanager.1.untaggedvlantype 6   # Bridge
psmcli set dmsb.vlanmanager.1.baseinterface eth0
```

VLAN Manager runs `brctl addbr brwan`, `brctl addif brwan eth0`, sets the MAC and brings `brwan` up.

### 4. Untagged WAN on a macvlan

As example 3 with `untaggedvlantype 0` (or leave the key unset) and a non-zero `macoffset` to give the interface its own MAC. VLAN Manager runs `ip link add link eth0 name brwan type macvlan mode private`.

### Enable and verify

```bash
dmcli eRT setv Device.X_RDK_Ethernet.VLANTermination.1.Enable bool true
dmcli eRT getv Device.X_RDK_Ethernet.VLANTermination.1.Status
ip -d link show wanvlan100          # type, VLAN id, egress-qos-map
brctl show                          # Bridge type
tc filter show dev wanvlan100 egress   # TC_QOS_CLASSIFY builds
```

The runtime log shows every command that was executed with its exit code (`exec:` lines).

---

## Runtime configuration (HAL enabled)

| File / setting                                                               | Value                                                |
| ---------------------------------------------------------------------------- | ---------------------------------------------------- |
| `/etc/rdk/conf/vlan_manager_conf.json` (source `config/vlan_manager_conf.json`) | `{"hal_schema_path": "/etc/rdk/schemas/ethlinkvlanterm_hal_schema.json", "server_port": 4096}` |
| `/etc/rdk/schemas/ethlinkvlanterm_hal_schema.json` (source `hal_schema/`)    | Schema. Do not modify (stated in the schema file)    |

`server_port` must match the port of the JSON HAL server. Details: [hal-abstraction.md](components/hal-abstraction.md).

Other runtime paths: `/var/tmp/vlanmanager.pid`, `/tmp/vlanmanager_initialized` (created after startup), `/etc/debug.ini` (logger).

---

## Adding a data model parameter

1. `config/RdkVlanManager.xml`: declare the parameter, type and access.
2. `vlan_dml.c` or `ethernet_dml.c`: add the get/set handlers.
3. `vlan_apis.c` or `ethernet_apis.c`: add the backing logic.
4. `vlan_apis.h` or `ethernet_apis.h`: declare the types and functions.

---

## Notes

> [!NOTE]
> - The HAL schema defines the module `ethvlanhal`; `hal_schema/example_setParameters.json` uses `vlanhal`. Use the schema value.
> - `hal_schema/example_getSchemaResponse_msg.json` shows `/etc/sky/hal_schemas/...`. Use the path from `vlan_manager_conf.json`.
> - `deleteObject` is in the schema but the client never sends it.
> - The region-based table `dmsb.vlanmanager.cfg.*` is legacy and not documented here: see [legacy code](architecture/component-diagram.md#8-legacy-code-and-planned-removal).

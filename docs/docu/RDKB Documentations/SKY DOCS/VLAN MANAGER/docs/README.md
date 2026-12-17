# VLAN Manager

VLAN Manager (`vlan-manager`) is an RDK-B CCSP component that creates and removes VLAN interfaces and reports their status to WAN Manager. It provides two TR-181 subtrees:

- `Device.X_RDK_Ethernet.VLANTermination.{i}.` – tagged VLAN interfaces.
- `Device.X_RDK_Ethernet.Link.{i}.` – untagged links and egress priority markings (`X_RDK_Marking`).

Interfaces are created with `ip link`, or through a vendor JSON HAL server when built with `VLAN_MANAGER_HAL_ENABLED`.

---

## Where to start

1. [architecture/component-diagram.md](architecture/component-diagram.md) – layers, threads, flows, interaction with WAN Manager and other components, build variants.
2. Components:
   - [components/ssp.md](components/ssp.md) – process and bus registration
   - [components/data-model-layer.md](components/data-model-layer.md) – objects, parameters, data structures
   - [components/vlan-termination.md](components/vlan-termination.md) – tagged VLAN enable/disable
   - [components/eth-link.md](components/eth-link.md) – untagged link, markings, refresh
   - [components/hal-abstraction.md](components/hal-abstraction.md) – JSON HAL client
3. [configuration-guide.md](configuration-guide.md) – runtime config, PSM keys, integration steps.

---

## Build

Autotools. Requires an RDK-B build environment with `ccsp_common`, `rdkloggers`, `libprivilege`, `secure_wrapper`, `hal_platform`, `syscfg`, `sysevent`, and `dbus-1` ≥ 1.6.18 (plus the JSON HAL client library for HAL mode).

```bash
autoreconf -i
./configure --enable-notify   # --enable-notify defines ENABLE_SD_NOTIFY
make
```

Feature flags (`VLAN_MANAGER_HAL_ENABLED`, `WAN_MANAGER_UNIFICATION_ENABLED`, `FEATURE_MAPT`) are described in [architecture/component-diagram.md](architecture/component-diagram.md#6-build-variants).

---

## Source layout

```text
source/RdkVlanManager/                  SSP: process, bus registration
source/TR-181/include/                  vlan_apis.h, ethernet_apis.h
source/TR-181/middle_layer_src/         data model handlers, backend APIs, HAL client
config/                                 RdkVlanManager.xml, vlan_manager_conf.json
hal_schema/                             JSON HAL schema and example messages
docs/                                   this documentation
```

---

## Interfaces

| Interface           | Purpose                                                          |
| ------------------- | ---------------------------------------------------------------- |
| CCSP bus            | Component `com.cisco.spvtg.ccsp.vlanmanager`; WAN Manager access (`VlanStatus`, `Marking` table) |
| PSM                 | Saved VLAN and Link instances, read at startup                   |
| JSON HAL (TCP)      | Interface and marking requests, HAL mode only (`server_port` in the JSON config) |
| Linux (`ip link`)   | Interface creation when HAL mode is not built                    |

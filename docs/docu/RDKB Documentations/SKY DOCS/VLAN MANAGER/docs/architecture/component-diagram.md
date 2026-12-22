# VLAN Manager Architecture

## 1. Overview

VLAN Manager is an RDK-B component that owns two TR-181 subtrees:

- `Device.X_RDK_Ethernet.VLANTermination.{i}.`: tagged VLAN interfaces (and VLAN tag-0).
- `Device.X_RDK_Ethernet.Link.{i}.`: untagged links (Linux bridge or macvlan) and per-link egress priority markings.

It creates and deletes the Linux interfaces using standard Linux utilities (`ip link`, Bridge Utils `brctl`, `tc`) or, when the hardware needs it, a JSON HAL server. It then tells WAN Manager when an interface goes `Up` or `Down`.

VLAN Manager has no state machine and no network monitor. Interface status is read on demand from the kernel (`ioctl(SIOCGIFFLAGS)`, `IFF_RUNNING`) and WAN Manager is notified by a bus write.

```mermaid
graph LR
    WAN["WAN Manager"] -->|"sets Enable, X_RDK_Refresh"| VLAN["VLAN Manager"]
    VLAN -->|"VlanStatus Up/Down"| WAN
    VLAN -->|"reads Marking table"| WAN
    VLAN -->|"ip link, brctl, tc (HAL disabled)<br/>or JSON HAL (HAL enabled)"| NET["Linux interfaces"]
```

> [!TIP]
> **Recommended:** use the standard Linux utilities (HAL disabled). Use the HAL only when the hardware cannot provide the required function through them. See [hal-abstraction.md](../components/hal-abstraction.md).

---

## 2. Layers

```mermaid
graph TB
    BUS["Message bus"]

    subgraph SSP["Process (source/RdkVlanManager)"]
        MAIN["ssp_main.c / ssp_action.c<br/>startup, bus registration"]
    end

    subgraph DML["Data model (source/TR-181/middle_layer_src)"]
        PLUG["plugin_main.c / plugin_main_apis.c<br/>VlanManager_Init"]
        VDML["vlan_dml.c"]
        EDML["ethernet_dml.c"]
        VINT["vlan_internal.c<br/>PSM load"]
        EINT["ethernet_internal.c<br/>PSM load"]
    end

    subgraph API["Backend APIs"]
        VAPI["vlan_apis.c<br/>Vlan_Enable / Vlan_Disable<br/>tagged interfaces, tc rules"]
        EAPI["ethernet_apis.c<br/>EthLink_Enable / Disable / Refresh<br/>untagged interfaces, markings, WAN Manager access"]
    end

    subgraph PLAT["Platform"]
        HALC["vlan_eth_hal.c<br/>JSON HAL client"]
        LNX["ip link, brctl, tc"]
    end

    BUS <--> MAIN
    MAIN --> PLUG
    PLUG --> VINT
    PLUG --> EINT
    BUS <--> VDML
    BUS <--> EDML
    VDML --> VAPI
    EDML --> EAPI
    VAPI -->|"Vlan_SetEthLink: sets Link Enable and PriorityTagging"| EDML
    VAPI --> HALC
    VAPI --> LNX
    EAPI --> HALC
    EAPI --> LNX
```

| Layer        | Responsibility                                                                                         |
| ------------ | ------------------------------------------------------------------------------------------------------ |
| Process      | Daemon lifecycle, bus connection, component registration (section 3).                                  |
| Data model   | TR-181 get/set handlers and PSM load. See [data-model-layer.md](../components/data-model-layer.md).    |
| Backend APIs | Interface create/delete, status polling, markings, QoS, WAN Manager notification. See [vlan-termination.md](../components/vlan-termination.md) and [eth-link.md](../components/eth-link.md). |
| Platform     | Linux utilities or JSON HAL. See [hal-abstraction.md](../components/hal-abstraction.md).                |

**Key dependency.** The VLAN entry holds the configuration (VLAN ID, type, base interface), but untagged interfaces are created by the `Link` object. `Vlan_Enable` and `Vlan_Disable` find the Link named in `LowerLayers` (`Device.X_RDK_Ethernet.Link.<n>`), copy the VLAN type to it, and drive it through its set handlers. A VLAN entry therefore needs a valid `LowerLayers`.

---

## 3. Process lifecycle (standard SSP)

Startup follows the common RDK-B service-process pattern and has no VLAN-specific logic:

1. `main()` parses `-subsys <prefix>` and `-c` (foreground), initialises logging, daemonises (unless `-c`), writes `/var/tmp/vlanmanager.pid`, and calls `VLAN_InitMutex()`.
2. Bus engage and registration: `ssp_Mbi_MessageBusEngage()`, `ssp_create()` (sets `VlanManager_Init` as the library init callback), `ssp_engage()` (`RegisterCcspDataModel2`, health Yellow then Green).
3. `VlanManager_Init` creates the backend manager, which loads both tables from PSM (`VlanCreate`, `EthernetCreate`). `Vlan_Init()` starts the HAL client in HAL builds, and `EthLink_Init()` opens sysevent.
4. `Cdm_Init()`, `sd_notify READY=1` (with `ENABLE_SD_NOTIFY`), `touch /tmp/vlanmanager_initialized`.
5. The main thread then only idles (`sleep(30)` in a loop, or reads commands from stdin with `-c`). It does no periodic work; all processing is driven by bus requests.

Identity: `com.cisco.spvtg.ccsp.vlanmanager`, object path `/com/cisco/spvtg/ccsp/vlanmanager`. The object tree is `config/RdkVlanManager.xml`.

> [!NOTE]
> `DMPackCreateDataModelXML` (used in `ssp_engage()`) is defined in `dm_pack_datamodel.c`, which is not in this repository.

---

## 4. Threads

| Context                               | Created by                                                                | Notes                                                                                   |
| ------------------------------------- | ------------------------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| Main thread                           | process start                                                             | Idle loop (section 3).                                                                  |
| `Vlan_Enable` / `Vlan_Disable` thread | `Vlan_SetParamBoolValue` (`pthread_create`; the thread detaches itself)   | One per `Enable` change. Serialised by the recursive mutex `vlan_access_mutex`.         |
| `EthLink_RefreshHandleThread`         | `EthLink_SetParamBoolValue`, `X_RDK_Refresh=true` on an enabled Link      | Detached. Not covered by `vlan_access_mutex`.                                           |
| `Link.Enable` handling                | Link set handler                                                          | Runs inline in the caller. From `Vlan_Enable` that is the `Vlan_Enable` thread.         |

> [!NOTE]
> A set of `Enable` to the value it already has is ignored. VLAN Manager never enables an entry by itself at boot; creation only happens when `Enable=true` is set (normally by WAN Manager).

---

## 5. Execution flows

Detailed sequence diagrams are next to the component that owns them:

- Tagged VLAN and VLAN tag-0 create/delete: [vlan-termination.md](../components/vlan-termination.md).
- Untagged bridge/macvlan create/delete, markings, `tc`, refresh: [eth-link.md](../components/eth-link.md).

### Status, WAN Manager update and `LastChange` across paths

| Event                             | Tagged / tag-0 (`VLANID > 0` or type `VlanTag0`)                           | Untagged (bridge / macvlan)                                                        |
| --------------------------------- | -------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| Interface created by              | `Vlan_Enable` (`Vlan_CreateTaggedInterface`)                               | `EthLink_Enable` (`EthLink_CreateUnTaggedInterface`)                               |
| Wait for `IFF_RUNNING` (10 x 2 s) | `Vlan_WaitForInterfaceUp`                                                  | `EthLink_Enable`, then `Vlan_WaitForInterfaceUp` again                             |
| `VlanStatus=Up` sent              | Once, only if the interface became running                                | Up to twice (both waits), only if running                                          |
| `LastChange` set                  | After the wait, even if the interface never came up                        | Same                                                                               |
| `Status` after enable             | `Up` (set unconditionally; creation failure sets `Error` first, then overwritten) | `Up`; the Link `Status` is also `Up`                                        |
| Interface deleted by              | `Vlan_Disable`                                                             | `EthLink_Disable`                                                                  |
| `VlanStatus=Down` sent            | Once (`Vlan_Disable`)                                                      | Twice (`EthLink_Disable`, then `Vlan_Disable`)                                     |
| `LastChange` on disable           | Not updated                                                                | Not updated                                                                        |

> [!WARNING]
> **Limitation:** the stored `Status` is only a cache. A read of `Status` always re-reads the kernel flags, so it can differ from the value set at the end of `Vlan_Enable`.

---

## 6. Interaction with other components

How a WAN agent talks to WAN Manager is described in the WAN Manager documentation; only the VLAN Manager side is listed here.

| Peer            | Direction       | What                                                                                                   | Code                                                    |
| --------------- | --------------- | ------------------------------------------------------------------------------------------------------ | ------------------------------------------------------- |
| WAN Manager     | WAN → VLAN Mgr  | Sets `Enable` on `VLANTermination` / `Link`, and `X_RDK_Refresh`                                       | `vlan_dml.c`, `ethernet_dml.c`                          |
| WAN Manager     | VLAN Mgr → WAN  | Sets `<Path>.VlanStatus` to `Up` / `Down`. `<Path>` is the `path` PSM key of the instance              | `EthLink_SendVirtualIfaceVlanStatus`                    |
| WAN Manager     | VLAN Mgr ← WAN  | Reads the `Marking` table of the matching WAN interface. The index is found by comparing the Link alias with PSM `dmsb.wanmanager.if.<i>.Name` | `EthLink_AddMarking`, `EthLink_GetActiveWanInterfaces` |
| PSM             | read            | Saved instances at startup ([configuration-guide.md](../configuration-guide.md))                       | `vlan_internal.c`, `ethernet_internal.c`                |
| PAM             | read            | `Device.DeviceInfo.X_CISCO_COM_BaseMacAddress`, base of the untagged interface MAC                     | `EthLink_GetMacAddr`                                    |
| `platform_hal`  | call            | `platform_hal_GetBaseMacAddress`, base of the tagged interface MAC (HAL disabled)                      | `Vlan_SetMacAddr`                                       |
| JSON HAL server | request / reply | `setParameters` over TCP ([hal-abstraction.md](../components/hal-abstraction.md))                      | `vlan_eth_hal.c`                                        |
| sysevent        | open            | `EthLink_Init` opens a sysevent connection                                                             | `ethernet_apis.c`                                       |
| systemd         | notify          | `sd_notify READY=1` with `ENABLE_SD_NOTIFY`                                                            | `ssp_main.c`                                            |

WAN Manager is addressed as `eRT.com.cisco.spvtg.ccsp.wanmanager` at `/com/cisco/spvtg/ccsp/wanmanager`.

---

## 7. Build variants

This is the single list of build flags. Other documents link here. None of them except `--enable-notify` is set by `configure.ac`; the platform build supplies them.

### Active

| Flag                                   | Effect                                                                                                                       |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `VLAN_MANAGER_HAL_ENABLED`             | **HAL enabled.** Interface and marking operations go through the JSON HAL client. Without it (**HAL disabled**) VLAN Manager uses Linux utilities (`ip link`, `brctl`, `tc`). |
| `TC_QOS_CLASSIFY`                      | HAL disabled only. Installs `tc` classification rules on each tagged VLAN interface ([eth-link.md](../components/eth-link.md#qos-and-traffic-control-hal-disabled)). |
| `WAN_MANAGER_UNIFICATION_ENABLED`      | Uses the unified WAN Manager data model for the marking table: `Device.X_RDK_WanManager.Interface.<i>.Marking.`.              |
| `ENABLE_SD_NOTIFY` (`--enable-notify`) | Sends `sd_notify READY=1` after startup.                                                                                     |

> [!TIP]
> **Recommended:** define `WAN_MANAGER_UNIFICATION_ENABLED` on every platform that uses the unified WAN Manager. Without it VLAN Manager reads the older `Device.X_RDK_WanManager.CPEInterface.<i>.Marking.` table, which is kept only for legacy WAN Manager builds.

### Legacy (do not use for new platforms)

| Flag                       | Status                                                                                                   |
| -------------------------- | -------------------------------------------------------------------------------------------------------- |
| `FEATURE_MAPT`             | **Legacy.** Old MAP-T kernel module (`ivi.ko`) handling. Not the recommended MAP-T implementation.      |
| `COMCAST_VLAN_HAL_ENABLED` | **Legacy, not actively used.** Selects an old platform bridge setup. Do not define it.                   |

> [!NOTE]
> **Developer note:** all flags are compile-time. Changing one needs a rebuild of the component by the platform recipe. When adding a feature, prefer a runtime configuration value (PSM key) over a new build flag.

---

## 8. Legacy code and planned removal

Items 1, 4 and 5 come from TODO comments in the source; the others are proposals for future improvements.

| Item                                                                                       | Proposed action                                                                                               |
| ------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------- |
| Region-based VLAN table in PSM (`dmsb.vlanmanager.cfg.*`, `_HUB4_PRODUCT_REQ_`)            | Remove once platforms use VLAN discovery or boot-time VLAN configuration (the source TODO states this).      |
| `FEATURE_MAPT` code in `Vlan_Disable`                                                      | Remove with the old MAP-T kernel implementation.                                                              |
| `COMCAST_VLAN_HAL_ENABLED` bridge code in `ethernet_apis.c`                                | Remove; HAL-independent untagged creation already exists.                                                     |
| PSM `path` keys                                                                            | Remove once RBus is supported by VLAN Manager and WAN Manager (source TODO).                                  |
| Marking retrieval retry                                                                    | Source TODO: a failed marking read is only logged and the interface is created without markings.              |
| Refresh QoS path (`EthLink_SetEgressQoSMap`, HAL disabled)                                 | Align with the create path: it still keys the map on `SKBMark` and names the interface `<Name>.<VLANID>`.     |

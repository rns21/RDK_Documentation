# Data Model Layer

Location: `source/TR-181/middle_layer_src/`. Object layout: `config/RdkVlanManager.xml`.

The layer maps bus get/set requests to the backend APIs in [vlan-termination.md](vlan-termination.md) and [eth-link.md](eth-link.md). Startup and PSM loading are described in the [architecture](../architecture/component-diagram.md#3-process-lifecycle-standard-ssp) and the [configuration guide](../configuration-guide.md).

```mermaid
graph LR
    BUS["Message bus"] --> VDML["vlan_dml.c"]
    BUS --> EDML["ethernet_dml.c"]
    VDML --> VAPI["vlan_apis.c"]
    EDML --> EAPI["ethernet_apis.c"]
    PSM["PSM"] --> VINT["vlan_internal.c"]
    PSM --> EINT["ethernet_internal.c"]
    VINT -->|"DML_VLAN[]"| VDML
    EINT -->|"DML_ETHERNET[]"| EDML
```

---

## Object model

| Object                                              | Type           | Max | Purpose                               |
| --------------------------------------------------- | -------------- | --- | ------------------------------------- |
| `Device.X_RDK_Ethernet.VLANTermination.{i}.`        | `staticTable`  | 128 | Tagged VLAN, VLAN tag-0 and the configuration of an untagged WAN |
| `Device.X_RDK_Ethernet.Link.{i}.`                   | `staticTable`  | 128 | Untagged bridge/macvlan, priority tagging, markings |
| `Device.X_RDK_Ethernet.Link.{i}.X_RDK_Marking.{i}.` | `dynamicTable` | 128 | Egress priority markings of a link    |

Status values (both objects): `Up`(1), `Down`(2), `Unknown`(3), `Dormant`(4), `NotPresent`(5), `LowerLayerDown`(6), `Error`(7).

### `VLANTermination`

| Parameter             | Type         | RW | Notes                                                                                           |
| --------------------- | ------------ | -- | ----------------------------------------------------------------------------------------------- |
| `Enable`              | boolean      | RW | Starts `Vlan_Enable` / `Vlan_Disable` in a new thread                                           |
| `Status`              | string(enum) | R  | Read from the kernel (`Vlan_GetStatus`)                                                         |
| `Alias`               | string(64)   | RW | **Instance identifier (RBus/TR-181 alias).** Not a Linux interface and not the base interface   |
| `Name`                | string(64)   | RW | Linux interface name that is created                                                            |
| `LastChange`          | unsignedInt  | R  | Seconds since the stored change time (system uptime recorded after the last enable wait)        |
| `LowerLayers`         | string(1024) | RW | `Device.X_RDK_Ethernet.Link.<n>` driven by this entry                                           |
| `VLANID`              | int          | RW | Selects tagged or untagged handling (see [VLAN ID rules](#vlan-id-rules))                       |
| `TPID`                | unsignedInt  | RW | Tag protocol identifier. Used by the HAL only                                                   |
| `UntaggedVlanType`    | string(enum) | R  | `MacvlanPrivate(0)`, `MacvlanVepa(1)`, `MacvlanBridge(2)`, `MacvlanPassthru(3)`, `MacvlanSource(4)`, `VlanTag0(5)`, `Bridge(6)`, `Tagged(7)`. Loaded from PSM |
| `X_RDK_BaseInterface` | string(64)   | RW | **Linux parent device** used by `ip link add link <base>` and `brctl addif`                     |

> [!WARNING]
> **Limitation:** `Alias` must not be documented or configured as the base interface. Earlier code used it as the `ip link add link` parent; the current code uses `X_RDK_BaseInterface`.

### `Link`

| Parameter             | Type         | RW | Notes                                                                       |
| --------------------- | ------------ | -- | --------------------------------------------------------------------------- |
| `Enable`              | boolean      | RW | Calls `EthLink_Enable` / `EthLink_Disable` inline                           |
| `Status`              | string(enum) | R  | Read from the kernel (`EthLink_GetStatus`)                                  |
| `Alias`               | string(64)   | RW | Instance identifier. Also matched with the WAN Manager interface name to find its marking table |
| `Name`                | string(64)   | RW | Linux name of the untagged interface that is created                        |
| `LowerLayers`         | string(1024) | RW |                                                                             |
| `X_RDK_BaseInterface` | string(64)   | RW | Parent device of the untagged bridge/macvlan                                |
| `MACAddress`          | string(17)   | R  | Computed: PAM base MAC + `MACAddrOffSet`                                    |
| `MACAddrOffSet`       | int          | RW | Signed offset added to the base MAC                                         |
| `PriorityTagging`     | boolean      | RW | `false`: `EthLink_Enable` creates the untagged interface. `true`: markings only (the VLAN entry creates the tagged interface) |
| `X_RDK_Refresh`       | boolean      | RW | `true` on an enabled Link starts the refresh thread                         |

### `X_RDK_Marking`

| Parameter              | Type        | RW | Meaning                                                                                  |
| ---------------------- | ----------- | -- | ---------------------------------------------------------------------------------------- |
| `EthernetPriorityMark` | int         | RW | PCP (802.1p priority, 0-7) written in the outgoing VLAN tag                              |
| `SKBPort`              | unsignedInt | R  | Internal QoS mapping key: the kernel `skb->priority` value that is mapped to the PCP. It is not a network port |

Both values come from the WAN Manager `Marking` table. The backend structure also keeps `Alias` (label such as DATA or VOICE) and `SKBMark`; they are not exposed in the data model.

---

## VLAN ID rules

`Vlan_Enable` and `Vlan_Disable` use the same test: **tagged path if `VLANID > 0` or `UntaggedVlanType == VlanTag0`, otherwise untagged path.**

| `VLANID`  | `UntaggedVlanType`        | Interface created                                                                                    |
| --------- | ------------------------- | ---------------------------------------------------------------------------------------------------- |
| `> 0`     | forced to `Tagged(7)`     | Tagged 802.1Q VLAN with that ID. Egress QoS map applies.                                             |
| `0`       | `VlanTag0(5)`             | 802.1Q VLAN with ID 0 (priority-tagged). Same path as tagged, so QoS map applies. PSM must store `vlanid 0`. |
| `0` or `< 0` | `0`-`4` (default `0`)  | Untagged macvlan (private, vepa, bridge, passthru, source). No PCP marking.                          |
| `0` or `< 0` | `Bridge(6)`            | Untagged Linux bridge with the base interface as its port. No PCP marking.                           |
| `0` or `< 0` | `Tagged(7)`            | Nothing is created (HAL disabled).                                                                   |

- Negative and zero are treated the same when the type is not `VlanTag0`. In HAL mode an untagged interface is requested with VLAN ID `-1` (`DEFAULT_VLAN_ID`).
- Only tagged and tag-0 interfaces can carry a PCP value. Bridges and macvlans have no 802.1Q tag at this layer.
- The type is decided when PSM is loaded (`VLANID > 0` forces `Tagged`; otherwise `untaggedvlantype`, default `0` when the key is absent).

> [!WARNING]
> **Limitation:** `UntaggedVlanType` is read-only and is not recomputed when `VLANID` is changed at runtime. Change the PSM values and restart instead.

> [!WARNING]
> **Limitation:** with HAL disabled the TPID is ignored: `ip link add ... type vlan` always creates an 802.1Q (`0x8100`) VLAN. The TPID reaches the VLAN device only through the HAL.

---

## Base interface, lower layers and markings

```mermaid
graph LR
    WANM["WAN Manager<br/>Marking table"] -->|"read when the Link is enabled or refreshed"| MARK["Link.1.X_RDK_Marking.{i}"]
    V["VLANTermination.1<br/>Name=wanvlan100<br/>X_RDK_BaseInterface=eth0<br/>LowerLayers=Link.1"] -->|"LowerLayers"| L["Link.1<br/>Alias=DATA<br/>Name, X_RDK_BaseInterface"]
    L --- MARK
    V -->|"ip link add link eth0 name wanvlan100"| NET["eth0 → wanvlan100"]
```

- **`X_RDK_BaseInterface`** is the Linux device the new interface sits on. A tagged VLAN uses the value on the VLAN entry. An untagged interface uses the value on the Link.
- **`LowerLayers`** on the VLAN entry selects the `Link` that holds the marking table (and creates the untagged interface). If it is missing or invalid, an untagged entry creates nothing; a tagged entry fails in HAL mode and is created without markings when HAL is disabled.
- **Markings** belong to the Link. The Link alias selects the WAN Manager interface whose `Marking` table is read.

> [!TIP]
> **Recommended:** for an untagged entry give the VLAN entry and its Link the same `Name`. The Link creates the interface under its own `Name`, but the VLAN entry waits for and reports the status of its own `Name`.

---

## In-memory data models

Defined in `source/TR-181/include/vlan_apis.h` and `ethernet_apis.h`.

```c
typedef struct _DML_VLAN {            // one VLANTermination instance
    ULONG              InstanceNumber;
    BOOLEAN            Enable;
    vlan_link_status_e Status;         // UP=1, DOWN, UNKNOWN, DORMANT, NOTPRESENT, LOWERLAYERDOWN, ERROR
    CHAR  Alias[64], Name[64];
    UINT               LastChange;
    CHAR  LowerLayers[1024], BaseInterface[64];
    INT                VLANId;
    UINT               TPId;
    INT                UnTaggedVlanType;   // untagged_vlan_type_t
    CHAR               Path[1024];     // PSM "path": WAN Manager virtual interface to notify
} DML_VLAN;

typedef struct _DML_ETHERNET {        // one Link instance
    ULONG                  InstanceNumber;
    BOOLEAN                Enable;
    ethernet_link_status_e Status;
    CHAR  Alias[64], Name[64], BaseInterface[64];
    UINT                   LastChange;
    CHAR  LowerLayers[1024], Path[1024], MACAddress[18];
    INT                    MACAddrOffSet;
    BOOLEAN                PriorityTagging;
    untagged_vlan_type_t   UnTaggedVlanType; // copied from the VLAN entry by Vlan_SetEthLink
    UINT                   NumberofMarkingEntries;
    PCOSA_DML_MARKING      pstDataModelMarking;   // X_RDK_Marking table
} DML_ETHERNET;

typedef struct _COSA_DML_MARKING {    // one X_RDK_Marking instance
    ULONG InstanceNumber;
    CHAR  Alias[32];
    UINT  SKBPort;
    INT   SKBMark;
    INT   EthernetPriorityMark;
} COSA_DML_MARKING;
```

The HAL and Linux-utility layers use `vlan_configuration_t` (`vlan_eth_hal.h`):

```c
typedef struct _vlan_configuration {
    unsigned int IfaceInstanceNumber;  // never assigned in the current code (0)
    char BaseInterface[64], L2Interface[64], L3Interface[64];
    int  VLANId;
    unsigned int TPId;
    unsigned int skbMarkingNumOfEntries;
    vlan_skb_config_t *skb_config;     // {alias, skbMark, skbPort, skbEthPriorityMark}[]
} vlan_configuration_t;
```

Defaults at load: `Enable=FALSE`, `Status=DOWN`, `UnTaggedVlanType=MacvlanPrivate`; for a Link also `PriorityTagging=FALSE` and no markings.

---

## Set-handler behaviour

| Handler                       | Behaviour                                                                                                         |
| ----------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `Vlan_SetParamBoolValue`      | `Enable`: no-op if unchanged; otherwise stores it and starts the enable/disable thread. Returns `FALSE` only if the thread cannot be created. |
| `EthLink_SetParamBoolValue`   | `Enable`: no-op if unchanged; otherwise stores it and calls enable/disable inline. `PriorityTagging`: stores the value. `X_RDK_Refresh`: starts the refresh thread if the Link is enabled. |

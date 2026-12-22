# VLAN Termination

Manages `Device.X_RDK_Ethernet.VLANTermination.{i}.`: one instance is one VLAN configuration. With `VLANID > 0` (or type `VlanTag0`) the component creates a tagged 802.1Q interface itself. Otherwise it delegates the untagged interface to the Link ([eth-link.md](eth-link.md)).

Code: `vlan_apis.c` (logic), `vlan_dml.c` (handlers), `vlan_internal.c` (PSM load), `vlan_apis.h`.

How `VLANID` and `UntaggedVlanType` select the path is in [data-model-layer.md](data-model-layer.md#vlan-id-rules). Status, WAN Manager and `LastChange` behaviour across all paths is in the [architecture](../architecture/component-diagram.md#status-wan-manager-update-and-lastchange-across-paths).

---

## How it works

`Enable` set → `Vlan_SetParamBoolValue` starts a thread (`Vlan_Enable` or `Vlan_Disable`) and returns. The work runs in that thread under the recursive mutex `vlan_access_mutex`.

```mermaid
flowchart TD
    A["Vlan_Enable (mutex held)"] --> B{"VLANID > 0<br/>or type == VlanTag0?"}
    B -- yes --> C["Vlan_SetEthLink(enable, PriorityTagging=true)<br/>Link loads markings, creates no interface"]
    C --> D["read interface status"]
    D --> E["delete the interface if present<br/>(HAL: vlan_eth_hal_deleteInterface<br/>HAL disabled: ip link set down, ip link delete)"]
    E --> G["Vlan_CreateTaggedInterface"]
    G --> H["Vlan_WaitForInterfaceUp<br/>poll IFF_RUNNING, 10 x 2 s"]
    H -->|"running"| I["VlanStatus=Up to WAN Manager"]
    H --> J["LastChange = uptime"]
    I --> J
    J --> K["Status = Up"]
    B -- no --> L["Vlan_SetEthLink(enable, PriorityTagging=false)<br/>EthLink_Enable creates the untagged interface"]
    L --> M["Vlan_WaitForInterfaceUp"]
    M --> K
```

---

## Tagged create sequence

Used for `VLANID > 0` and for `VlanTag0` (a real 802.1Q device with ID 0).

```mermaid
sequenceDiagram
    participant T as Vlan_Enable thread
    participant SE as Vlan_SetEthLink
    participant EE as EthLink_Enable
    participant CI as Vlan_CreateTaggedInterface
    participant K as Kernel / HAL
    participant WM as WAN Manager

    T->>SE: enable=TRUE, PriorityTagging=TRUE
    SE->>SE: copy UnTaggedVlanType to the Link
    SE->>EE: Link PriorityTagging=TRUE, Enable=TRUE
    EE->>WM: read Marking table (EthLink_AddMarking)
    Note over EE: PriorityTagging=TRUE, so no untagged interface is created
    T->>K: delete the interface if it exists
    T->>CI: create
    alt HAL disabled
        CI->>K: ip link add link BaseInterface name Name type vlan id N
        CI->>K: ip link set Name up
        CI->>K: ip link set dev Name address MAC
        CI->>K: ip link set Name type vlan egress-qos-map SKBPort:PCP (per marking)
        opt TC_QOS_CLASSIFY
            CI->>K: tc qdisc add clsact, tc filter add (fw and arp)
        end
    else HAL enabled
        CI->>K: setParameters: Alias, Name, VLANID, TPID, markings
    end
    loop up to 10 times, 2 s apart
        T->>K: read IFF_RUNNING
    end
    T->>WM: VlanStatus = Up
    T->>T: LastChange = uptime, Status = Up
```

> [!NOTE]
> The delete before create is attempted whenever the status read does not return `NotPresent` or `Error`. A failed `ioctl` is reported as `Down`, so for a missing interface the delete is still issued and simply fails.

> [!WARNING]
> **Limitation:** if the interface never reports `IFF_RUNNING`, no `Up` is sent to WAN Manager, but `LastChange` is still updated and `Status` is still set to `Up`.

---

## Tagged delete sequence

```mermaid
sequenceDiagram
    participant T as Vlan_Disable thread
    participant SE as Vlan_SetEthLink
    participant ED as EthLink_Disable
    participant K as Kernel / HAL
    participant WM as WAN Manager

    T->>SE: enable=FALSE, PriorityTagging=TRUE
    SE->>ED: Link Enable=FALSE
    ED->>ED: free the marking table (PriorityTagging=TRUE, so no interface action)
    alt HAL disabled
        T->>K: ip link set Name down
        T->>K: ip link delete Name
    else HAL enabled
        T->>K: setParameters: Link Enable=false, Name
    end
    T->>T: Status = Down
    T->>WM: VlanStatus = Down
```

The interface is always brought down before `ip link delete` so the kernel does not reject removal of a running device. `LastChange` is not updated on delete. The untagged delete sequence is in [eth-link.md](eth-link.md#untagged-delete-sequence).

---

## Functions

### `Vlan_Enable()` / `Vlan_Disable()`

See the sequences above. Notes:

- The tagged interface is created on `X_RDK_BaseInterface` with the name `Name` (HAL disabled).
- **MAC address (HAL disabled):** `platform_hal_GetBaseMacAddress` plus the Link `MACAddrOffSet`, applied with `ip link set dev <Name> address <MAC>`.
- **QoS and `tc`:** see [eth-link.md](eth-link.md#qos-and-traffic-control-hal-disabled).
- A creation failure sets `Status=Error`, but the function still ends with `Status=Up` and still runs the wait.

### `Vlan_GetStatus()`

`ioctl(SIOCGIFFLAGS)` on a datagram socket. `IFF_RUNNING` → `Up`, otherwise `Down`. This is the value a data model read returns.

### `Vlan_Init()`

Calls `vlan_eth_hal_init()` in HAL builds ([hal-abstraction.md](hal-abstraction.md)).

---

## Persistent configuration

Instances are loaded from `dmsb.vlanmanager.*` by `VlanTerminationInitialize()` ([configuration guide](../configuration-guide.md)). Changes made through the data model are not written back to PSM by this component's code.

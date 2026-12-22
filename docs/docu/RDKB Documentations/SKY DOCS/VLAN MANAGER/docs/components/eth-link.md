# Ethernet Link

Manages `Device.X_RDK_Ethernet.Link.{i}.`: one instance is a link on a base interface plus its `X_RDK_Marking` table. `PriorityTagging` decides whether the Link creates an untagged interface (Linux bridge or macvlan).

Code: `ethernet_apis.c` (logic, WAN Manager access), `ethernet_dml.c` (handlers), `ethernet_internal.c` (PSM load), `ethernet_apis.h`.

A Link is normally driven by a `VLANTermination` ([vlan-termination.md](vlan-termination.md)). It can also be set directly.

---

## How it works

```mermaid
flowchart TD
    EN["EthLink_Enable"] --> M["EthLink_AddMarking<br/>(read WAN Manager Marking table)"]
    M --> PT{"PriorityTagging == false?"}
    PT -- no --> DONE["return (markings only)"]
    PT -- yes --> S["read interface status"]
    S --> H{"HAL enabled?"}
    H -- yes --> DEL1["delete the interface if present<br/>(vlan_eth_hal_deleteInterface)"]
    DEL1 --> CR1["vlan_eth_hal_createInterface"]
    H -- no --> T{"UntaggedVlanType"}
    T -- "macvlan 0-4" --> DEL2["delete an existing interface of that name<br/>(ip link set down, ip link delete)"]
    DEL2 --> CR2["ip link add type macvlan mode m<br/>allmulticast on, multicast on, mtu 1500"]
    T -- "Bridge 6" --> CR3["brctl addbr (only if missing)<br/>brctl addif base"]
    CR2 --> MAC["ip link set dev address MAC<br/>ip link set up"]
    CR3 --> MAC
    CR1 --> POLL
    MAC --> POLL["poll IFF_RUNNING, 10 x 2 s"]
    POLL -->|"running"| UP["VlanStatus=Up to WAN Manager"]
    UP --> ST["Status = Up"]
    POLL --> ST
```

> [!NOTE]
> An existing interface is removed before it is created again in both variants, except for a Linux bridge with HAL disabled: an existing bridge is reused and only the base interface is added to it.

---

## Untagged create sequence

```mermaid
sequenceDiagram
    participant T as Vlan_Enable thread
    participant SE as Vlan_SetEthLink
    participant EE as EthLink_Enable
    participant CU as EthLink_CreateUnTaggedInterface
    participant K as Kernel / HAL
    participant WM as WAN Manager

    T->>SE: enable=TRUE, PriorityTagging=FALSE
    SE->>SE: copy UnTaggedVlanType to the Link
    SE->>EE: Link PriorityTagging=FALSE, Enable=TRUE
    EE->>WM: read Marking table
    EE->>CU: create untagged
    alt HAL enabled
        CU->>K: delete if present, then setParameters (create)
    else Bridge
        CU->>K: brctl addbr Name (if missing)
        CU->>K: brctl addif Name BaseInterface
    else macvlan modes
        CU->>K: delete existing, ip link add link Base name Name type macvlan mode m
        CU->>K: ip link set Name allmulticast on, multicast on, mtu 1500
    end
    CU->>K: ip link set dev Name address MAC (HAL disabled)
    CU->>K: ip link set Name up (HAL disabled)
    EE->>K: poll IFF_RUNNING, 10 x 2 s
    EE->>WM: VlanStatus = Up
    T->>K: Vlan_WaitForInterfaceUp polls again
    T->>WM: VlanStatus = Up (second notification)
    T->>T: LastChange = uptime, Status = Up
```

> [!IMPORTANT]
> **mtu 1500:** a macvlan interface is always created with `mtu 1500`. If the base interface uses a larger MTU, the macvlan does not inherit it.

> [!NOTE]
> The interface is created with the **Link** `Name` and `X_RDK_BaseInterface`. The VLAN entry waits for its own `Name`, so use the same name in both.

## Untagged delete sequence

```mermaid
sequenceDiagram
    participant T as Vlan_Disable thread
    participant ED as EthLink_Disable
    participant K as Kernel / HAL
    participant WM as WAN Manager

    T->>ED: Link Enable=FALSE (PriorityTagging=FALSE)
    ED->>ED: free the marking table
    alt HAL enabled
        ED->>K: setParameters: Link Enable=false, Name
    else macvlan modes
        ED->>K: ip link set Name down
        ED->>K: ip link delete Name
    else Bridge
        ED->>K: brctl delif Name BaseInterface
        ED->>K: ifconfig Name down
        ED->>K: brctl delbr Name
    end
    ED->>ED: Link Status = Down
    ED->>WM: VlanStatus = Down
    T->>WM: VlanStatus = Down (second notification)
    T->>T: Status = Down
```

The interface is always brought down before it is deleted.

---

## Functions

### `EthLink_Enable()` / `EthLink_Disable()`

- `EthLink_Enable`: `EthLink_AddMarking` (a failure is logged and creation continues without markings; the source has a retry TODO). If `PriorityTagging` is `false`, create the untagged interface (see the flow). A creation failure sets `Status=Error` and returns. With `PriorityTagging=true` nothing else is done and `Status` is unchanged.
- `EthLink_Disable`: `EthLink_DeleteMarking`, then, if `PriorityTagging` is `false`, delete the interface, set `Status=Down` and send `VlanStatus=Down`.

### MAC address

`EthLink_GetMacAddr`: PAM base MAC (`Device.DeviceInfo.X_CISCO_COM_BaseMacAddress`) + `MACAddrOffSet`. It backs the `MACAddress` parameter and is applied to every untagged type (bridge and macvlan) before the interface is brought up. If the MAC cannot be read the kernel default is kept.

### Marking table and WAN Manager notification

`EthLink_AddMarking` finds the WAN Manager interface whose PSM `dmsb.wanmanager.if.<i>.Name` equals the Link alias, then reads `Alias`, `SKBPort`, `SKBMark` and `EthernetPriorityMark` of each entry of its `Marking` table over the bus. The result is stored in `pstDataModelMarking` and appears as `X_RDK_Marking.{i}`. `EthLink_DeleteMarking` frees it.

`EthLink_SendVirtualIfaceVlanStatus(path, status)` sets `<path>.VlanStatus` (`Up` or `Down`) on WAN Manager. The return value of the bus call is not checked.

### Refresh (`X_RDK_Refresh=true`)

`EthLink_RefreshHandleThread` (detached) re-reads the markings and re-applies them:

1. `EthLink_AddMarking`.
2. `EthLink_GetVlanIdAndTPId`: finds the VLAN entry whose `X_RDK_BaseInterface` matches the Link `BaseInterface` in the first 3 characters.
3. Apply the markings: HAL `vlan_eth_hal_setMarkings`; HAL disabled `EthLink_SetEgressQoSMap`.
4. Poll up to 10 x 2 s and send `VlanStatus=Up` when running.

> [!WARNING]
> **Limitation:** in the HAL-disabled refresh path `EthLink_SetEgressQoSMap` runs `ip link set <Name>.<VLANID> type vlan egress-qos-map <SKBMark>:<PCP>`. The create path uses the interface `<Name>` and the key `SKBPort`. Check the interface name and key before relying on refresh in HAL-disabled builds.

---

## QoS and traffic control (HAL disabled)

With the HAL, markings are sent to the HAL server. With HAL disabled, VLAN Manager configures the kernel itself, and only for **tagged and tag-0** interfaces (the only ones with a PCP field).

```mermaid
flowchart LR
    WM["WAN Manager Marking table"] --> AM["EthLink_AddMarking"] --> TBL["Link marking table"]
    TBL --> CT["Vlan_CreateTaggedInterface"]
    CT --> MAP["ip link set type vlan<br/>egress-qos-map SKBPort:PCP"]
    CT -->|"TC_QOS_CLASSIFY"| TC["tc qdisc clsact<br/>tc filter fw / arp"]
    TC -->|"sets skb->priority"| MAP
    MAP --> PCP["PCP in the VLAN tag"]
```

| Step                    | Command                                                                                                    | Effect                                                                                     |
| ----------------------- | ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| Egress QoS map          | `ip link set <Name> type vlan egress-qos-map <SKBPort>:<EthernetPriorityMark>` (one per marking)           | Maps the packet `skb->priority` (`SKBPort`) to the PCP written in the tag                  |
| Classifier hook         | `tc qdisc add dev <Name> clsact`                                                                           | Adds the classification hook (`TC_QOS_CLASSIFY` only)                                      |
| Mark to priority        | `tc filter add dev <Name> egress protocol all prio 1 handle 0x100000/0x0ff00000 fw action skbedit priority 1` (also `0x200000` → 2, `0x300000` → 3) | Packets whose fwmark, masked with `0x0ff00000`, equals the handle get `skb->priority` 1, 2 or 3 |
| ARP                     | `tc filter add dev <Name> egress protocol arp prio 2 u32 match u32 0 0 action skbedit priority 1`          | All ARP frames get priority 1                                                              |

How it works: a firewall sets the fwmark of a flow; the `fw` filters turn the masked mark into `skb->priority`; the VLAN `egress-qos-map` turns that priority into the PCP. The priorities set by `tc` (1, 2, 3) must therefore appear as `SKBPort` keys in the marking table.

> [!NOTE]
> The `tc` rules are the recently added way to set `skb->priority`. According to the source they replace the earlier iptables `CLASSIFY` rules. Without `TC_QOS_CLASSIFY`, something else (for example a firewall `CLASSIFY` rule) must set the priority.

> [!WARNING]
> **Limitation:** bridge and macvlan interfaces get no `egress-qos-map` and no `tc` rules from VLAN Manager. QoS for them is handled elsewhere in the stack.

Check on the device:

```bash
ip -d link show <Name>           # shows the egress-qos-map
tc filter show dev <Name> egress # shows the fw and arp filters
```

---

## Legacy

> [!WARNING]
> `COMCAST_VLAN_HAL_ENABLED` is **not actively used. Do not define it.** It makes untagged creation call a platform-specific bridge setup (`EthLink_CreateBridgeInterface`, marked TODO in the source) and skips untagged deletion. It is a candidate for removal ([architecture](../architecture/component-diagram.md#8-legacy-code-and-planned-removal)).

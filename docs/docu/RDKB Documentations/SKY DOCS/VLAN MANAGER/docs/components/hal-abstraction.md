# HAL Abstraction and Linux Utilities

VLAN Manager has two variants, chosen at build time by `VLAN_MANAGER_HAL_ENABLED` ([build variants](../architecture/component-diagram.md#7-build-variants)).

> [!IMPORTANT]
> **Use the HAL only if necessary for the hardware.** If the hardware cannot provide a required function (for example VLAN or marking handled in a switch or offload engine) through the standard Linux utilities, use a JSON HAL server. Otherwise leave the HAL disabled: it needs no platform-specific server and keeps VLAN and bridge setup purely configuration-driven.

| Aspect                | HAL disabled (default)                                              | HAL enabled (`VLAN_MANAGER_HAL_ENABLED`)                        |
| --------------------- | ------------------------------------------------------------------- | --------------------------------------------------------------- |
| Interface create/delete | Linux utilities (below), run by VLAN Manager                      | `setParameters` requests to a JSON HAL server (`vlan_eth_hal.c`) |
| Interface types       | Tagged, VLAN tag-0, bridge, five macvlan modes                      | Whatever the HAL server implements                              |
| Markings / QoS        | `egress-qos-map`, optional `tc` rules ([eth-link.md](eth-link.md#qos-and-traffic-control-hal-disabled)) | Sent to the HAL server with the create/refresh request |
| TPID                  | Ignored (always 802.1Q `0x8100`)                                    | Sent to the HAL                                                 |
| MAC address           | VLAN Manager sets it with `ip link`                                 | HAL server decides                                              |
| Extra dependency      | `bridge-utils` (`brctl`), `iproute2`, `tc`                          | JSON HAL client library and a running HAL server                |

---

## Linux utilities (HAL disabled)

Commands are run through `EthLink_RunCmd` (`EXEC_CMD`), which logs the command, its output and its exit code.

| Utility                    | Used for                                                                                                  | Code                                  |
| -------------------------- | --------------------------------------------------------------------------------------------------------- | ------------------------------------- |
| `ip link add ... type vlan id N` | Tagged and tag-0 interface on `X_RDK_BaseInterface`                                                 | `Vlan_CreateTaggedInterface`          |
| `ip link add ... type macvlan mode m` | Untagged macvlan (`private`, `vepa`, `bridge`, `passthru`, `source`)                           | `EthLink_IpLinkCreateMacvlan`         |
| `ip link set ... up / down`, `ip link delete`, `ip link set dev ... address` | Bring up, remove, set MAC                    | both                                  |
| `ip link set ... allmulticast on`, `multicast on`, `mtu 1500` | Macvlan setup only                                                     | `EthLink_IpLinkCreateMacvlan`         |
| `ip link set ... type vlan egress-qos-map k:p` | Map `skb->priority` to PCP on tagged/tag-0                                         | `Vlan_CreateTaggedInterface`, `EthLink_SetEgressQoSMap` |
| `brctl addbr / addif / delif / delbr` (Bridge Utils) | Untagged Linux bridge and its port                                           | `EthLink_IpLinkCreateBridge`, `EthLink_IpLinkDeleteBridge` |
| `ifconfig ... down`        | Bring a bridge down before `brctl delbr`                                                                  | `EthLink_IpLinkDeleteBridge`          |
| `tc qdisc` / `tc filter`   | Classification rules, `TC_QOS_CLASSIFY` only                                                              | `Vlan_SetTcClassify`                  |

> [!WARNING]
> `brctl` and `ifconfig` are legacy tools. The image must provide Bridge Utils and net-tools for the untagged `Bridge` type to work. The macvlan types need only `iproute2`.

Interface selection and examples: [configuration guide](../configuration-guide.md#interface-type-selection).

---

## JSON HAL client (HAL enabled)

`source/TR-181/middle_layer_src/vlan_eth_hal.c`. Contract: `hal_schema/ethlinkvlanterm_hal_schema.json` (module `ethvlanhal`).

```mermaid
graph LR
    VAPI["vlan_apis.c"] --> HAL["vlan_eth_hal.c"]
    EAPI["ethernet_apis.c"] --> HAL
    CFG["/etc/rdk/conf/vlan_manager_conf.json"] --> HAL
    HAL <-->|"JSON RPC, TCP"| SRV["JSON HAL server"]
```

### Initialisation

`vlan_eth_hal_init()` (from `Vlan_Init`): `json_hal_client_init(<conf path>)`, `json_hal_client_run()`, then waits up to 10 s (1 s steps) for `json_hal_is_client_connected()`. Failure returns an error.

### Requests

All requests use `setParameters` and read the result with `json_hal_get_result_status`. A failed result is logged but the function still returns `RETURN_OK`; only a transport failure returns an error.

| Function                       | Used for                          | Parameters sent                                                                                                                                      |
| ------------------------------ | --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| `vlan_eth_hal_createInterface` | Tagged and untagged interface     | `Device.Ethernet.VLANTermination.<n>.{Alias, Name, VLANID, TPID}` and per marking `Device.Ethernet.Link.<n>.X_RDK_Marking.<m>.{SKBPort, EthernetPriorityMark}` |
| `vlan_eth_hal_setMarkings`     | Link refresh                      | Same parameters as create                                                                                                                            |
| `vlan_eth_hal_deleteInterface` | Tagged and untagged interface     | `Device.Ethernet.Link.<n>.Enable=false`, `Device.Ethernet.Link.<n>.Name=<ifname>`                                                                    |

`Alias` carries the base interface (`L2Interface`) and `Name` the interface name (`L3Interface`) in the HAL message. `<n>` is `IfaceInstanceNumber` for create and refresh. That field is never assigned in the current code, so it is `0`. Delete uses the instance number passed by the caller. `deleteObject` and `getParameters` are in the schema; the client does not send them.

### Configuration

`vlan_manager_conf.json` (path `/etc/rdk/conf/vlan_manager_conf.json`): `hal_schema_path` (`/etc/rdk/schemas/ethlinkvlanterm_hal_schema.json`) and `server_port` (`4096`). See the [configuration guide](../configuration-guide.md).

> [!NOTE]
> `hal_schema/example_setParameters.json` uses the module name `vlanhal`; the schema and other examples use `ethvlanhal`. Use the schema value.

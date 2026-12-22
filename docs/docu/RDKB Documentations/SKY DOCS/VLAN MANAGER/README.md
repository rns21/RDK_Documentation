# RdkVlanBridgingManager (VLAN Manager)

VLAN Manager (`vlan-manager`, also called the VLAN Bridging Manager) is an RDK-B component responsible for managing WAN-side VLAN interfaces, bridges and Ethernet links. It handles the creation, deletion and status reporting of these interfaces, working in coordination with WAN Manager.

It exposes two TR-181 data model subtrees:

- `Device.X_RDK_Ethernet.VLANTermination.{i}.`: manages tagged VLAN interfaces used for WAN connectivity.
- `Device.X_RDK_Ethernet.Link.{i}.`: manages untagged Ethernet links (bridge or macvlan) and associated egress priority markings (`X_RDK_Marking`).

## Why it is configurable

The interface type is chosen by data (PSM keys `vlanid`, `untaggedvlantype`, `baseinterface`, `lowerlayers`), not by platform code:

- The same binary can create a tagged VLAN, a VLAN tag-0, a Linux bridge or one of five macvlan modes on any base interface.
- A different WAN topology (another VLAN ID or TPID, or an untagged WAN on a bridge) is a configuration change, not a code change.
- Hardware-specific handling stays outside the component, in an optional JSON HAL server.

## Documentation

| Topic                               | Document                                                                          |
| ----------------------------------- | --------------------------------------------------------------------------------- |
| Index of all documents              | [docs/README.md](docs/README.md)                                                  |
| Architecture, flows, build variants | [docs/architecture/component-diagram.md](docs/architecture/component-diagram.md)  |
| Component details                   | [docs/components/README.md](docs/components/README.md)                            |
| PSM keys, interface types, examples | [docs/configuration-guide.md](docs/configuration-guide.md)                        |

# VLAN Manager Documentation

Read in this order (simple to detailed):

1. [architecture/component-diagram.md](architecture/component-diagram.md): layers, threads, flows, interaction with other components, build variants, legacy options.
2. [components/README.md](components/README.md): one document per component (data model, VLAN termination, Ethernet link, HAL).
3. [configuration-guide.md](configuration-guide.md): PSM keys, interface type selection, worked examples, verification.

The notes in these documents use GitHub callouts:

> [!NOTE]
> Background or behaviour worth knowing.

> [!TIP]
> **Recommended** practice.

> [!WARNING]
> **Limitation**, legacy option, or configuration-specific behaviour. Do not rely on it for new platforms.

## Source layout

```text
source/RdkVlanManager/            process startup and bus registration (standard SSP)
source/TR-181/include/            vlan_apis.h, ethernet_apis.h
source/TR-181/middle_layer_src/   data model handlers, backend APIs, HAL client
config/                           RdkVlanManager.xml, vlan_manager_conf.json
hal_schema/                       JSON HAL schema and example messages
```

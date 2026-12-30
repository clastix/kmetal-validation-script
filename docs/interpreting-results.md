# Interpreting results

[← Index](README.md)

The most frequent FAIL and WARN messages, what usually causes them, and how to fix them. Each
group's full rules are in [Under cluster checks](undercluster-checks.md) and
[Platform checks](kmetal-checks.md).

## Under cluster

| Message (abridged) | Likely cause | Fix |
|---|---|---|
| `cannot run sudo -n over SSH as <user>` | Key not authorised, wrong `ansible_user`, sudo asks for a password, or the host key changed | Test `ssh <user>@<mgmt ip> sudo -n true`; adjust `ansible_user`, `ansible_ssh_common_args` (jump host) or the sudoers rule. `-vvv` shows the SSH session |
| `<net> interface <if> not found` | `interface` misspelt in the inventory, or the VLAN not configured on that node | Compare with `ip -br link`; fix netplan or the inventory |
| `expected VLAN <id>, found …` | Wrong VLAN on the sub-interface, or the interface is not a VLAN device | Correct the netplan `vlans:` entry, or omit `vlan` for a non-VLAN interface |
| `expected <ip>/<len>, has: …` | Address or prefix differs from the plan | Fix the address, or the node's `kmv_addresses` / the network's `cidr` |
| `provider … carries IPv4` | An address left on the provider interface | Remove it from netplan; Kube-OVN takes the interface whole |
| `node networks not declared in netplan` | Interface created by hand; lost at reboot | Declare it in netplan |
| `provider interfaces … not in netplan` (INFO) | kMetal manages the provider network | Nothing to do, unless kMetal is not installed |
| `-> <peer> on <net>: unreachable` | Switch port not trunking the VLAN, wrong address, or a firewall | Check the switch configuration for that VLAN on both ports |
| `MTU … does not pass end to end` | Switch or peer below the declared MTU | Raise the MTU along the path, or lower `mtu` and the interface MTU |
| `<net> reaches the internet; only mgmt should` | A default route or policy route on a non-management network | Remove the route; tenant egress must leave through OVN only |
| `kernel modules not available: geneve …` | Minimal kernel without the module package | Install the distribution's extra modules package (e.g. `linux-modules-extra-$(uname -r)`) |
| `… tunnel … no traffic` | UDP between overlay addresses filtered, or overlay routing broken | Allow UDP 6081 (and the test port) between overlay addresses |
| `swap is on` / `net.ipv4.ip_forward=0` | Host not prepared for Kubernetes | `swapoff -a` and remove swap from fstab; set the sysctl persistently |
| `AppArmor restricts unprivileged user namespaces but the unprivileged_userns profile is not loaded` | `kernel.apparmor_restrict_unprivileged_userns=1` (Ubuntu 24.04 default) while the profile that allows them is missing, typically because `apparmor.service` is stopped or failed | `systemctl restart apparmor`, or `apparmor_parser -r /etc/apparmor.d/unprivileged_userns`; check with `grep ^unprivileged_userns /sys/kernel/security/apparmor/profiles` |
| `/dev/kvm missing` | Virtualisation disabled in BIOS, or the kvm module not loaded | Enable VT-x/AMD-V; `modprobe kvm_intel` (or `kvm_amd`) |
| `kvm_intel/kvm_amd not loaded` (WARN) | The module is not listed in `/proc/modules` | `modprobe kvm_intel` (or `kvm_amd`); if it does not load, enable VT-x/AMD-V in the BIOS |
| `fs.inotify.max_user_instances … < 8192` | Kernel default (128) | `sysctl fs.inotify.max_user_instances=8192` and persist it in `/etc/sysctl.d/` |

## Platform

| Message (abridged) | Likely cause | Fix |
|---|---|---|
| `… exclude-from-external-load-balancers is set …` | kubeadm labels control planes this way; the kMetal 1.0.1 operator removes it, so the node labelling controller is not working | Check the operator logs; meanwhile `kubectl label node <n> node.kubernetes.io/exclude-from-external-load-balancers-` |
| `no Ready MetalLB speaker on this spec.placement node` (WARN) | Speaker DaemonSet not scheduled there (label, taint or node selector) | `kubectl get ds -n kmetal-metallb`; check `spec.placement`, tolerations and the exclusion label |
| `no IPAddressPool tenant-cp-pool` | The operator did not create the pool from `loadBalancer.tenantControlPlanes` | Check the KMetal components and the operator logs; tenant control planes get no address until it exists |
| `component X is Pending/Failed: …` | The first non-Ready component blocks the ones after it | Read the message; check the Flux object of that component in `kmetal-flux` |
| `operator not found` | Installed in another namespace, or from a renamed chart | `helm list -A \| grep kmetal`; set `kmv_operator_namespace`, `kmv_operator_release` or `kmv_operator_chart` |
| `ERROR ... kMetal X is a different minor release: this kmetal-validate release validates kMetal 1.1.0 only` (run stopped) | kMetal minor release differs from 1.1 (for example 1.0.1 or 1.2.0) | Run the kmetal-validate release built for that kMetal minor release |
| `operator chart is X; these playbooks validate kMetal 1.1.0` (WARN) | Another 1.1.x release or pre-release, or a version that is not X.Y.Z | Results may not match that version's rules; interpret them with care |
| `loadBalancer.<role> … is not in any IPAddressPool` | Spec and MetalLB pools drifted | Let the operator reconcile, or fix the spec |
| `Service from pool … got no EXTERNAL-IP` | Pool exhausted, or the MetalLB controller is unhealthy | `kubectl get ipaddresspool -n kmetal-metallb -o yaml`; free addresses |
| `no VolumeSnapshotClass for driver …` | CSI driver without snapshot support, or the class is missing | Install the snapshot class for the platform storage driver |
| `StorageProfile … has no snapshotClass` | No VolumeSnapshotClass on the platform class's driver; or one exists but CDI never refreshed the profile, because the snapshot CRDs were installed after the CDI controller started (the message compares the times) | Create the snapshot class; for a stale profile, `kubectl rollout restart deployment/cdi-deployment -n system-cdi`, or set `spec.snapshotClass` on the StorageProfile |
| `volume restored from a … snapshot is not usable` | The driver restores snapshots read-only | FAIL when the StorageProfile clones by snapshot: use another backend for the platform class, or a `copy` clone strategy |
| `<class>: PVC/pod smoke test did not complete` | Provisioning failure, or the pod cannot be scheduled (e.g. a node-local class on nodes without its path) | Read the PVC events printed under the message |
| `no node labelled node-role.kubernetes.io/compute` | Labels not applied; the platform still reports healthy | `kubectl label node <n> node-role.kubernetes.io/compute=` |
| `no node labelled node-role.kubernetes.io/network=` | Network nodes not labelled; on an upgrade from 1.0.0, the `kmetal.io/ovn` label was not replaced | `kubectl label node <n> node-role.kubernetes.io/network=` on every node carrying the overlay |
| `node-role.kubernetes.io/network=true; the value must be empty` | Labelled with a value; Kube-OVN's DaemonSets match only the empty value | `kubectl label node <n> --overwrite node-role.kubernetes.io/network=` |
| `no Ready kmetal-networking agent pod` | The agent does not run on that network node (the message shows the DaemonSet's `nodeSelector`, `node-role.kubernetes.io/network=` in 1.1.0): tenant workers never join | Check the node's network label (empty value) and `kubectl get ds -n kmetal-system kmetal-system-kmetal-networking-agent` |
| `kmetal-networking agent … is scheduled on no node` | No node matches the agent's nodeSelector | Label the network nodes as the message shows |
| `ovn.kubernetes.io/external-gw=true missing` | The operator's node labelling controller did not apply it | Check the operator logs and that the node carries the network label |
| `kube-ovn/role=master missing on a central node` | The operator's node labelling controller did not apply it | Check the operator logs and the `centralNodes` names |
| `control plane labelled node-role.kubernetes.io/network` (WARN) | Kube-OVN per-node components scheduled on a control plane without overlay | `kubectl label node <n> node-role.kubernetes.io/network-` |
| `no provider subnet is named external` | VPC external access looks for a subnet literally named `external` | Rename or add the subnet in `providerNetworks` |
| `worker listed in centralNodes` (WARN) | ovn-central placed on workers | Prefer the three control planes in `centralNodes` |
| `N central node(s): fill centralNodes to three` (WARN) | Raft cannot tolerate a failure | List three nodes |
| `provider … interface … missing` | That network node lacks the NIC/VLAN | Configure it, or add the node to `excludeNodes` |
| `… overlaps provider subnet …` | Two provider networks share addresses | Give each provider network its own block |
| `frames would be tagged twice` (WARN) | Kernel VLAN device plus a `vlanID` in the subnet | Set `vlanID: 0` for kernel VLAN sub-interfaces |
| `a … member created a namespace with no capsule.clastix.io/tenant label` | `multiTenancy.users` does not match Capsule's configuration | Align `spec.multiTenancy.users` |
| `osArtifact tag X: Artifact … not usable` | The image is not Ready, is deprecated or was not delivered | Read the reason in the message; fix or rebuild the image-builder `Artifact` |
| `no usable image for Kubernetes X` | No image-builder `Artifact` for that Kubernetes minor | Build an `Artifact` with that version, or set `kmv_e2e_k8s_version` to a version listed in the message |
| `N VM(s) cannot live migrate` | PVCs created `ReadWriteOnce`, usually before live migration was enabled | Roll the Machines, recreate the tenant PVCs |
| `VMI … is not LiveMigratable` | KubeVirt refuses to migrate the worker; the message carries its reason | Usually a disk that is not `ReadWriteMany`: see the `migration` group |
| `VMI … did not migrate` | The migration failed or its target pod was not scheduled; the message carries the reason | Check the free capacity and CPU model of the other compute nodes, and shared access to the volume |
| `default Blueprint … not Ready` | Its Dockerfile ConfigMap is missing or invalid; the message carries the reason | Reconcile the `image-builder` HelmRelease in `kmetal-flux` |
| `Artifact … not Ready (build failed)` | The build failed; the build pod's last log lines are printed above | Usually no access to the Ubuntu, Kubernetes, Docker or GitHub repositories, or a Kubernetes version that was never published: set `kmv_e2e_image_k8s_version` |
| `Artifact … not Ready after …` | The build or the copy to the golden DataVolume is slow or stuck | Read the pods and PVCs printed above; raise `kmv_timeout_image` |
| `image not tested: Clusters without a pinned image would switch …` | The requested version would make other Clusters use the test image | Set `kmv_e2e_image_k8s_version` to a lower patch |
| `spec.bareMetal: … is outside cidrBlock`, `… is inside dhcpRange`, `… are both …` | Wrong address in the `KMetal` resource | Correct `spec.bareMetal` |
| `dnsmasq (DHCP, TFTP): Deployment … not available` | Usually its node lacks the provisioning interface, or the address is already in use | `kubectl describe pod -n kmetal-beskar7 -l app.kubernetes.io/name=beskar7-boot-server-dnsmasq`; check `spec.bareMetal.placement` |
| `boot server answers HTTP 503` | It cannot write to the OS image volume, or it does not trust the boot API yet | `kubectl logs -n kmetal-beskar7 deploy/beskar7-boot-server` |
| `OS image volume … is Pending` | No provisioner for the class on the nodes of the boot server, often control planes | Set `spec.bareMetal.artifacts.storageClassName` to a class those nodes can mount, such as `local-path`; delete the PVC first |

## End-to-end

| Message (abridged) | Likely cause | Fix |
|---|---|---|
| `end-to-end tests skipped: N failures above` | An earlier platform group failed | Fix those first, or use `-e kmv_force_e2e=true` |
| `the owner of <t1> is allowed on tenant <t2>: …` | A ClusterRole or RoleBinding grants tenant owners rights beyond their own tenant (e.g. a broad aggregated role, or a binding to the whole tenant group) | Find the binding with `kubectl auth can-i --list --as <owner>`; scope it to the tenant's own namespaces. Multi-tenancy is broken until fixed |
| `the owner of <t> cannot read pods in its own environment` (WARN) | Capsule does not grant the owner's admin role in its namespaces | Check the Tenant's `owners` and Capsule's additional role bindings |
| `... still waiting (attempt N of M)` (with `-v`: `FAILED - RETRYING: … (N retries left)`) | Not a check result: a step polling for a pod, a claim or a cluster | Nothing; wait. A verdict follows when the wait ends |
| `ERROR on <host>, step "…"` | A step failed in a way no check expected, and the playbook stopped | Read the message; rerun with `-v` for the step's full result |
| `isolation <x> -> <y> not probed` (INFO) | Both clusters use the same worker addresses | Expected for one direction; keep different worker counts so the other direction is probed |
| `e2e needs a multiTenancy Group system:serviceaccounts:<namespace>` | Tenancy uses users or another group form | Add such a group to `spec.multiTenancy.users` |
| `owner of <t> cannot create environment` | Capsule rejected the owner, e.g. a forced namespace prefix or a namespace quota | Check the Tenant and the CapsuleConfiguration users |
| `subnetclaim primary not Ready` | VPC not ready, or no provider subnet capacity | `kubectl get vpcclaim,subnetclaim -n <environment> -o yaml` |
| `Cluster … not available` | Image, storage, network or capacity problem | The printed machines, VMIs and events point to the stage: VMI Pending means scheduling or storage; Running without a node means network or bootstrap |
| `tenant API … unreachable from <node>` | Tenant VLAN or the MetalLB L2 advertisement | Check the tenant pool's L2Advertisement and the tenant VLAN on the control planes |
| `nodes not Ready … (no CNI?)` | The tenant CNI was not delivered | `kubectl get clustersummaries -n <environment>` |
| `no egress from the tenant cluster` | SNAT, provider gateway or upstream routing | Check the `external` EipClaim, the provider gateway, and upstream NAT for the provider subnet |
| `Service … got no EXTERNAL-IP` (EIP) | Missing `loadBalancerClass: kmetal`, or the claim is not Ready | `kubectl get eipclaims -n kv-<id>-a` |
| `… reaches …'s worker …: VPCs are not isolated` | VPC isolation broken, between environments (`e2e`) or between tenants (`e2e-tenants`) | Escalate: tenant traffic crosses VPCs |

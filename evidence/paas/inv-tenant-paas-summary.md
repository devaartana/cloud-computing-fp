# Invoice INV-TENANT-PAAS-202612 (tenant-paas): how the three levels add up

Summary rows of the portal's invoice CSV for tenant-paas (118 rows), transcribed from the team's
metering evidence on 20 Dec 2026 (UTC). Invoice total: $1.34 ($0.83 VM hours + $0.51 additional metrics).

| Level | Item | Resource / app / customer | Quantity | Unit | Cost ($) |
|---|---|---|---|---|---|
| L1 IaaS | VM hours (compute) | ctr-tenant-p-1 | 7.75 | VM-hour | |
| L1 IaaS | VM hours (compute) | ctr-tenant-p-2 | 13.92 | VM-hour | |
| L1 IaaS | VM hours (compute) | ctr-tenant-p-3 | 14.75 | VM-hour | |
| L1 IaaS | VM hours (compute) | ctr-tenant-p-4 | 5.08 | VM-hour | |
| L1 IaaS | VM hours (compute) | ctr-tenant-p-5 | 2.75 | VM-hour | |
| L1 IaaS | VM hours (compute) | ctr-tenant-p-6 | 4.92 | VM-hour | |
| L1 IaaS | VM hours (small) | paas-cp | 15.83 | VM-hour | |
| L2 CaaS | Container hours (12 containers) | all running tenant-paas containers | 6.0 | container-hour | 0 |
| L2 CaaS | Container vCPU (66 containers) | cumulative container vCPU | 36.1050 | vCPU-hour | 0.3601 |
| L3 PaaS | PaaS app container-hours | app:hello | 1 | container-hour | 0.004 |
| L3 PaaS | PaaS app container-hours | app:hellodb | 0.5 | container-hour | 0.002 |
| L3 PaaS | PaaS app container-hours | app:taskspace | 0.5 | container-hour | 0.002 |
| L3 PaaS | PaaS app container-hours | app:taskspace-db | 0.5 | container-hour | 0.002 |
| L3 PaaS | PaaS app container-hours | app:taskspace-web | 1.5 | container-hour | 0.006 |
| L3 PaaS | PaaS app container-hours | app:tes | 1 | container-hour | 0.004 |
| L3 PaaS | PaaS app container-hours | app:teslagi | 1 | container-hour | 0.004 |
| L3 PaaS | PaaS app requests | app:taskspace-web | 272 | request | 0.0027 |
| L3 PaaS | PaaS app requests | app:hello, app:taskspace, app:tes, app:teslagi | 0 | request | 0 |
| L3 SaaS | SaaS customer API requests | saas:6ff82c1e | 15 | api-request | 0.0015 |
| L3 SaaS | SaaS customer API requests | saas:9df72eb9 | 31 | api-request | 0.0031 |
| L3 SaaS | SaaS customer API requests | saas:26d67774 | 0 | api-request | 0 |
| L3 SaaS | SaaS customer tasks created | saas:6ff82c1e | 1 | task | 0.001 |
| L3 SaaS | SaaS customer tasks created | saas:9df72eb9 | 3 | task | 0.003 |
| L3 SaaS | SaaS customer tasks created | saas:26d67774 | 0 | task | 0 |

Check: L3 app container-hours 1 + 0.5 + 0.5 + 0.5 + 1.5 + 1 + 1 = 6.0 = L2 container-hours 6.0.
The container hosts that run these containers are billed at level 1 as compute VMs.

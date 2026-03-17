DOCUMENTATION = r'''
---
module: pve_virtual_machine
short_description: Manage Proxmox VMs using pvesh CLI commands
description:
  - Create, start, stop, or remove QEMU virtual machines in a Proxmox Virtual Environment.
  - This module uses the C(pvesh) CLI tool instead of the Proxmox API or qm CLI.

author:
  - "Teodor Dimov (@Toka7a)"

options:
  state:
    description:
      - Desired state of the virtual machine.
      - C(present) ensures the VM exists (creates it if missing, stops it if running).
      - C(started) ensures the VM exists and is running (creates and/or starts).
      - C(absent) ensures the VM is stopped and removed if present.
    type: str
    choices: [absent, present, started]
    default: started

  node:
    description:
      - The Proxmox node on which the VM should exist.
    type: str
    required: true

  vmid:
    description:
      - The VM ID (unique integer identifying the VM on the Proxmox node).
    type: int
    required: true

  name:
    description:
      - Name of the virtual machine.
      - Required when C(state=present) or C(state=started).
    type: str
    required: false

  memory:
    description:
      - Amount of RAM (in MB) to allocate for the VM when creating it.
    type: int
    default: 2048

  cores:
    description:
      - Number of CPU cores assigned to the VM when creating it.
    type: int
    default: 1

  storage:
    description:
      - Storage name on which the VM disk will be created.
    type: str
    default: local

  disk_size:
    description:
      - Size of the VM disk in gigabytes.
    type: int
    default: 32

  iso_image:
    description:
      - ISO file to use as installation media.
      - Required when C(state=present) or C(state=started).
    type: str
    required: false

  iso_url:
    description:
      - URL of the ISO file to use as installation media.
      - Required when C(state=present) or C(state=started).
      - When C(iso_image) cannot be found on the system, C(iso_url) will be used to download the image and save it as the name specified by C(iso_image).
    type: str
    required: false

  net_bridge:
    description:
      - Network bridge to attach the primary network interface to.
    type: str
    default: vmbr0

  macaddr:
    description:
      - MAC address to assign to the primary network interface.
      - If not specified, a random MAC address will be generated.
    type: str
    required: false

  onboot:
    description:
      - Whether the VM should automatically start when the Proxmox node boots.
    type: bool
    default: true

attributes:
  check_mode:
    support: full
    description: Fully supports check mode.
  diff_mode:
    support: none
    description: Does not support diff mode.
  platform:
    support: partial
    description: Only supports Proxmox VE ans Proxmox BS
    platforms: [pve, pbs]
'''

EXAMPLES = r'''
- name: Ensure a VM exists (stop it if running, create if missing)
  gvdimov.proxmox.pve_virtual_machine:
    state: present
    node: pve1
    vmid: 140
    name: testvm
    iso_image: debian-12.iso
    iso_url: https://cdimage.debian.org/cdimage/archive/12.12.0/amd64/iso-cd/debian-12.12.0-amd64-netinst.iso
    memory: 4096
    cores: 2
    storage: local-lvm
    disk_size: 20
    net_bridge: vmbr1

- name: Ensure a VM exists and is running (start it if stopped, create if missing)
  gvdimov.proxmox.pve_virtual_machine:
    state: started
    node: pve1
    vmid: 150
    name: prod-vm
    iso_image: ubuntu-24.iso
    iso_url: https://cdimage.debian.org/cdimage/archive/12.12.0/amd64/iso-cd/debian-12.12.0-amd64-netinst.iso

- name: Remove an existing VM
  gvdimov.proxmox.pve_virtual_machine:
    state: absent
    node: pve1
    vmid: 170
'''

from ansible.module_utils.basic import AnsibleModule
import json


def iso_exists(module, iso_image):
    iso_path = f"/var/lib/vz/template/iso/{iso_image}"

    check_cmd = f"test -f {iso_path}"
    result = module.run_command(check_cmd)
    rc = result[0]

    return rc == 0


def vm_exists(module, vmid, node):
    result = module.run_command(
        f"pvesh get /nodes/{node}/qemu/{vmid}/status/current"
    )
    rc = result[0]
    return rc == 0


def vm_is_running(module, vmid, node):
    result = module.run_command(
        f"pvesh get /nodes/{node}/qemu/{vmid}/status/current --output-format json"
    )
    stdout = result[1]

    status = json.loads(stdout)
    return status.get("status") == "running"


def download_iso(module, node, iso_image, iso_url):
    download_cmd = (
        f"pvesh create /nodes/{node}/storage/local/download-url "
        f"--content iso "
        f"--filename {iso_image} "
        f"--url {iso_url} "
    )

    result = module.run_command(download_cmd)
    stderr = result[2]

    if stderr:
        module.fail_json(msg=f"Failed to start ISO download task for {iso_image}: {stderr}")


def create_vm(module, node, vmid):
    name = module.params['name']
    memory = module.params['memory']
    cores = module.params['cores']
    storage = module.params['storage']
    disk_size = module.params['disk_size']
    net_bridge = module.params['net_bridge']
    onboot = module.params['onboot']
    iso_image = module.params['iso_image']
    macaddr = module.params['macaddr']

    macaddr_param = f',macaddr={macaddr}' if macaddr else ''

    create_cmd = (
        f"pvesh create /nodes/{node}/qemu --vmid {vmid} "
        f"--balloon 0 "
        f"--cores {cores} "
        f"--cpu x86-64-v2-AES "
        f"--ide2 local:iso/{iso_image},media=cdrom "
        f"--memory {memory} "
        f"--name {name} "
        f"--net0 virtio,bridge={net_bridge},firewall=1{macaddr_param} "
        f"--onboot {onboot} "
        f"--ostype l26 "
        f"--scsi0 {storage}:{disk_size},format=qcow2,ssd=1,iothread=1 "
        f"--scsihw virtio-scsi-single "
        f"--sockets 1 "
    )

    result = module.run_command(create_cmd)
    stderr = result[2]

    if stderr:
        module.fail_json(msg=f"Failed to create VM {vmid}: {stderr}")


def stop_vm(module, node, vmid):
    stop_cmd = f"pvesh create /nodes/{node}/qemu/{vmid}/status/stop"

    result = module.run_command(stop_cmd)
    stderr = result[2]

    if stderr:
        module.fail_json(msg=f"Failed to stop VM {vmid}: {stderr}")


def delete_vm(module, node, vmid):
    delete_cmd = f"pvesh delete /nodes/{node}/qemu/{vmid}"

    result = module.run_command(delete_cmd)
    stderr = result[2]

    if stderr:
        module.fail_json(msg=f"Failed to delete VM {vmid}: {stderr}")


def start_vm(module, node, vmid):
    start_cmd = f"pvesh create /nodes/{node}/qemu/{vmid}/status/start"

    result = module.run_command(start_cmd)
    stderr = result[2]

    if stderr:
        module.fail_json(msg=f"Failed to start VM {vmid}: {stderr}")


def ensure_vm_is_present_and_stopped(module, node, vmid):
    if vm_exists(module, vmid, node):
        if vm_is_running(module, vmid, node):
            if not module.check_mode:
                stop_vm(module, node, vmid)

            return {'changed': True}
        else:
            return {
                'changed': False,
                'msg': f'VM {vmid} already exists!'
            }
    else:
        if not module.check_mode:
            create_vm(module, node, vmid)

        return {'changed': True}


def ensure_vm_is_running(module, node, vmid):
    if vm_exists(module, vmid, node):
        if vm_is_running(module, vmid, node):
            return {
                'changed': False,
                'msg': f'VM {vmid} is already running!'
            }
        else:
            if not module.check_mode:
                start_vm(module, node, vmid)

            return {'changed': True}
    else:
        if not module.check_mode:
            create_vm(module, node, vmid)
            start_vm(module, node, vmid)

        return {'changed': True}


def ensure_vm_is_absent(module, node, vmid):
    if not vm_exists(module, vmid, node):
        return {
            'changed': False,
            'msg': f'VM {vmid} does not exist!'
        }
    else:
        if not module.check_mode:
            if vm_is_running(module, vmid, node):
                stop_vm(module, node, vmid)
            delete_vm(module, node, vmid)

        return {'changed': True}


def main():
    module = AnsibleModule(
        argument_spec={
            'state': {
                'type': 'str',
                'default': 'started',
                'choices': ['absent', 'present', 'started']
            },
            'node': {'type': 'str', 'required': True},
            'vmid': {'type': 'int', 'required': True},
            'name': {'type': 'str'},
            'memory': {'type': 'int', 'default': 2048},
            'cores': {'type': 'int', 'default': 1},
            'storage': {'type': 'str', 'default': 'local'},
            'disk_size': {'type': 'int', 'default': 32},
            'iso_image': {'type': 'str'},
            'iso_url': {'type': 'str'},
            'net_bridge': {'type': 'str', 'default': 'vmbr0'},
            'macaddr': {'type': 'str'},
            'onboot': {'type': 'bool', 'default': True},
        },
        required_if=[
            ['state', 'present', ['name', 'iso_image', 'iso_url']],
            ['state', 'started', ['name', 'iso_image', 'iso_url']],
        ],
        supports_check_mode=True,
    )

    state = module.params['state']
    node = module.params['node']
    vmid = module.params['vmid']
    iso_image = module.params['iso_image']
    iso_url = module.params['iso_url']

    if state in ['present', 'started'] and not iso_exists(module, iso_image) and not module.check_mode:
        download_iso(module, node, iso_image, iso_url)

    if state == 'present':
        result = ensure_vm_is_present_and_stopped(module, node, vmid)
    elif state == 'started':
        result = ensure_vm_is_running(module, node, vmid)
    else:
        result = ensure_vm_is_absent(module, node, vmid)

    module.exit_json(**result)


if __name__ == "__main__":
    main()

#!/usr/bin/python3
import docker
import argparse
import shutil
import signal
import time
import sys
import os

label_name = "hoster.domains"
enclosing_pattern = "#-----------Docker-Hoster-Domains----------\n"
hosts_path = "/tmp/hosts"
hosts = {}

def signal_handler(signal, frame):
    global hosts
    hosts = {}
    update_hosts_file()
    sys.exit(0)

def main():
    # register the exit signals
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    args = parse_args()
    global hosts_path
    hosts_path = args.file

    dockerClient = docker.APIClient(base_url='unix://%s' % args.socket)
    events = dockerClient.events(decode=True)
    #get running containers
    for c in dockerClient.containers(quiet=True, all=False):
        container_id = c["Id"]
        try:
            container = get_container_data(dockerClient, container_id)
            hosts[container_id] = container
        except docker.errors.NotFound:
            continue

    update_hosts_file()

    #listen for events to keep the hosts file updated
    for e in events:
        event_type = e.get("Type")
        action = e.get("Action") or e.get("status")
        if not action:
            continue

        if event_type == "container":
            container_id = (e.get("Actor") or {}).get("ID") or e.get("id")
            if not container_id:
                continue

            if action == "start":
                try:
                    container = get_container_data(dockerClient, container_id)
                except docker.errors.NotFound:
                    continue
                hosts[container_id] = container
                update_hosts_file()

            elif action in ("stop", "die", "destroy"):
                if container_id in hosts:
                    hosts.pop(container_id)
                    update_hosts_file()

            elif action == "rename":
                if container_id in hosts:
                    try:
                        container = get_container_data(dockerClient, container_id)
                    except docker.errors.NotFound:
                        hosts.pop(container_id, None)
                    else:
                        hosts[container_id] = container
                    update_hosts_file()

        elif event_type == "network" and action in ("connect", "disconnect"):
            container_id = ((e.get("Actor") or {}).get("Attributes") or {}).get("container")
            if container_id and container_id in hosts:
                try:
                    container = get_container_data(dockerClient, container_id)
                except docker.errors.NotFound:
                    hosts.pop(container_id, None)
                else:
                    hosts[container_id] = container
                update_hosts_file()


def get_container_data(dockerClient, container_id):
    #extract all the info with the docker api
    info = dockerClient.inspect_container(container_id)
    config = info.get("Config") or {}
    container_hostname = config.get("Hostname") or ""
    container_name = (info.get("Name") or "").lstrip("/")
    domainname = config.get("Domainname") or ""
    if domainname and container_hostname:
        container_hostname = container_hostname + "." + domainname

    network_settings = info.get("NetworkSettings") or {}
    container_ip_fallback = network_settings.get("IPAddress") or ""

    result = []

    networks = network_settings.get("Networks") or {}
    for net_vals in networks.values():
        if not net_vals:
            continue
        ip = net_vals.get("IPAddress") or ""
        if not ip:
            continue

        domains = set()
        aliases = net_vals.get("Aliases") or []
        domains.update(a for a in aliases if a)
        if container_name:
            domains.add(container_name)
        if container_hostname:
            domains.add(container_hostname)

        if domains:
            result.append({
                "ip": ip,
                "name": container_name,
                "domains": sorted(domains),
            })

    if container_ip_fallback and not any(r["ip"] == container_ip_fallback for r in result):
        domains = {d for d in (container_name, container_hostname) if d}
        if domains:
            result.append({
                "ip": container_ip_fallback,
                "name": container_name,
                "domains": sorted(domains),
            })

    return result


def update_hosts_file():
    if len(hosts)==0:
        print("Removing all hosts before exit...")
    else:
        print("Updating hosts file with:")

    for id,addresses in hosts.items():
        for addr in addresses:
            print("ip: %s domains: %s" % (addr["ip"], addr["domains"]))

    #read all the lines of thge original file
    lines = []
    with open(hosts_path, "r") as hosts_file:
        lines = hosts_file.readlines()

    #remove all the lines after the known pattern
    for i,line in enumerate(lines):
        if line==enclosing_pattern:
            lines = lines[:i]
            break

    #remove all the trailing newlines on the line list
    while lines and lines[-1].strip() == "":
        lines.pop()

    #append all the domain lines
    if len(hosts)>0:
        lines.append("\n\n"+enclosing_pattern)
        
        for id, addresses in hosts.items():
            for addr in addresses:
                lines.append("%s    %s\n"%(addr["ip"],"   ".join(addr["domains"])))
        
        lines.append("#-----Do-not-add-hosts-after-this-line-----\n\n")

    #write it on the auxiliar file
    aux_file_path = hosts_path+".aux"
    with open(aux_file_path,"w") as aux_hosts:
        aux_hosts.writelines(lines)

    #replace etc/hosts with aux file, making it atomic
    shutil.move(aux_file_path, hosts_path)


def parse_args():
    parser = argparse.ArgumentParser(description='Synchronize running docker container IPs with host /etc/hosts file.')
    parser.add_argument('socket', type=str, nargs="?", default="/tmp/docker.sock", help='The docker socket to listen for docker events.')
    parser.add_argument('file', type=str, nargs="?", default="/tmp/hosts", help='The /etc/hosts file to sync the containers with.')
    return parser.parse_args()

if __name__ == '__main__':
    main()


#!/usr/bin/env python3
"""Provision a Docker hosted repository and its authentication realm."""
import argparse
import sys

from nexus_api import Client, NexusError, differences, merge

REPOSITORY = 'docker-hosted'
DESIRED = {
    'name': REPOSITORY, 'online': True,
    'storage': {'blobStoreName': 'default', 'strictContentTypeValidation': True,
                'writePolicy': 'ALLOW_ONCE'},
    'docker': {'v1Enabled': False, 'forceBasicAuth': False, 'httpPort': 8082},
}


def plan(client):
    """Preflight every collision before any writes; retain unrelated realms/settings."""
    changes = []
    inventory = {item['name']: item for item in client.json('GET', '/repositories')}
    endpoint = '/repositories/docker/hosted'
    existing = inventory.get(REPOSITORY)
    if existing:
        if existing['format'] != 'docker' or existing['type'] != 'hosted':
            raise NexusError('docker-hosted already exists with another format/type.')
        current = client.json('GET', endpoint + '/' + REPOSITORY)
        if current['storage']['blobStoreName'] != DESIRED['storage']['blobStoreName']:
            raise NexusError('Refusing to migrate the existing Docker blob store.')
        if differences(current, DESIRED):
            payload = merge(current, DESIRED)
            for key in ('url', 'format', 'type'):
                payload.pop(key, None)
            changes.append(('PUT', endpoint + '/' + REPOSITORY, payload))
    else:
        # A connector collision must be resolved by the operator, never by replacing it.
        for item in inventory.values():
            if item.get('format') == 'docker':
                config = client.json('GET', '/repositories/docker/' + item['type'] + '/' + item['name'])
                if config.get('docker', {}).get('httpPort') == 8082:
                    raise NexusError('Docker connector 8082 is already assigned to another repository.')
        changes.append(('POST', endpoint, DESIRED))
    active = client.json('GET', '/security/realms/active')
    if 'DockerToken' not in active:
        changes.append(('PUT', '/security/realms/active', active + ['DockerToken']))
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Apply the reviewed plan')
    parser.add_argument('--verify', action='store_true', help='Read-only configuration verification')
    args = parser.parse_args()
    if args.apply and args.verify:
        parser.error('--apply and --verify are mutually exclusive')
    try:
        client = Client()
        if args.apply or args.verify:
            client.require_eula()
        changes = plan(client)
        for method, endpoint, _ in changes:
            print(method + ' ' + endpoint)  # Never log account payloads/passwords.
        if args.verify:
            if changes:
                raise NexusError('Docker configuration is incomplete or differs from the expected configuration.')
            print('VERIFIED Docker repository, immutable policy and authentication realm.')
        elif args.apply:
            for method, endpoint, payload in changes:
                client.json(method, endpoint, payload)
            if plan(client):
                raise NexusError('Post-provision configuration verification failed.')
            print('VERIFIED Docker provisioning; live push/pull still requires image verification.')
        else:
            print('PLAN ONLY. Review, then use --apply. Maven configuration is preserved.')
    except (NexusError, OSError, ValueError, KeyError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

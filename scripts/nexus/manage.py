#!/usr/bin/env python3
"""Provision and verify the Maven portion of buy-02's Nexus installation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from urllib.parse import urlencode
from xml.etree import ElementTree as ET

from nexus_api import (Client, NexusError, artifact_directory, artifact_paths, base_url,
                       repository_plan, required, validate_version)

ROOT = Path(__file__).resolve().parents[2]
SERVICES = ('discovery', 'gateway', 'user-service', 'product-service', 'media-service', 'order-service')
NS = {'m': 'http://maven.apache.org/POM/4.0.0'}
SETTINGS = ROOT / 'nexus/maven/settings.xml'


def specs():
    return json.loads((ROOT / 'nexus/repositories.json').read_text())


def coordinates(service):
    pom = ET.parse(ROOT / service / 'pom.xml').getroot()
    return tuple(pom.findtext('m:' + key, namespaces=NS) for key in ('groupId', 'artifactId', 'version'))


def selected(service):
    return SERVICES if service == 'all' else (service,)


def maven(service, goals, nexus=True):
    command = [os.environ['MAVEN_BIN']] if os.environ.get('MAVEN_BIN') else ['bash', './mvnw']
    args = ['-B', '-ntp']
    normalized_url = None
    if nexus:
        # Maven accepts HTTP URLs; enforce the same TLS policy as the REST client first.
        normalized_url = base_url(required('NEXUS_URL'))
        required('NEXUS_CI_USERNAME')
        required('NEXUS_CI_PASSWORD')
        args += ['-s', str(SETTINGS)]
    if os.environ.get('NEXUS_MAVEN_CACHE'):
        args += ['-Dmaven.repo.local=' + str(Path(os.environ['NEXUS_MAVEN_CACHE']).resolve())]
    env = os.environ.copy()
    if normalized_url:
        env['NEXUS_URL'] = normalized_url
    # Provisioning credentials are never needed in a build or its test subprocesses.
    for key in ('NEXUS_ADMIN_USERNAME', 'NEXUS_ADMIN_PASSWORD'):
        env.pop(key, None)
    result = subprocess.run(command + args + goals, cwd=ROOT / service, env=env, check=False)
    if result.returncode:
        raise NexusError(f'Maven failed for {service} (exit {result.returncode}). Nothing is confirmed published. '
                         'Check the first Maven error, JDK version, Nexus availability, permissions, '
                         'release immutability and Docker for Testcontainers. Do not skip tests to publish.')


def provision_ci_account(client):
    username = 'nexus-ci'
    users = client.json('GET', '/security/users?userId=nexus-ci&source=default')
    existing = next((user for user in users if user['userId'] == username), None)
    if existing and (existing.get('source', 'default') != 'default' or
                     existing.get('status') != 'active' or set(existing['roles']) != {username}):
        raise NexusError('Existing nexus-ci must be active and use only the nexus-ci role. Review it in Nexus; its password was not changed.')
    privileges = ['nx-repository-view-maven2-maven-public-' + action for action in ('browse', 'read')]
    privileges += ['nx-repository-view-' + kind + '-' + repository + '-' + action
                   for kind, repository in [('maven2', 'maven-releases'), ('maven2', 'maven-snapshots'),
                                               ('docker', 'docker-hosted')]
                   for action in ('browse', 'read', 'add', 'edit')]
    role = dict(id=username, name='Nexus CI', description='Project Maven and Docker read/publish',
                privileges=privileges, roles=[])
    current = next((item for item in client.json('GET', '/security/roles')
                    if item['id'] == username and item.get('source', 'default') == 'default'), None)
    password_file = ROOT / 'jenkins-lab/jenkins-secrets/NEXUS_CI_PASSWORD'
    if password_file.is_symlink() or (password_file.exists() and not password_file.is_file()):
        raise NexusError('NEXUS_CI_PASSWORD must be a regular private file, not a symlink.')
    if password_file.exists():
        if password_file.stat().st_mode & 0o077:
            raise NexusError('Set mode 0600 on jenkins-lab/jenkins-secrets/NEXUS_CI_PASSWORD.')
        password = password_file.read_bytes().decode('utf-8').rstrip('\n')
        if not password.strip():
            raise NexusError('NEXUS_CI_PASSWORD file is empty. Supply the existing account password, or remove the empty file before creating a new account.')
    else:
        password = os.environ.get('NEXUS_CI_PASSWORD', '')
    if not existing and not password:
        password = secrets.token_urlsafe(32)
    if password:
        if not password.strip() or any(char in password for char in '\r\n\0') or (not existing and len(password) < 16):
            raise NexusError('Use a single-line Nexus CI password of at least 16 characters for a new account.')
        if not password_file.exists():
            password_file.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, 'w') as stream:
                stream.write(password)
    if current is None or set(current['privileges']) != set(privileges) or current['roles']:
        client.json('POST' if current is None else 'PUT',
                    '/security/roles' + ('' if current is None else '/' + username), role)
    if existing:
        print('Reusing nexus-ci; its password is unchanged.')
    else:
        client.json('POST', '/security/users', dict(userId=username, firstName='Nexus', lastName='CI',
                    emailAddress='nexus-ci@example.invalid', password=password, status='active', roles=[username]))
        print('Created nexus-ci. Its password is stored privately for Jenkins; no password is printed.')
    if not password:
        print('For Jenkins, supply the existing nexus-ci password through its private secret file or the nexus-ci username/password credential.')


def provision(args):
    client = Client()
    if args.apply:
        client.require_eula()
    repositories = repository_plan(client, specs())
    for method, endpoint, payload, name in repositories:
        print(f'{method} repository {name}')
    if not args.apply:
        print('Setup also configures docker-hosted and the single nexus-ci service account.')
        print('PLAN ONLY. Use provision --apply to perform these changes.')
        return
    for method, endpoint, payload, name in repositories:
        client.json(method, endpoint, payload)
    import registry
    for method, endpoint, payload in registry.plan(client):
        client.json(method, endpoint, payload)
    provision_ci_account(client)
    verify_config(args)


def verify_config(args):
    client = Client()
    client.require_eula()
    for path in ('/service/rest/v1/status', '/service/rest/v1/status/writable'):
        with client.open('GET', path):
            pass
    changes = repository_plan(client, specs())
    if changes:
        raise NexusError('Repository configuration differs: ' + ', '.join(p[3] for p in changes))
    for spec in specs():
        print('VERIFIED ' + client.url + '/repository/' + spec['config']['name'] + '/')
    print('VERIFIED readiness and repository configuration.')


def file_digest(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def verify_artifact(args):
    publisher = Client('NEXUS_CI')
    reader = Client('NEXUS_CI')
    group, artifact, current = coordinates(args.service)
    version = args.version or current
    repository = 'maven-snapshots' if version.endswith('-SNAPSHOT') else 'maven-releases'
    paths = artifact_paths(publisher, repository, group, artifact, version)
    for extension, path in paths.items():
        hosted_hash = publisher.digest(path)
        group_path = path.replace('/repository/' + repository + '/', '/repository/maven-public/', 1)
        if reader.digest(group_path) != hosted_hash:
            raise NexusError('Hosted and group artifact checksums differ. Retry after metadata propagation.')
        if args.local:
            if version != current:
                raise NexusError('Local verification requires the POM and requested version to match.')
            local = (ROOT / args.service / 'pom.xml' if extension == 'pom' else
                     ROOT / args.service / 'target' / f'{artifact}-{version}.jar')
            if not local.is_file() or file_digest(local) != hosted_hash:
                raise NexusError(f'Local {extension} does not match the downloaded Nexus artifact.')
        print(f'VERIFIED {extension} sha256={hosted_hash} {reader.url}{group_path}')
    print(f'CONFIRMED available: {group}:{artifact}:{version}')


def build(args):
    for service in selected(args.service):
        maven(service, ['clean', 'verify'], nexus=not args.direct)


def publish(args):
    publisher = Client('NEXUS_CI')
    Client('NEXUS_CI')  # Fail early if resolution credentials are missing.
    # Repository policy is established by provision/verify-config. Builds need
    # only nexus-ci; never require an administrator in CI.
    for service in selected(args.service):
        group, artifact, version = coordinates(service)
        validate_version(version)
        if not version.endswith('-SNAPSHOT'):
            path = '/repository/maven-releases/' + artifact_directory(group, artifact, version)
            if publisher.exists(path + f'/{artifact}-{version}.pom'):
                raise NexusError(f'Release {group}:{artifact}:{version} already exists. Use a new version.')
        # deploy includes test, package and verify before the deploy phase, including JaCoCo.
        maven(service, ['clean', 'deploy'])
        verify_artifact(argparse.Namespace(service=service, version=version, local=True))


def set_version(args):
    version = validate_version(args.version)
    for service in selected(args.service):
        # Maven's versions plugin updates only the application version, preserving its parent/dependencies.
        maven(service, ['org.codehaus.mojo:versions-maven-plugin:2.19.1:set',
                        '-DnewVersion=' + version, '-DgenerateBackupPoms=false',
                        '-DprocessAllModules=false'])
        print(f'Updated {service}: {coordinates(service)[2]}. Review git diff, then build before publishing.')


def resolve(args):
    group, artifact, current = coordinates(args.service)
    version = validate_version(args.version or current)
    maven(args.service, ['org.apache.maven.plugins:maven-dependency-plugin:3.8.1:get',
                         '-Dartifact=' + f'{group}:{artifact}:{version}:jar', '-Dtransitive=false', '-U'])
    print(f'Resolved {group}:{artifact}:{version} through nexus-public.')


def cached_asset(admin, group, artifact, version, path):
    params = dict(repository='maven-central', group=group, name=artifact, version=version)
    while True:
        result = admin.json('GET', '/search/assets?' + urlencode(params))
        for item in result['items']:
            # Nexus 3.98 can return a leading slash in the stored asset path.
            if (item.get('repository') == 'maven-central'
                    and item['path'].removeprefix('/') == path.removeprefix('/')):
                return item
        token = result.get('continuationToken')
        if not token:
            return None
        params['continuationToken'] = token


def cache(args):
    admin, reader = Client(), Client('NEXUS_CI')
    # Fixed, small public release; no project or global Maven cache is modified.
    group, artifact, version = 'org.apache.commons', 'commons-lang3', '3.17.0'
    path = artifact_directory(group, artifact, version) + f'/{artifact}-{version}.jar'
    before = cached_asset(admin, group, artifact, version, path)
    print('Proxy asset before request: ' + ('already cached' if before else 'not found in search index'))
    group_path = '/repository/maven-public/' + path
    first = reader.digest(group_path)
    second = reader.digest(group_path)
    # Verify downloaded bytes AND Nexus's repository-scoped stored asset record.
    proxy_hash = admin.digest('/repository/maven-central/' + path)
    if first != second or first != proxy_hash:
        raise NexusError('Group and proxy checksums differ.')
    after = None
    # Four lookups, at most seven seconds of backoff; no rebuild or repository changes.
    for delay in (0, 1, 2, 4):
        if delay:
            time.sleep(delay)
        after = cached_asset(admin, group, artifact, version, path)
        if after:
            break
    if not after:
        raise NexusError('No stored maven-central asset record after bounded retries; caching is not confirmed.')
    if after.get('checksum', {}).get('sha256') != first:
        raise NexusError('Stored proxy asset SHA-256 is missing or differs from the download; caching is not confirmed.')
    print('VERIFIED repeated group downloads and stored maven-central asset: sha256=' + first)
    print('No local Maven cache was used. Inspect request.log for the two GET requests; '
          'this check alone does not prove upstream was offline.')


def audit(args):
    failures = []
    for service in SERVICES:
        pom = ET.parse(ROOT / service / 'pom.xml').getroot()
        group, artifact, version = coordinates(service)
        validate_version(version)
        java = pom.findtext('m:properties/m:java.version', namespaces=NS)
        parent = pom.findtext('m:parent/m:version', namespaces=NS)
        packaging = pom.findtext('m:packaging', default='jar', namespaces=NS)
        print(f'{service}: {group}:{artifact}:{version}, {packaging}, Spring Boot {parent}, Java {java}')
        if packaging != 'jar':
            failures.append(service + ': expected existing executable JAR packaging')
        for element, server, repo in [('repository', 'nexus-releases', 'maven-releases'),
                                      ('snapshotRepository', 'nexus-snapshots', 'maven-snapshots')]:
            node = pom.find('m:distributionManagement/m:' + element, NS)
            if node is None or node.findtext('m:id', namespaces=NS) != server or node.findtext('m:url', namespaces=NS) != '${env.NEXUS_URL}/repository/' + repo + '/':
                failures.append(service + ': invalid deployment configuration')
        if args.java11 and (int(java) > 11 or int(parent.split('.')[0]) >= 3):
            failures.append(service + ': Java 11 incompatible with existing Spring Boot/Java baseline')
    settings = ET.parse(SETTINGS).getroot()
    ns = {'s': 'http://maven.apache.org/SETTINGS/1.2.0'}
    if settings.findtext('s:mirrors/s:mirror/s:mirrorOf', namespaces=ns) != '*':
        failures.append('Dependency/plugin resolution must use the Nexus mirror')
    ids = {n.findtext('s:id', namespaces=ns) for n in settings.findall('s:servers/s:server', ns)}
    if ids != {'nexus-public', 'nexus-releases', 'nexus-snapshots'}:
        failures.append('Maven server IDs do not match repository/mirror IDs')
    if failures:
        raise NexusError('\n'.join(failures))
    print('VERIFIED local POM/settings XML, coordinates, deployment IDs and mirror configuration.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('audit', help='Validate local XML/configuration; no network')
    p.add_argument('--java11', action='store_true', help='Fail if the existing app is incompatible with Java 11')
    p.set_defaults(run=audit)
    for name, action in [('provision', provision), ('verify-config', verify_config),
                         ('cache', cache)]:
        p = commands.add_parser(name)
        if name == 'provision':
            p.add_argument('--apply', action='store_true', help='Apply the displayed configuration to the selected Nexus')
        p.set_defaults(run=action)
    for name, action in [('build', build), ('publish', publish), ('set-version', set_version),
                         ('verify-artifact', verify_artifact), ('resolve', resolve)]:
        p = commands.add_parser(name)
        p.add_argument('service', choices=SERVICES + (() if name in ('verify-artifact', 'resolve') else ('all',)))
        if name in ('verify-artifact', 'resolve'):
            p.add_argument('--version')
        if name == 'set-version':
            p.add_argument('version')
        if name == 'verify-artifact':
            p.add_argument('--local', action='store_true', help='Compare hosted JAR/POM SHA-256 to local files')
        if name == 'build':
            p.add_argument('--direct', action='store_true', help='Baseline build using normal Maven settings without Nexus')
        p.set_defaults(run=action)
    args = parser.parse_args()
    try:
        args.run(args)
    except (NexusError, OSError, ET.ParseError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

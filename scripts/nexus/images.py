#!/usr/bin/env python3
"""Build, publish and retrieve Buy02 images with isolated Docker credentials."""
import argparse
import base64
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from urllib import error, parse, request

from manage import ROOT, SERVICES, coordinates
from nexus_api import NexusError, NoRedirect, required

APPLICATIONS = SERVICES + ('frontend',)
PLATFORM = ('product-mongodb', 'media-mongodb', 'user-mongodb', 'order-mongodb', 'kafka')


def registry(value):
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]{1,5})?', value):
        raise NexusError('NEXUS_DOCKER_REGISTRY must be hostname[:port], without scheme or path.')
    if ':' in value and not 1 <= int(value.rsplit(':', 1)[1]) <= 65535:
        raise NexusError('Invalid registry port.')
    return value


def tag(value):
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}', value) or value == 'latest':
        raise NexusError('Use a unique version/commit/build tag, not latest.')
    return value


def validate_challenge(status, challenge, host):
    realm = re.search(r'\brealm="([^"]+)"', challenge)
    if status != 401 or not challenge.lower().startswith('bearer ') or not realm:
        raise NexusError('Expected an authenticated Docker bearer challenge; verify DockerToken/anonymous settings.')
    target = parse.urlsplit(realm[1])
    if (target.scheme != 'https' or target.netloc != host or target.username or target.password
            or target.fragment):
        raise NexusError('Registry token endpoint must use HTTPS on the configured registry host/port.')


def verify_tls(host):
    """Validate TLS/challenge before sending any credentials, including on loopback."""
    context = ssl.create_default_context(cafile=os.environ.get('NEXUS_CA_BUNDLE') or None)
    opener = request.build_opener(NoRedirect(), request.HTTPSHandler(context=context))
    try:
        try:
            response = opener.open('https://' + host + '/v2/', timeout=30)
        except error.HTTPError as exc:
            response = exc
        with response:
            validate_challenge(response.code, response.headers.get('WWW-Authenticate', ''), host)
    except (error.URLError, TimeoutError, OSError):
        raise NexusError('Registry TLS/connectivity check failed. Check CA trust, DNS and proxy configuration.') from None


def docker(args, config=None, password=None, check=True):
    command = ['docker'] + (['--config', str(config)] if config else []) + args
    env = {key: value for key, value in os.environ.items()
           if not key.startswith('NEXUS_')}
    result = subprocess.run(command, input=password, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, env=env, check=False)
    if check and result.returncode:
        # Docker output is useful, but a login response must never echo a secret.
        message = 'Docker login failed; check TLS trust, account and registry endpoint.' if password else result.stdout
        raise NexusError(message.strip())
    return result


def login(config, host, prefix):
    user, password = required(prefix + '_USERNAME'), required(prefix + '_PASSWORD')
    docker(['login', host, '--username', user, '--password-stdin'], config, password + '\n')


def image_id(reference, config=None):
    return docker(['image', 'inspect', '--format', '{{.Id}}', reference], config).stdout.strip()


def registry_digest(reference, loopback_connect_host=None):
    host, image = reference.split('/', 1)
    repository, release_tag = image.rsplit(':', 1)
    registry(host)
    url = parse.urlsplit('https://' + host)
    context = ssl.create_default_context(cafile=os.environ.get('NEXUS_CA_BUNDLE') or None)
    connection = http.client.HTTPSConnection(host, context=context, timeout=30)
    if url.hostname in ('localhost', '127.0.0.1') and loopback_connect_host:
        # Keep the registry's original Host header and TLS identity on the Compose network.
        connection._create_connection = lambda address, *args: socket.create_connection(
            (loopback_connect_host, address[1]), *args)
    path = '/v2/' + parse.quote(repository, safe='/') + '/manifests/' + parse.quote(release_tag, safe='')
    headers = {'Accept': ', '.join((
        'application/vnd.oci.image.index.v1+json',
        'application/vnd.docker.distribution.manifest.list.v2+json',
        'application/vnd.oci.image.manifest.v1+json',
        'application/vnd.docker.distribution.manifest.v2+json',
    ))}
    try:
        connection.request('HEAD', path, headers=headers)
        with connection.getresponse() as response:
            challenge = response.getheader('WWW-Authenticate', '')
            validate_challenge(response.status, challenge, host)
        fields = dict(re.findall(r'\b(\w+)="([^"]*)"', challenge))
        realm = parse.urlsplit(fields['realm'])
        query = parse.parse_qsl(realm.query, keep_blank_values=True)
        query.extend((key, fields[key]) for key in ('service', 'scope') if key in fields)
        credentials = required('NEXUS_CI_USERNAME') + ':' + required('NEXUS_CI_PASSWORD')
        basic = base64.b64encode(credentials.encode()).decode('ascii')
        connection.request('GET', (realm.path or '/') + '?' + parse.urlencode(query),
                           headers={'Authorization': 'Basic ' + basic})
        with connection.getresponse() as response:
            if response.status != 200:
                raise NexusError(f'Registry token request failed (HTTP {response.status}).')
            data = json.loads(response.read())
        token = data.get('token') or data.get('access_token')
        if not token:
            raise NexusError('Registry returned no authentication token.')
        headers['Authorization'] = 'Bearer ' + token
        connection.request('HEAD', path, headers=headers)
        with connection.getresponse() as response:
            digest = response.getheader('Docker-Content-Digest', '')
            if response.status != 200 or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
                raise NexusError(f'Registry did not return a manifest digest for {reference} (HTTP {response.status}).')
            return digest
    finally:
        connection.close()


def push_digest(reference, config=None, loopback_connect_host=None):
    result = docker(['push', reference], config)
    digests = re.findall(r'\bdigest:\s*(sha256:[0-9a-f]{64})\b', result.stdout)
    if digests:
        return digests[-1]

    # Podman's Docker API can complete the push without printing a digest.
    return registry_digest(reference, loopback_connect_host)


def read_manifest(path, host):
    try:
        data = json.loads(Path(path).read_text())
    except FileNotFoundError:
        raise NexusError(f'Release manifest is missing: {path}') from None
    if not isinstance(data, dict):
        raise NexusError('Release manifest must be a JSON object.')
    if data.get('schema') != 1 or data.get('registry') != host:
        raise NexusError('Manifest schema/registry mismatch.')
    tag(data.get('source_tag', ''))
    entries = data.get('images', [])
    if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
        raise NexusError('Release manifest images must be a list of objects.')
    names = [item.get('service') for item in entries]
    expected = set(SERVICES) | ({'frontend'} if 'frontend' in names else set())
    if len(names) != len(expected) or set(names) != expected:
        raise NexusError('Manifest must contain each service exactly once.')
    for item in entries:
        if (item.get('repository') != host + '/buy02/' + item['service']
                or not re.fullmatch(r'sha256:[0-9a-f]{64}', item.get('digest', ''))
                or not re.fullmatch(r'sha256:[0-9a-f]{64}', item.get('image_id', ''))):
            raise NexusError('Invalid repository, digest or image ID in release manifest.')
        tag(item.get('tag', ''))
    return data


def deployment_manifest(path, host, release):
    if not re.fullmatch(r'[1-9][0-9]*', release):
        raise NexusError('Deployment release must be a positive Jenkins build number.')
    data = read_manifest(path, host)
    if data['source_tag'] != release or {item['service'] for item in data['images']} != set(APPLICATIONS):
        raise NexusError(f'Manifest must describe release #{release} and all seven application images: {path}')
    return data


def check_jars():
    for service in SERVICES:
        _, artifact, version = coordinates(service)
        target = ROOT / service / 'target'
        expected = target / f'{artifact}-{version}.jar'
        matches = sorted(target.glob('*.jar'))
        if matches != [expected] or not expected.is_file() or not expected.stat().st_size:
            found = ', '.join(path.name for path in matches) or 'none'
            raise NexusError(f'{service} Docker build requires exactly {expected.name} in target/; found: {found}')
        print(f'VERIFIED Docker build input: {service}/target/{expected.name}')


def pull(data, config, smoke=False):
    for item in data['images']:
        pinned = item['repository'] + '@' + item['digest']
        try:
            docker(['pull', pinned], config)
        except NexusError as exc:
            raise NexusError(f'Cannot retrieve {item["service"]} at {item["digest"]}: {exc}') from exc
        if image_id(pinned, config) != item['image_id']:
            raise NexusError('Pulled image differs from the published image: ' + item['service'])
        if smoke and item['service'] != 'frontend':
            docker(['run', '--rm', '--network', 'none', '--entrypoint', 'java', pinned, '-version'], config)
        # Restore the exact source tag expected by the existing staging Compose/rollback.
        docker(['tag', pinned, item['service'] + ':' + tag(data['source_tag'])], config)
        print('VERIFIED pull ' + pinned)


def verify_deployment(data, project, env_file):
    expected = {item['service']: item['image_id'] for item in data['images']}
    compose = ['compose', '-p', project, '--env-file', env_file, 'ps', '--all', '--quiet']
    for service in PLATFORM + APPLICATIONS:
        ids = docker(compose + [service]).stdout.split()
        if len(ids) != 1:
            raise NexusError(f'Expected one container for {project}/{service}; found {len(ids)}.')
        for attempt in range(18):
            actual, state, health = docker([
                'inspect', '--format',
                '{{.Image}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}',
                ids[0],
            ]).stdout.split()
            if service in expected and actual != expected[service]:
                raise NexusError(f'{service} runs {actual}; expected {expected[service]} from release #{data["source_tag"]}.')
            if state == 'running' and health == 'healthy':
                print(f'VERIFIED running {service}: {actual} ({health})', flush=True)
                break
            if state in ('exited', 'dead', 'removing') or attempt == 17:
                raise NexusError(f'{project}/{service} did not become healthy (state={state}, health={health}).')
            print(f'Waiting for {project}/{service} ({state}, {health})', flush=True)
            time.sleep(5)


def record_release(data, state):
    release = data['source_tag']
    history = state / 'releases'
    history.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest = history / f'release-{release}.json'
    pointer = state / 'last-successful-release'
    for directory, contents, destination, immutable in (
        (history, json.dumps(data, indent=2) + '\n', manifest, True),
        (state, release + '\n', pointer, False),
    ):
        with tempfile.NamedTemporaryFile(mode='w', dir=directory, delete=False) as temp:
            temporary = Path(temp.name)
        try:
            with temporary.open('w') as stream:
                stream.write(contents)
                stream.flush()
                os.fsync(stream.fileno())
            if immutable:
                try:
                    os.link(temporary, destination)
                except FileExistsError:
                    if json.loads(destination.read_text()) != data:
                        raise NexusError(f'Refusing to overwrite existing release manifest: {destination}') from None
            else:
                os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    print(f'Recorded healthy release #{release}: {manifest}')


def publish(args):
    host = registry(required('NEXUS_DOCKER_REGISTRY'))
    output = Path(args.manifest)
    if output.exists():
        raise NexusError('Release manifest already exists; preserve it and choose a new output file.')
    names = SERVICES + (('frontend',) if args.include_frontend else ())
    source_tag, release_tag = tag(args.source_tag), tag(args.tag)
    # Inspect all sources and credentials before the first upload.
    for prefix in ('NEXUS_CI',):
        required(prefix + '_USERNAME')
        required(prefix + '_PASSWORD')
    entries = [dict(service=name, repository=host + '/buy02/' + name,
                    tag=release_tag, image_id=image_id(name + ':' + source_tag)) for name in names]
    verify_tls(host)
    commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True,
                            capture_output=True, check=True).stdout.strip()
    data = dict(schema=1, registry=host, source_tag=source_tag, git_commit=commit,
                maven={name: ':'.join(coordinates(name)) for name in SERVICES}, images=entries)
    with tempfile.TemporaryDirectory(prefix='buy02-docker-publish-') as publisher:
        login(publisher, host, 'NEXUS_CI')
        for item in entries:
            reference = item['repository'] + ':' + release_tag
            docker(['tag', item['service'] + ':' + source_tag, reference], publisher)
            item['digest'] = push_digest(reference, publisher)
            print('PUBLISHED ' + reference + '@' + item['digest'])
    # Save uploaded digests even if read-back verification fails, for safe retry/rollback.
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x') as stream:
        json.dump(data, stream, indent=2)
        stream.write('\n')
    with tempfile.TemporaryDirectory(prefix='buy02-docker-read-') as reader:
        login(reader, host, 'NEXUS_CI')
        pull(data, reader, smoke=True)
    print('VERIFIED release manifest: ' + str(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('check-jars', help='Reject ambiguous backend Docker build inputs')
    p = commands.add_parser('push-digest', help='Push a tagged image and print its registry digest')
    p.add_argument('reference')
    p.add_argument('--loopback-connect-host')
    p = commands.add_parser('tag', help='Generate version/commit/build tag')
    p.add_argument('--build', required=True)
    p = commands.add_parser('build', help='Build existing packaged application artifacts')
    p.add_argument('--source-tag', required=True)
    p.add_argument('--include-frontend', action='store_true')
    p = commands.add_parser('publish', help='Push images, then pull/verify using nexus-ci')
    p.add_argument('--source-tag', required=True)
    p.add_argument('--tag', required=True)
    p.add_argument('--manifest', required=True)
    p.add_argument('--include-frontend', action='store_true')
    p = commands.add_parser('pull', help='Retrieve an existing release, including rollback')
    p.add_argument('--manifest', required=True)
    p.add_argument('--release', help='Require all seven images and this Jenkins build number')
    p = commands.add_parser('verify-deployment', help='Verify Compose health and running image identities')
    p.add_argument('--manifest', required=True)
    p.add_argument('--release', required=True)
    p.add_argument('--project', required=True)
    p.add_argument('--env-file', required=True)
    p.add_argument('--record-in', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'check-jars':
            check_jars()
        elif args.command == 'push-digest':
            print(push_digest(args.reference, loopback_connect_host=args.loopback_connect_host))
        elif args.command == 'tag':
            if not re.fullmatch(r'[0-9]+', args.build):
                raise NexusError('Build identifier must be numeric.')
            versions = {coordinates(name)[2] for name in SERVICES}
            if len(versions) != 1:
                raise NexusError('Service versions differ; select a release tag explicitly.')
            commit = subprocess.run(['git', 'rev-parse', '--short=12', 'HEAD'], cwd=ROOT,
                                    capture_output=True, text=True, check=True).stdout.strip()
            print(tag(next(iter(versions)) + '-g' + commit + '-b' + args.build))
        elif args.command == 'build':
            check_jars()
            for name in SERVICES + (('frontend',) if args.include_frontend else ()):
                print(docker(['build', '--load', '-t', name + ':' + tag(args.source_tag),
                              str(ROOT / name)]).stdout, end='')
        elif args.command == 'publish':
            publish(args)
        elif args.command == 'pull':
            host = registry(required('NEXUS_DOCKER_REGISTRY'))
            data = (deployment_manifest(args.manifest, host, args.release) if args.release is not None
                    else read_manifest(args.manifest, host))
            verify_tls(host)
            with tempfile.TemporaryDirectory(prefix='buy02-docker-read-') as reader:
                login(reader, host, 'NEXUS_CI')
                pull(data, reader, smoke=True)
        else:
            host = registry(required('NEXUS_DOCKER_REGISTRY'))
            data = deployment_manifest(args.manifest, host, args.release)
            os.environ['APP_IMAGE_TAG'] = args.release
            verify_deployment(data, args.project, args.env_file)
            if args.record_in is not None:
                record_release(data, args.record_in)
    except (NexusError, OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

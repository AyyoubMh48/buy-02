#!/usr/bin/env python3
"""Create Docker credentials or automatically configure Nexus accounts and Jenkins."""
import argparse
import getpass
import os
from pathlib import Path
import re
import secrets
import shlex
import stat
import sys
import tempfile
from types import SimpleNamespace

from nexus_api import Client, NexusError, base_url
from setup_credentials import private_environment

ROOT = Path(__file__).resolve().parents[2]
ACCOUNTS = (
    ('NEXUS_READ', 'buy02-reader'),
    ('NEXUS_PUBLISH', 'buy02-publisher'),
    ('NEXUS_DOCKER_READ', 'buy02-docker-reader'),
    ('NEXUS_DOCKER_PUBLISH', 'buy02-docker-publisher'),
)


def read_private(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, encoding='utf-8') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise NexusError('Private credential files must be owned by you with mode 0600.')
        return stream.read()


def save_private(path, text, replace=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not replace:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(text)
        return
    descriptor, temporary = tempfile.mkstemp(prefix='.nexus-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def automatic_setup(args):
    if not args.admin_password_file:
        raise NexusError('--auto requires --admin-password-file with the current Nexus admin password (not a SonarQube token).')
    try:
        password = read_private(args.admin_password_file).rstrip('\r\n')
    except FileNotFoundError:
        raise NexusError('Nexus administrator password file not found: ' + str(args.admin_password_file)) from None
    if not password.strip() or any(char in password for char in '\r\n\0'):
        raise NexusError('The admin password file must contain one nonempty password line.')
    values = {'NEXUS_URL': base_url(args.url), 'NEXUS_ADMIN_USERNAME': 'admin',
              'NEXUS_ADMIN_PASSWORD': password}
    ca = ROOT / '.local/nexus-tls/ca.crt'
    if ca.is_file():
        values['NEXUS_CA_BUNDLE'] = str(ca)
    with private_environment(values):
        admin = Client()
        admin.require_eula()
        existing = {user['userId'] for user in admin.json('GET', '/security/users')}
        files = [(ROOT / '.local/nexus-maven.env', ACCOUNTS[:2]), (args.file, ACCOUNTS[2:])]
        generated = []
        for path, accounts in files:
            allowed = {'NEXUS_URL'} | {prefix + suffix for prefix, _ in accounts
                                       for suffix in ('_USERNAME', '_PASSWORD', '_EMAIL')}
            if path.exists() or path.is_symlink():
                loaded = {}
                for line in read_private(path).splitlines():
                    key, separator, raw = line.partition('=')
                    words = shlex.split(raw)
                    if not separator or key not in allowed or key in loaded or len(words) != 1:
                        raise NexusError('Invalid saved service-account file; no values displayed.')
                    loaded[key] = words[0]
                if 'NEXUS_URL' in loaded and base_url(loaded['NEXUS_URL']) != values['NEXUS_URL']:
                    raise NexusError('Saved service credentials target another Nexus URL. Use the matching --url.')
                for prefix, _ in accounts:
                    for suffix in ('_USERNAME', '_PASSWORD', '_EMAIL'):
                        if not loaded.get(prefix + suffix):
                            raise NexusError('Saved service-account file is incomplete: ' + prefix + suffix)
                values.update(loaded)
                existing.update(loaded[prefix + '_USERNAME'] for prefix, _ in accounts)
            else:
                for prefix, default in accounts:
                    username = default
                    while username in existing:
                        username = default + '-' + secrets.token_hex(4)
                    existing.add(username)
                    values.update({prefix + '_USERNAME': username,
                                   prefix + '_PASSWORD': secrets.token_urlsafe(32),
                                   prefix + '_EMAIL': username + '@example.invalid'})
                generated.append((path, allowed))
        # Save generated passwords before server writes so an interrupted setup can resume.
        for path, allowed in generated:
            save_private(path, ''.join(key + '=' + shlex.quote(values[key]) + '\n'
                                       for key in sorted(allowed)))
        with private_environment(values):
            import manage
            import registry
            manage.provision(SimpleNamespace(apply=True))
            for method, endpoint, payload in registry.plan(admin):
                admin.json(method, endpoint, payload)
            if registry.plan(admin):
                raise NexusError('Docker provisioning is incomplete; rerun --auto to resume.')
            # Confirm the saved passwords authenticate without granting administration.
            for prefix, _ in ACCOUNTS:
                with Client(prefix).open('GET', '/service/rest/v1/security/users', allowed=(403,)):
                    pass
        directory = ROOT / 'jenkins-lab/jenkins-secrets'
        for prefix, _ in ACCOUNTS:
            for suffix in ('_USERNAME', '_PASSWORD'):
                save_private(directory / (prefix + suffix), values[prefix + suffix], replace=True)
        save_private(directory / 'NEXUS_CI_URL', os.environ.get('NEXUS_CI_URL', 'https://nexus.buy02.test:8443'), replace=True)
        save_private(directory / 'NEXUS_CI_REGISTRY', os.environ.get('NEXUS_CI_REGISTRY', 'nexus.buy02.test:5443'), replace=True)
    print('Configured Maven and Docker reader/publisher accounts; existing account passwords were not reset.')
    print('Saved private service credentials and Jenkins bindings. No administrator password was copied.')
    print('Restart Jenkins after active builds finish to load its Nexus credentials.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--file', type=Path, default=ROOT / '.local/nexus-docker.env')
    parser.add_argument('--auto', action='store_true', help='Generate/reuse Maven and Docker service credentials, provision Nexus, and write Jenkins bindings without prompts')
    parser.add_argument('--admin-password-file', type=Path, help='Private mode-0600 file containing the current Nexus administrator password')
    parser.add_argument('--url', default='http://127.0.0.1:8081', help='Nexus endpoint; defaults to the local instance')
    args = parser.parse_args()
    if args.auto:
        try:
            automatic_setup(args)
            return 0
        except NexusError as exc:
            print('ERROR: ' + str(exc), file=sys.stderr)
        except (OSError, ValueError):
            print('ERROR: Check the admin password file and saved credential files (regular files, owned by you, mode 0600). No secret values displayed.', file=sys.stderr)
        return 1
    if args.admin_password_file:
        parser.error('--admin-password-file requires --auto.')
    path = Path(args.file)
    if path.exists():
        parser.error('File already exists; load/reuse it instead of replacing credentials.')
    values = {'NEXUS_URL': base_url(args.url)}
    for prefix, default in [('NEXUS_DOCKER_READ', 'buy02-docker-reader'),
                            ('NEXUS_DOCKER_PUBLISH', 'buy02-docker-publisher')]:
        user = input(f'{prefix} username [{default}]: ').strip() or default
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', user) or user in ('admin', 'anonymous'):
            parser.error('Invalid service-account username.')
        email = input(f'{prefix} email: ').strip()
        if not email or '@' not in email:
            parser.error('Supply a service-account email address.')
        while True:
            password = getpass.getpass(f'{prefix} password (Enter generates one for a NEW account): ')
            if not password:
                password = secrets.token_urlsafe(32)
                break
            if len(password) < 16 or any(c in password for c in '\r\n\0'):
                print('Use at least 16 characters, or press Enter to generate a password; try again.')
                continue
            if getpass.getpass('Confirm password: ') != password:
                print('Passwords differ; try again.')
                continue
            break
        values.update({prefix + '_USERNAME': user, prefix + '_PASSWORD': password,
                       prefix + '_EMAIL': email})
    if values['NEXUS_DOCKER_READ_USERNAME'] == values['NEXUS_DOCKER_PUBLISH_USERNAME']:
        parser.error('Reader and publisher accounts must differ.')
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        for key, value in values.items():
            stream.write(key + '=' + shlex.quote(value) + '\n')
    print('Created private service-account file: ' + str(path))
    print('Existing Nexus account passwords must match; provisioning never resets them.')
    return 0


if __name__ == '__main__':
    sys.exit(main())

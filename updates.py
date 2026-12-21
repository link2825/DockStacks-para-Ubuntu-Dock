#!/usr/bin/python3
"""Actualizaciones optativas de Releases estables del repositorio oficial."""
import argparse
import ast
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import zipfile

REPO = 'link2825/DockStacks-para-Ubuntu-Dock'
UUID = 'carpetas-isla@manuel.local'
EXTENSION_SCHEMA = 'schemas/org.gnome.shell.extensions.carpetas-isla.gschema.xml'
APP_VERSION = '17.0.0'
ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('XDG_DATA_HOME', str(Path.home() / '.local/share')))
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config')))
STATE = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state'))) / 'dockstacks'
MANAGER = DATA / 'dockstacks/manager'
EXTENSION = DATA / 'gnome-shell/extensions' / UUID
LAUNCHER = DATA / 'applications/com.github.link2825.DockStacks.desktop'
LEGACY_LAUNCHER = DATA / 'applications/dockstacks.desktop'
ICON = DATA / 'icons/hicolor/256x256/apps/com.github.link2825.DockStacks.png'
TIMER = 'dockstacks-updates.timer'
SERVICE = 'dockstacks-updates.service'
MAX_ZIP = 40 * 1024 * 1024
MAX_EXPANDED = 150 * 1024 * 1024
HEADERS = {'User-Agent': 'DockStacks/' + APP_VERSION, 'Accept': 'application/vnd.github+json'}


class UpdateError(Exception):
    pass


def version_tuple(value):
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', str(value))
    if not match:
        raise UpdateError('La versión no tiene el formato estable vN.N.N.')
    return tuple(map(int, match.groups()))


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {} if default is None else default


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        json.dump(value, stream, ensure_ascii=False)
        temporary = Path(stream.name)
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def preferences():
    return load_json(CONFIG / 'dockstacks/updates.json', {'daily': False})


def installed_version():
    # The manager and extension are updated together; either older component
    # must allow a repair/update instead of claiming the install is current.
    manager = version_tuple(APP_VERSION)
    extension = load_json(EXTENSION / 'metadata.json').get('version', 0)
    return min(manager, (int(extension), 0, 0))


def official_url(url, download=False):
    parsed = urlparse(str(url))
    hosts = {'api.github.com', 'github.com'}
    if download:
        hosts |= {'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
    if parsed.scheme != 'https' or parsed.hostname not in hosts or parsed.username or parsed.password:
        raise UpdateError('La descarga no pertenece a un servidor HTTPS de GitHub permitido.')
    return url


def request_bytes(url, limit, download=False):
    request = Request(official_url(url, download), headers=HEADERS)
    with urlopen(request, timeout=25) as response:
        official_url(response.url, download)
        content = response.read(limit + 1)
    if len(content) > limit:
        raise UpdateError('La respuesta supera el tamaño permitido.')
    return content


def parse_release(data, current):
    if not isinstance(data, dict) or data.get('draft') or data.get('prerelease'):
        raise UpdateError('La publicación recibida no es una versión estable.')
    tag = data.get('tag_name', '')
    version = version_tuple(tag)
    page = f'https://github.com/{REPO}/releases/tag/{tag}'
    if data.get('html_url') != page:
        raise UpdateError('La publicación no pertenece al repositorio esperado.')
    name = f'DockStacks-{tag}.zip'
    asset = next((a for a in data.get('assets', []) if a.get('name') == name), None)
    if asset is None:
        raise UpdateError('La Release todavía no contiene el paquete instalable de DockStacks.')
    expected_url = f'https://github.com/{REPO}/releases/download/{tag}/{name}'
    if asset.get('browser_download_url') != expected_url:
        raise UpdateError('El paquete no pertenece a la Release esperada.')
    digest = asset.get('digest', '')
    if not re.fullmatch(r'sha256:[a-fA-F0-9]{64}', digest):
        raise UpdateError('GitHub todavía no informa una suma SHA-256 válida del paquete.')
    return {'tag': tag, 'version': list(version), 'available': version > tuple(current),
            'url': page, 'download_url': expected_url, 'digest': digest.lower(),
            'name': name, 'size': int(asset.get('size', 0)), 'notes': str(data.get('body') or '')[:20000]}


def check_release():
    try:
        raw = request_bytes(f'https://api.github.com/repos/{REPO}/releases/latest', 2 * 1024 * 1024)
    except HTTPError as error:
        if error.code == 404:
            return {'available': False, 'no_release': True,
                    'message': 'Aún no hay una Release estable publicada en GitHub.'}
        raise UpdateError(f'GitHub respondió con error {error.code}. Inténtalo más tarde.') from error
    try:
        result = parse_release(json.loads(raw), installed_version())
    except (ValueError, TypeError) as error:
        raise UpdateError('La respuesta de GitHub no es válida.') from error
    save_json(STATE / 'latest.json', {**result, 'checked_at': int(time.time())})
    return result


def notify_release(release):
    try:
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        body = f"Está disponible DockStacks {release['tag']}. Abre DockStacks y pulsa Actualizar ahora."
        bus.call_sync('org.freedesktop.Notifications', '/org/freedesktop/Notifications',
                      'org.freedesktop.Notifications', 'Notify',
                      GLib.Variant('(susssasa{sv}i)', ('DockStacks', 0,
                          'com.github.link2825.DockStacks', 'Nueva versión de DockStacks',
                          body, [], {}, -1)), None, Gio.DBusCallFlags.NONE, 5000, None)
        return True
    except Exception as error:
        print(f'No se pudo mostrar la notificación: {error}', file=sys.stderr)
        return False


def daily_check():
    if not preferences().get('daily', False):
        return {'available': False, 'disabled': True}
    result = check_release()
    state = load_json(STATE / 'notification.json')
    if (result.get('available') and state.get('notified') != result['tag']
            and time.time() >= state.get('snooze_until', 0)):
        if notify_release(result):
            save_json(STATE / 'notification.json', {'notified': result['tag']})
    return result


def snooze():
    state = load_json(STATE / 'notification.json')
    state['snooze_until'] = time.time() + 86400
    save_json(STATE / 'notification.json', state)


def unit_quote(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def install_timer():
    directory = CONFIG / 'systemd/user'
    directory.mkdir(parents=True, exist_ok=True)
    executable = unit_quote(MANAGER / 'updates.py')
    (directory / 'dockstacks-updates.service').write_text(
        '[Unit]\nDescription=Buscar actualizaciones de DockStacks\n'
        '[Service]\nType=oneshot\n'
        f'ExecStart=/usr/bin/python3 {executable} --daily\n'
        'TimeoutStartSec=60\n', encoding='utf-8')
    (directory / 'dockstacks-updates.timer').write_text(
        '[Unit]\nDescription=Revisión diaria opcional de DockStacks\n'
        '[Timer]\nOnCalendar=daily\nOnStartupSec=5min\nRandomizedDelaySec=15min\n'
        'Persistent=true\n[Install]\nWantedBy=timers.target\n', encoding='utf-8')
    subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True, capture_output=True, text=True, timeout=15)


def set_daily(enabled):
    if not shutil.which('systemctl'):
        raise UpdateError('Este sistema no dispone de systemd de usuario.')
    previous = preferences()
    if enabled:
        install_timer()
    subprocess.run(['systemctl', '--user', 'enable' if enabled else 'disable', '--now',
                    'dockstacks-updates.timer'], check=True, capture_output=True, text=True, timeout=15)
    if not enabled:
        subprocess.run(['systemctl', '--user', 'stop', 'dockstacks-updates.service'],
                       check=False, capture_output=True, text=True, timeout=15)
    save_json(CONFIG / 'dockstacks/updates.json', {**previous, 'daily': bool(enabled)})


def restore_timer():
    # Installation never turns daily checks on unless the user selected them.
    if preferences().get('daily', False):
        set_daily(True)


def install_command(*args, env=None):
    result = subprocess.run(args, capture_output=True, text=True, timeout=30, env=env)
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise UpdateError(detail or f'Falló {args[0]} ({result.returncode}).')
    return result.stdout.strip()


def install_preflight():
    if os.geteuid() == 0:
        raise UpdateError('Ejecuta el instalador con tu usuario normal, sin sudo.')
    missing = [name for name in ('gnome-shell', 'gnome-extensions', 'gsettings', 'glib-compile-schemas')
               if not shutil.which(name)]
    if missing:
        raise UpdateError('Faltan dependencias: ' + ', '.join(missing))
    shell_version = install_command('gnome-shell', '--version')
    if not re.search(r'\b50\.', shell_version):
        raise UpdateError(f'DockStacks requiere GNOME Shell 50. Detectado: {shell_version}')
    install_command('glib-compile-schemas', '--version')

    archive = ROOT / f'{UUID}.shell-extension.zip'
    with zipfile.ZipFile(archive) as package:
        required = {'metadata.json', 'extension.js', 'prefs.js', EXTENSION_SCHEMA}
        if not required.issubset(package.namelist()) or package.testzip():
            raise UpdateError('El ZIP de la extensión está incompleto o dañado.')
        for member in package.infolist():
            path = PurePosixPath(member.filename)
            if (path.is_absolute() or '..' in path.parts or '\\' in member.filename
                    or stat.S_ISLNK(member.external_attr >> 16)):
                raise UpdateError('El ZIP de la extensión contiene una ruta no permitida.')
        metadata = json.loads(package.read('metadata.json'))
        if metadata.get('uuid') != UUID or '50' not in metadata.get('shell-version', []):
            raise UpdateError('El ZIP no corresponde a DockStacks para GNOME Shell 50.')
    required = ('dockstacks.py', 'updates.py', 'instalar.sh')
    if any(not (ROOT / name).is_file() for name in required):
        raise UpdateError('Faltan archivos del gestor en el paquete.')
    if not any((ROOT / name).is_file() for name in
               ('extension/assets/dockstacks.png', 'assets/dockstacks.png')):
        raise UpdateError('Falta el icono del gestor en el paquete.')
    if preferences().get('daily', False):
        if not shutil.which('systemctl'):
            raise UpdateError('Falta systemctl para la revisión diaria configurada.')
        install_command('systemctl', '--user', 'show', '--property=Version', '--value')

    extensions = set(install_command('gnome-extensions', 'list').splitlines())
    if extensions.isdisjoint({'ubuntu-dock@ubuntu.com', 'dash-to-dock@micxgx.gmail.com'}):
        raise UpdateError('Falta Ubuntu Dock o Dash to Dock en la sesión de GNOME.')
    registered = UUID in extensions
    settings = {key: install_extension_list(key)
                for key in ('enabled-extensions', 'disabled-extensions')}
    return archive, registered, settings


def install_extension_list(key):
    value = install_command('gsettings', 'get', 'org.gnome.shell', key)
    return ast.literal_eval(value.removeprefix('@as '))


def restore_extension_state(settings):
    for key, original in settings.items():
        current = install_extension_list(key)
        if (UUID in original) == (UUID in current):
            continue
        if UUID in original:
            current.insert(original.index(UUID), UUID)
        else:
            current.remove(UUID)
        install_command('gsettings', 'set', 'org.gnome.shell', key, repr(current))


@contextlib.contextmanager
def install_transaction(targets, operation='instalación'):
    backups = {}
    parents = set()
    temporary = []
    keep_backups = False
    try:
        for target in targets:
            if target.is_symlink():
                raise UpdateError(f'El destino es un enlace simbólico: {target}')
            parent = target.parent
            while not parent.exists():
                parents.add(parent)
                parent = parent.parent
            if not target.exists():
                backups[target] = None
                continue
            directory = Path(tempfile.mkdtemp(prefix='.dockstacks-respaldo-', dir=target.parent))
            temporary.append(directory)
            backup = directory / target.name
            if target.is_dir():
                shutil.copytree(target, backup, symlinks=True)
            else:
                shutil.copy2(target, backup)
            backups[target] = backup
        try:
            yield
        except BaseException as error:
            failures = []
            for target, backup in reversed(backups.items()):
                try:
                    if target.is_dir() and not target.is_symlink():
                        shutil.rmtree(target)
                    else:
                        target.unlink(missing_ok=True)
                    if backup is not None:
                        backup.replace(target)
                except OSError as rollback_error:
                    failures.append(f'{target}: {rollback_error}')
            for parent in sorted(parents, key=lambda path: len(path.parts), reverse=True):
                try:
                    parent.rmdir()
                except OSError:
                    pass  # An existing file from another operation may now use it.
            if failures:
                keep_backups = True
                raise UpdateError(f'Falló la {operation}: {error}. Reversión incompleta: '
                                  + '; '.join(failures)
                                  + '. Respaldos: ' + ', '.join(map(str, temporary))) from error
            raise UpdateError(f'Falló la {operation}; se restauraron los archivos anteriores. {error}') from error
    finally:
        if not keep_backups:
            for directory in temporary:
                shutil.rmtree(directory, ignore_errors=True)


@contextlib.contextmanager
def installation_lock():
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}'))
    if not runtime.is_dir() or runtime.stat().st_uid != os.getuid():
        raise UpdateError('Falta el directorio de ejecución de tu sesión de GNOME.')
    fd = os.open(runtime / 'dockstacks-install.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise UpdateError('Ya hay otra operación de instalación de DockStacks en curso.') from error
        yield


def install_local(save_launcher, launcher_targets):
    archive, registered, settings = install_preflight()
    with installation_lock():
        with install_transaction((EXTENSION, *launcher_targets)):
            # The archive and its destination are local. Avoid unrelated GVfs metadata writes.
            install_command('gnome-extensions', 'install', '--force', str(archive),
                            env={**os.environ, 'GIO_USE_VFS': 'local'})
            with zipfile.ZipFile(archive) as package:
                for name in ('metadata.json', 'extension.js', 'prefs.js', EXTENSION_SCHEMA):
                    if (EXTENSION / name).read_bytes() != package.read(name):
                        raise UpdateError(f'El archivo instalado no coincide con el paquete: {name}')
            if not (EXTENSION / 'schemas/gschemas.compiled').stat().st_size:
                raise UpdateError('GNOME no generó el esquema GSettings de la extensión.')
            save_launcher()
            if registered:
                try:
                    install_command('gnome-extensions', 'enable', UUID)
                except BaseException as error:
                    try:
                        restore_extension_state(settings)
                    except Exception as rollback_error:
                        raise UpdateError(f'{error}. No se pudo restaurar la habilitación: '
                                          f'{rollback_error}') from error
                    raise
    return registered


def uninstall_local():
    if os.geteuid() == 0:
        raise UpdateError('Desinstala con tu usuario normal, sin sudo.')
    with update_lock(), installation_lock():
        uninstall_files()
    return {'uninstalled': True}


def uninstall_files():
    targets = [EXTENSION, MANAGER, LAUNCHER, ICON]
    if LEGACY_LAUNCHER.is_file() and 'dockstacks/manager' in LEGACY_LAUNCHER.read_text():
        targets.append(LEGACY_LAUNCHER)
    units = [CONFIG / 'systemd/user' / name for name in (TIMER, SERVICE)]
    units = [path for path in units if path.exists() or path.is_symlink()]
    targets.extend(units)

    remove_registered = False
    if EXTENSION.exists():
        extensions = install_command('gnome-extensions', 'list', '--user').splitlines()
        remove_registered = UUID in extensions
    extension_settings = {key: install_extension_list(key)
                          for key in ('enabled-extensions', 'disabled-extensions')} if remove_registered else {}
    timer_present = any(path.name == TIMER for path in units)
    if units:
        install_command('systemctl', '--user', 'show', '--property=Version', '--value')
    timer_enabled = timer_present and systemd_unit_status('is-enabled', TIMER)
    timer_active = timer_present and systemd_unit_status('is-active', TIMER)

    timer_changed = extension_changed = False
    try:
        with install_transaction(targets, operation='desinstalación'):
            if units:
                timer_changed = True
                if timer_present:
                    install_command('systemctl', '--user', 'disable', '--now', TIMER)
                if any(path.name == SERVICE for path in units):
                    install_command('systemctl', '--user', 'stop', SERVICE)
                for path in units:
                    path.unlink()
                install_command('systemctl', '--user', 'daemon-reload')
            for target in targets:
                if target == EXTENSION or target in units:
                    continue
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink(missing_ok=True)
            if remove_registered:
                extension_changed = True
                install_command('gnome-extensions', 'uninstall', UUID,
                                env={**os.environ, 'GIO_USE_VFS': 'local'})
                if EXTENSION.exists():
                    raise UpdateError('GNOME todavía conserva la carpeta de la extensión.')
            elif EXTENSION.exists():
                shutil.rmtree(EXTENSION)
    except Exception as error:
        try:
            if extension_changed:
                restore_extension_state(extension_settings)
            if timer_changed:
                install_command('systemctl', '--user', 'daemon-reload')
                if timer_enabled:
                    install_command('systemctl', '--user', 'enable', TIMER)
                if timer_active:
                    install_command('systemctl', '--user', 'start', TIMER)
        except Exception as rollback_error:
            raise UpdateError(f'{error}. No se pudo restaurar el estado de la sesión: '
                              f'{rollback_error}') from error
        raise


def systemd_unit_status(action, unit):
    result = subprocess.run(['systemctl', '--user', action, '--quiet', unit],
                            capture_output=True, text=True, timeout=15)
    if result.stderr.strip():
        raise UpdateError(result.stderr.strip())
    return result.returncode == 0


def extract_package(archive, destination, expected_major):
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        if sum(m.file_size for m in members) > MAX_EXPANDED or len(members) > 2000:
            raise UpdateError('El paquete descomprimido supera el límite permitido.')
        roots = set()
        for member in members:
            path = PurePosixPath(member.filename)
            if path.is_absolute() or '..' in path.parts or '\\' in member.filename:
                raise UpdateError('El ZIP contiene una ruta no permitida.')
            mode = member.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise UpdateError('El ZIP contiene un enlace simbólico no permitido.')
            if path.parts:
                roots.add(path.parts[0])
        if len(roots) != 1:
            raise UpdateError('El ZIP no contiene una carpeta única de instalación.')
        bundle.extractall(destination)
    root = Path(destination) / roots.pop()
    required = ['dockstacks.py', 'updates.py', 'instalar.sh', 'instalar-visual.sh',
                'carpetas-isla@manuel.local.shell-extension.zip', 'extension/metadata.json']
    if any(not (root / name).is_file() for name in required):
        raise UpdateError('El paquete está incompleto.')
    metadata = load_json(root / 'extension/metadata.json')
    if metadata.get('uuid') != UUID or metadata.get('version') != expected_major:
        raise UpdateError('La identidad o versión de la extensión no coincide con la Release.')
    with zipfile.ZipFile(root / 'carpetas-isla@manuel.local.shell-extension.zip') as extension:
        if json.loads(extension.read('metadata.json')) != metadata or extension.testzip():
            raise UpdateError('El ZIP de la extensión no coincide con el proyecto.')
    return root


@contextlib.contextmanager
def update_lock():
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / 'update.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise UpdateError('Ya hay otra actualización en curso.') from error
        yield


def prune_update_backups(keep=None):
    backups = [path for path in STATE.glob('backup-*')
               if re.fullmatch(r'backup-\d+', path.name) and not path.is_symlink() and path.is_dir()]
    if keep is None:
        keep = max(backups, key=lambda path: int(path.name.removeprefix('backup-')), default=None)
    for previous in backups:
        if previous != keep:
            try:
                shutil.rmtree(previous)
            except OSError as error:
                print(f'No se pudo retirar el respaldo anterior {previous}: {error}', file=sys.stderr)


def install_downloaded(root, runner=subprocess.run):
    # Keep both components for rollback; do not read or overwrite dconf/icon choices.
    enabled = runner(['gnome-extensions', 'list', '--enabled'], check=True,
                     capture_output=True, text=True, timeout=15).stdout.splitlines()
    was_enabled = UUID in enabled
    backup = STATE / ('backup-' + str(time.time_ns()))
    backup.mkdir(parents=True)
    components = [('manager', MANAGER), ('extension', EXTENSION)]
    try:
        for name, target in components:
            if target.is_dir():
                shutil.copytree(target, backup / name, symlinks=True)
    except OSError:
        shutil.rmtree(backup, ignore_errors=True)
        raise
    try:
        runner(['bash', str(root / 'instalar-visual.sh')], check=True,
               capture_output=True, text=True, timeout=120, cwd=root)
        if not was_enabled:
            runner(['gnome-extensions', 'disable', UUID], check=True,
                   capture_output=True, text=True, timeout=15)
    except Exception as error:
        try:
            for name, target in components:
                if (backup / name).exists():
                    if target.exists():
                        shutil.rmtree(target)
                    shutil.copytree(backup / name, target, symlinks=True)
        except OSError as rollback_error:
            raise UpdateError(f'La instalación falló y la restauración no se completó. '
                              f'Se conserva el respaldo en {backup}. {rollback_error}') from error
        shutil.rmtree(backup, ignore_errors=True)
        raise UpdateError('La instalación falló; se restauraron los archivos anteriores. '
                          'Cierra sesión y vuelve a entrar.') from error
    prune_update_backups(backup)
    return str(backup)


def apply_update(expected_tag):
    if os.geteuid() == 0:
        raise UpdateError('Actualiza con tu usuario normal, sin sudo.')
    with update_lock():
        # Fetch again rather than trusting stale cached download addresses.
        release = check_release()
        if not release.get('available') or release.get('tag') != expected_tag:
            raise UpdateError('La Release cambió o ya no hay una actualización pendiente. Busca de nuevo.')
        if not 0 < release['size'] <= MAX_ZIP:
            raise UpdateError('El tamaño del paquete no es válido.')
        with tempfile.TemporaryDirectory(prefix='dockstacks-update-') as temporary:
            work = Path(temporary)
            content = request_bytes(release['download_url'], MAX_ZIP, download=True)
            if len(content) != release['size'] or 'sha256:' + hashlib.sha256(content).hexdigest() != release['digest']:
                raise UpdateError('El paquete no supera la verificación SHA-256 de GitHub.')
            archive = work / 'package.zip'
            archive.write_bytes(content)
            root = extract_package(archive, work / 'extracted', release['version'][0])
            backup = install_downloaded(root)
    return {'installed': release['tag'], 'backup': backup,
            'message': 'Actualización instalada. Cierra DockStacks, cierra sesión y vuelve a entrar.'}


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--check', action='store_true')
    actions.add_argument('--daily', action='store_true')
    actions.add_argument('--apply', metavar='TAG')
    actions.add_argument('--daily-setting', choices=['on', 'off'])
    actions.add_argument('--snooze', action='store_true')
    actions.add_argument('--uninstall', action='store_true')
    actions.add_argument('--prune-backups', action='store_true')
    args = parser.parse_args()
    try:
        if args.check:
            result = check_release()
        elif args.daily:
            result = daily_check()
        elif args.apply:
            result = apply_update(args.apply)
        elif args.daily_setting:
            set_daily(args.daily_setting == 'on')
            result = {'daily': args.daily_setting == 'on'}
        elif args.uninstall:
            result = uninstall_local()
        elif args.prune_backups:
            with update_lock():
                prune_update_backups()
            result = {}
        else:
            snooze()
            result = {'postponed': True}
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())

#!/usr/bin/python3
"""Gestor visual local de DockStacks. No necesita permisos de administrador."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import updates

try:
    import gi
    gi.require_version('Gtk', '4.0')
    gi.require_version('Adw', '1')
    from gi.repository import Adw, Gio, GLib, Gtk
except (ImportError, ValueError) as error:
    message = ('Faltan los componentes gráficos de GNOME. Instala:\n'
               'sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 libglib2.0-bin\n\n' + str(error))
    print(message, file=sys.stderr)
    if '--install' not in sys.argv and shutil.which('zenity'):
        subprocess.run(['zenity', '--error', '--text', message], check=False)
    sys.exit(1)

UUID = 'carpetas-isla@manuel.local'
SHELL_BUS = 'org.gnome.Shell'
SHELL_PATH = '/org/gnome/Shell'
EXTENSIONS_INTERFACE = 'org.gnome.Shell.Extensions'
ROOT = Path(__file__).resolve().parent
DATA = updates.DATA
INSTALLED = updates.EXTENSION
MANAGER = updates.MANAGER
LAUNCHER = updates.LAUNCHER
LEGACY_LAUNCHER = updates.LEGACY_LAUNCHER
ICON = updates.ICON
REOPEN_NOTICE = 'DOCKSTACKS_REOPEN_NOTICE'


def unpack_info(reply):
    """GVariant may unpack nested variants or leave them wrapped."""
    values = reply.unpack()[0]
    return {key: value.unpack() if hasattr(value, 'unpack') else value
            for key, value in values.items()}


def extension_info():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    reply = bus.call_sync(SHELL_BUS, SHELL_PATH, EXTENSIONS_INTERFACE, 'GetExtensionInfo',
                          GLib.Variant('(s)', (UUID,)), None,
                          Gio.DBusCallFlags.NONE, 2000, None)
    return unpack_info(reply)


def save_launcher():
    """Keep the manager after the downloaded project is removed."""
    MANAGER.mkdir(parents=True, exist_ok=True)
    for name in ('dockstacks.py', 'updates.py', 'instalar.sh', 'carpetas-isla@manuel.local.shell-extension.zip'):
        source, target = ROOT / name, MANAGER / name
        if target.is_symlink():
            raise OSError(f'El destino es un enlace simbólico: {target}')
        if source.resolve() != target.resolve():
            shutil.copy2(source, target)
    asset = ROOT / 'extension/assets/dockstacks.png'
    if not asset.is_file():
        asset = ROOT / 'assets/dockstacks.png'
    bundled_icon = MANAGER / 'assets/dockstacks.png'
    if bundled_icon.parent.is_symlink() or bundled_icon.is_symlink():
        raise OSError(f'El destino del icono es un enlace simbólico: {bundled_icon}')
    bundled_icon.parent.mkdir(parents=True, exist_ok=True)
    if asset.resolve() != bundled_icon.resolve():
        shutil.copy2(asset, bundled_icon)
    ICON.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(asset, ICON)
    LAUNCHER.parent.mkdir(parents=True, exist_ok=True)
    # Desktop Entry quoting: escape backslash, quote, backtick and dollar sign.
    script = str(MANAGER / 'dockstacks.py')
    for char in ('\\', '"', '`', '$'):
        script = script.replace(char, '\\' + char)
    script = script.replace('%', '%%')
    LAUNCHER.write_text(
        '[Desktop Entry]\nType=Application\nName=DockStacks\n'
        'Comment=Administrar DockStacks e iconos de Ubuntu Dock\n'
        f'Exec=/usr/bin/python3 "{script}"\n'
        'Icon=com.github.link2825.DockStacks\nStartupWMClass=com.github.link2825.DockStacks\nTerminal=false\nCategories=Settings;Utility;\n', encoding='utf-8')

    if LEGACY_LAUNCHER.is_file() and 'dockstacks/manager' in LEGACY_LAUNCHER.read_text():
        LEGACY_LAUNCHER.unlink()


def install_manager():
    try:
        registered = updates.install_local(save_launcher, (MANAGER, ICON, LAUNCHER, LEGACY_LAUNCHER))
    except Exception as error:
        print(f'DockStacks: {error}', file=sys.stderr)
        return 1
    # These optional services run only once the required files are installed.
    try:
        if shutil.which('gtk-update-icon-cache'):
            subprocess.run(['gtk-update-icon-cache', '--force', '--ignore-theme-index',
                            str(DATA / 'icons/hicolor')], check=False, timeout=15,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        updates.restore_timer()
    except Exception as error:
        print(f'DockStacks instalado. Falló la configuración opcional: {error}')
    print('DockStacks instalado. Cierra sesión y vuelve a entrar para cargar la extensión.')
    if not registered:
        print(f'Después, habilítala con: gnome-extensions enable {UUID}')
    return 0


class Manager(Adw.Application):
    def __init__(self):
        super().__init__(application_id='com.github.link2825.DockStacks',
                         flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.busy = False
        self.checking = False
        self.updating = False
        self.release = None
        self._sync_daily = False
        self._changing_daily = False
        self._sync_extension = False
        self._extension_bus = None
        self._extension_subscription = 0
        self._reopened_after_install = False
        self.connect('activate', self.activate_window)
        self.connect('shutdown', self.stop_watching_extension)

    def activate_window(self, *_):
        if self.get_active_window():
            self.get_active_window().present()
            return
        self.window = Adw.ApplicationWindow(application=self, title=f'DockStacks · {updates.APP_VERSION}',
                                           default_width=560, default_height=510)
        self.window.connect('close-request', self.close_requested)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title='DockStacks',
                                                           subtitle=updates.APP_VERSION))
        toolbar.add_top_bar(header)
        self.session_banner = Adw.Banner(
            title='Para cargar la extensión nueva, vuelve a iniciar sesión.',
            button_label='Cerrar sesión')
        self.session_banner.connect('button-clicked', self.request_logout)
        toolbar.add_top_bar(self.session_banner)
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        clamp = Adw.Clamp(maximum_size=520, tightening_threshold=400)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24,
                          margin_top=24, margin_bottom=24, margin_start=18, margin_end=18)

        group = Adw.PreferencesGroup(title='Extensión')
        self.extension_switch = Adw.SwitchRow(title='Integración con Ubuntu Dock',
                                              subtitle='Consultando a GNOME Shell…')
        self.extension_switch.connect('notify::active', self.extension_changed)
        group.add(self.extension_switch)
        self.status = Adw.ActionRow(title='Consultando…')
        self.install = Gtk.Button(label='Instalar', valign=Gtk.Align.CENTER)
        self.install.add_css_class('suggested-action')
        self.install.connect('clicked', lambda *_: self.install_extension())
        self.status.add_suffix(self.install)
        self.refresh = Gtk.Button(label='Reintentar', valign=Gtk.Align.CENTER)
        self.refresh.connect('clicked', lambda *_: self.watch_extension())
        self.status.add_suffix(self.refresh)
        group.add(self.status)
        self.icons = Adw.ActionRow(title='Personalizar iconos', activatable=True)
        self.icons.add_prefix(Gtk.Image(icon_name='preferences-desktop-theme-symbolic'))
        self.icons.add_suffix(Gtk.Image(icon_name='go-next-symbolic'))
        self.icons.connect('activated', lambda *_: self.open_icons())
        group.add(self.icons)
        content.append(group)

        notice = os.environ.pop(REOPEN_NOTICE, '')
        self._reopened_after_install = bool(notice)
        self.message = Gtk.Label(label=notice, wrap=True, selectable=True, xalign=0,
                                 visible=bool(notice))
        self.message.connect('notify::label',
                             lambda label, _property: label.set_visible(bool(label.get_label())))
        content.append(self.message)

        updates_group = Adw.PreferencesGroup(title='Actualizaciones')
        self.update_status = Adw.ActionRow(title='Versiones de GitHub')
        self.search_updates = Gtk.Button(label='Buscar', valign=Gtk.Align.CENTER,
                                         tooltip_text='Buscar actualizaciones')
        self.search_updates.connect('clicked', lambda *_: self.check_updates())
        self.update_status.add_suffix(self.search_updates)
        updates_group.add(self.update_status)
        self.daily = Adw.SwitchRow(title='Revisión diaria', subtitle='Avisa si hay una nueva versión.',
                                   active=bool(updates.preferences().get('daily', False)))
        self.daily.connect('notify::active', self.daily_changed)
        updates_group.add(self.daily)
        content.append(updates_group)

        self.update_actions = Adw.WrapBox(child_spacing=8, line_spacing=8, align=1.0,
                                          visible=False)
        self.view_changes = Gtk.Button(label='Ver cambios')
        self.view_changes.add_css_class('flat')
        self.view_changes.connect('clicked', lambda *_: self.open_release_notes())
        self.update_actions.append(self.view_changes)
        self.later = Gtk.Button(label='Más tarde')
        self.later.add_css_class('flat')
        self.later.connect('clicked', self.snooze_update)
        self.update_actions.append(self.later)
        self.update_now = Gtk.Button(label='Actualizar ahora')
        self.update_now.add_css_class('suggested-action')
        self.update_now.connect('clicked', lambda *_: self.start_update())
        self.update_actions.append(self.update_now)
        content.append(self.update_actions)

        self.uninstall_group = Adw.PreferencesGroup(title='Mantenimiento')
        uninstall_row = Adw.ActionRow(title='Quitar la instalación local',
                                      subtitle='Conserva tus ajustes y respaldos.')
        self.uninstall_button = Gtk.Button(label='Desinstalar DockStacks', valign=Gtk.Align.CENTER)
        self.uninstall_button.add_css_class('destructive-action')
        self.uninstall_button.connect('clicked', self.confirm_uninstall)
        uninstall_row.add_suffix(self.uninstall_button)
        self.uninstall_group.add(uninstall_row)
        content.append(self.uninstall_group)

        clamp.set_child(content)
        scroll.set_child(clamp)
        toolbar.set_content(scroll)
        self.window.set_content(toolbar)
        self.window.present()
        self.watch_extension()
        self.check_updates()
        if self._reopened_after_install:
            # The preceding version may have installed this release without pruning.
            self.updater_command(['--prune-backups'], 'prune-backups')

    def watch_extension(self):
        if not self._extension_subscription:
            try:
                self._extension_bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                self._extension_subscription = self._extension_bus.signal_subscribe(
                    SHELL_BUS, EXTENSIONS_INTERFACE, 'ExtensionStateChanged', SHELL_PATH, UUID,
                    Gio.DBusSignalFlags.NONE, self.extension_state_changed)
            except GLib.Error:
                pass  # refresh_status expone el error y la opción de reintentar.
        self.refresh_status()

    def extension_state_changed(self, _bus, _sender, _path, _interface, _signal, _parameters, *_):
        self.refresh_status()

    def stop_watching_extension(self, *_):
        if self._extension_subscription:
            self._extension_bus.signal_unsubscribe(self._extension_subscription)
            self._extension_subscription = 0

    def extension_changed(self, row, _property):
        if not self._sync_extension and not self.busy and not self.updating:
            action = 'enable' if row.get_active() else 'disable'
            self.run_command(['gnome-extensions', action, UUID])

    def refresh_actions(self):
        blocked = self.busy or self.updating
        for control in (self.extension_switch, self.install, self.refresh, self.icons,
                        self.uninstall_button):
            control.set_sensitive(not blocked)
        self.search_updates.set_visible(not self.updating)
        self.search_updates.set_sensitive(not blocked and not self.checking)
        self.daily.set_sensitive(not blocked and not self._changing_daily)
        self.session_banner.set_sensitive(not blocked)
        pending = bool(self.release and self.release.get('available'))
        self.update_actions.set_visible(pending and not self.checking and not self.updating)
        self.update_actions.set_sensitive(not blocked)

    def close_requested(self, _window):
        if self.busy or self.updating:
            self.message.set_text('Espera a que termine la operación en curso.')
            return True
        return False

    def reopen_manager(self, notice):
        script = MANAGER / 'dockstacks.py'
        try:
            if not script.is_file():
                raise OSError('No se encontró el gestor recién instalado.')
            launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.NONE)
            launcher.setenv(REOPEN_NOTICE, notice, True)
            launcher.spawnv(['/usr/bin/python3', '-B', str(script)])
        except (GLib.Error, OSError) as error:
            self.message.set_text(f'{notice}\nNo se pudo volver a abrir DockStacks: {error}')
            return False
        self.quit()
        return True

    def refresh_status(self):
        info, error = {}, None
        try:
            info = extension_info()
        except GLib.Error as exc:
            error = str(exc)
        metadata_path = INSTALLED / 'metadata.json'
        installed = metadata_path.is_file()
        disk_version = updates.load_json(metadata_path).get('version')
        session_version = info.get('version')
        reload_pending = disk_version is not None and session_version is not None and disk_version != session_version
        state = int(info.get('state', 0))
        can_toggle = installed and not error and state in (1, 2, 6)
        self._sync_extension = True
        self.extension_switch.set_active(state == 1)
        self._sync_extension = False
        self.extension_switch.set_subtitle('Habilitada' if state == 1 else 'Deshabilitada')
        self.extension_switch.set_visible(can_toggle)

        labels = {3: 'Error al cargar la extensión', 4: 'Versión de GNOME incompatible',
                  5: 'Descargando la extensión…', 7: 'Deshabilitando…', 8: 'Habilitando…'}
        pending = installed and state in (0, 99)
        title = 'Extensión instalada' if pending else 'Extensión sin instalar'
        self.status.set_title('GNOME Shell no responde' if error else labels.get(state, title))
        self.status.set_subtitle(error or (info.get('error', '') if state == 3 else ''))
        self.status.set_visible(not can_toggle)
        self.session_banner.set_revealed(installed and (self._reopened_after_install or reload_pending
                                                         or (pending and not error)))
        self.install.set_visible(not error and (not installed or state == 3))
        self.install.set_label('Reparar' if installed else 'Instalar')
        self.refresh.set_visible(bool(error))
        self.icons.set_visible(can_toggle and bool(info.get('hasPrefs', True)))
        self.uninstall_group.set_visible(any(path.exists()
                                            for path in (INSTALLED, MANAGER, LAUNCHER, ICON)))
        self.refresh_actions()

    def request_logout(self, *_):
        if not self.busy and not self.updating and self.session_banner.get_revealed():
            self.run_command(['gnome-session-quit', '--logout'])

    def install_extension(self):
        if os.geteuid() == 0:
            self.message.set_text('Abre DockStacks con tu usuario normal, sin sudo.')
            return
        self.run_command(['/usr/bin/python3', '-B', str(ROOT / 'dockstacks.py'), '--install'],
                         installing=True)

    def run_command(self, args, installing=False):
        try:
            process = Gio.Subprocess.new(args, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
        except GLib.Error as error:
            self.message.set_text(str(error))
            return
        self.busy = True
        self.refresh_actions()
        self.message.set_text('Instalando…' if installing else '')
        process.communicate_utf8_async(None, None, self.command_finished, installing)

    def command_finished(self, process, result, installing):
        try:
            _, output, errors = process.communicate_utf8_finish(result)
            if process.get_successful():
                if installing:
                    self._reopened_after_install = True
                    if self.reopen_manager(output.strip() or 'Instalación completada.'):
                        return
                else:
                    self.message.set_text('')
            else:
                self.message.set_text((errors or output or 'No se pudo completar la operación.').strip())
        except GLib.Error as error:
            self.message.set_text(str(error))
        self.busy = False
        self.refresh_status()

    def updater_command(self, args, operation):
        try:
            process = Gio.Subprocess.new(['/usr/bin/python3', str(ROOT / 'updates.py'), *args],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
            process.communicate_utf8_async(None, None, self.updater_finished, operation)
        except GLib.Error as error:
            self.finish_update_operation(operation, {'error': str(error)})

    def confirm_uninstall(self, *_):
        if self.busy or self.updating:
            return
        dialog = Adw.AlertDialog.new(
            '¿Desinstalar DockStacks?',
            'Se quitarán la extensión, el gestor y su icono. Tus ajustes, iconos personalizados '
            'y respaldos se conservarán.')
        dialog.add_response('cancel', 'Cancelar')
        dialog.add_response('uninstall', 'Desinstalar')
        dialog.set_default_response('cancel')
        dialog.set_close_response('cancel')
        dialog.set_response_appearance('uninstall', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect('response', self.uninstall_confirmed)
        dialog.present(self.window)

    def uninstall_confirmed(self, _dialog, response):
        if response != 'uninstall' or self.busy or self.updating:
            return
        self.busy = True
        self.message.set_text('Desinstalando DockStacks…')
        self.refresh_actions()
        self.updater_command(['--uninstall'], 'uninstall')

    def check_updates(self):
        if self.checking or self.updating:
            return
        self.checking = True
        self.update_status.set_title('Buscando versiones estables…')
        self.update_status.set_subtitle('')
        self.refresh_actions()
        self.updater_command(['--check'], 'check')

    def daily_changed(self, switch, _property):
        if self._sync_daily or self._changing_daily:
            return
        self._changing_daily = True
        self.refresh_actions()
        self.updater_command(['--daily-setting', 'on' if switch.get_active() else 'off'], 'daily')

    def snooze_update(self, *_):
        self.later.set_sensitive(False)
        self.updater_command(['--snooze'], 'snooze')

    def open_release_notes(self):
        if not self.release:
            return
        try:
            Gio.AppInfo.launch_default_for_uri(self.release['url'], None)
        except GLib.Error as error:
            self.message.set_text(str(error))

    def start_update(self):
        if self.updating or self.busy or not self.release or not self.release.get('available'):
            return
        self.updating = True
        self.refresh_actions()
        self.update_status.set_title('Descargando y verificando la actualización…')
        self.update_status.set_subtitle('')
        self.message.set_text('')
        self.updater_command(['--apply', self.release['tag']], 'apply')

    def updater_finished(self, process, result, operation):
        try:
            _, output, errors = process.communicate_utf8_finish(result)
            try:
                data = json.loads(output)
            except ValueError:
                data = {'error': (errors or output or 'Respuesta vacía del actualizador.').strip()}
            if not process.get_successful() and 'error' not in data:
                data = {'error': errors or 'No se completó la operación.'}
        except GLib.Error as error:
            data = {'error': str(error)}
        self.finish_update_operation(operation, data)

    def finish_update_operation(self, operation, data):
        if operation == 'check':
            self.checking = False
            self.release = None
            if data.get('error'):
                self.update_status.set_title('No se pudo comprobar la actualización')
                self.update_status.set_subtitle(data['error'])
            elif data.get('no_release'):
                self.update_status.set_title('Sin Release estable publicada')
                self.update_status.set_subtitle(data['message'])
            else:
                self.release = data
                self.update_status.set_title('Nueva versión disponible: ' + data['tag'] if data['available'] else 'DockStacks está actualizado')
                self.update_status.set_subtitle('Instalada: ' + '.'.join(map(str, updates.installed_version())) + ' · GitHub: ' + data['tag'])
            self.refresh_actions()
        elif operation == 'daily':
            self._sync_daily = True
            self.daily.set_active(bool(updates.preferences().get('daily', False)))
            self._sync_daily = False
            self._changing_daily = False
            self.refresh_actions()
            if data.get('error'):
                self.message.set_text(data['error'])
        elif operation == 'snooze':
            self.later.set_sensitive(True)
            if data.get('error'):
                self.message.set_text(data['error'])
            else:
                self.release = None
                self.update_status.set_title('Aviso pospuesto durante 24 horas')
                self.update_status.set_subtitle('Puedes volver a buscar una actualización en cualquier momento.')
                self.refresh_actions()
        elif operation == 'uninstall':
            self.busy = False
            self.refresh_status()
            if not data.get('uninstalled'):
                self.message.set_text(data.get('error') or 'No se confirmó la desinstalación.')
                return
            self.message.set_text('')
            dialog = Adw.AlertDialog.new('DockStacks se desinstaló',
                                         'Se conservaron tus ajustes y respaldos.')
            dialog.add_response('close', 'Cerrar')
            dialog.set_default_response('close')
            dialog.set_close_response('close')
            dialog.connect('response', lambda *_: self.quit())
            dialog.present(self.window)
        elif operation == 'apply':
            self.updating = False
            if data.get('error'):
                self.refresh_status()
                self.message.set_text(data['error'])
                self.update_status.set_title('La actualización falló')
                return
            self.release = None
            self._reopened_after_install = True
            self.refresh_status()
            installed = data['installed']
            self.update_status.set_title(f'Actualización instalada: {installed}')
            self.update_status.set_subtitle('')
            self.reopen_manager(f'DockStacks {installed} actualizado.')

    def open_icons(self):
        # The preferences process owns the native file chooser and previews.
        try:
            Gio.Subprocess.new(['gnome-extensions', 'prefs', UUID], Gio.SubprocessFlags.NONE)
            self.message.set_text('En Iconos del dock puedes elegir PNG/SVG, escribir un nombre del tema o restaurar cada icono.')
        except GLib.Error as error:
            self.message.set_text(str(error))


if __name__ == '__main__':
    if sys.argv[1:] == ['--install']:
        sys.exit(install_manager())
    GLib.set_application_name('DockStacks')
    GLib.set_prgname('com.github.link2825.DockStacks')
    Gtk.Window.set_default_icon_name('com.github.link2825.DockStacks')
    print(f'DockStacks {updates.APP_VERSION}', flush=True)
    sys.exit(Manager().run(sys.argv))

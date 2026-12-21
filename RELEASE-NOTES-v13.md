# DockStacks 13.0.0

- El dock se sincroniza por eventos de GNOME Shell. Se elimina la consulta periódica cada 500 ms y se conserva un reintento cuando el dock todavía está arrancando.
- Si Ubuntu Dock se desactiva, DockStacks restaura su preferencia de mostrar aplicaciones abiertas. La integración se recupera cuando Ubuntu Dock vuelve a activarse.
- Los instaladores de la extensión y del gestor verifican las dependencias antes de escribir. Si falla la instalación, restauran los archivos anteriores y retiran los nuevos.

Probada en Ubuntu 26.04.1 con GNOME Shell 50.1 y Ubuntu Dock.

Para actualizar desde DockStacks, pulsa **Buscar actualizaciones** y después **Actualizar ahora**. Cuando aparezca la confirmación, cierra la sesión de GNOME y vuelve a entrar para cargar la extensión nueva.

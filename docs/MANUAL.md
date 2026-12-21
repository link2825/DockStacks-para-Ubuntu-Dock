# Manual del gestor DockStacks

## Controles de la extensión

| Control | Función |
| --- | --- |
| Instalar / Reparar | Usa el paquete local incluido con el gestor. Se muestra cuando falta la extensión o GNOME informa un error al cargarla. |
| Integración con Ubuntu Dock | Activa los controles del dock. Al apagar el interruptor, se retiran y se restaura la opción anterior de aplicaciones abiertas. |
| Reintentar | Vuelve a consultar GNOME Shell cuando falla la conexión. |
| Personalizar iconos | Cambia los cuatro botones mediante nombre del tema o PNG/SVG. |
| Restaurar iconos por defecto | Recupera los cuatro diseños propios, sin borrar imágenes ni alterar otros ajustes. |

El interruptor refleja los cambios de estado que comunica GNOME Shell.

## Actualizaciones de GitHub

| Control | Función |
| --- | --- |
| Buscar | Consulta la última Release estable del repositorio oficial. También se comprueba al abrir la ventana. |
| Revisión diaria | Interruptor opcional, desactivado por defecto. Activa o detiene el temporizador de usuario. |
| Ver cambios | Abre las notas de la Release en GitHub. |
| Actualizar ahora | Descarga, verifica e instala la Release pendiente. Conserva ajustes e iconos y crea un respaldo. |
| Más tarde | Pospone el aviso durante 24 horas; puedes actualizar manualmente antes. |

No se descargan ni instalan actualizaciones sin pulsar Actualizar ahora. Las búsquedas sí consultan la API pública de GitHub. No se necesitan claves ni una cuenta GitHub para usar el actualizador.

Ver cambios, Actualizar ahora y Más tarde aparecen cuando hay una versión nueva disponible.

Si activas la revisión diaria, se utilizan unidades `dockstacks-updates.timer` y `dockstacks-updates.service` de systemd de usuario. El equipo debe estar encendido y tener sesión de usuario y conexión. Tras encenderlo recupera revisiones pendientes; un pequeño retraso aleatorio evita que todas las instalaciones consulten a la misma hora. Desactivar el interruptor detiene las revisiones de fondo; la búsqueda al abrir el gestor se mantiene.

La notificación informa de la versión y te pide abrir DockStacks para actualizar. Una versión ya notificada no genera avisos repetidos. Si la red falla, no cambia el estado de la extensión.

## Títulos de los controles

Al pasar el ratón por los cuatro controles aparecen Aplicaciones abiertas, Descargas, Documentos e Imágenes. La versión 12 corrige su visibilidad y los sitúa fuera del botón con el estilo nativo del dock.

## Después de actualizar

Desde la versión 14, el gestor se vuelve a abrir al terminar la actualización. Si aparece el aviso de que GNOME aún debe cargar la extensión nueva, guarda tu trabajo y usa **Cerrar sesión** en el aviso. Vuelve a entrar para cargar la extensión. Al actualizar desde la versión 13, también puedes volver a abrir el gestor para ver antes la interfaz nueva.

Los respaldos de actualización quedan en el directorio de estado del usuario, normalmente `~/.local/state/dockstacks/backup-*`. No contienen tus documentos personales; incluyen los archivos del gestor y extensión anteriores.

## Desinstalar DockStacks

Abre **Mantenimiento → Desinstalar DockStacks** y lee la confirmación. El gestor retira la extensión, el gestor, el lanzador del menú y su icono. También detiene y quita la revisión diaria si estaba instalada.

Tus ajustes, iconos personalizados y respaldos quedan disponibles para una reinstalación. Puedes salir del diálogo con **Cancelar** antes de hacer cambios.

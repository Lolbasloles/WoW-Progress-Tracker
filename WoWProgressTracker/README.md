# WoWProgressTracker

Addon ligero  para exportar el progreso de tus personajes y cuenta de **World of Warcraft (Retail)** a un archivo de texto plano (`SavedVariables`) que puedes compartir con un modelo de IA.

## Instalación

1. Copia la carpeta **`WoWProgressTracker`** completa dentro de tu directorio de addons de WoW:
   ```
   C:\Program Files (x86)\World of Warcraft\_retail_\Interface\AddOns\WoWProgressTracker
   ```
   *(Ajusta la ruta si tienes el juego instalado en otro disco).*
2. Al entrar al juego, asegúrate de que **WoW Progress Tracker (Export)** aparece activado en **Accesorios**.

## Cómo usarlo

1. Entra al juego con cada personaje que quieras registrar (basta con entrar unos segundos).
2. El addon guarda automáticamente los datos al entrar y al salir, o puedes forzarlo escribiendo **`/wpt`** o **`/exportar`** en el chat.
3. Haz **`/reload`** (o desconecta/cierra el juego) para que WoW escriba los datos en el disco duro.

## Dónde está el archivo con tus datos

El archivo generado se guarda en:
```
World of Warcraft\_retail_\WTF\Account\<TU_CUENTA>\SavedVariables\WoWProgressTracker.lua
```


## Qué registra exactamente

- **Por personaje:** Nivel, clase, raza, facción, oro, experiencia descansada, ilvl, Modo Guerra, profesiones (y concentración disponible), todas las reputaciones, misiones activas, todas las IDs de misiones completadas, monedas con saldo y bloqueos semanales de bandas/mazmorras.
- **De cuenta:** Versión del juego, oro total sumado de personajes escaneados, monturas, juguetes y todas las IDs de logros completados.

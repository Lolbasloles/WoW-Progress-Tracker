# WoW Progress Tracker

Addon ligero para **World of Warcraft (Retail)** que exporta el progreso de tus personajes, profesiones, reputaciones, misiones, logros, monedas, bloqueos semanales y bancos (personal y de Banda Guerrera) al archivo `SavedVariables` para poder analizarlo externamente.

## Instalación

1. Descarga o clona este repositorio.
2. Copia la carpeta **`WoWProgressTracker`** dentro de tu directorio de addons de WoW:
   ```
   World of Warcraft\_retail_\Interface\AddOns\WoWProgressTracker
   ```
3. Asegúrate de que aparece activado en el menú de **Accesorios** dentro del juego.

## Uso

- **Automático:** Al entrar con un personaje (4 s tras la pantalla de carga) guarda sus datos ligeros, al abrir el banco escanea tu banco personal y el de Banda Guerrera, y al desconectar guarda los datos globales de cuenta.
- **Manual:** Escribe **`/wpt`** o **`/exportar`** en el chat para forzar un guardado completo y ver un resumen en pantalla.
- Para escribir los cambios al disco duro, haz **`/reload`** o cierra sesión.

El archivo generado se guarda en:
```
World of Warcraft\_retail_\WTF\Account\<TU_CUENTA>\SavedVariables\WoWProgressTracker.lua
```

# Verticamigos

Pack de Minecraft **1.21.1 (Fabric)** gestionado con [packwiz](https://packwiz.infra.link/).

- URL del pack: <https://badkidpmg.github.io/Verticamigos/pack.toml>
- Plantilla de Prism Launcher: `prismpack/Verticamigos.zip`

## Instalación con Prism Launcher

1. Importa `prismpack/Verticamigos.zip` como nueva instancia en Prism Launcher.
2. Inicia la instancia: `unsup` descargará y actualizará el pack desde la URL anterior.
3. Elige el perfil de rendimiento cuando lo pida:
   - `low_end`: sin shaders ni Distant Horizons; recomendado para equipos modestos.
   - `high_end`: incluye shaders (Iris + Complementos/BSL/Photon/Rethinking Voxels), Distant Horizons y efectos visuales.

## Mods de cliente y de servidor

La plantilla incluye `minecraft/unsup.ini` con `use_envs=true` y marcadores para detectar si se ejecuta en cliente o servidor. Así, un cliente normal no descarga mods marcados como `side = "server"` (backups, permisos, pregeneración, administración, etc.) y el servidor sí los recibe.

Si ya tenías una instancia creada antes de este cambio, sustituye su `minecraft/unsup.ini` por el de la plantilla (o añade `use_envs=true` y las secciones `[env.client]` / `[env.server]`) y vuelve a iniciar la instancia. `unsup` retirará los mods que no correspondan al cliente.

## Probar generación de mundo con mods de servidor

Un cliente normal omite los mods `side = "server"`. Para probar la generación de mundo en local con ellos:

1. Duplica la instancia de Prism Launcher para no tocar la que usas para jugar en el servidor.
2. En el `minecraft/unsup.ini` de la copia, añade esta línea en la parte superior (después de `source=`):

   ```ini
   force_env=server
   ```

3. Inicia esa copia. `unsup` instalará los mods `both` y `server`, y omitirá los de solo cliente (shaders, Distant Horizons, etc.).
4. Para volver al comportamiento normal, elimina `force_env=server` y reinicia la instancia.

No dejes `force_env=server` en tu instancia habitual de cliente para conectarte al servidor.

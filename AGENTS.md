# AGENTS.md

## Contexto

Verticamigos es un modpack Fabric 1.21.1 gestionado con packwiz.

- Repo packwiz: `/home/badkidpmg/Proyectos/Verticamigos`
- Instancia de escritorio (PrismLauncher): `/home/badkidpmg/.local/share/PrismLauncher/instances/Verticamigos test local`
- Instancia de portátil (ElyPrismLauncher): `/home/badkidpmg/.local/share/ElyPrismLauncher/instances/Verticamigos base local`
- Configs del cliente: `<instancia>/minecraft/config/`
- Vault Obsidian: `$OBSIDIAN_VAULT` (por defecto `$HOME/Obsidian/Minecraft/Minecraft`)
- Servidor documentado: `Servidores/Navidad 2026`
- Notas de mods: `Servidores/Navidad 2026/Mods/`
- Plantilla: `Plantillas/mod.md`
- Dashboard: `Servidores/Navidad 2026/Verticamigos.base`
- Inventario generado: `Servidores/Navidad 2026/Packwiz.md`

El repo packwiz es público. El vault es local y **no** debe añadirse como submódulo,
remote ni copiarse dentro del repo packwiz.

## Regla de oro: `main` es el pack publicado

`estado` en la nota es la decisión humana; `main` es el hecho.

| `estado` | Significado | ¿En `main`? |
| --- | --- | --- |
| `Pendiente` | Idea, sin probar | No |
| `Candidato` | En pruebas | **No** |
| `Elegido` | Elegido y commiteado | Sí |
| `Rechazado` | Descartado | No |

- Nunca commitees un mod `Candidato` en `main`.
- Prueba candidatos en ramas `test/<nombre>` o worktrees.
- Un commit en una rama de prueba está bien; lo que importa es `main`.
- No cambies `estado` salvo que el usuario diga que el mod se eligió o se rechazó.
- `Pendiente` y `Rechazado` tampoco deben estar en `main`.

## Estructura del repo

- `pack.toml` — metadatos y versiones de Minecraft/Fabric.
- `mods/*.pw.toml` — un metafichero por mod; fuente de verdad.
- `index.toml` — índice generado; no editar a mano.
- `config/` — overrides de configuración incluidos en el pack.
- `.github/workflows/ci.yml` — exporta el `.mrpack` y comprueba dependencias.
- `scripts/vault_sync.py` — sincronización unidireccional packwiz → vault.
- `.packwizignore` — excluye `AGENTS.md`, `scripts/` y cachés del `.mrpack`.
- `.gitignore` — excluye exports y cachés de Python del repo.

## Configs desde la instancia

Hay dos instancias:
- Escritorio (PrismLauncher): `/home/badkidpmg/.local/share/PrismLauncher/instances/Verticamigos test local/`
- Portátil (ElyPrismLauncher): `/home/badkidpmg/.local/share/ElyPrismLauncher/instances/Verticamigos base local/`

Usa la instancia que exista en la máquina actual.

- Las configs reales del cliente viven en `minecraft/config/`.
- Para llevar una config al pack, copia el archivo exacto a `config/` y
  documenta su contenido en la nota del mod.
- Si el mod está en `main`, la config va a `main`; si es `Candidato`, va al
  worktree `test/*` (por ejemplo, `../Verticamigos-test/config/`), no a `main`.
- `minecraft/emi.json` es historial/favoritos de EMI, no configuración. La
  config de EMI es `minecraft/config/emi.css`.
- No copies el `options.txt` global: YOSBR usa `config/yosbr/options.txt` y está
  en la lista de excepciones.
- Después de copiar: `packwiz refresh`, actualizar la nota y ejecutar
  `scripts/vault_sync.py`.

## Comandos

| Tarea | Comando |
| --- | --- |
| Listar mods | `packwiz list` |
| Añadir desde Modrinth | `packwiz modrinth add <slug-o-url>` |
| Añadir desde GitHub | `packwiz github add <owner/repo>` |
| Actualizar uno | `packwiz update <slug>` |
| Actualizar todos | `packwiz update --all` |
| Quitar | `packwiz remove <slug>` |
| Refrescar índice | `packwiz refresh` |
| Servidor local | `scripts/serve_local.sh` |
| Exportar | `packwiz mr export -o /tmp/verticamigos.mrpack` |
| Sincronizar vault | `python3 scripts/vault_sync.py` |
| Comprobar vault | `python3 scripts/vault_sync.py --check` |
| Modo estricto | `python3 scripts/vault_sync.py --strict --check` |

`packwiz update --all` cambia muchas versiones a la vez. Ejecútalo sólo si el
usuario pide una actualización completa.

El script usa `$OBSIDIAN_VAULT` o, si no está definida,
`$HOME/Obsidian/Minecraft/Minecraft`. Para otro vault, pasa `--vault RUTA`.

## Servidor local de pruebas

- Usa siempre el puerto `8080`, tanto para `main` como para `test/*`.
- No sirvas `main` y candidatos a la vez: sólo puede haber un servidor en
  `8080`.
- Sirve sólo en local con `scripts/serve_local.sh` y la URL
  `http://localhost:8080/pack.toml` (escucha en `127.0.0.1` y `::1`). El script
  usa `pasta` para aislar `packwiz serve` y no abrir el puerto al exterior; no
  abras el puerto en el firewall.
- Deja el servidor en segundo plano cuando el usuario vaya a probar; el usuario
  no debe tener que mantener otra terminal.

## Flujo de desarrollo

1. **Idea** → nota con `estado: Pendiente`.
2. **Prueba** → `estado: Candidato`, rama `test/<nombre>` o worktree, `packwiz add`,
   configurar, `scripts/serve_local.sh`.
3. **Aceptar** → `estado: Elegido`, merge de la rama en `main`, commit y push.
4. **Rechazar** → `estado: Rechazado`, borrar rama/worktree, nunca merge.
5. **Config** → documentar en la nota, implementar en `config/`, commitear con el
   mod y poner `config_estado: Implementado`.

Ejemplo de prueba aislada:

```bash
cd /home/badkidpmg/Proyectos/Verticamigos
git switch main
git worktree add ../Verticamigos-test -b test/mi-mod main
cd ../Verticamigos-test

# Añadir el mod y su config
packwiz modrinth add <slug>
packwiz refresh
scripts/serve_local.sh
```

Si se acepta:

```bash
cd ../Verticamigos-test
git add -A
git commit -m "Prueba: <mod>"

cd ../Verticamigos
git switch main
git merge --no-ff test/mi-mod
git worktree remove ../Verticamigos-test
git branch -d test/mi-mod
git push
```

Si se rechaza:

```bash
cd /home/badkidpmg/Proyectos/Verticamigos
git worktree remove --force ../Verticamigos-test
git branch -D test/mi-mod
```

Antes del merge, la nota debe estar en `Elegido` y su configuración resuelta.

Si `pack.toml` o `index.toml` dan conflicto al mergear, no resuelvas hashes a
mano: elige una versión, ejecuta `packwiz refresh`, revisa el diff y commitea el
índice regenerado.

## Configuración de mods

Cada nota de mod puede tener:

```yaml
config_estado: Pendiente   # Pendiente | Implementado | No aplica
```

- `Pendiente`: la nota documenta ajustes que todavía no están en el pack, o que
  son manuales y no se pueden verificar automáticamente.
- `Implementado`: los ajustes están en `config/` o el usuario confirma que ya
  están aplicados.
- `No aplica`: no hay configuración que hacer.

Si `config_estado` falta, `scripts/vault_sync.py` lo infiere:

- parsea bloques JSON/TOML de `## Configuración necesaria`;
- consulta `CONFIG_EXCEPTIONS` para las configs que se ignoran;
- los compara como subconjunto contra `config/` en `main`;
- si coinciden, `Implementado`; si no, `Pendiente`;
- las instrucciones en prosa se consideran manuales y quedan `Pendiente`.

El script nunca cambia `estado`, `categoria`, `mecanica`, `url` ni el cuerpo de
una nota. Las configs pendientes aparecen en `Packwiz.md` y en la vista
`Configs pendientes` de `Verticamigos.base`.

No promociones un mod a `Elegido` con una config pendiente salvo que el usuario
acepte explícitamente dejarla para después.

## Excepciones de configuración

`scripts/vault_sync.py` no verifica automáticamente algunas configs. La lista
está en `CONFIG_EXCEPTIONS` y debe mantenerse sincronizada con este apartado:

- `yosbr`: `options.txt` cambia con el cliente; se ignora la verificación y no
  hace falta actualizar la copia en cada cambio.
- `emi`: `emi.css` no es JSON/TOML; se ignora la verificación.

Para añadir una excepción, añade el slug a `CONFIG_EXCEPTIONS` y documenta aquí
el motivo. Si el mod deja de necesitarla, elimínala de ambos sitios. No uses
excepciones para ocultar configs pendientes reales.

## Sincronización con el vault

El flujo es unidireccional: **packwiz → vault**.

```bash
cd /home/badkidpmg/Proyectos/Verticamigos
python3 scripts/vault_sync.py
```

El script:

- lee `main` y el working tree;
- empareja mods con notas por `slug_packwiz`, nombre normalizado o URL;
- comprueba `estado` contra `main`;
- comprueba configs documentadas contra `config/`;
- elimina enlaces `[[...]]` a mods `Rechazado` en `Servidores/<servidor>/Diseño/`;
- regenera `Servidores/Navidad 2026/Packwiz.md`.

Opciones:

- `--dry-run`: no escribe; imprime la nota generada.
- `--check`: falla si el inventario está desactualizado o hay inconsistencias.
- `--strict`: también falla por configs pendientes en `Elegido`/`Candidato`.
- `--link-notes`: rellena un `slug_packwiz` vacío sólo si el emparejamiento es
  inequívoco. No cambia notas ya enlazadas.
- `--repo RUTA`: analiza otro checkout, por ejemplo un worktree de prueba, sin
  moverte de `main`:

```bash
python3 scripts/vault_sync.py --repo ../Verticamigos-test --dry-run
```

`Packwiz.md` es una nota normal del vault (`tipo: indice`), así que Syncthing la
sincroniza aunque el `.git` del vault sea local.

Para la nota canónica, ejecuta el script desde el checkout de `main`. Desde un
worktree `test/*`, usa `--dry-run` si sólo quieres revisar el estado de prueba
sin sobrescribir el inventario del pack publicado.

## Git

- Repo packwiz: commits en español, siguiendo el historial (`Añadido X`,
  `Actualizado Y`, `Quitado Z`). No commitees `*.mrpack`, exports, cachés ni
  secretos.
- Vault: repositorio Git **local-only**. No añadir remote ni hacer push.
- El `.git` del vault está excluido de Syncthing con `/Minecraft/Minecraft/.git`
  en `~/Obsidian/.stignore`. No cambies esa línea sin pedirlo.
- `discord-mc-chat.json` contiene un token y está ignorado. No lo commitees.
- Commitea los dos repos por separado; no mezcles notas del vault en el repo
  público.

## Notas de mods

Usa `Plantillas/mod.md`. La forma del frontmatter es:

```yaml
---
tipo: mod
estado: Pendiente
config_estado: ""
categoria: Utilidad
mecanica: []
perfil_unsup: base
lado: both
slug_packwiz: ""
url: ""
servidores:
  - Navidad2026
---
```

- `slug_packwiz` es el nombre del `.pw.toml` sin `.pw.toml` (por ejemplo `aileron`).
- Es el enlace estable entre la nota y el pack; rellénalo al crear la nota.
- Las librerías y addons de EMI normalmente no necesitan nota. No crees stubs
  automáticamente; sólo cuando el usuario lo pida o la tarea incluya documentar
  ese mod.
- Las notas `Rechazado`/`Pendiente` pueden conservar su `slug_packwiz` como
  histórico aunque el mod ya no esté instalado.

## Añadir mods al pack y al vault

Al añadir un mod, aunque sea como candidato:

1. Añádelo al checkout de pruebas (`../Verticamigos-test`, rama `test/candidates`)
   con `packwiz modrinth add <slug>`. No lo pongas en `main` hasta que se acepte.
2. Crea o actualiza su nota en `Servidores/<servidor>/Mods/` usando
   `Plantillas/mod.md`. Mientras se prueba usa `estado: Candidato`; al aceptarlo,
   `Elegido`.
3. Documéntalo con el estilo del vault: 1-3 bullets cortos en
   `## Qué aporta y por qué entra (o se descarta)` sobre lo que lo hace útil o
   distinto, sin listar todas sus características. Rellena
   `## Configuración necesaria` y `## Dependencias e incompatibilidades` con lo real.
4. Enlaza la nota (`[[Nombre]]`) en `## Mods` del documento de diseño que le
   corresponda dentro de `Servidores/<servidor>/Diseño/` (Social, QOL, Utilidades,
   Administración, Worldgen, Movimiento, Progresión...). Si no existe un documento
   adecuado, créalo con `Plantillas/diseño.md` en la carpeta temática que toque.
5. Si el mod viene de las listas generales de `/Mods/`, mantén también su ficha en
   `/Mods/Mods/` y su wikilink en el índice general. Si el nombre coincide con otra
   nota del vault, enlaza con ruta para evitar ambigüedad:
   `[[Mods/Mods/Nombre|Nombre]]` o
   `[[Servidores/Navidad 2026/Mods/Nombre|Nombre]]`.
6. Si el mod necesita un datapack global, usa Paxi y déjalo en
   `config/paxi/datapacks/<nombre>/`.
7. Ejecuta `python3 scripts/vault_sync.py`, revisa el diff y pasa
   `python3 scripts/vault_sync.py --check`. Commitea el pack y el vault por separado.

No hace falta nota para librerías o dependencias automáticas.

## Checklist antes de commitear

1. `packwiz refresh` si tocaste archivos del pack a mano.
2. `packwiz list` y `git diff` para revisar el cambio.
3. `python3 scripts/vault_sync.py --check`.
4. Revisar `Servidores/Navidad 2026/Packwiz.md` y el diff del vault.
5. Commitear el repo packwiz.
6. Commitear el vault por separado:

```bash
git -C "${OBSIDIAN_VAULT:-$HOME/Obsidian/Minecraft/Minecraft}" \
  add "Servidores/Navidad 2026/Packwiz.md" "Servidores/Navidad 2026/Mods"
git -C "${OBSIDIAN_VAULT:-$HOME/Obsidian/Minecraft/Minecraft}" \
  commit -m "Actualizado inventario de packwiz"
```

El vault no tiene remote: no hagas `push`.

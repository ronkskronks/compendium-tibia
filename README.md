# Compendium Tibia

Base de conhecimento offline sobre Tibia: cópia local das wikis, mapa com marcações próprias,
respawns de criaturas e dossiês de hunt. Feito em Python, com o app de mapa em JavaScript
(derivado do TibiaMaps).

## Requisitos

- Linux ou Windows 10/11
- [uv](https://docs.astral.sh/uv/) (baixa o Python 3.12 sozinho)
- Node.js, para compilar o app do mapa
- Internet para os tiles do mapa (`tibiamaps.github.io`) e para baixar a wiki

## Instalação

Na pasta do projeto, em qualquer sistema:

    uv sync
    cd apps/tibia-map
    npm ci
    npm run build
    cd ../tibia-map-dev
    npm ci
    npm run build

Testes: `uv run pytest`.

## Mapa

| App                  | Porta | Mapas salvos em                |
|----------------------|-------|--------------------------------|
| `apps/tibia-map`     | 8765  | `data/geospatial/maps/`        |
| `apps/tibia-map-dev` | 8766  | `data/geospatial/markers-dev/` |

O primeiro é o de uso diário; mudanças são testadas antes no `-dev`, que também tem o painel de
tiers e respawns.

Linux:

    scripts/mymap.sh
    scripts/mymap-dev.sh 33233,32704,7:2

Windows:

    scripts\mymap.bat
    scripts\mymap-dev.bat 33233,32704,7:2

O argumento é opcional (`x,y,z[:zoom]`). Se o servidor não estiver rodando, o script sobe um.

Para iniciar junto com o login:

- Linux: `bash scripts/install-services.sh` (systemd do usuário, espera o projeto em `~/compendium-tibia`).
- Windows: `powershell -ExecutionPolicy Bypass -File scripts\install-startup.ps1` cria atalhos na pasta
  Inicializar. Com `-Remove`, apaga os atalhos. Diferente do systemd, não reinicia o servidor se ele cair.

## Pasta do cliente

| Sistema | Padrão                                                      |
|---------|-------------------------------------------------------------|
| Linux   | `~/.local/share/CipSoft GmbH/Tibia/packages/Tibia`          |
| Windows | `%LOCALAPPDATA%\Tibia\packages\Tibia`                       |

Em outro lugar, defina `COMPENDIUM_TIBIA_CLIENT_DIR`. O cliente só é lido; a única gravação é a do
`map-export`, no `minimapmarkers.bin`, com o Tibia fechado e com backup.

## Comandos

`uv run compendium-tibia` lista todos. O uso de cada um está em [FERRAMENTAS.md](FERRAMENTAS.md).

## Dados que não estão no repositório

- `data/raw/`: cópia das wikis, páginas salvas, ícones do cliente e backups do minimapa.
- `data/telemetry/` e `dossies/`: sessões de hunt.
- `apps/*/dist/` e `node_modules/`: gerados no build.

O mapa funciona sem esses dados. `hunt-report`, `map-locate`, `map-marker` e `map-respawns` precisam da wiki.

## Windows

O suporte a Windows foi escrito e testado a partir do Linux, com testes que simulam o sistema. Falta
rodar numa máquina Windows de verdade:

- `mymap.bat`, `mymap-dev.bat` e `install-startup.ps1`
- leitura da área de transferência no `hunt-report`
- detecção do Tibia aberto e gravação no `map-export`
- `npm ci` e o build dos apps

Antes de usar o `map-export`, confira com `--dry-run` e guarde uma cópia do `minimapmarkers.bin`.

## Licenças e fontes

- App de mapa: [tibia-map](https://github.com/tibiamaps/tibia-map), MIT (`apps/*/LICENSE-MIT.txt`).
- Codificação do minimapa: [tibia-maps-script](https://github.com/tibiamaps/tibia-maps-script), MIT
  (`src/compendium_tibia/modules/m2_geospatial_engine/LICENSE-tibia-maps-script.txt`).
- Respawns: tibiopedia.pl e [Canary](https://github.com/opentibiabr/canary) (GPL-2.0).
- Dificuldade e ocorrência: [TibiaWiki](https://tibia.fandom.com) (CC BY-SA 3.0).

Tibia é marca da CipSoft GmbH.

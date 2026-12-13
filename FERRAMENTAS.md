# Ferramentas

Todos os comandos rodam na pasta do projeto, iguais no Linux e no Windows:

```bash
uv run compendium-tibia
uv run compendium-tibia hunt-report --help
```

| Quero... | Comando |
|---|---|
| Analisar uma hunt | `hunt-report` |
| Abrir o mapa | `scripts/mymap.sh` ou `scripts\mymap.bat` |
| Passar marcações para o jogo | botão no mapa ou `map-export` |
| Achar a coordenada de um lugar ou NPC | `map-locate` |
| Gerar uma marcação a partir da wiki | `map-marker` |
| Subir o servidor do mapa na mão | `map-serve` |
| Refazer o painel de tiers e respawns | `map-respawns` |
| Baixar a TibiaWiki EN | `wiki-collect en` |
| Importar a TibiaWiki BR | `wiki-import-xml br` |
| Conferir se a wiki está completa | `wiki-verify` |

## Hunts

### hunt-report

Copie a sessão do Hunt Analyzer para a área de transferência e rode:

```bash
uv run compendium-tibia hunt-report
```

| Opção | O que faz |
|---|---|
| (nada) | lê a área de transferência |
| `arquivo.txt` | lê um arquivo |
| `-` | lê da entrada padrão |
| `arquivo.json` | refaz o dossiê de uma sessão já guardada |
| `--stdout` | só mostra na tela |
| `--out ARQUIVO` | escolhe onde salvar |
| `--client-dir`, `--wiki-dir`, `--records-dir` | trocam as pastas do cliente, da wiki e dos dados |

- Grava em `dossies/` e `data/telemetry/hunts/`.
- Rode logo depois da hunt: a rota vem dos horários do minimapa, que mudam quando você volta à área.
- Precisa da wiki EN em `data/raw/wikis/en`.
- No Linux usa `xclip` ou `wl-paste`; no Windows, o PowerShell.
- Party Analyzer e Server Log não são lidos. Os valores são de NPC, não de Market.

## Mapa

No app, o botão `+` ou a tecla `N` cria uma marcação na mira. A lista no canto superior direito troca
de mapa:

- *TibiaMaps*: marcações globais, pontos de interesse ou mapa em branco (só leitura).
- *Meus mapas*: cada um mostra só as próprias marcações, gravadas na hora.

Mapas excluídos vão para a pasta `.lixeira`, dentro da pasta dos mapas.

O `-dev` tem também os botões *Beginner*, *Adept*, *Expert* e *Master*: criaturas por tier, com todos os
respawns no mapa. Respawns de outros andares aparecem menores e apagados.

### Serviços (Linux)

```bash
systemctl --user status compendium-map compendium-map-dev
systemctl --user restart compendium-map compendium-map-dev
journalctl --user -u 'compendium-map*' -n 30
systemctl --user disable --now compendium-map compendium-map-dev
```

### map-locate

```bash
uv run compendium-tibia map-locate "Demona"
```

Procura o título nas wikis EN e BR locais e mostra `x,y,z`.

### map-marker

```bash
uv run compendium-tibia map-marker "Demona" --icon skull
uv run compendium-tibia map-marker --at 33233,32704,7 --desc "Entrada" --icon star
```

| Opção | O que faz |
|---|---|
| `--at` | posição manual ou endereço copiado do mapa (exige `--desc`) |
| `--wiki en` ou `--wiki br` | de qual wiki ler (padrão: `br`) |
| `--pick N` | qual coordenada usar quando há várias |
| `--icon`, `--desc` | ícone e texto |
| `--add` | grava em `data/geospatial/markers/compendium.json` |

O arquivo do `--add` não aparece nos mapas abertos pelos scripts; neles, use o botão `+`.

### map-export

Grava um mapa no minimapa do cliente. Feche o Tibia antes e simule primeiro:

```bash
uv run compendium-tibia map-export meu-mapa --sets-dir data/geospatial/maps --dry-run
```

| Opção | O que faz |
|---|---|
| `--sets-dir PASTA` | pasta dos mapas (padrão: a do `-dev`) |
| `--dry-run` | só mostra quantas marcações ficariam |
| `--replace` | apaga as marcações do jogo e deixa só as do mapa |
| `--list-backups` | lista os backups |
| `--restore ARQUIVO` | volta um backup |

**Cuidado:** um nome de mapa que não existe conta como mapa vazio. Com `--replace`, isso apaga todas as
marcações do jogo. Confira no `--dry-run` se "do conjunto" não é 0.

O arquivo anterior é copiado para `data/raw/minimap-backups/`.

### map-serve

```bash
uv run compendium-tibia map-serve --port 8770 --sets-dir data/geospatial/maps --editable
```

| Opção | O que faz |
|---|---|
| `--port` | porta (padrão 8765) |
| `--dist` | qual app servir (padrão `apps/tibia-map/dist`) |
| `--sets-dir` | pasta com os mapas, um `.json` cada |
| `--pack` | arquivo único de marcações, sem `--sets-dir` |
| `--editable` | permite criar e apagar marcações pelo app |
| `--no-official` | sem as marcações do TibiaMaps |
| `--refresh-official` | baixa de novo as marcações do TibiaMaps |

### map-respawns

```bash
uv run compendium-tibia map-respawns
```

- Lê a wiki EN, `data/raw/tibiopedia/`, `data/raw/canary/` e o cliente.
- Grava `data/geospatial/respawns/creatures.json` e os ícones em `data/raw/creature-icons/`.
- `--no-client` ignora o cliente (sem ícones).
- Os arquivos do tibiopedia são salvos pelo navegador: a página da tier list e, em
  `tibiopedia.pl/maps/monsters_respawn`, o resultado de `copy(JSON.stringify(respsData))` no Console,
  como `respawns.txt`.
- Depois, recompile o app: `npm run build` em `apps/tibia-map-dev`.

O nome de cada região vem da área mais próxima no TibiaMaps e ignora o andar, então pode errar no subsolo.
Criaturas sem dados no tibiopedia usam o Canary, que pode estar incompleto.

## Wiki

Cada página fica em `data/raw/wikis/<en|br>/pages/ns<ns>/<bloco>/<pageid>.json`, com o texto em `content`.

### wiki-collect

```bash
uv run compendium-tibia wiki-collect en
```

| Opção | O que faz |
|---|---|
| `--relist` | refaz a lista e baixa as páginas novas |
| `--data-dir PASTA` | grava em outra pasta |
| `--interval N` | segundos entre pedidos (padrão 1) |
| `--batch-size N` | páginas por pedido (máximo 50) |

Pode parar com Ctrl+C e continuar depois. Páginas já baixadas não são atualizadas.
A API da TibiaWiki BR fica atrás do Cloudflare; para ela, use o `wiki-import-xml`.

### wiki-import-xml

```bash
uv run compendium-tibia wiki-import-xml br arquivo.xml
```

Aceita `.xml` ou `.xml.zst`, exportado em `Especial:Exportar` ou de um dump do WikiTeam no archive.org.
Só troca uma página se a do arquivo for mais nova.

| Opção | O que faz |
|---|---|
| `--source TEXTO` | origem do arquivo |
| `--collected-at DATA` | data do dump, ex.: `2026-10-12T00:00:00Z` |
| `--force` | regrava mesmo com revisão igual ou mais antiga |
| `--data-dir PASTA` | grava em outra pasta |

### wiki-verify

```bash
uv run compendium-tibia wiki-verify en br
```

Compara a lista de páginas com o disco. Completo quando `not_stored` é 0.

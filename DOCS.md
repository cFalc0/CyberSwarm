# CyberSwarm — Documentación Técnica

## Índice

1. [Visión general](#1-visión-general)
2. [Estructura del proyecto](#2-estructura-del-proyecto)
3. [Arquitectura y flujo de ejecución](#3-arquitectura-y-flujo-de-ejecución)
4. [Módulos](#4-módulos)
   - [run.py](#41-runpy)
   - [config.py](#42-configpy)
   - [bot/bot.py](#43-botbotpy)
   - [bot/state.py](#44-botstatepy)
   - [bot/scout.py](#45-botscoutpy)
   - [macro/build_order.py](#46-macrobuild_orderpy)
   - [macro/opener.py](#47-macroopenerpy)
   - [macro/economy.py](#48-macroeconomypy)
   - [macro/zvz.py](#49-macrozvzpy)
   - [micro/combat.py](#410-microcombatpy)
   - [micro/queens.py](#411-microqueenspy)
   - [strategy/tree.py](#412-strategytreepy)
   - [strategy/dispatcher.py](#413-strategydispatcherpy)
   - [brain/](#414-brain)
5. [Sistema de fases](#5-sistema-de-fases)
6. [Constantes clave de tuning](#6-constantes-clave-de-tuning)
7. [Flujo ZvZ](#7-flujo-zvz)
8. [Sistema de decisiones](#8-sistema-de-decisiones)
9. [Scouting y señales de inteligencia](#9-scouting-y-señales-de-inteligencia)
10. [Gotchas de burnysc2](#10-gotchas-de-burnysc2)
11. [Branches y estado de desarrollo](#11-branches-y-estado-de-desarrollo)
12. [Cómo correr el bot](#12-cómo-correr-el-bot)

---

## 1. Visión general

**CyberSwarm** es un bot de StarCraft II que juega como Zerg contra la IA integrada del juego. Está construido sobre [burnysc2](https://github.com/BurnySc2/python-sc2) (fork activo de python-sc2).

### Filosofía de diseño

| Principio | Implementación |
|-----------|----------------|
| La economía es la condición de victoria | El bot siempre prioriza drones hasta 70% de saturación antes de producir ejército extra |
| El árbol determinístico maneja el 90% | `strategy/tree.py` cubre todos los casos normales sin latencia de LLM |
| El LLM es el fallback para situaciones anómalas | `brain/client.py` consulta a Ollama solo cuando el árbol devuelve `None` |
| El micro nunca toca el LLM | `micro/` es puro código determinístico; latencia cero |
| `config.py` es la única fuente de verdad | Toda constante tuneable vive ahí; ningún otro módulo hardcodea configuración |
| La lógica ZvZ nunca contamina `economy.py` | `macro/zvz.py` es el único lugar de lógica específica de ZvZ |

---

## 2. Estructura del proyecto

```
zerg-brain/
├── run.py                  # Punto de entrada: lanza la partida
├── config.py               # Configuración global (raza, dificultad, LLM, etc.)
├── requirements.txt        # Dependencias Python
│
├── bot/
│   ├── bot.py              # CyberSwarm(BotAI): clase principal, conecta subsistemas
│   ├── scout.py            # ScoutManager: OL routing + drone scout + detección de raza
│   └── state.py            # snapshot() + get_phase() helpers
│
├── macro/
│   ├── build_order.py      # Definición de build orders (BuildStep registry)
│   ├── opener.py           # OpenerManager: ejecuta el opener supply-gated
│   ├── economy.py          # EconomyManager: economía post-opener (workers, supply, gas, tech, upgrades)
│   └── zvz.py              # ZvZManager: lógica específica ZvZ (Roach/Ravager, Bane Nest, upgrades ZvZ)
│
├── micro/
│   ├── combat.py           # CombatManager: defend + attack + Corrosive Bile + Baneling micro
│   └── queens.py           # QueenManager: injects + creep spread
│
├── strategy/
│   ├── tree.py             # Árbol de decisiones determinístico → Decision
│   └── dispatcher.py       # Orquesta árbol → LLM, throttling de logs
│
├── brain/
│   ├── client.py           # OllamaClient: HTTP async al LLM local
│   ├── parser.py           # parse_llm_response(): extrae Decision del JSON del LLM
│   └── prompt.py           # Genera el prompt a partir del state snapshot
│
├── tests/
│   ├── test_brain.py
│   ├── test_state.py
│   ├── test_tree.py
│   └── test_ollama_live.py
│
└── data/
    ├── logs/               # Decisiones del dispatcher (JSONL, generados en runtime)
    └── stats/              # Estadísticas de partidas (generados en runtime)
```

---

## 3. Arquitectura y flujo de ejecución

Cada tick del juego llama a `CyberSwarm.on_step()` en este orden:

```
on_step(iteration)
│
├─ 1. ScoutManager.on_step()
│     ├─ _cache_expansion_positions()   — calcula natural/tercera propia y enemiga (una vez)
│     ├─ _detect_enemy_race()           — identifica raza desde cualquier unidad visible
│     ├─ _route_overlords()             — OL1: nat propia→nat enemiga / OL2: 3ra propia→3ra enemiga
│     ├─ _spread_extra_overlords()      — OL3+: posiciones de expansión propias
│     ├─ _update_enemy_expansion_count()
│     ├─ _check_enemy_rush()            — nat enemiga visible + vacía → bot.enemy_rushing = True
│     └─ drone scout (asigna/ejecuta)
│
├─ 2. OpenerManager.on_step()
│     └─ Ejecuta build steps del opener hasta que done=True
│
├─ 3. EconomyManager.on_step()
│     ├─ _manage_supply()
│     ├─ _manage_workers()
│     ├─ _manage_gas()
│     ├─ _manage_expansion()
│     ├─ _manage_queens()
│     ├─ _manage_tech_buildings()
│     └─ si NO ZvZ: _manage_upgrades() + _manage_army()
│
├─ 4. CombatManager.on_step()
│     ├─ _use_corrosive_bile()
│     ├─ _micro_banelings()
│     ├─ _defend_if_needed()  ← sale si hay amenaza
│     └─ _attack_if_ready()
│
├─ 5. QueenManager.on_step()
│     ├─ inject a todas las hatcheries con energía ≥ 25
│     └─ creep spread (queens inactivas)
│
├─ 6. ZvZManager.on_step()  [solo si enemy_race == "Zerg"]
│     ├─ _manage_tech()      — Bane Nest → Roach Warren → Spine Crawlers
│     ├─ _manage_upgrades()  — Metabolic Boost → +1 Missile/Carapace → Glial
│     └─ _manage_army()      — Lings+Banes early / Roach+Ravager mid/late
│
└─ 7. Dispatcher.on_step()
      ├─ snapshot(bot) → state dict
      ├─ tree.evaluate(state) → Decision (o None)
      └─ si None y USE_LLM: OllamaClient.query(state) → Decision
```

---

## 4. Módulos

### 4.1 `run.py`

Punto de entrada. Lee `config.py` y llama a `sc2.main.run_game()`.

Los valores de `config.py` son los defaults de producción. Los flags CLI los sobreescriben para esa ejecución sin tocar el archivo.

| Flag | Valores | Default |
|------|---------|---------|
| `--race` | `Terran` \| `Zerg` \| `Protoss` \| `Random` | `config.OPPONENT_RACE` |
| `--difficulty` | `VeryEasy` \| `Easy` \| `Medium` \| `MediumHard` \| `Hard` \| `Harder` \| `VeryHard` \| `CheatVision` \| `CheatMoney` \| `CheatInsane` | `config.DIFFICULTY` |
| `--map` | Cualquier mapa AIE instalado | Aleatorio entre los 8 AIE |
| `--fast` | — (flag booleano) | Realtime activado |

```bash
python run.py                                        # Random, VeryHard, mapa random, realtime
python run.py --race Zerg                            # ZvZ, VeryHard, mapa random, realtime
python run.py --race Zerg --fast                     # ZvZ, VeryHard, mapa random, sin realtime
python run.py --difficulty Hard                      # Random, Hard, mapa random, realtime
python run.py --map MagannathaAIE                    # Random, VeryHard, mapa fijo
python run.py --race Terran --difficulty Hard --fast # ZvT, Hard, mapa random, sin realtime
```

Mapas AIE disponibles: `IncorporealAIE`, `LastFantasyAIE`, `LeyLinesAIE`, `MagannathaAIE`, `PersephoneAIE`, `PylonAIE`, `TorchesAIE`, `UltraloveAIE`.

---

### 4.2 `config.py`

Única fuente de verdad para toda la configuración tuneable.

| Variable | Tipo | Default | Descripción |
|----------|------|---------|-------------|
| `OPPONENT_RACE` | `str` | `"Random"` | Raza del oponente IA: `"Terran"` \| `"Zerg"` \| `"Protoss"` \| `"Random"` |
| `DIFFICULTY` | `str` | `"VeryHard"` | Dificultad de la IA integrada |
| `REALTIME` | `bool` | `True` | `True` = velocidad humana; `False` = lo más rápido posible (para tests) |
| `BUILD_MODE` | `str` | `"zvx_opener"` | Selecciona el build order activo |
| `USE_LLM` | `bool` | `False` | Habilita el fallback a Ollama |
| `OLLAMA_MODEL` | `str` | `"qwen3.5:9b"` | Modelo Ollama a usar |
| `THINK_MODE` | `bool` | `False` | Activa chain-of-thought en el LLM (más lento) |
| `LLM_TIMEOUT` | `float` | `2.0` | Timeout en segundos por request al LLM |
| `LLM_INTERVAL` | `dict` | `{early:30, mid:15, late:20}` | Segundos reales entre consultas al LLM por fase |

---

### 4.3 `bot/bot.py`

**Clase:** `CyberSwarm(BotAI)`

Clase principal. Hereda de `sc2.BotAI`. Instancia todos los subsistemas en `on_start()` y los llama en orden en `on_step()`.

**Atributos de estado de inteligencia** (escritos por `ScoutManager`, leídos por todos):

| Atributo | Tipo | Descripción |
|----------|------|-------------|
| `enemy_race` | `str` | `"Unknown"` / `"Zerg"` / `"Terran"` / `"Protoss"` |
| `enemy_rushing` | `bool` | `True` si la natural enemiga está visible y vacía (rush detectado) |
| `enemy_base_location` | `dict \| None` | `{"x": float, "y": float}` de la base principal enemiga |
| `enemy_expansion_count` | `int` | Estimado de bases enemigas |
| `scouted_units` | `list[str]` | Unit type IDs vistos del enemigo (para el LLM) |

---

### 4.4 `bot/state.py`

**Funciones públicas:**

#### `get_phase(game_time_seconds: float) -> str`
Devuelve la fase del juego basada en el tiempo:
- `"early"`: 0 – 3 min
- `"mid"`: 3 – 8 min
- `"late"`: 8+ min

Usada por `economy.py`, `zvz.py`, `combat.py` para aplicar umbrales distintos por fase.

#### `snapshot(bot) -> dict`
Genera un diccionario serializable a JSON con el estado completo del juego. Es el input del árbol de decisiones y del LLM.

Campos del snapshot:

```python
{
  # Economía
  "minerals", "vespene", "supply_used", "supply_cap",
  # Ejército
  "drones", "zerglings", "queens", "mutalisks", "ultralisks",
  # Bases
  "base_count", "hatchery_locations",
  # Tech
  "has_lair", "has_hive", "has_spire", "has_evo_chamber",
  "upgrades": {"metabolic_boost": bool, "melee_1": bool, ...},
  # Inteligencia
  "enemy_race", "enemy_base_count", "scouted_units", "enemy_base_location",
  # Tiempo
  "game_time",   # "MM:SS"
  "phase",       # "early" | "mid" | "late"
}
```

---

### 4.5 `bot/scout.py`

**Clase:** `ScoutManager`

Maneja todo el scouting: routing de Overlords, drone scout y actualización de inteligencia enemiga.

#### Routing de Overlords

```
OL1: (inmediato al calcular posiciones)
     natural propia  ──► natural enemiga

OL2: (cuando nace el segundo OL)
     tercera propia  ──► tercera enemiga

OL3+: expansiones propias en orden (drop detection)
```

**Atributos de estado interno:**

| Atributo | Descripción |
|----------|-------------|
| `_own_natural` | Posición natural propia (cache) |
| `_own_third` | Posición tercera base propia (cache) |
| `_enemy_natural` | Posición natural enemiga (cache) |
| `_enemy_third` | Posición tercera base enemiga (cache) |
| `_ol1_route_set` | OL1 recibió su primer orden |
| `_ol1_reached_natural` | OL1 llegó a la natural propia |
| `_ol2_route_set` | OL2 recibió su primer orden |
| `_ol2_reached_own_third` | OL2 llegó a la tercera propia |

#### Detección de raza

`_detect_enemy_race()` corre cada tick. Detecta la raza desde **cualquier** unidad o estructura enemiga visible, usando los sets:

```python
_TERRAN_MARKERS  = {SUPPLYDEPOT, BARRACKS, COMMANDCENTER, ...}
_ZERG_MARKERS    = {SPAWNINGPOOL, HATCHERY, EXTRACTOR}
_PROTOSS_MARKERS = {PYLON, GATEWAY, NEXUS, ASSIMILATOR}
```

Esto resuelve el bug donde el enemigo scoutea tu base antes de que tu drone salga, y el bot nunca actualizaba `enemy_race`.

#### Señal de rush (`_check_enemy_rush`)

Después de los 2 minutos: si la posición de la natural enemiga está dentro del campo de visión y no hay estructura de expansión ahí → `bot.enemy_rushing = True`.

#### Drone scout

- Se activa cuando el Spawning Pool está listo
- Enviado a `enemy_start_locations[0]`
- Se recuerda el enemigo scouted en `bot.scouted_units`
- Se retira al confirmar la raza o a los 3 minutos

---

### 4.6 `macro/build_order.py`

Define los build orders como listas de `BuildStep(supply, action, label, optional)`.

**Build order activo: `ZVX_OPENER`**

| Supply | Acción | Nota |
|--------|--------|------|
| 13 | Overlord | |
| 16 | Hatchery | Natural |
| 18 | Spawning Pool | |
| 18 | Overlord | |
| 20 | Queen #1 | |
| 22 | Queen #2 | |
| 22 | Zergling x2 | Par de scouts |

**Build order inactivo: `YOLO_LING_FLOOD`**

All-in de zerglings con speed. Se activa con `BUILD_MODE = "yolo_ling_flood"` en `config.py`.

---

### 4.7 `macro/opener.py`

**Clase:** `OpenerManager`

Ejecuta el build order paso a paso. Un paso no avanza hasta que su `supply` threshold se cumple y la acción se puede realizar.

- `done = True` → pasa el control a `EconomyManager`
- Maneja casos especiales: Hatchery (expansión), Spawning Pool (cerca del start), Extractor (geyser), Queen (requiere Pool listo)

---

### 4.8 `macro/economy.py`

**Clase:** `EconomyManager`

Toda la economía post-opener. Corre cada tick con este orden interno:

#### `_manage_supply()`
Construye Overlords cuando `supply_left ≤ OVERLORD_BUFFER (10)`. Permite hasta 3 en vuelo simultáneo cuando el supply está crítico (≤ 2 libre), porque un inject de queens puede consumir 4+ supply en un burst.

#### `_manage_workers()`
- Redistribuye workers cada 5s con `distribute_workers()`
- Entrena drones hasta `base_count × MAX_WORKERS_PER_BASE (16)`
- **Reservas de minerales** para evitar que el spam de drones bloquee research/morphs:
  - Metabolic Boost pendiente: reserva 150 min si gas ≥ 100
  - Hive morph pendiente: reserva 250 min si gas ≥ 200
  - Mutas disponibles: reserva 150 min si gas ≥ 100

#### `_manage_gas()`
Construye extractores y los mantiene staffeados (3 workers por extractor).

Cap de extractores por fase:

| Condición | Early | Mid | Late |
|-----------|-------|-----|------|
| Sin Spire | 1 | 2 | ilimitado |
| Con Spire | 4 | 4 | ilimitado |

El cap se eleva cuando el Spire existe para garantizar suficiente gas para la transición a Mutas.

#### `_manage_expansion()`
Tres triggers para expandir (con cap por fase: early=2, mid=4, late=8):

1. **Saturación**: drones ≥ 70% de la capacidad ideal
2. **Doctrina Artosis**: `base_count ≤ enemy_expansion_count`
3. **Mineral float**: > 500 minerales con ≥ 2 bases

Cooldowns anti-spam: 60s en mid, 30s en late. Usa timestamp porque `already_pending(HATCHERY)` es poco confiable mientras el drone camina.

#### `_manage_queens()`
Entrena una Queen por Hatchery/Lair/Hive hasta `MAX_QUEENS (8)`. Cooldown de 40s para evitar que `already_pending(QUEEN)` lento cause overproducción.

#### `_manage_tech_buildings()`
Árbol de tech en orden de prioridad:
1. **Lair** — cuando metabolic done + ≥ 2 bases. **Siempre morfea la hatchery más cercana a `start_location`** (fix: evita morfear la natural por error)
2. **Evolution Chambers x2** — cuando Lair existe
3. **Spire** — cuando Lair listo, solo en no-ZvZ
4. **Infestation Pit** — cuando Lair listo + ≥ 3 bases
5. **Hive** — cuando InfPit listo
6. **Ultralisk Cavern** — cuando Hive listo

#### `_manage_upgrades()` (solo no-ZvZ)
Orden de prioridad con cooldowns de 120s (previene gaps por lag de `already_pending_upgrade()`):

1. Metabolic Boost (pool + gas listos)
2. +1 Melee y +1 Armor (paralelo con 2 Evo Chambers)
3. +2 Melee y +2 Armor
4. Adrenal Glands (requiere Hive)
5. +3 Melee y +3 Armor
6. +1 Flyer Attack / +1 Flyer Armor (desde Spire idle)

#### `_manage_army()` (solo no-ZvZ)
- **Primero**: Mutas si Spire listo (prioridad sobre lings para usar el gas)
- **Mínimo defensivo**: `MIN_LINGS[phase]` zerglings incondicionales
- **Gate de economía**: ejército extra solo cuando drones ≥ 70% (60% en late)
- **Late**: Ultralisks desde Ultralisk Cavern

---

### 4.9 `macro/zvz.py`

**Clase:** `ZvZManager`

Solo corre cuando `bot.enemy_race == "Zerg"`. Reemplaza `_manage_upgrades()` y `_manage_army()` del EconomyManager.

#### Composición por fase

| Fase | Composición |
|------|-------------|
| Early (0–3 min) | Lings + Banelings (defender floods) |
| Mid (3–8 min) | Roach Warren online → Roach + Ravager; Lings para soporte |
| Late (8+ min) | Roach/Ravager con upgrades; Lings para surround/runby |

#### Tech order ZvZ

```
Pool ready →
  ├─ Baneling Nest  (cooldown 120s)
  ├─ Roach Warren   (cooldown 120s, sin gate de Metabolic)
  └─ Spine Crawlers x2  (solo después del Warren)
```

#### Upgrades ZvZ (con cooldowns `_research_times`)

1. Metabolic Boost (absoluta prioridad, solo cuando pool listo Y affordable)
2. +1 Missile Attacks + +1 Carapace (paralelo con 2 Evo Chambers)
3. +2 Missile + +2 Carapace
4. Glial Reconstitution (Roach Warren + Lair listos)

#### Army ZvZ

Mínimos defensivos: `MIN_LINGS_ZVZ = {early: 14, mid: 20, late: 28}`

Lógica de producción:
1. Lings hasta el mínimo defensivo (incondicional)
2. Banelings desde lings sobrantes: `BANE_TARGET = {early: 4, mid: 8, late: 8}`
3. *(gate de economía: 70% saturación)*
4. Roaches hasta `MAX_ROACH_RAVAGER (40)`, morfea Ravagers hasta `RAVAGER_TARGET_RATIO (25%)`
5. Lings extra mientras el Warren está en construcción

---

### 4.10 `micro/combat.py`

**Clase:** `CombatManager`

Corre cada tick. Orden de prioridad:

```
1. _use_corrosive_bile()    — habilidades activas de Ravagers
2. _micro_banelings()       — micro de banelings idle
3. _defend_if_needed()      — si hay amenaza, rally completo + return
4. _attack_if_ready()       — ataque cuando army_value ≥ threshold
```

#### `_use_corrosive_bile()`

- Cooldown interno por unidad: 14s (`_bile_cooldowns: dict[int, float]`)
- **Prioridad 1**: estructura enemiga más cercana en rango (9 tiles)
- **Prioridad 2**: posición con más unidades enemigas en radio 2.5 tiles

#### `_micro_banelings()`

Solo banelings **idle**. Busca el clúster enemigo con mayor score:
- Zergling vale 2 puntos; cualquier otra unidad vale 1
- Radio de búsqueda de clúster: 3 tiles
- Emite `move` hacia el centro del clúster (SC2 maneja la detonación por contacto)

#### `_defend_if_needed()`
- Scan de unidades enemigas terrestres en radio 30 tiles de cualquier Hatchery/Lair/Hive
- Rally de todo el ejército + queens hacia la Hatchery amenazada
- Re-emite órdenes cada `_ORDER_COOLDOWN_SECS (2s)`

#### `_attack_if_ready()`
Umbral de ataque (`army_value` ponderado):

| Phase | Threshold | Valores |
|-------|-----------|---------|
| early | 999 (nunca) | |
| mid | 20 | Zergling=1, Baneling=1, Roach=2, Ravager=3, Mutalisk=2, Ultralisk=4 |
| late | 20 | |

En ZvZ: **no se divide el threshold a la mitad** aunque la decisión sea "rush" (previene ataques suicidas con 16 lings).

Target de ataque (prioridad):
1. Estructura enemiga más cercana a nuestro start
2. Base enemiga scouted
3. `enemy_start_locations[0]`

---

### 4.11 `micro/queens.py`

**Clase:** `QueenManager`

- **Inject**: Queens con energía ≥ 25 inyectan su Hatchery/Lair/Hive más cercana
- **Creep spread**: Queens idle en bases sin tumor activo extienden creep (prioridad secundaria)

---

### 4.12 `strategy/tree.py`

**Clase:** `Decision(decision, priority, reason, source)`

- `decision`: `"drone"` | `"rush"` | `"expand"` | `"tech"` | `"defend"`
- `priority`: 1 (bajo) – 5 (crítico)
- `source`: `"tree"` o `"llm"`

#### Reglas (evaluadas en orden, primera que aplica gana)

| # | Regla | Trigger | Decisión |
|---|-------|---------|----------|
| 1 | `_rule_defend_early_rush` | Fase early + > 8 unidades scouted | `defend` p=5 |
| 2 | `_rule_supply_block` | Supply left ≤ 2 | `drone` p=5 |
| 3 | `_rule_artosis_enemy_expanding` | Enemy ≥ 2 bases + army ≥ 16 | `rush` p=3 |
| 4 | `_rule_artosis_enemy_turtling` | Enemy 1 base en mid/late + nosotros < 4 | `expand` p=3 |
| 5 | `_rule_expand_vs_enemy` | Nuestras bases ≤ enemy bases + min ≥ 300 | `expand` p=4 |
| 6 | `_rule_third_before_army` | < 3 bases en mid + min ≥ 300 | `expand` p=4 |
| 7 | `_rule_expand_saturated` | Drones ≥ 85% ideal + < 4 bases | `expand` p=3 |
| 8 | `_rule_drone_undersaturated` | Drones < 75% ideal | `drone` p=3 |
| 9 | `_rule_late_drone` | Late + drones < 70 | `drone` p=2 |
| 10 | `_rule_metabolic_boost` | Metabolic no done + gas ≥ 100 | `tech` p=4 |
| 11 | `_rule_lair_timing` | Sin Lair + ≥ 3 bases + metabolic done | `tech` p=3 |
| 12 | `_rule_upgrades_plus_one` | Lair + sin melee_1 + gas ≥ 100 | `tech` p=3 |
| 13 | `_rule_spire_for_mutas` | Lair + sin Spire + min ≥ 200 + gas ≥ 200 | `tech` p=3 |
| 14 | `_rule_hive_transition` | Lair + sin Hive + melee_1 + ≥ 4 bases | `tech` p=2 |
| 15 | `_rule_muta_production` | Spire + mid/late + gas ≥ 100 + mutas < 12 | `rush` p=3 |
| 16 | `_rule_spend_minerals` | Minerales > 800 | `expand` o `rush` p=2 |

Si ninguna regla aplica → `None` → el Dispatcher escala al LLM.

---

### 4.13 `strategy/dispatcher.py`

**Clase:** `Dispatcher`

Orquesta el pipeline árbol → LLM:

1. `snapshot(bot)` para obtener el estado
2. `tree.evaluate(state)` → Decision o None
3. Si None y `USE_LLM=True` y el intervalo por fase ha pasado → `OllamaClient.query(state)`

**Throttling de logs**: solo registra una decisión si cambió o han pasado ≥ 5 segundos de juego desde el último log. Esto evita que el log se llene con la misma decisión repetida 300 veces por minuto.

**Buffer de decisiones**: acumula hasta 200 entradas JSONL y las escribe a `data/logs/decisions_{timestamp}.jsonl` al final del juego (o cuando el buffer llena).

---

### 4.14 `brain/`

Módulos del fallback LLM (solo activos si `USE_LLM=True`):

| Archivo | Responsabilidad |
|---------|----------------|
| `client.py` | `OllamaClient`: async HTTP POST a `OLLAMA_URL` con timeout |
| `parser.py` | `parse_llm_response()`: extrae `Decision` del JSON de respuesta del LLM |
| `prompt.py` | Construye el prompt de texto a partir del state snapshot |

---

## 5. Sistema de fases

```python
# bot/state.py
get_phase(bot.time)   # bot.time está en segundos

"early"  →  0 – 180s   (0 – 3 min)
"mid"    →  180 – 480s  (3 – 8 min)
"late"   →  480s+       (8+ min)
```

La fase controla:
- Mínimos de lings/banelings/roaches
- Umbrales de ataque
- Cap de expansiones (2/4/8)
- Cap de extractores
- Gate de ejército extra (70% / 60%)

---

## 6. Constantes clave de tuning

### `macro/economy.py`

```python
MAX_WORKERS_PER_BASE      = 16
GAS_WORKERS_PER_EXTRACTOR = 3
OVERLORD_BUFFER           = 10     # construir OL cuando supply_left ≤ esto
OPENER_MINERAL_FLOOR      = 200    # no entrenar drones durante opener si min < esto
MIN_LINGS = {"early": 6, "mid": 20, "late": 36}
MAX_MUTAS = 24
MAX_QUEENS = 8
```

### `macro/zvz.py`

```python
MIN_LINGS_ZVZ = {"early": 14, "mid": 20, "late": 28}
BANE_TARGET   = {"early": 4,  "mid": 8,  "late": 8}
MAX_ROACH_RAVAGER    = 40
RAVAGER_TARGET_RATIO = 0.25   # 25% del ejército Roach+Ravager deben ser Ravagers
```

### `micro/combat.py`

```python
_ATTACK_THRESHOLD = {"early": 999, "mid": 20, "late": 20}
_DEFENSE_RADIUS   = 30.0   # tiles desde cualquier Hatchery
_ORDER_COOLDOWN_SECS = 2.0
# Bile
_BILE_COOLDOWN = 14.0   # segundos por unidad
_BILE_RANGE    = 9.0    # tiles
```

---

## 7. Flujo ZvZ

La detección de ZvZ activa un subsistema paralelo:

```
enemy_race == "Zerg"
│
├─ EconomyManager: skips _manage_upgrades() y _manage_army()
│                  skips Spire en _manage_tech_buildings()
│
└─ ZvZManager (bot.py:96):
       Tech:     Bane Nest → Roach Warren → Spine Crawlers x2
       Upgrades: Metabolic → +1 Missile/Carapace → Glial Reconstitution
       Army:     Lings+Banes early / Roach+Ravager mid/late
```

### Por qué no hay Metabolic Gate en Roach Warren

El opener genérico (pool al 18) ya es lento para ZvZ. Agregar un gate de Metabolic Boost al Roach Warren retrasaría los primeros Roaches de ~3.5 min a ~5.5 min. Sin el gate, los Roaches llegan ~2 minutos antes y pueden responder rushes.

### El bug crítico resuelto

Antes de la rama `zvz-roach-ravager`: los Roaches y Ravagers se producían pero se quedaban **quietos**. `CombatManager._get_army()` solo incluía Zergling, Mutalisk, Ultralisk. Al agregar Roach/Ravager/Baneling → 5 victorias consecutivas inmediatas.

---

## 8. Sistema de decisiones

```
tree.evaluate(state) → Decision | None
                              │
                    ┌─────────┴──────────┐
                 Decision             None
                 source="tree"    (situación anómala)
                                        │
                                  USE_LLM=True?
                                        │
                               ┌────────┴────────┐
                              No                Sí
                           (ignorar)      OllamaClient.query()
                                              → parse → Decision
                                              source="llm"
```

El árbol maneja ~90% de los casos. El LLM es para situaciones fuera del árbol (combinaciones de estado poco comunes). Con `USE_LLM=False` (default), el bot es 100% determinístico.

**Importante**: el Dispatcher no actúa directamente. Produce una `Decision` que `CombatManager` consulta para ajustar umbrales de ataque. La macro se maneja independientemente en `economy.py`/`zvz.py`.

---

## 9. Scouting y señales de inteligencia

### Variables en `bot`

| Variable | Escrita por | Leída por |
|----------|-------------|-----------|
| `enemy_race` | `ScoutManager._detect_enemy_race()` | `economy.py`, `zvz.py`, `combat.py`, `bot.py` |
| `enemy_rushing` | `ScoutManager._check_enemy_rush()` | (disponible para uso futuro en expansión/opener) |
| `enemy_expansion_count` | `ScoutManager._update_enemy_expansion_count()` | `economy._manage_expansion()`, `tree.py` |
| `enemy_base_location` | `ScoutManager._execute_drone_scout()` | `combat._get_attack_target()` |
| `scouted_units` | `ScoutManager._execute_drone_scout()` | `brain/prompt.py`, `tree.py` |

### Markers de raza

```python
_TERRAN_MARKERS  = {SUPPLYDEPOT, BARRACKS, COMMANDCENTER, REFINERY, ORBITALCOMMAND}
_ZERG_MARKERS    = {SPAWNINGPOOL, HATCHERY, EXTRACTOR}
_PROTOSS_MARKERS = {PYLON, GATEWAY, NEXUS, ASSIMILATOR}
```

---

## 10. Gotchas de burnysc2

Problemas conocidos del framework con sus soluciones aplicadas en este proyecto:

### `already_pending(STRUCTURE)` es poco confiable
Mientras un drone camina hacia el sitio de construcción, la estructura aún no aparece en `already_pending`. **Solución**: usar timestamp cooldowns (`_tech_build_times`, `_last_hatchery_time`).

### `already_pending_upgrade()` tiene lag de varios frames
Después de emitir `research()`, `already_pending_upgrade()` puede devolver 0 durante varios frames. Esto causa múltiples llamadas a `research()` en el mismo tick. **Solución**: diccionarios `_research_times` con cooldowns de 120s (patrón en `zvz.py` y `economy.py`).

### Lair y Hive no aparecen en `structures(LAIR)` inmediatamente
El morph tarda varios frames en registrarse. **Solución**: cooldown de 120s después de emitir el comando de morph.

### `distribute_workers()` cada 5s es obligatorio
Sin redistribución periódica, el bot puede terminar con 30 drones en la base principal y 0 en las expansiones. **Solución**: `_manage_workers()` llama a `distribute_workers()` cada 5 segundos de juego.

### Sólo marcar cooldown cuando la acción realmente ocurre
Para research: marcar el cooldown **solo** cuando pool está listo Y se puede pagar. Marcar en una llamada fallida retrasa la investigación 120s innecesariamente.

### SC2 puede quedar en estado hung
Si se mata el proceso de SC2 a mitad de partida con taskkill, puede quedar en estado colgado. Requiere reinicio limpio del proceso.

---

## 11. Branches y estado de desarrollo

| Branch | Estado | Descripción |
|--------|--------|-------------|
| `master` | Estable | v0.2 base |
| `improvements/v0.3-strategy` | Validado | 8W/4L vs VeryHard Random; todas las derrotas fueron ZvZ |
| `improvements/zvz-roach-ravager` | **Activo** | ZvZ Roach/Ravager en desarrollo y testing |

### Historial de problemas resueltos en `zvz-roach-ravager`

1. **Roaches/Ravagers idle** (bug crítico) — `_get_army()` no los incluía → fix: agregados a la lista de unidades de combate
2. **Threshold de ataque 40 en ZvZ** — causaba estancamiento → revertido a 20
3. **Rush threshold halveo en ZvZ** — causaba ataques suicidas con 16 lings → desactivado para ZvZ
4. **Metabolic Boost con cooldown incorrecto** — se marcaba en llamadas fallidas → fix: solo marcar cuando pool listo Y affordable
5. **Natural hatchery morfea a Lair** — `hatch.first` no garantiza el main → fix: `hatch.closest_to(start_location)`
6. **Detección de raza solo durante drone scout** — si el enemigo scouta primero, la raza no se detectaba → fix: `_detect_enemy_race()` corre cada tick

### Próximos pasos pendientes

1. Validar winrate ZvZ con 10-15 partidas limpias (SC2 reiniciado)
2. Mejor placement del Roach Warren (actualmente se destruye antes de producir)
3. Aprovechar `bot.enemy_rushing` en el opener/expansión para reaccionar a 1-base all-ins

---

## 12. Cómo correr el bot

### Requisitos

```bash
pip install -r requirements.txt
# StarCraft II instalado en la ruta default de Battle.net
```

### Correr una partida

```bash
cd zerg-brain
python run.py                                        # defaults: Random, VeryHard, mapa random, realtime
python run.py --race Zerg                            # forzar ZvZ
python run.py --race Zerg --fast                     # ZvZ sin realtime (debug/tests rápidos)
python run.py --difficulty Hard                      # bajar dificultad
python run.py --map MagannathaAIE                    # mapa específico
```

Para cambiar los defaults permanentes, editar `config.py`:

```python
OPPONENT_RACE = "Random"     # default producción
DIFFICULTY    = "VeryHard"
REALTIME      = True         # False para tests sin observar
BUILD_MODE    = "zvx_opener"
USE_LLM       = False        # True requiere Ollama corriendo localmente
```

### Correr tests

```bash
cd zerg-brain
pytest tests/
# Para tests de integración con Ollama (requiere servidor):
pytest tests/test_ollama_live.py
```

### Logs

Los logs de decisiones se escriben automáticamente al final de cada partida en:
```
data/logs/decisions_{timestamp}.jsonl
```

Cada línea es un objeto JSON con: `game_time`, `phase`, `source`, `decision`, `priority`, `reason`, `minerals`, `vespene`, `drones`, `bases`, `enemy_bases`.

# Observaciones de comportamiento — CyberSwarm

---

## Sesión 2026-04-15 — Batch macro-and-composition (15 juegos)

Config: `DIFFICULTY=VeryHard`, `REALTIME=False`  
Rama: `improvements/macro-and-composition`  
Cambios activos: pirámide de composición, swarm mode, muta upgrades nivel 2

### ZvZ — 5 juegos: **2W / 3L (40%)**

| # | Resultado | Mapa | Duración | Notas |
|---|-----------|------|----------|-------|
| 1 | **Derrota** | PylonAIE | ~13:09 | Sobrevivió mucho más que antes; bases colapsaron en late |
| 2 | **Victoria** | LeyLinesAIE | ~8:24 | Attack value=67 — Roaches confirmados funcionando ✓ |
| 3 | **Victoria** | IncorporealAIE | ~7:39 | Attack value=51 — Roaches confirmados ✓ |
| 4 | **Derrota** | LeyLinesAIE | ~5:30 | Rush agresivo destruyó natural antes de Roaches |
| 5 | **Derrota** | UltraloveAIE | ~4:30 | Rush destruyó natural, base_count cayó de 2→1 durante queens |

**Record ZvZ: 2W / 3L — igual que sesión anterior, pero naturaleza diferente.**  
Antes: todas las derrotas por supply blocks + cero Roaches.  
Ahora: cuando el bot sobrevive el early rush, los Roaches SÍ producen (values 51-67). Las derrotas son exclusivamente por rushes que destruyen la natural antes de que el Warren produzca.

---

### ZvT — 5 juegos: **2W / 3L (40%) ⚠️ REGRESIÓN vs. 5W/0L anterior**

| # | Resultado | Duración | Notas |
|---|-----------|----------|-------|
| 1 | **Derrota** | ~27:36 | Juego muy largo; economy collapse; base_count cayó a 1 en min 20 |
| 2 | **Derrota** | ~16:10 | Ultralisk Cavern construida; economy collapse tardío |
| 3 | **Derrota** | ~13:48 | base_count cayó a 0 a las 13:23 |
| 4 | **Victoria** | ~6:48 | Attack value=75 — victoria rápida |
| 5 | **Victoria** | ~7:00 | Attack value=84 (threshold=10) — barrida rápida |

**Patrón claro:** victorias rápidas (6-7 min) con army fuerte; derrotas largas (13-27 min) por colapso económico. Regresión seria respecto a la sesión anterior.

---

### ZvP — 5 juegos: **3W / 2L (60%)**

| # | Resultado | Duración | Notas |
|---|-----------|----------|-------|
| 1 | **Victoria** | — | Attack value=102 (threshold=10) — ejército masivo |
| 2 | **Derrota** | — | Army ciclando 16-22 value, atacando y muriendo repetidamente |
| 3 | **Victoria** | — | Attack value=61 |
| 4 | **Victoria** | — | Attack value=77 — múltiples oleadas |
| 5 | **Derrota** | — | Army ciclando 16-23 value, mismo patrón que J2 |

---

## ✅ Comportamientos que funcionan correctamente

### Roaches producidos en ZvZ cuando el bot sobrevive
- Attack values de 51 y 67 en ZvZ confirman que la pirámide de composición funciona.
- En la sesión anterior, los valores máximos eran ~22 (puros Zerglings).

### Victorias rápidas con army fuerte (ZvT y ZvP)
- ZvT J4: value=75, ZvT J5: value=84, ZvP J1: value=102, ZvP J4: value=77.
- Cuando el bot construye army antes de recibir presión, cierra rápido y limpio.

### Tech chain ZvZ completo por primera vez
- ZvZ J1: Lair → Hive → Ultralisk Cavern completados en un juego de 13 min.
- Antes, el ZvZ colapsaba a los 4-5 min sin llegar a Lair.

### Mapas aleatorios funcionando
- PylonAIE, LeyLinesAIE, IncorporealAIE, UltraloveAIE — todos corrieron sin errores.

---

## ⚠️ Problemas identificados

### 1. Regresión ZvT — ataques prematuros con ejército de Zerglings

**Severidad: CRÍTICA**

**Causa raíz identificada:** En el nuevo código, `min_lings` es la prioridad 1 incondicional — antes del drone gate y antes de las Mutas. En mid game, `MIN_LINGS["mid"] = 20` → 20 Zerglings = value 20. Con la decisión "rush" del árbol, el threshold se divide a 10. Con 16+ Lings (value 16 > threshold 10), el bot ataca inmediatamente con Zerglings antes de tener Mutas.

En el código anterior, las Mutas eran Prioridad 0 (antes incluso del check de min lings). El bot acumulaba Mutas sin atacar hasta tener army value ≥ 20. Ahora llega a ese threshold con solo Lings y ataca antes de tiempo.

**Consecuencia:** Army de puro Zergling muere rápido en ZvT/ZvP, el bot pierde bases, economía colapsa, juegos largos terminan en derrota.

---

### 2. Cycling de ejército en ZvP — derrotas en J2 y J5

**Severidad: ALTA**

En ZvP J2 y J5, el army value ciclaba entre 16-22 indefinidamente:
- Bot alcanza value=16 (threshold=10 con rush) → ataca → pierde army
- Reconstruye a value=16 → ataca → pierde army
- Nunca acumula suficiente para cerrar el juego

Causa: misma que el punto 1. Con threshold=10 y min_lings=20 (value 20), el ciclo de ataque-muerte se retroalimenta.

---

### 3. Colapso económico en ZvT long games

**Severidad: ALTA**

En ZvT J1-J3, juegos de 13-27 minutos donde base_count cae progresivamente (4→3→2→1→0 en algunos casos). Dos factores contribuyen:

- **Swarm mode** (supply ≥ 170 → para de entrenar drones): cuando el ejército muere, supply cae por debajo de 170, el bot reanuda drones, pero ya tiene pocas bases y poco income. Ciclo boom-bust.
- **Ataques prematuros** (punto 1): army de Lings que muere consume el supply, bases se pierden en la pelea, el bot nunca estabiliza la economía.

---

### 4. Opener ZvZ sigue siendo vulnerable a rushes tempranos

**Severidad: ALTA (ZvZ)**

Las 3 derrotas ZvZ (J1, J4, J5) son todas rushes que destruyen la natural antes de los 5 minutos. El opener (Pool al 18, Hatch al 16) es demasiado greedy para ZvZ VeryHard. Esta es la misma causa raíz documentada en la sesión anterior — sin cambios desde entonces.

---

## 📋 Hipótesis de causas raíz

| Problema | Causa probable |
|---------|----------------|
| Ataques prematuros con Lings en ZvT/ZvP | `min_lings` incondicional + rush threshold=10 → army value ≥ 10 demasiado rápido |
| Cycling army ZvP J2/J5 | Mismo; ejército demasiado pequeño para cerrar, pero suficiente para el threshold |
| Colapso económico ZvT long games | Swarm mode detiene drones + ataques prematuros destruyen bases |
| Derrotas ZvZ por rush | Opener greedy (pool 18, hatch 16) — sin cambios pendientes |

---

## 🔲 Prioridades para siguiente iteración

### Crítico — regresión a resolver antes de continuar

1. **Restaurar prioridad de Mutas en ZvT/ZvP**
   - En mid/late con Spire lista, Mutas deben producirse ANTES de los min_lings (o al menos antes de que la army value llegue al threshold de ataque).
   - Opción A: devolver Mutas a Prioridad 0 para non-ZvZ (como antes), manteniendo min_lings después.
   - Opción B: aumentar el threshold de ataque para Lings (solo atacar con value≥30+ si el ejército son puros Lings, no si hay Mutas).

2. **Revisar swarm mode**
   - El corte en supply=170 es agresivo. En juegos donde el ejército muere y el bot reconstruye, el ciclo boom-bust colapsa la economía.
   - Alternativa: solo activar swarm mode cuando las bases están estables (base_count ≥ 3 Y supply ≥ 170).

### Alta prioridad

3. **Opener ZvZ defensivo** — pool más temprano para resistir rushes (documentado desde sesión anterior)

4. **Placement Roach Warren** — aún destruido antes de producir en derrotas ZvZ (documentado desde sesión anterior)

---

## 📊 Winrates acumulados

| Sesión | ZvZ | ZvT | ZvP |
|--------|-----|-----|-----|
| v0.3-strategy (sesión 1) | 0W/5L | — | — |
| zvz-roach-ravager (sesión 2, 2026-04-14) | 2W/3L | 5W/0L | desconocido |
| macro-and-composition (sesión 3, 2026-04-15) | 2W/3L | 2W/3L | 3W/2L |

---

## Sesión 2026-04-14 — Batch observación inicial (15 juegos)

Config: `DIFFICULTY=VeryHard`, `REALTIME=False`  
Rama: `improvements/zvz-roach-ravager`

### ZvZ — 5 juegos: **2W / 3L**

| # | Resultado | Duración aprox | Notas |
|---|-----------|---------------|-------|
| 1 | **Victoria** | ~08:00 | Actividad de ataque confirmada |
| 2 | **Victoria** | ~08:00 | Actividad de ataque confirmada |
| 3 | **Derrota** | ~05:00 | Supply blocks ~04:00; no alcanzó umbral de ataque |
| 4 | **Derrota** | ~04:30 | Supply blocks ~04:13; ejército destruido defensivamente |
| 5 | **Derrota** | ~05:00 | Supply blocks continuos; sin producción de Roaches |

**Record ZvZ (batch): 2W / 3L**

### ZvT — 5 juegos: **5W / 0L (probable)**

| # | Resultado | Duración aprox | Notas |
|---|-----------|---------------|-------|
| 1 | **Victoria** (probable) | ~10:00+ | Lair→Hive→Spire completado; ataques 16-55 |
| 2 | **Victoria** (probable) | ~10:00+ | 4 queens; 4 expansiones; ataques sostenidos |
| 3 | **Victoria** (probable) | ~10:00+ | Tech chain completo en todos |
| 4 | **Victoria** (probable) | ~10:00+ | Expansiones ejecutando normalmente |
| 5 | **Victoria** (probable) | ~10:00+ | Attack values máximos 55 |

**Record ZvT (batch): 5W / 0L (probable)**

### ZvP — 5 juegos: **resultado desconocido** (logs cortados antes del final)

| # | Resultado | Duración aprox | Notas |
|---|-----------|---------------|-------|
| 1 | Desconocido* | ~08:00+ | Lair→Hive→Spire; ataques 28-48; 4 expansiones |
| 2 | Desconocido* | ~08:00+ | 4 queens; ataque max value=48; 4 expansiones |
| 3 | Desconocido* | ~08:00+ | Supply blocks 04:08, 07:36; Evo Chamber reconstruida |
| 4 | Desconocido* | ~08:30+ | Ataque max value=64; Lair destruido y reconstruido |
| 5 | Desconocido* | ~08:00+ | Hive ~05:15; ataques 36-42; Evo Chamber reconstruida |

*Los logs de ZvP fueron capturados con `head -120` — los archivos se cortan antes de que el juego termine.

**Record ZvP: desconocido (5 juegos con tech chain completo y actividad de ataque)**

---

## ✅ Lo que funciona bien — confirmado en sesión 2026-04-14

### Opener timing consistente (todas las razas)
- **13 OL** → ~35s | **16 Hatch** → ~65s | **18 Pool** → ~90s | **20 Queens + Lings** → ~145s

### Detección de raza pasiva
- ZvZ: [02:26] | ZvT: [02:26-02:27] | ZvP: [02:26-04:43]

### Fix del Lair en main base
- Confirmado en todos los juegos: `Morphing Hatchery -> Lair (main base)`

### Tech chain ZvT / ZvP — muy robusto
- Lair: ~04:00-04:35 | Spire: ~05:00-05:30 | Hive: ~05:10-06:10 | 4 queens: siempre

---

## ⚠️ Problemas confirmados — sesión 2026-04-14

### Supply blocks frecuentes
- Severidad: ALTA — presentes en todas las razas, fatales en ZvZ
- `OVERLORD_BUFFER=10` insuficiente. Sugerencia: subir a 14-16

### Roach Warren destruido — ZvZ
- Severidad: ALTA — en ninguno de los 5 juegos ZvZ hay producción de Roaches
- El Warren se destruye antes de completarse

### Expansión bloqueada — ZvZ bajo presión
- Drone de expansión muerto + `already_pending` stuck → bot sin expandir 3+ minutos

### Evolution Chambers reconstruidas
- ZvP games 3 y 5: construidas en posición vulnerable, destruidas, reconstruidas

---

## 🔲 Prioridades de la sesión 2026-04-14 (referencia histórica)

1. Subir `OVERLORD_BUFFER` a 14-16 ← **pendiente aún**
2. Detectar expansión fallida — resetear si `already_pending(HATCHERY)` > 90s ← **pendiente**
3. Placement defensivo Roach Warren ← **pendiente**
4. Log explícito para producción de Roaches ← **pendiente**
5. Placement para Evo Chambers ← **pendiente**
6. Snooze de decisión repetida en dispatcher ← **pendiente**

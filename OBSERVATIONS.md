# Observaciones de comportamiento — CyberSwarm

Config: `DIFFICULTY=VeryHard`, `REALTIME=False`  
Rama: `improvements/zvz-roach-ravager`  
Sesión: 2026-04-14

---

## Resumen de partidas — Batch completo (15 juegos)

### ZvZ — 5 juegos (config: `OPPONENT_RACE=Zerg`)

| # | Resultado | Duración aprox | Notas |
|---|-----------|---------------|-------|
| 1 | **Victoria** | ~08:00 | Actividad de ataque confirmada |
| 2 | **Victoria** | ~08:00 | Actividad de ataque confirmada |
| 3 | **Derrota** | ~05:00 | Supply blocks ~04:00; no alcanzó umbral de ataque |
| 4 | **Derrota** | ~04:30 | Supply blocks ~04:13; ejército destruido defensivamente |
| 5 | **Derrota** | ~05:00 | Supply blocks continuos; sin producción de Roaches |

**Record ZvZ (batch): 2W / 3L**

### ZvT — 5 juegos (config: `OPPONENT_RACE=Terran`)

| # | Resultado | Duración aprox | Notas |
|---|-----------|---------------|-------|
| 1 | **Victoria** (probable) | ~10:00+ | Lair→Hive→Spire completado; ataques 16-55 |
| 2 | **Victoria** (probable) | ~10:00+ | 4 queens; 4 expansiones; ataques sostenidos |
| 3 | **Victoria** (probable) | ~10:00+ | Tech chain completo en todos |
| 4 | **Victoria** (probable) | ~10:00+ | Expansiones ejecutando normalmente |
| 5 | **Victoria** (probable) | ~10:00+ | Attack values máximos 55 |

**Record ZvT (batch): 5W / 0L (probable)**

### ZvP — 5 juegos (config: `OPPONENT_RACE=Protoss`)

| # | Resultado | Duración aprox | Notas |
|---|-----------|---------------|-------|
| 1 | Desconocido* | ~08:00+ | Lair→Hive→Spire; ataques 28-48; 4 expansiones |
| 2 | Desconocido* | ~08:00+ | 4 queens; ataque max value=48; 4 expansiones |
| 3 | Desconocido* | ~08:00+ | Supply blocks 04:08, 07:36; Evo Chamber reconstruida |
| 4 | Desconocido* | ~08:30+ | Ataque max value=64; Lair destruido y reconstruido; enemy_rushing a 454s |
| 5 | Desconocido* | ~08:00+ | Hive ~05:15; ataques 36-42; Evo Chamber reconstruida |

*Los logs de ZvP fueron capturados con `head -120` — los archivos se cortan antes de que el juego termine; V/D no registrado.

**Record ZvP: desconocido (5 juegos con tech chain completo y actividad de ataque)**

---

## Resumen global acumulado

| Raza | W | L | % |
|------|---|---|---|
| ZvZ | 2 | 3 | 40% |
| ZvT | 5 | 0 | 100% (prob.) |
| ZvP | ? | ? | — |
| **Total** | **7+** | **3** | — |

*(Incluye los 4 juegos vs Random de la primera sesión: 2W/2L)*

---

## ✅ Lo que funciona bien — confirmado en 15 juegos

### Opener timing consistente (todas las razas)
Las 15 partidas ejecutaron casi idéntico:
- **13 OL** → ~35s
- **16 Hatch** (natural) → ~65s
- **18 Pool** → ~90-91s
- **18 OL** → ~118-125s
- **20 Queens + Zerglings** → ~138-145s

### Detección de raza pasiva
Funciona perfectamente en todos los juegos. Tiempos de detección:
```
ZvZ: [02:26] Enemy race identified: Zerg (passive scan)
ZvT: [02:26-02:27] Enemy race identified: Terran (passive scan)
ZvP: [02:26-02:43] Enemy race identified: Protoss (passive scan)
```
En ZvP game 5, la raza se detectó a 04:43 (más tarde — Protoss no construyó nada visible hasta ese punto).

### Routing de Overlords
OL1 sale hacia la natural propia inmediatamente. OL2 cubre la tercera. Ambos se redirigen correctamente con safe offset al llegar.

### Fix del Lair en main base
Confirmado en todos los juegos. Siempre: `Morphing Hatchery -> Lair (main base)`.

### Señal enemy_rushing
Se activó en ZvP game 4 (`Enemy natural empty at 454s`) indicando all-in Protoss de 1 base. La lógica downstream puede leer este flag.

### Tech chain ZvT / ZvP — muy robusto
En todos los ZvT y ZvP:
- Lair: ~04:00-04:35
- Evo Chambers: ~05:00-05:30
- Infestation Pit: junto con Evo Chambers
- Spire: ~05:00-05:30
- Hive: ~05:10-06:10
- 4 queens: en todos los juegos

### 4 queens garantizadas
Confirmado en todos los juegos ZvT y ZvP. Siempre se alcanza el mínimo de 4 queens independientemente del número de bases.

### Expansiones ejecutando normalmente — ZvT y ZvP
En todos los ZvT y ZvP, el bot expande normalmente a 3 y 4 bases:
```
[03:30-04:00] Expanding to ... | base_count=2->3
[05:30-06:30] Expanding to ... | base_count=3->4
```
El bug de expansión bloqueada **no se reprodujo** en ZvT ni ZvP — solo en ZvZ bajo presión.

### Ataques sostenidos — ZvT y ZvP
ZvT: attack values 16-55, múltiples oleadas.
ZvP: attack values 16-64, múltiples oleadas, targets cambian correctamente al destruirse estructuras enemigas.

---

## ⚠️ Problemas confirmados

### 1. Supply blocks frecuentes — todas las razas
**Severidad: ALTA**

Presentes en todas las razas, pero más destructivos en ZvZ:

```
ZvZ — game 3: [04:00] supply block imminent... (hasta derrota)
ZvZ — game 4: [04:13] supply block imminent... (hasta derrota)
ZvP — game 1: [04:08-04:38] supply block imminent...
ZvP — game 3: [04:08, 04:31-04:36, 07:36] supply block imminent...
ZvP — game 4: [04:05-04:32, 05:21-05:41, 07:18-07:26] supply block imminent...
ZvP — game 5: [03:43-05:15] supply block imminent...
```

Los supply blocks **no eliminan al bot** en ZvT/ZvP porque la IA de esas razas no aplica suficiente presión early. En ZvZ son fatales: el enemigo ataca durante el bloqueo.

`OVERLORD_BUFFER=10` claramente insuficiente. Sugerencia: **subir a 14-16**.

---

### 2. Expansión bloqueada indefinidamente — solo ZvZ bajo presión
**Severidad: ALTA (ZvZ)**

En ZvZ games 3-5 el bot no expande. El patrón:
```
[04:30+] expand p=2 — heavily banked minerals, expand now (cada 5s)
```
Sin que `Expanding to...` aparezca nunca. Causa probable: drone de expansión destruido + `already_pending(HATCHERY)` queda marcado.

En ZvT y ZvP el bot expande normalmente — confirma que la causa es la presión early ZvZ que elimina el drone de expansión.

---

### 3. Roach Warren destruido antes de producir — ZvZ
**Severidad: ALTA (ZvZ)**

En ninguno de los 5 juegos ZvZ hay producción de Roaches o Ravagers. El Roach Warren es destruido antes de completarse o inmediatamente después. El ejército es exclusivamente Zerglings y Banelings:
```
Attack — value=20/20 | units=20   (value=1/unidad → solo Zerglings)
Attack — value=22/20 | units=2
```
En 5 juegos ZvZ, **cero Roaches producidos**. El Warren necesita placement defensivo (detrás de Spine Crawlers o dentro del mineral line).

---

### 4. Evolution Chambers reconstruidas múltiples veces
**Severidad: MEDIA**

Observado en ZvZ (batch anterior) y ZvP games 3 y 5:
```
ZvP game 3: Building Evolution Chamber (2/2) → aparece DESPUÉS de Hive morph (primera destruida)
ZvP game 5: Building Evolution Chamber (2/2) → ídem
```
Las Evo Chambers están en posición vulnerable. El cooldown de 30s no es protección suficiente — si muere, el bot la reconstruye en el mismo lugar vulnerable.

---

### 5. Lair destruido durante transición — ZvP game 4
**Severidad: MEDIA (ZvP)**

```
[04:19] Morphing Hatchery -> Lair (main base)
...
[05:34] Morphing Hatchery -> Lair (main base)  ← segunda vez
```
El primer Lair fue destruido antes de completarse. El bot lo reintentó correctamente, pero esto indica que Protoss 1-base all-in puede eliminar estructuras de tech en el main.

El bot lo recuperó: Hive se completó eventualmente y continuó el juego.

---

### 6. Árbol de decisiones spam en situaciones bloqueadas
**Severidad: BAJA (cosmética)**

El dispatcher repite la misma señal cada 5s cuando está bloqueado:
```
[04:08] expand p=2 — heavily banked minerals, expand now
[04:13] expand p=2 — heavily banked minerals, expand now
[04:18] expand p=2 — heavily banked minerals, expand now
...
```
No es bug funcional pero dificulta leer los logs. Un snooze de decisión tras N ciclos idénticos mejoraría legibilidad.

---

### 7. ZvZ sin transición tech funcional
**Severidad: ALTA (ZvZ)**

El subsistema ZvZ activa Baneling Nest + Roach Warren pero:
- Roach Warren es destruido antes de producir
- No hay log de Lair en ZvZ games perdidos (destruido antes de completarse o nunca iniciado por supply blocks)
- El ejército se basa exclusivamente en Zerglings

Mientras que ZvT y ZvP tienen Lair→Hive→Spire en todos los juegos, ZvZ queda atascado en early game por presión + supply blocks.

---

## 📊 Comparativa por matchup

| Métrica | ZvZ | ZvT | ZvP |
|---------|-----|-----|-----|
| Winrate | 40% | ~100% | ? |
| Tech chain completo | No (bloqueado) | Siempre | Siempre |
| Lair en main | Sí (cuando llega) | Sí | Sí |
| 4 queens | Parcial | Siempre | Siempre |
| Roaches/Ravagers | **Nunca** | N/A | N/A |
| Supply blocks fatales | Sí | No | No |
| Expansiones ejecutando | Bloqueadas bajo presión | Normal | Normal |
| Ataque max value | ~22 | ~55 | ~64 |

---

## 📋 Hipótesis de causas raíz actualizadas

| Problema | Causa probable | Matchup |
|---------|---------------|---------|
| Supply blocks prolongados | `OVERLORD_BUFFER=10` insuficiente en producción agresiva | Todas |
| Expansión nunca ejecuta | Drone de expansión muerto; `already_pending` stuck; presión ZvZ | ZvZ |
| Roach Warren destruido | Placement en zona de tráfico; sin escolta; línea de frente está en el main | ZvZ |
| Sin producción de Roaches | Warren destruido antes o inmediatamente después | ZvZ |
| Evo Chambers reconstruidas | Posición vulnerable; se reconstruyen en el mismo lugar | ZvZ, ZvP |
| Lair destruido en ZvP | All-in 1-base Protoss alcanza el main; se recupera si tiene tiempo | ZvP |
| ZvZ vs ZvT/ZvP: gap de rendimiento | ZvZ tiene presión early más agresiva que destruye infraestructura tech | ZvZ |

---

## 🔲 Prioridades para siguiente iteración

### Alta prioridad

1. **Subir `OVERLORD_BUFFER` a 14-16**
   - Eliminar supply blocks prolongados en early/mid game
   - Impacto directo en ZvZ (supply blocks son fatales ahí)

2. **Detectar expansión fallida en ZvZ**
   - Si `already_pending(HATCHERY)` lleva más de 90s sin resultado, resetear cooldown y reintentar con otro drone
   - Actualmente el bot puede quedarse 3+ minutos sin expandir

3. **Placement defensivo para Roach Warren**
   - Construir dentro del mineral line o detrás de Spine Crawlers
   - Sin Roaches, el bot pierde ZvZ por falta de DPS

4. **Confirmar producción de Roaches con log explícito**
   - Agregar `INFO` cuando se produce Roach/Ravager para validar el fix

### Media prioridad

5. **Placement para Evo Chambers**
   - Construirlas detrás de la línea de Spine Crawlers / dentro del mineral line
   - Reducir reconstrucciones costosas

6. **Snooze de decisión repetida en dispatcher**
   - Cuando la misma señal se repite N veces consecutivas, registrar solo la primera y última
   - Mejora legibilidad de logs

### Baja prioridad

7. **Capturar Victory/Defeat en logs**
   - El resultado del juego no aparece actualmente en el log filtrado
   - Agregar al filtro de grep para tener record completo

---

## Notas de captura de logs

Los logs ZvP fueron capturados con `| head -120` en el filtro, lo que corta los logs antes del final del juego. Para la siguiente sesión de observación, aumentar o eliminar el límite para capturar el resultado completo (Victory/Defeat).

Los logs ZvZ y ZvT de la sesión extendida (5 juegos cada uno) no fueron guardados en archivo — se procesaron en contexto durante la sesión anterior. Los datos de esa sesión están reflejados en este documento basados en el análisis en tiempo real.

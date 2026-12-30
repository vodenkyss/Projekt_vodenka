
# Dokumentace: Plánovač služeb lékařů

- **Název projektu:** Plánovač služeb lékařů (paralelní verze)
- **Typ projektu:** Školní projekt (předmět PV)
- **Autor:** Martin Vodenka (třída C4c)
- **Kontakt:** *vodenka2@spsejecna.cz*
- **Škola:** Střední průmyslová škola elektrotechnická Ječná (SPŠE Ječná)
- **Datum vypracování:** 30. 12. 2026
- **Verze:** 1.0



## 1. Specifikace požadavků

Cílem aplikace je univerzální nástroj pro generování a vyhledávání přípustných rozpisů 12hodinových služeb (denní `D`, noční `N`) lékařů v nemocnici s využitím skutečného fyzického paralelismu.

### Funkční požadavky
- Načítání libovolného scénáře (lékaři, kvalifikace, omezení, vztahy, požadavky na směny) z JSON souboru bez zásahu do zdrojového kódu.
- Konfigurace počtu worker procesů, hloubky dělení stromu a režimu hledání:
  - `ALL` – nalezení všech přípustných rozpisů,
  - `LIMIT N` – nalezení nejvýše `N` různých řešení,
  - `TIMEOUT X` – ukončení hledání po uplynutí `X` sekund.
- Interaktivní ovládání za běhu z konzole: spuštění, zobrazení stavu workerů, pauza, obnovení (`RESUME`), restart, náhled rozpisu a okamžité ukončení.
- Automatický export nalezených rozpisů do čitelného HTML pro lékaře, seřazeného podle měkkých preferencí.
- Průběžné logování činnosti procesů do souboru `.jsonl` odolné vůči náhlému pádu systému.

### UML Use Case diagram

```mermaid
flowchart LR
    U[Uživatel / Dispečer]
    subgraph Aplikace [Plánovač služeb lékařů]
        UC1((Konfigurovat běh a scénář))
        UC2((Spustit / Restartovat výpočet))
        UC3((Zobrazit stav workerů))
        UC4((Pozastavit / Obnovit))
        UC5((Ukončit aplikaci))
        UC6((Exportovat a zobrazit rozpis))
    end
    U --> UC1
    U --> UC2
    U --> UC3
    U --> UC4
    U --> UC5
    U --> UC6
    
```
## 2. Architektura aplikace

Aplikace využívá architekturu **Master–Worker** s oddělenou prezentační/řídicí vrstvou (`main.py`), výpočetním jádrem (`solver.py`) a exportérem (`exporter.py`).

- **Návrhové vzory a principy:**
  - *Producer–Consumer:* hlavní proces generuje unikátní startovní prefixy do fronty `task_q`, workery je konzumují bez duplicitní práce.
  - *Backtracking (DFS) s prořezáváním:* neplatné větve jsou okamžitě zahazovány (včetně rychlé kontroly `min_shifts` a `preflight_check`).
  - *Oddělený logger proces:* zápis na disk probíhá v samostatném procesu přes `log_q`, aby nebrzdil výpočetní workery.

### Schéma komponent a komunikace

```mermaid
flowchart TB
    subgraph MainProc [Hlavní proces - src/main.py]
        CLI[Konzolové menu]
        MON[Monitor vlákno]
        PRE[preflight_check + generate_prefixes]
    end
    TQ[(task_q: Queue)]
    RQ[(result_q: Queue)]
    LQ[(log_q: Queue)]
    SYNC[Synchronizace: pause_ev, stop_ev, found_val + found_lock, nodes_arr, worker_state_arr]

    W0[Worker proces 0]
    W1[Worker proces N]
    LOG[Logger proces]
    HTML[output/rozpis.html]
    JSONL[logs/run_*.jsonl]

    CLI --> PRE
    PRE --> TQ
    TQ --> W0
    TQ --> W1
    W0 --> RQ
    W1 --> RQ
    RQ --> MON
    MON --> HTML
    W0 -.-> SYNC
    W1 -.-> SYNC
    CLI -.-> SYNC
    W0 --> LQ
    W1 --> LQ
    CLI --> LQ
    LQ --> LOG
    LOG --> JSONL
```

### Popis synchronizačních primitiv

- `multiprocessing.Event` (`pause_ev`): při vymazání (`clear()`) uspí workery přes `pause_ev.wait()` bez zátěže CPU; při nastavení (`set()`) pokračují.
- `multiprocessing.Event` (`stop_ev`): signál pro bezpečné ukončení všech workerů při `LIMIT N`, `TIMEOUT X`, restartu nebo ukončení aplikace.
- `multiprocessing.Value` (`found_val`) + `multiprocessing.Lock` (`found_lock`): atomické navyšování počtu nalezených řešení (zabraňuje race condition, kdy by dva workery v režimu `LIMIT 1` zapsaly řešení dvakrát).
- `multiprocessing.Array` (`nodes_arr`, `worker_state_arr`): sdílená pole pro bezlockové vyčítání počtu prozkoumaných uzlů a stavu workerů (`0` nečinný/hotovo, `1` pracuje, `2` pauza).
- `multiprocessing.Queue` (`task_q`, `result_q`, `log_q`): bezpečná meziprocesová komunikace (IPC).

---

## 3. Popis běhu aplikace (UML Sequence diagram)

```mermaid
sequenceDiagram
    actor U as Uživatel
    participant M as main.py (Hlavní proces)
    participant W as worker_loop (Procesy)
    participant L as logger_loop

    U->>M: příkaz "1" (Start)
    M->>M: preflight_check()
    M->>L: start logger procesu
    M->>M: generate_prefixes(split_depth)
    M->>W: start N procesů (čtou z task_q)
    loop Hledání řešení
        W->>L: log_event(solution_found / task_start)
        W-->>M: result_q.put(řešení)
    end
    U->>M: příkaz "p" (Pauza)
    M->>W: pause_ev.clear()
    U->>M: příkaz "c" (Resume)
    M->>W: pause_ev.set()
    M->>M: všichni workery skončili -> export_html()
```

---

## 4. Rozhraní, protokoly a závislosti

- **Programovací jazyk:** Python 3 (testováno na macOS a kompatibilní s Windows přes `freeze_support()`).
- **Externí knihovny / balíčky třetích stran:** **žádné**. Používají se výhradně moduly standardní knihovny Pythonu (`itertools`, `json`, `os`, `html`, `threading`, `time`, `unittest`, `multiprocessing`).
- **Síťová komunikace a databáze:** aplikace nevyužívá síť ani databázi. Veškerá data jsou uložena lokálně v souborech JSON / JSONL / HTML.

---

## 5. Právní a licenční aspekty

- Veškerý zdrojový kód, testy a dokumentace jsou vlastním dílem autora (**Martin Vodenka**), vytvořeným jako školní projekt na SPŠE Ječná.
- Projekt nepoužívá žádný převzatý zdrojový kód třetích stran ani externí placené služby.
- Kód je poskytován pro studijní a výukové účely.

---

## 6. Konfigurace

### Konfigurace běhu (`data/config.json`)

| Klíč | Typ | Význam / přípustné hodnoty |
|---|---|---|
| `scenario_file` | string | Cesta ke vstupnímu JSON scénáři (např. `data/vo1.json`) |
| `workers` | int | Počet paralelních worker procesů (minimálně `1`) |
| `mode` | string | Režim hledání: `ALL`, `LIMIT`, `TIMEOUT` |
| `limit` | int | Maximální počet řešení pro režim `LIMIT` |
| `timeout_sec` | number | Časový limit v sekundách pro režim `TIMEOUT` |
| `split_depth` | int | Hloubka stromu, na které hlavní proces rozdělí práci do fronty prefixů |

### Datový formát vstupního scénáře (`data/*.json`)

- **Povinné položky:** `name`, `days` (seznam dnů), `doctors` (seznam objektů s `id`), `shifts` (objekty `weekday` a `weekend`, uvnitř `D` a `N` s `count`).
- **Volitelné položky u lékaře:** `quals`, `unavailable_days`, `only_shift` (`"D"`/`"N"`/`null`), `min_shifts`, `max_shifts`, `max_consecutive_days`, `no_night_to_day`, `no_consecutive_nights`, `prefer_shift`.
- **Volitelné globální položky:** `weekend_days`, `max_shifts_per_day` (výchozí `1`), `rules` (`must_pair_with`, `cannot_pair`, `weekend_only_pair`).

### Formáty výstupů a logů

- **HTML export (`output/rozpis.html`):** přehledná tabulka až 10 nejlepších rozpisů seřazených podle skóre preferencí lékařů.
- **Log běhu (`logs/run_YYYYMMDD_HHMMSS.jsonl`):** jeden JSON objekt na řádek (`ts`, `pid`, `worker`, `event` + doplňková data), po každém řádku se volá `flush()` kvůli odolnosti při pádu OS.

---

## 7. Instalace, spuštění a ovládání

Podrobný návod ke spuštění bez IDE na Windows i macOS/Linux a tabulka všech klávesových příkazů jsou uvedeny v souboru [`../README.md`](../README.md).

---

## 8. Chybové stavy a jejich řešení

| Situace / Hláška | Příčina | Řešení |
|---|---|---|
| `[PREFLIGHT] Rozpis zjevně nelze sestavit` | Nedostatek lékařů pro směnu, nedostatečná denní kapacita nebo chybějící kvalifikace (např. scénář R5X) | Upravit vstupní scénář (doplnit lékaře, snížit `count` nebo změnit omezení) |
| `[VÝSLEDEK] Žádný přípustný rozpis neexistuje` | Pravidla si protiřečí i po průchodu preflight kontrolou (prázdný strom prefixů) | Zkontrolovat pravidla `cannot_pair`, `must_pair_with` nebo `min_shifts` |
| `Nelze pozastavit / obnovit` | Uživatel zadal `p` když nic neběží, nebo `c` když není pauza | Použít `[s]` pro ověření aktuálního stavu |
| Nespustitelný soubor / `FileNotFoundError` | Aplikace spuštěna ze špatné složky | Spouštět z kořenové složky projektu nebo přes `bin/run.bat` / `run.sh` |

---

## 9. Ověření, testování a validace

Testování probíhá pomocí standardního modulu `unittest` v souboru `test/test_solver.py`.

| Test | Co ověřuje | Výsledek |
|---|---|---|
| `test_vo1_completeness` | Úplnost a správnost scénáře VO1 (očekává přesně 4 platné rozpisy: 2 možnosti v Po × 2 možnosti v Út) | OK |
| `test_r5x_preflight_detects_shortage` | Že `preflight_check` okamžitě odhalí nedostatek kapacity v pátek u scénáře R5X | OK |
| `test_vu3_has_valid_prefix` | Že scénář VU3 projde preflight kontrolou a má platné startovní prefixy | OK |

*(Během testování byla odhalena a opravena chyba v `preflight_check`, kdy kontrola probíhala jen pro jednotlivé směny, nikoli pro součet směn za celý den při `max_shifts_per_day = 1`.)*

---

## 10. Přehled verzí a známá omezení

### Přehled verzí

- **v1.0 (30. 12. 2026):** základní paralelní solver, preflight kontrola (včetně denní kapacity), konzolové ovládání, HTML export, `.jsonl` logování s `flush()`, scénáře VO1/VT2/VU3/R5X, `unittest` testy a dokumentace.

### Známá omezení

1. **Pravidla měnící se v čase (scénář O4V):** aktuální verze JSON formátu nepodporuje pravidla platná jen pro vybrané týdny (např. „první dva týdny jen den, pak i noc“, „min. 1 denní služba každý týden“ nebo „výjimka pro poslední pondělí v měsíci“).
2. **Paměťová náročnost při ukládání všech řešení:** v režimu `ALL` se všechna nalezená řešení ukládají do paměti (`self.solutions`) kvůli následnému řazení pro HTML export. Při miliardách řešení by bylo nutné použít režim `LIMIT N`, `TIMEOUT X` nebo průběžný zápis na disk.
3. **Checkpoint/Resume po restartu OS:** logovací soubor `.jsonl` přežije pád OS, ale stav fronty `task_q` se zatím automaticky neukládá pro navázání přesně v místě přerušení.
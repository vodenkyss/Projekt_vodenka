# Plánovač služeb lékařů (paralelní verze)

Školní projekt pro předmět PV (SPŠE Ječná) – konzolová aplikace v Pythonu 3, která pomocí skutečného fyzického paralelismu (`multiprocessing`) hledá přípustné rozpisy 12hodinových denních a nočních služeb lékařů.

- **Autor:** Martin Vodenka (třída C4c)
- **Škola:** SPŠE Ječná
- **Kompletní dokumentace:** [`doc/dokumentace.md`](doc/dokumentace.md)

## Struktura projektu

- `src/main.py` – konzolové rozhraní, řízení výpočtu, hlídání `TIMEOUT`
- `src/solver.py` – preflight kontrola, bezduplicitní dělení práce, `multiprocessing` workery a crash-safe logování
- `src/exporter.py` – formátování výstupu pro konzoli a export do HTML (`output/rozpis.html`)
- `data/config.json` – konfigurace běhu (počet procesů, režim, cesta ke scénáři)
- `data/*.json` – vstupní scénáře (`vo1.json`, `vt2.json`, `vu3.json`, `r5x.json`)
- `test/test_solver.py` – automatické testy (`unittest`)
- `bin/` – spouštěcí skripty bez IDE (`run.bat`, `run.sh`)
- `logs/` – záznamy průběhu běhu (`.jsonl`, generuje se automaticky)
- `output/` – vygenerované HTML rozpisy (generuje se automaticky)

## Požadavky a instalace

Aplikace využívá **pouze standardní knihovnu Pythonu 3** (nevyžaduje instalaci žádných balíčků třetích stran přes `pip`).

## Spuštění bez IDE

**Windows (školní PC):**
Spusť `bin\run.bat`, nebo v Příkazovém řádku ze složky projektu:
```bat
python src\main.py
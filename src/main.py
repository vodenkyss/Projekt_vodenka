# Autor: Martin Vodenka
# Školní projekt - Konzolové rozhraní pro plánování služeb (SPŠE Ječná)

import json
import os
import threading
import time
from multiprocessing import Process, freeze_support

from src.exporter import export_html, format_console
from src.solver import (
    create_run_context,
    generate_prefixes,
    log_event,
    logger_loop,
    preflight_check,
    worker_loop,
)

STATE_NAMES = {0: "nečinný/hotovo", 1: "pracuje", 2: "pauza"}


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


class SchedulerApp:
    def __init__(self, config_path="data/config.json"):
        self.config_path = config_path
        self.ctx = None
        self.workers = []
        self.logger_proc = None
        self.monitor_thread = None
        self.solutions = []
        self.data = None
        self.config = None
        self.start_time = None
        self.running = False
        self.paused = False
        self.log_path = None
        self.sol_lock = threading.Lock()

    def _drain_results(self):
        while not self.ctx["result_q"].empty():
            try:
                sol = self.ctx["result_q"].get_nowait()
                with self.sol_lock:
                    self.solutions.append(sol)
            except Exception:
                break

    def _monitor(self):
        mode = self.config.get("mode", "ALL").upper()
        timeout_sec = float(self.config.get("timeout_sec", 30))

        while self.running:
            self._drain_results()

            if mode == "TIMEOUT" and (time.time() - self.start_time) >= timeout_sec:
                log_event(self.ctx["log_q"], "main", "timeout_reached", seconds=timeout_sec)
                print(f"\n[TIMEOUT] Vypršel limit {timeout_sec} s, ukončuji výpočet...")
                self.ctx["stop_ev"].set()
                self.ctx["pause_ev"].set()

            if all(not p.is_alive() for p in self.workers):
                self._drain_results()
                self.running = False
                self.paused = False
                elapsed = time.time() - self.start_time
                log_event(
                    self.ctx["log_q"],
                    "main",
                    "run_finished",
                    solutions=len(self.solutions),
                    elapsed_sec=round(elapsed, 3),
                )
                print(f"\n[HOTOVO] Nalezeno {len(self.solutions)} řešení za {elapsed:.2f} s.")
                if self.solutions:
                    out_file = export_html(self.data, self.ctx["slots"], self.solutions)
                    print(f"[EXPORT] Rozpis uložen do: {out_file}")
                break

            time.sleep(0.1)

    def start(self):
        if self.running:
            print("Výpočet už běží. Použij [s] stav, [p] pauza nebo [r] restart.")
            return

        self.config = load_json(self.config_path)
        self.data = load_json(self.config["scenario_file"])
        self.ctx = create_run_context(self.data, self.config)
        self.solutions = []

        # Preflight kontrola zjevných rozporů před spuštěním procesů
        errors = preflight_check(self.data, self.ctx["slots"])
        if errors:
            print("\n[PREFLIGHT] Rozpis zjevně nelze sestavit:")
            for err in errors:
                print(f"  - {err}")
            return

        os.makedirs("logs", exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        self.log_path = os.path.join("logs", f"run_{ts}.jsonl")

        self.logger_proc = Process(target=logger_loop, args=(self.ctx["log_q"], self.log_path))
        self.logger_proc.start()

        log_event(
            self.ctx["log_q"],
            "main",
            "run_start",
            scenario=self.config["scenario_file"],
            mode=self.config.get("mode", "ALL"),
            workers=self.ctx["workers"],
        )

        split_depth = int(self.config.get("split_depth", 2))
        prefixes = generate_prefixes(self.data, self.ctx["slots"], split_depth)
        if not prefixes:
            print("[VÝSLEDEK] Žádný přípustný rozpis neexistuje (prázdný strom po prořezání).")
            self.ctx["log_q"].put(None)
            self.logger_proc.join(timeout=2)
            return

        for p in prefixes:
            self.ctx["task_q"].put(p)

        mode = self.config.get("mode", "ALL").upper()
        limit = int(self.config.get("limit", 10))

        self.workers = []
        for wid in range(self.ctx["workers"]):
            proc = Process(
                target=worker_loop,
                args=(
                    wid,
                    self.data,
                    self.ctx["slots"],
                    self.ctx["task_q"],
                    self.ctx["result_q"],
                    self.ctx["log_q"],
                    self.ctx["pause_ev"],
                    self.ctx["stop_ev"],
                    self.ctx["found_val"],
                    self.ctx["found_lock"],
                    self.ctx["nodes_arr"],
                    self.ctx["worker_state_arr"],
                    mode,
                    limit,
                ),
            )
            proc.start()
            self.workers.append(proc)

        self.start_time = time.time()
        self.running = True
        self.paused = False
        self.monitor_thread = threading.Thread(target=self._monitor, daemon=True)
        self.monitor_thread.start()

        print(
            f"[START] Spuštěno {self.ctx['workers']} procesů, "
            f"{len(prefixes)} unikátních úkolů ve frontě. Log: {self.log_path}"
        )

    def stop_current(self, quiet=False):
        if not self.ctx:
            return
        self.ctx["stop_ev"].set()
        self.ctx["pause_ev"].set()
        for p in self.workers:
            p.join(timeout=1.5)
            if p.is_alive():
                p.terminate()
        self.running = False
        self.paused = False
        if self.logger_proc and self.logger_proc.is_alive():
            self.ctx["log_q"].put(None)
            self.logger_proc.join(timeout=2)
        if not quiet:
            print("[STOP] Výpočet zastaven.")

    def pause(self):
        if not self.running or self.paused:
            print("Nelze pozastavit (výpočet neběží nebo už je pozastaven).")
            return
        self.ctx["pause_ev"].clear()
        self.paused = True
        log_event(self.ctx["log_q"], "main", "pause_requested")
        print("[PAUZA] Workery pozastaveny.")

    def resume(self):
        if not self.running or not self.paused:
            print("Nelze obnovit (výpočet není pozastaven).")
            return
        self.ctx["pause_ev"].set()
        self.paused = False
        log_event(self.ctx["log_q"], "main", "resume_requested")
        print("[RESUME] Workery obnoveny.")

    def restart(self):
        print("[RESTART] Ukončuji aktuální výpočet a spouštím znovu...")
        self.stop_current(quiet=True)
        self.start()

    def status(self):
        if not self.ctx:
            print("Zatím nebyl spuštěn žádný výpočet.")
            return
        elapsed = (time.time() - self.start_time) if self.start_time else 0.0
        state_txt = "PAUZA" if self.paused else ("BĚŽÍ" if self.running else "UKONČENO")
        print(f"\n--- STAV: {state_txt} | Čas: {elapsed:.2f} s | Nalezeno: {len(self.solutions)} ---")
        total_nodes = 0
        for wid in range(self.ctx["workers"]):
            nodes = self.ctx["nodes_arr"][wid]
            total_nodes += nodes
            st = STATE_NAMES.get(self.ctx["worker_state_arr"][wid], "?")
            print(f"  Worker {wid}: {st:<15} | prozkoumáno uzlů: {nodes}")
        print(f"  Celkem uzlů: {total_nodes} | Log: {self.log_path}\n")

    def show_sample(self):
        with self.sol_lock:
            if not self.solutions:
                print("Zatím nejsou k dispozici žádná řešení.")
                return
            best = max(self.solutions, key=lambda s: s["score"])
        print("\n" + format_console(self.ctx["slots"], best, limit=14) + "\n")


def print_menu():
    print("Příkazy: [1] Start  [s] Stav  [p] Pauza  [c] Resume  [r] Restart  [v] Ukázat rozpis  [q] Konec")


def main():
    app = SchedulerApp()
    print("=== Plánovač služeb lékařů (paralelní verze) ===")
    print_menu()

    while True:
        cmd = input("> ").strip().lower()
        if cmd == "1":
            app.start()
        elif cmd == "s":
            app.status()
        elif cmd == "p":
            app.pause()
        elif cmd == "c":
            app.resume()
        elif cmd == "r":
            app.restart()
        elif cmd == "v":
            app.show_sample()
        elif cmd == "q":
            app.stop_current(quiet=True)
            print("Aplikace ukončena.")
            break
        else:
            print_menu()


if __name__ == "__main__":
    freeze_support()
    main()

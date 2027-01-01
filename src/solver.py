# Autor: Martin Vodenka
# Školní projekt - Plánování služeb lékařů (SPŠE Ječná)

import itertools
import json
import os
import time
from multiprocessing import Array, Event, Lock, Process, Queue, Value


def log_event(log_q, worker, event, **info):
    # Pošle událost do fronty pro logger proces
    log_q.put({
        "ts": round(time.time(), 3),
        "pid": os.getpid(),
        "worker": worker,
        "event": event,
        **info,
    })


def logger_loop(log_q, log_path):
    # Běží v samostatném procesu, aby se workery nepraly o zápis do jednoho souboru
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as f:
        while True:
            msg = log_q.get()
            if msg is None: # signál k ukončení loggeru
                break
            f.write(json.dumps(msg, ensure_ascii=False) + "\n")
            f.flush() # rovnou na disk, kdyby spadl OS


def build_slots(data):
    # Převede dny z JSONu na plochý seznam směn (Po D, Po N, Ut D...), ať se v DFS jen posouvá index
    slots = []
    weekends = set(data.get("weekend_days", []))
    for day_idx, day_name in enumerate(data["days"]):
        is_wknd = day_name in weekends
        cfg = data["shifts"]["weekend" if is_wknd else "weekday"]
        for sh_type in ("D", "N"):
            if sh_type in cfg and cfg[sh_type]["count"] > 0:
                slots.append({
                    "day_idx": day_idx,
                    "day": day_name,
                    "shift": sh_type,
                    "weekend": is_wknd,
                    "count": cfg[sh_type]["count"],
                    "req_quals": cfg[sh_type].get("required_quals", []),
                })
    return slots


def preflight_check(data, slots):
    # Rychlá kontrola ještě před spuštěním procesů - chytá zjevné blbosti jako v R5X
    errors = []
    docs = data["doctors"]
    for slot in slots:
        avail = [
            d for d in docs
            if slot["day"] not in d.get("unavailable_days", [])
            and d.get("only_shift") in (None, slot["shift"])
        ]
        if len(avail) < slot["count"]:
            errors.append(
                f"{slot['day']} {slot['shift']}: potřeba {slot['count']} lékařů, "
                f"k dispozici jen {len(avail)}."
            )
        for q in slot["req_quals"]:
            if not any(q in d.get("quals", []) for d in avail):
                errors.append(
                    f"{slot['day']} {slot['shift']}: chybí lékař s kvalifikací '{q}'."
                )
    # Kontrola celkové kapacity za celý den (důležité při max_shifts_per_day = 1)
    max_per_day = data.get("max_shifts_per_day", 1)
    by_day = {}
    for slot in slots:
        by_day.setdefault(slot["day"], []).append(slot)

    for day, day_slots in by_day.items():
        needed = sum(s["count"] for s in day_slots)
        avail_day = [
            d for d in docs
            if day not in d.get("unavailable_days", [])
        ]
        capacity = len(avail_day) * max_per_day
        if capacity < needed:
            errors.append(
                f"{day}: celkem potřeba {needed} lékařů-směn, "
                f"ale při limitu {max_per_day}/den je kapacita jen {capacity}."
            )
    return errors


def can_take_slot(doc, slot, assigned, max_per_day):
    # Kontroluje individuální omezení jednoho lékaře pro danou směnu
    did = doc["id"]
    if slot["day"] in doc.get("unavailable_days", []):
        return False
    if doc.get("only_shift") not in (None, slot["shift"]):
        return False

    total = 0
    day_count = 0
    worked_days = set()
    night_days = set()

    # Spočítá, co už má lékař v aktuální větvi rozpisu přiřazeno
    for s_idx, team in enumerate(assigned):
        if did in team:
            total += 1
            s = slot_cache_ref[s_idx]
            worked_days.add(s["day_idx"])
            if s["day_idx"] == slot["day_idx"]:
                day_count += 1
            if s["shift"] == "N":
                night_days.add(s["day_idx"])

    if day_count >= max_per_day:
        return False
    if doc.get("max_shifts") is not None and total >= doc["max_shifts"]:
        return False

    d_idx = slot["day_idx"]
    # Po noční nesmí další den na denní
    if slot["shift"] == "D" and doc.get("no_night_to_day") and (d_idx - 1) in night_days:
        return False
    # Zákaz dvou nočních po sobě
    if slot["shift"] == "N" and doc.get("no_consecutive_nights") and (d_idx - 1) in night_days:
        return False

    max_cons = doc.get("max_consecutive_days")
    # Kontrola max dnů v kuse bez volna
    if max_cons is not None and d_idx not in worked_days:
        streak = 1
        prev = d_idx - 1
        while prev in worked_days:
            streak += 1
            prev -= 1
        if streak > max_cons:
            return False

    return True


def valid_team(team, slot, docs_by_id, rules):
    # Kontroluje celou skupinu lékařů na jednu směnu (kvalifikace + vztahy mezi nimi)
    team_set = set(team)
    for q in slot["req_quals"]:
        if not any(q in docs_by_id[d].get("quals", []) for d in team):
            return False

    # Např. David může jen s Adamem nebo Gabrielou
    for d in team:
        req = rules.get("must_pair_with", {}).get(d)
        if req and not (team_set & set(req)):
            return False

    # Např. David může jen s Adamem nebo Gabrielou
    for a, b in rules.get("cannot_pair", []):
        if a in team_set and b in team_set:
            return False

    # Dvojice, co spolu můžou jen o víkendu
    if not slot["weekend"]:
        for a, b in rules.get("weekend_only_pair", []):
            if a in team_set and b in team_set:
                return False

    return True


def check_min_shifts(data, slots, assigned):
    # Prořezávání stromu: když už lékař ani teoreticky nestihne své min_shifts, větev zahodím
    idx = len(assigned)
    counts = {d["id"]: 0 for d in data["doctors"]}
    for team in assigned:
        for did in team:
            counts[did] += 1

    # Rychlý odhad zbývajících použitelných směn (max 1 za den, pokud max_shifts_per_day == 1)
    rem_days = len({s["day_idx"] for s in slots[idx:]})
    rem_slots = len(slots) - idx
    max_possible_extra = rem_days if data.get("max_shifts_per_day", 1) == 1 else rem_slots

    for d in data["doctors"]:
        min_s = d.get("min_shifts", 0)
        if counts[d["id"]] + max_possible_extra < min_s:
            return False
    return True


def score_schedule(data, slots, assigned):
    # Měkké preference (neblokují rozpis, jen řadí výsledky v HTML exportu)
    docs_by_id = {d["id"]: d for d in data["doctors"]}
    score = 0
    for s, team in zip(slots, assigned):
        for did in team:
            if docs_by_id[did].get("prefer_shift") == s["shift"]:
                score += 1
    return score


def slot_candidates(data, slots, assigned, slot):
    # Vrátí postupně (yield) všechny platné kombinace lékařů pro jednu směnu
    docs_by_id = {d["id"]: d for d in data["doctors"]}
    max_per_day = data.get("max_shifts_per_day", 1)
    rules = data.get("rules", {})
    avail = [d["id"] for d in data["doctors"] if can_take_slot(d, slot, assigned, max_per_day)]
    # combinations neřeší pořadí, takže nevznikají duplicitní dvojice [A, B] a [B, A]
    for team in itertools.combinations(avail, slot["count"]):
        if valid_team(team, slot, docs_by_id, rules):
            yield list(team)


def generate_prefixes(data, slots, split_depth):
    # V hlavním procesu rozbalí prvních pár směn, ať má každý worker unikátní práci bez duplicit
    global slot_cache_ref
    slot_cache_ref = slots
    prefixes = []
    target = min(split_depth, len(slots))

    def dfs(assigned):
        if not check_min_shifts(data, slots, assigned):
            return
        if len(assigned) == target:
            prefixes.append(assigned)
            return
        for team in slot_candidates(data, slots, assigned, slots[len(assigned)]):
            dfs(assigned + [team])

    dfs([])
    return prefixes


def worker_loop(
    worker_id,
    data,
    slots,
    task_q,
    result_q,
    log_q,
    pause_ev,
    stop_ev,
    found_val,
    found_lock,
    nodes_arr,
    worker_state_arr,
    mode,
    limit,
):
    # Na Windows se procesy spouští přes spawn, takže si každý nastaví svůj cache
    global slot_cache_ref
    slot_cache_ref = slots
    log_event(log_q, worker_id, "worker_start")

    def dfs(assigned):
        if stop_ev.is_set():
            return
        # Pauza: wait() uspí proces v OS, takže nežere CPU
        if not pause_ev.is_set():
            worker_state_arr[worker_id] = 2  # 2 = paused
            log_event(log_q, worker_id, "paused")
            pause_ev.wait()
            if stop_ev.is_set():
                return
            worker_state_arr[worker_id] = 1  # 1 = running
            log_event(log_q, worker_id, "resumed")

        # Každý worker píše jen na svůj index -> nepotřebuje lock
        nodes_arr[worker_id] += 1

        if not check_min_shifts(data, slots, assigned):
            return

        # Hotový rozpis
        if len(assigned) == len(slots):
            # Lock proti race condition, aby dva workery nepřekročily LIMIT N
            with found_lock:
                if mode == "LIMIT" and found_val.value >= limit:
                    stop_ev.set()
                    return
                found_val.value += 1
                sol_num = found_val.value
                if mode == "LIMIT" and sol_num >= limit:
                    stop_ev.set()
            score = score_schedule(data, slots, assigned)
            result_q.put({"num": sol_num, "score": score, "schedule": assigned})
            log_event(log_q, worker_id, "solution_found", sol_num=sol_num, score=score)
            return

        for team in slot_candidates(data, slots, assigned, slots[len(assigned)]):
            if stop_ev.is_set():
                return
            dfs(assigned + [team])

    # Bere unikátní prefixy z fronty, dokud není prázdná nebo nepřijde stop
    while not stop_ev.is_set():
        try:
            prefix = task_q.get_nowait()
        except Exception:
            break
        worker_state_arr[worker_id] = 1
        log_event(log_q, worker_id, "task_start", prefix_len=len(prefix))
        dfs(prefix)

    worker_state_arr[worker_id] = 0  # 0 = idle/done
    log_event(log_q, worker_id, "worker_done", nodes=nodes_arr[worker_id])


def create_run_context(data, config):
    # Na jednom místě vytvoří všechny sdílené fronty a synchronizační primitiva
    slots = build_slots(data)
    workers = max(1, int(config.get("workers", 4)))
    task_q = Queue()
    result_q = Queue()
    log_q = Queue()
    pause_ev = Event()
    pause_ev.set()  # nastaveno = běží, smazáno = pauza
    stop_ev = Event()
    found_val = Value("i", 0)
    found_lock = Lock()
    from multiprocessing import Array
    nodes_arr = Array("q", workers) # "q" = 64bit int (pro velké počty uzlů)
    worker_state_arr = Array("i", workers)
    return {
        "slots": slots,
        "workers": workers,
        "task_q": task_q,
        "result_q": result_q,
        "log_q": log_q,
        "pause_ev": pause_ev,
        "stop_ev": stop_ev,
        "found_val": found_val,
        "found_lock": found_lock,
        "nodes_arr": nodes_arr,
        "worker_state_arr": worker_state_arr,
    }
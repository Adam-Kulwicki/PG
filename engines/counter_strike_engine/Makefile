.DEFAULT_GOAL := help
.ONESHELL:
.SHELLFLAGS := -eu -c

# Ścieżki działają także przy uruchomieniu przez make -C.
ENGINE_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
ROOT_DIR := $(abspath $(ENGINE_DIR)/../..)
DATA_DIR ?= $(ENGINE_DIR)/data
ML_DIR ?= $(DATA_DIR)/ml
MODULE := engines.counter_strike_engine

HISTORY ?= $(DATA_DIR)/history_test.csv
BEST_PARAMS ?= $(DATA_DIR)/best_params.json
RUN ?= study_full
OUTPUT ?= $(ML_DIR)/$(RUN)
HISTORY_PATH := $(abspath $(HISTORY))
PARAMS_PATH := $(abspath $(BEST_PARAMS))
RUN_DIR := $(abspath $(OUTPUT))

# Granice z zapisanego benchmarku Elo. TRAIN_FROM przycina wejściową historię.
TRAIN_FROM ?=
VALIDATION_FROM ?= 2025-07-01T00:00:00Z
TEST_FROM ?= 2026-01-01T00:00:00Z
SPLIT := --validation-from "$(VALIDATION_FROM)" --test-from "$(TEST_FROM)"

PYTHON3 ?= python3
VENV ?= $(ML_DIR)/.venv
VENV_DIR := $(abspath $(VENV))
PYTHON := $(VENV_DIR)/bin/python
ML_STAMP := $(VENV_DIR)/.requirements-ml
export MPLCONFIGDIR ?= $(VENV_DIR)/matplotlib

API_URL ?= http://localhost:3000
MODEL_STATE ?= $(RUN_DIR)/runtime/model_state.json
MONITOR_DB ?= $(RUN_DIR)/runtime/monitor.sqlite3
STATE_PATH := $(abspath $(MODEL_STATE))
AS_OF ?=
OPEN ?= xdg-open
OPTIMIZE_FLAGS ?=

.PHONY: help setup stats backtest optimize features experiment report plot train predict agent test

help:
	@printf '%s\n' 'Polecenia silnika CS2' \
	    '  make setup       Środowisko i zależności ML' \
	    '  make stats       Liczebność i daty podziału danych' \
	    '  make backtest    Odtworzenie zapisanej optymalizacji Elo' \
	    '  make optimize    Optymalizacja Elo z opcjonalnym OPTIMIZE_FLAGS' \
	    '  make features    Generowanie cech przedmeczowych' \
	    '  make experiment  Porównanie siedmiu modeli' \
	    '  make report      Odczyt tabeli porównawczej' \
	    '  make plot        Otwarcie wykresu kalibracji ML' \
	    '  make train       Zapis stanu Elo z lokalnej historii' \
	    '  make predict     Prognozy Elo dla bieżącego terminarza' \
	    '  make agent       Jeden cykl agenta w trybie dry-run' \
	    '  make test        Wszystkie testy silnika' \
	    '' 'Wybierz osobny przebieg przez RUN=nazwa lub OUTPUT=ścieżka.'

$(PYTHON):
	"$(PYTHON3)" -m venv "$(VENV_DIR)"

$(ML_STAMP): $(ENGINE_DIR)/requirements-ml.txt $(PYTHON)
	"$(PYTHON)" -m pip install -r "$(ENGINE_DIR)/requirements-ml.txt"
	touch "$@"

setup: $(ML_STAMP)

# Eksport zachowuje wcięcia Pythona podczas uruchamiania celów przez .ONESHELL.
export define CS2_PY_SLICE_HISTORY
import csv
import sys
from engines.counter_strike_engine.training.train import _timestamp

history, snapshot, from_date = sys.argv[1:]
cutoff = _timestamp(from_date)
with open(history, encoding="utf-8-sig", newline="") as source, open(snapshot, "w", encoding="utf-8", newline="") as output:
    reader = csv.DictReader(source, strict=True)
    writer = csv.DictWriter(output, fieldnames=reader.fieldnames)
    writer.writeheader()
    writer.writerows(row for row in reader if _timestamp(row["starts_at"]) >= cutoff)
endef

export define CS2_PY_BACKTEST
import json
import sys
from pathlib import Path
from engines.counter_strike_engine.training.optimize import _timestamp, optimize

run, reference = map(Path, sys.argv[1:3])
validation, test = map(_timestamp, sys.argv[3:])
settings = json.loads(reference.read_text(encoding="utf-8"))["experiment"]
optimize(run / "history.csv", validation, test, grid=settings["grid"], metric=settings["metric"],
         output=run / "optimization_results.csv", best_output=run / "best_params.json")
endef

export define CS2_PY_STATS
import sys
from pathlib import Path
from engines.counter_strike_engine.evaluation.replay import read_events
from engines.counter_strike_engine.training.optimize import _timestamp

history, first, validation, test = sys.argv[1:]
validation, test = map(_timestamp, (validation, test))
if validation >= test:
    raise SystemExit("Walidacja musi zaczynać się przed testem")
cutoff = _timestamp(first) if first else None
events = read_events(Path(history))
starts = [at for at, is_result, _ in events if not is_result]
print(f"Historia: {len(starts)} unikalnych meczów")
groups = {name: [] for name in ("Trening", "Walidacja", "Test")}
for at in starts:
    if cutoff is None or cutoff <= at:
        period = "Trening" if at < validation else "Walidacja" if at < test else "Test"
        groups[period].append(at)
for name, times in groups.items():
    bounds = f"{times[0].isoformat()} – {times[-1].isoformat()}" if times else "brak meczów"
    print(f"{name} według startu: {len(times)} | {bounds}")
endef

export define CS2_PY_ML
from engines.counter_strike_engine.evaluation.ml_report import MODEL_LABELS
from engines.counter_strike_engine.training.experiment import main

MODEL_LABELS["elo"] = "Klasyczne Elo K=32"
main()
endef

export define CS2_PY_COMPARE
import csv
import json
import sys
from pathlib import Path
from engines.counter_strike_engine.evaluation.ml_report import MODEL_LABELS
from engines.counter_strike_engine.evaluation.replay import read_events
from engines.counter_strike_engine.training.optimize import _timestamp

run = Path(sys.argv[1])
cutoff = _timestamp(sys.argv[2])
benchmark = json.loads((run / "best_params.json").read_text(encoding="utf-8"))
ml = json.loads((run / "ml/report.json").read_text(encoding="utf-8"))
expected = [match["match_id"] for at, result, match in read_events(run / "history.csv") if not result and at >= cutoff]
with (run / "ml/test_predictions.csv").open(encoding="utf-8", newline="") as stream:
    actual = [row["match_id"] for row in csv.DictReader(stream)]
baselines = benchmark["test"]
classic = ml["models"]["elo"]["test"]
if actual != expected or any(classic[key] != value for key, value in baselines["classic_elo"].items()):
    raise SystemExit("Rozbieżność meczów testowych lub wyników klasycznego Elo")
models = [("50/50", baselines["uniform_50_50"]), ("Klasyczne Elo K=32", classic),
          ("Zoptymalizowane Elo", baselines["selected"])]
models.extend((MODEL_LABELS[name], result["test"]) for name, result in ml["models"].items() if name != "elo")
if any(score["matches"] != len(expected) for _, score in models):
    raise SystemExit("Modele mają różne liczebności testu")
lines = ["# Porównanie modeli CS2", "", baselines["note"], "",
         "| Okres | Mecze | Pierwszy start UTC | Ostatni start UTC |", "| --- | ---: | --- | --- |"]
for name, title in (("training", "Trening"), ("validation", "Walidacja"), ("test", "Test")):
    part = ml["periods"][name]
    lines.append(f"| {title} | {part['matches']} | {part['first_match_at']} | {part['last_match_at']} |")
lines.extend(["", "| Model | Mecze | Accuracy | Brier | Log loss | Brier skill |", "| --- | ---: | ---: | ---: | ---: | ---: |"])
for title, score in models:
    lines.append(f"| {title} | {score['matches']} | {score['accuracy']:.2%} | {score['brier_score']:.6f} | "
                 f"{score['log_loss']:.6f} | {score['brier_skill_score']:+.2%} |")
(run / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
endef

# Każdy etap ma własny katalog. Ponowne użycie nazwy nie nadpisze wyników.
define start_run
run_dir="$(RUN_DIR)/$(1)"
mkdir -p "$(RUN_DIR)"
mkdir "$$run_dir" || { printf '%s\n' "Wybierz inny RUN albo OUTPUT dla celu $(1)." >&2; exit 1; }
cd "$(ROOT_DIR)"
endef

define snapshot_history
if [ -z "$(TRAIN_FROM)" ]; then
    cp "$(HISTORY_PATH)" "$$run_dir/history.csv"
else
    "$(PYTHON)" -B -c "$$CS2_PY_SLICE_HISTORY" "$(HISTORY_PATH)" "$$run_dir/history.csv" "$(TRAIN_FROM)"
fi
endef

# Zapisana siatka i kryterium odtwarzają pierwotny wybór wyłącznie na walidacji.
define saved_benchmark
"$(PYTHON)" -B -c "$$CS2_PY_BACKTEST" "$$run_dir" "$(PARAMS_PATH)" "$(VALIDATION_FROM)" "$(TEST_FROM)"
endef

# Stała konfiguracja K=32 pozwala wyliczyć cechy także przed doborem parametrów K=16.
define generate_features
"$(PYTHON)" -B -c 'import json; from engines.counter_strike_engine.training.optimize import CLASSIC_ELO; print(json.dumps({"parameters": CLASSIC_ELO.export()}))' \
    > "$$run_dir/classic_elo.json"
"$(PYTHON)" -B -m $(MODULE).features "$$run_dir/history.csv" \
    --best-params "$$run_dir/classic_elo.json" --output "$$run_dir/features.csv"
endef

stats: $(PYTHON)
	@cd "$(ROOT_DIR)"
	"$(PYTHON)" -B -c "$$CS2_PY_STATS" "$(HISTORY_PATH)" "$(TRAIN_FROM)" "$(VALIDATION_FROM)" "$(TEST_FROM)"

backtest: $(PYTHON)
	@$(call start_run,backtest)
	$(snapshot_history)
	$(saved_benchmark)

optimize: $(PYTHON)
	@$(call start_run,optimize)
	$(snapshot_history)
	"$(PYTHON)" -B -m $(MODULE).training.optimize "$$run_dir/history.csv" $(OPTIMIZE_FLAGS) $(SPLIT) \
	    --output "$$run_dir/optimization_results.csv" --best-output "$$run_dir/best_params.json"

features: $(PYTHON)
	@$(call start_run,features)
	$(snapshot_history)
	$(generate_features)

experiment: setup
	@$(call start_run,experiment)
	$(snapshot_history)
	$(generate_features)
	$(saved_benchmark)
	"$(PYTHON)" -B -c "$$CS2_PY_ML" "$$run_dir/features.csv" $(SPLIT) --output-dir "$$run_dir/ml"
	# Oba raporty powstają z tej samej kopii historii i granicy testu.
	"$(PYTHON)" -B -c "$$CS2_PY_COMPARE" "$$run_dir" "$(TEST_FROM)"
	printf 'Raport porównania %s\n' "$$run_dir/report.md"

report:
	@cat "$(RUN_DIR)/experiment/report.md"

plot:
	@test -f "$(RUN_DIR)/experiment/ml/calibration.png"
	$(OPEN) "$(RUN_DIR)/experiment/ml/calibration.png"

train: $(PYTHON)
	@test ! -e "$(STATE_PATH)" || { printf '%s\n' 'Wybierz nowy RUN lub MODEL_STATE, aby zachować istniejący stan.' >&2; exit 1; }
	cd "$(ROOT_DIR)"
	"$(PYTHON)" -B -m $(MODULE).training.train "$(HISTORY_PATH)" --best-params "$(PARAMS_PATH)" \
	    --output "$(STATE_PATH)" $(if $(AS_OF),--as-of "$(AS_OF)")

predict: $(PYTHON)
	@cd "$(ROOT_DIR)"
	"$(PYTHON)" -B -m $(MODULE).runtime.predict --api-url "$(API_URL)" --model-state "$(STATE_PATH)"

agent: $(PYTHON)
	@cd "$(ROOT_DIR)"
	"$(PYTHON)" -B -m $(MODULE).runtime.agent --api-url "$(API_URL)" --model-state "$(STATE_PATH)" \
	    --history "$(HISTORY_PATH)" --monitor-db "$(abspath $(MONITOR_DB))" --no-bootstrap --dry-run --once

test: setup
	@cd "$(ROOT_DIR)"
	"$(PYTHON)" -B -m unittest discover -s engines/counter_strike_engine/tests -t engines -v

# CS Prediction Engine

Silnik prognozuje wyniki meczów Counter-Strike 2 w projekcie PG. Agent wykorzystuje Elo do bieżących prognoz. Tryb badawczy porównuje modele na historycznych meczach CS2.

## Zaimplementowane funkcjonalności

### Bieżące prognozy w PG

- Import zakończonych meczów i pobieranie terminarza z REST API PG.
- Trening, zapis i odczyt stanu Elo. Stan obejmuje ratingi, konfigurację, formę i historię przetworzonych wyników.
- Obliczanie prawdopodobieństw oraz kursów bez marży. Prognozy można zapisać do CSV lub JSON. Publikacja w PG wysyła prawdopodobieństwa.
- Agent aktualizuje ratingi po udostępnieniu wyników, obsługuje korekty i odkłada prognozy do archiwum SQLite. Monitoring ocenia prognozy po rozstrzygnięciu spotkań.

### Eksperymenty

- Chronologiczny backtest klasycznego i zoptymalizowanego Elo. Warianty Elo mogą uwzględniać zanik ratingu, przewagę map i formę.
- Generowanie cech przedmeczowych oraz trening regresji logistycznej, Random Forest i XGBoost w dwóch wariantach, z cechami Elo lub pełnym zestawem cech.
- Wybór hiperparametrów na walidacji, wspólne mecze testowe, zapis i odczyt klasyfikatorów oraz raporty metryk i kalibracji.
- Makefile do konfiguracji środowiska, odtwarzania eksperymentów, uruchamiania testów i lokalnej pracy z agentem.

## Struktura modułu

```text
counter_strike_engine/
├── .dockerignore
├── Dockerfile
├── __init__.py
├── Makefile
├── README.md
├── dataloader.py
├── features.py
├── requirements-ml.txt
├── data/
├── core/
│   ├── __init__.py
│   ├── elo.py
│   ├── ml.py
│   └── model.py
├── training/
│   ├── __init__.py
│   ├── experiment.py
│   ├── ml.py
│   ├── train.py
│   └── optimize.py
├── evaluation/
│   ├── __init__.py
│   ├── ml_report.py
│   ├── replay.py
│   ├── report.py
│   └── monitor.py
├── runtime/
│   ├── __init__.py
│   ├── agent.py
│   ├── predict.py
│   └── update.py
└── tests/
    ├── __init__.py
    ├── test_agent.py
    ├── test_features.py
    ├── test_live.py
    ├── test_ml.py
    ├── test_monitor.py
    ├── test_optimize.py
    └── test_update.py
```

| Plik | Opis |
| --- | --- |
| `Makefile` | Środowisko, eksperymenty, testy i lokalne uruchamianie Elo. |
| `requirements-ml.txt` | Przypięte wersje zależności eksperymentów ML. |
| `Dockerfile`, `.dockerignore` | Obraz agenta Elo i pliki wyłączone z kontekstu budowania. |
| `__init__.py` w pakietach | Definicje pakietów Pythona. |
| `data/` | Lokalne dane i artefakty uruchomień. |
| `dataloader.py` | Pobieranie i walidacja historii meczów z API backendu PG oraz eksport do CSV. |
| `features.py` | Cechy drużyn obliczone przy odtwarzaniu znanych wyników oraz zapis zbioru ML do CSV. |
| `core/elo.py` | Obliczanie prawdopodobieństwa wygranej, aktualizacja ratingów, zanik ratingu i korekta formy. |
| `core/model.py` | Wspólny stan Elo oraz operacje na ratingach i formie używane przez replay, trening i predykcje. |
| `core/ml.py` | Symetryczne prognozy klasyfikatorów, zapis i odczyt artefaktów oraz adapter do interfejsu prognozy meczu. |
| `evaluation/replay.py` | Wczytywanie i walidacja CSV, odtwarzanie historii, generowanie prognoz i końcowego rankingu. |
| `evaluation/report.py` | Porównywanie wariantów modelu, obliczanie metryk i eksport raportu CSV. |
| `training/optimize.py` | Przeszukiwanie konfiguracji modelu, ocena walidacyjna i testowa, zapis wyników oraz najlepszych hiperparametrów. |
| `training/train.py` | Trening Elo z wybranymi parametrami i zapis pełnego stanu do JSON. |
| `training/ml.py` i `training/experiment.py` | Podział chronologiczny, trening klasyfikatorów, wybór na walidacji i ocena na teście. |
| `evaluation/ml_report.py` | Metryki porównawcze, ważność cech i wykres kalibracji. |
| `runtime/predict.py` | Pobieranie terminarza, obliczanie prawdopodobieństw i kursów bez marży, lokalny eksport oraz opcjonalna publikacja prawdopodobieństw w PG. |
| `runtime/update.py` | Synchronizacja wyników, obsługa korekt i bezpieczny zapis zaktualizowanego stanu. |
| `runtime/agent.py` | Cykliczna aktualizacja, generowanie i archiwizacja prognoz, opcjonalna publikacja przez REST. |
| `evaluation/monitor.py` | Archiwum SQLite i raport skuteczności prognoz przedmeczowych. |
| `tests/test_optimize.py` | Automatyczne testy jednostkowe, integracyjne i regresyjne modelu, metryk oraz procesu optymalizacji. |
| `tests/test_features.py`, `tests/test_ml.py` | Chronologia cech i podziału, symetria, obsługa braków, zapis i odczyt modeli oraz wspólny zbiór testowy. |
| `tests/test_live.py` | Testy zapisu i odczytu stanu, granic czasowych treningu, prognoz oraz kursów i eksportu. |
| `tests/test_update.py`, `tests/test_agent.py`, `tests/test_monitor.py` | Testy chronologii aktualizacji, awarii, restartu, archiwum i oceny prognoz. |

### Jak moduły współpracują

- **Elo.** `dataloader.py` zapisuje historię. `evaluation/replay.py` odtwarza ją z użyciem `core/model.py`. `training/optimize.py` zapisuje wybraną konfigurację, a `training/train.py` buduje z niej stan ratingów.
- **ML.** `features.py` przygotowuje zbiór z tego samego mechanizmu replay. `training/experiment.py` zapisuje klasyfikatory przez `core/ml.py` i generuje porównanie przez `evaluation/ml_report.py`.
- **Agent.** `runtime/update.py` synchronizuje wyniki, `runtime/predict.py` liczy prognozy, a `evaluation/monitor.py` archiwizuje i ocenia prognozy. Publikacja, gdy jest włączona, następuje po zapisie w archiwum.

## Wymagania

- Do pracy z Makefile użyj GNU Make oraz Pythona z modułem `venv`. Benchmark wykonano na Pythonie 3.12. Tej samej wersji używa obraz agenta.
- Elo, eksport danych, generowanie cech i agent korzystają z biblioteki standardowej. `make setup` instaluje dodatkowo NumPy, scikit-learn, XGBoost i Matplotlib z `requirements-ml.txt`. Na Linuksie x86-64 plik wybiera `xgboost-cpu`.
- Pobieranie danych, `predict` i agent wymagają backendu PG z danymi CS2. Backtest, trening z CSV i eksperymenty działają offline po przygotowaniu środowiska i wejść.

## Format danych wejściowych

Historia meczów powinna być zapisana w pliku CSV, np. `history.csv`:

```csv
match_id,starts_at,result_available_at,team_a_id,team_b_id,winner_team_id,maps_won_a,maps_won_b
1,2026-01-01T12:00:00Z,2026-01-01T14:00:00Z,team_a,team_b,team_a,2,0
2,2026-01-02T12:00:00Z,2026-01-02T14:00:00Z,team_a,team_b,team_b,1,2
```

Identyfikator meczu musi być unikalny, daty muszą zawierać strefę czasową, a wynik musi być dostępny po rozpoczęciu meczu. Opcjonalne kolumny `maps_won_a` i `maps_won_b` umożliwiają uwzględnienie przewagi map. Dataloader zapisuje dodatkowo `season`, `game_version` i `result_time_source`. Ostatnia kolumna wskazuje, czy czas dostępności wyniku pochodzi z API (`reported`), czy jest szacowany (`estimated`).

## Uruchamianie

Polecenia poniżej uruchamiaj z głównego katalogu repozytorium PG. Jeśli jesteś już w `engines/counter_strike_engine`, pomiń `-C engines/counter_strike_engine` w poleceniach Make. Ścieżki względne przekazane do Make odnoszą się do katalogu roboczego po zastosowaniu `-C`.

### Polecenia Makefile

```bash
make -C engines/counter_strike_engine setup PYTHON3=python3.12
make -C engines/counter_strike_engine help
make -C engines/counter_strike_engine test
```

`setup` tworzy środowisko i instaluje zależności, gdy brakuje znacznika instalacji `.requirements-ml` lub zmienił się `requirements-ml.txt`. `experiment` i `test` uruchamiają `setup` automatycznie. Cele Elo i generowania cech w razie potrzeby tworzą samo środowisko.

| Cel | Działanie i pliki wynikowe |
| --- | --- |
| `help` | Cel domyślny. Wyświetla listę poleceń. |
| `setup` | Przygotowuje środowisko `VENV` i znacznik instalacji. |
| `stats` | Wyświetla liczbę unikalnych meczów i zakresy dat startu w każdym okresie. |
| `backtest` | Odtwarza optymalizację Elo według siatki i metryki z `BEST_PARAMS`. Zapisuje `history.csv`, `optimization_results.csv` i `best_params.json` w `backtest/`. |
| `optimize` | Uruchamia optymalizację Elo z domyślną siatką lub `OPTIMIZE_FLAGS`. Zapisuje kopię historii, ranking CSV i konfigurację JSON w `optimize/`. |
| `features` | Wylicza cechy z użyciem klasycznego Elo `K=32`. Zapisuje `history.csv`, `classic_elo.json`, `features.csv` i `features.meta.json` w `features/`. |
| `experiment` | Generuje cechy, odtwarza benchmark Elo i sprawdza zgodność ID meczów testowych. Zapisuje dane, optymalizację Elo i tabelę siedmiu modeli w `experiment/`, a szczegóły ML w `experiment/ml/`. |
| `report` | Wyświetla `experiment/report.md` z wybranego przebiegu. |
| `plot` | Otwiera `experiment/ml/calibration.png` z krzywymi klasycznego Elo i czterech wariantów ML. |
| `train` | Trenuje Elo na wynikach dostępnych przed `AS_OF` i zapisuje `MODEL_STATE`. Ścieżka powinna prowadzić do nowego pliku. |
| `predict` | Pobiera terminarz z `API_URL` i wyświetla prognozy z `MODEL_STATE`. Do eksportu użyj modułu `runtime.predict`. |
| `agent` | Wykonuje jeden cykl `--no-bootstrap --dry-run --once`. Wymaga istniejącego stanu. Aktualizuje go i zapisuje prognozy w `MONITOR_DB`. |
| `test` | Uruchamia cały zestaw `unittest`, w tym testy ML. |

Ścieżki `backtest/`, `optimize/`, `features/` i `experiment/` w tabeli są podkatalogami `OUTPUT`. `experiment/ml/` zawiera `report.md`, `report.json`, `test_predictions.csv`, `calibration.png` oraz cztery klasyfikatory w `models/*.pkl`. Wybierz nowy `RUN` lub `OUTPUT`, aby zachować istniejące wyniki tego samego celu.

| Parametr | Wartość domyślna i zastosowanie |
| --- | --- |
| `DATA_DIR`, `ML_DIR` | `data/` w katalogu silnika oraz jego podkatalog `ml/`. |
| `PYTHON3`, `VENV` | `python3` do tworzenia środowiska oraz `$(ML_DIR)/.venv` jako jego ścieżka. `MPLCONFIGDIR` domyślnie wskazuje `matplotlib/` w tym środowisku. |
| `RUN`, `OUTPUT` | `study_full` oraz `$(ML_DIR)/$(RUN)`. `OUTPUT` pozwala wskazać katalog wprost. |
| `HISTORY`, `BEST_PARAMS` | `$(DATA_DIR)/history_test.csv` oraz `$(DATA_DIR)/best_params.json`. `train` odczytuje z JSON konfigurację. `backtest` i `experiment` odczytują siatkę i metrykę zapisanej optymalizacji. |
| `TRAIN_FROM` | Pusta wartość oznacza całą historię. Data odcina wcześniejsze mecze także od rozgrzewki Elo w `stats`, `backtest`, `optimize`, `features` i `experiment`. |
| `VALIDATION_FROM`, `TEST_FROM` | `2025-07-01T00:00:00Z` i `2026-01-01T00:00:00Z`. Początki okresów według czasu startu. Daty podawaj w ISO 8601 ze strefą czasową. |
| `OPTIMIZE_FLAGS` | Pusta wartość oznacza domyślną siatkę i wybór według log loss. Opcje optymalizatora przekaż jako jeden argument Make. |
| `API_URL` | `http://localhost:3000` dla `predict` i `agent`. |
| `MODEL_STATE`, `MONITOR_DB` | `$(OUTPUT)/runtime/model_state.json` oraz `$(OUTPUT)/runtime/monitor.sqlite3`. |
| `AS_OF` | Pusta wartość oznacza chwilę uruchomienia treningu w UTC. Odcięcie dotyczy dostępności wyników. |
| `OPEN` | `xdg-open` do otwarcia wykresu. Możesz wskazać inne narzędzie. |

### Odtworzenie benchmarku 2026

Umieść oryginalny eksport 5832 meczów w `data/history_test.csv`, a archiwalną konfigurację w `data/best_params.json` w katalogu silnika. Pliki w `data/` są lokalne i ignorowane przez Git. Pobierz tę samą kopię historii od zespołu. Nowy eksport z PG może zawierać dodatkowe mecze lub korekty.

```bash
make -C engines/counter_strike_engine stats
make -C engines/counter_strike_engine experiment RUN=pelny_2026
make -C engines/counter_strike_engine report RUN=pelny_2026
make -C engines/counter_strike_engine plot RUN=pelny_2026
```

Do odtworzenia samego Elo użyj `make -C engines/counter_strike_engine backtest RUN=pelny_2026`. Jeśli masz oryginalny CSV i brakuje konfiguracji, uruchom `make -C engines/counter_strike_engine optimize RUN=referencja_elo`. Przekaż wtedy `BEST_PARAMS=data/ml/referencja_elo/optimize/best_params.json` do `backtest` lub `experiment`. Domyślna siatka i daty odpowiadają zapisanej optymalizacji.

### Bezpośrednie uruchamianie modułów

Z głównego katalogu PG używaj nazw `engines.counter_strike_engine.*`. Z katalogu `engines/` używaj `counter_strike_engine.*` i skróć ścieżki do danych o początkowe `engines/`. Każdy moduł CLI udostępnia `--help`.

### Pobranie historii meczów

Dataloader pobiera strony po maksymalnie 500 rekordów z `GET /api/v1/matches` z filtrami `sport=CS2` i `status=FINISHED`. Eksport obejmuje mecze z rozpoznanym zwycięzcą. Brak danych lub błąd walidacji zachowuje dotychczasowy plik. Do bieżących prognoz pobierz historię z tej samej bazy PG, z której odczytasz terminarz. Identyfikatory meczów i drużyn są lokalne dla bazy.

```bash
python3 -m engines.counter_strike_engine.dataloader \
    --api-url http://localhost:3000 \
    --output engines/counter_strike_engine/data/history_pg.csv \
    --result-delay-hours 3
```

| Argument | Opis |
| --- | --- |
| `--api-url` | Bazowy adres PG, domyślnie `http://localhost:3000`. |
| `--output` | Wymagana ścieżka do wynikowego CSV. |
| `--result-delay-hours` | Opcjonalne opóźnienie wyniku względem startu. Eksport wymaga tej wartości, jeśli API pomija czas dostępności wyniku. |
| `--date-from`, `--date-to` | Opcjonalne granice czasu rozpoczęcia. Obie są włączne i wymagają ISO 8601 ze strefą czasową. |

Trzy godziny to przybliżenie użyte w eksperymencie. Lokalny PG musi mieć zaimportowane dane CS2. Do synchronizacji z PandaScore backend korzysta z `PANDASCORE_API_KEY`. [Dokumentacja backendu](../../backend/README_backend.md#get-apiv1matches)

### Klasyczne Elo i warianty

Klasyczne Elo używa ratingu początkowego 1500, skali 400 i `K=32`. Replay wyświetla kolejność prognoz i końcowy ranking.

```bash
python3 -m engines.counter_strike_engine.evaluation.replay \
    engines/counter_strike_engine/data/history_test.csv
```

`--half-life-days 90` włącza zanik odchylenia ratingu od 1500, `--score-margin` zwiększa zmianę ratingu zależnie od przewagi w mapach, a `--form-window 5` uwzględnia odchylenie rzeczywistych wyników od prognoz Elo w ostatnich pięciu meczach. Te opcje są dostępne również w `evaluation.report`.

### Porównanie modeli i zapis raportu

```bash
python3 -m engines.counter_strike_engine.evaluation.report \
    engines/counter_strike_engine/data/history_test.csv \
    --test-from 2026-01-01T00:00:00Z \
    --half-life-days 90 --score-margin --form-window 5 \
    --output engines/counter_strike_engine/data/replay_predictions.csv
```

`--test-from` odcina początek ocenianego okresu, a wcześniejsza historia buduje ratingi. Raport porównuje klasyczne Elo, Elo z zanikiem, prognozę 50/50 i wskazany wariant rozszerzony. Metryki trafiają do terminala, a prognozy z okresu oceny do pliku `--output`.

### Optymalizacja hiperparametrów

`make optimize` dobiera parametry na walidacji i ocenia wybraną konfigurację na teście. Domyślna siatka obejmuje 240 unikalnych konfiguracji.

| Opcja `training.optimize` | Wartości domyślne |
| --- | --- |
| `--k-factors` | `16,32,48,64` |
| `--half-life-days` | `none,60,90,180` |
| `--score-margin-weights` | `0,0.25,0.5` |
| `--form-windows` | `0,3,5` |
| `--form-elo-weights` | `25,50` |
| `--metric` | `log-loss`. Alternatywnie `brier` lub `brier-score`. |

`none` wyłącza zanik, zerowa waga przewagi map wyłącza jej wpływ, a zerowe okno lub waga formy usuwa powtarzające się warianty. Do metryk walidacji wchodzą tylko mecze z wynikiem dostępnym przed początkiem testu.

```bash
make -C engines/counter_strike_engine optimize RUN=siatka_elo \
    OPTIMIZE_FLAGS='--metric brier --k-factors 16,32'

python3 -m engines.counter_strike_engine.training.optimize --help
```

Moduł przy bezpośrednim uruchomieniu wymaga `--validation-from` i `--test-from`, a wyniki można skierować do osobnych plików przez `--output` i `--best-output`. `optimization_results.csv` zawiera ranking konfiguracji na walidacji. `best_params.json` zawiera hiperparametry, metryki, daty i siatkę. Ratingi zapisuje osobno `train`.

### Trening modelu i prognozy nadchodzących meczów

```bash
make -C engines/counter_strike_engine train RUN=local_pg HISTORY=data/history_pg.csv
make -C engines/counter_strike_engine predict RUN=local_pg API_URL=http://localhost:3000
make -C engines/counter_strike_engine agent RUN=local_pg HISTORY=data/history_pg.csv API_URL=http://localhost:3000
```

`train` przetwarza wyniki dostępne przed `AS_OF`. Stan JSON zawiera konfigurację, ratingi, czas aktualizacji i formę każdej drużyny, historię wyników oraz mecze kontrolne. Przy bezpośrednim uruchomieniu `training.train` granicę można podać przez `--as-of`, a ścieżki przez `--best-params` i `--output`.

`predict` sprawdza mecze kontrolne, a następnie pobiera `SCHEDULED` z filtrami `sport=CS2`, `date_from`, `limit` i `offset`. Prognozuje mecze z dwiema ustalonymi drużynami, które mają się rozpocząć po chwili prognozy. Gwiazdka w tabeli oznacza drużynę z ratingiem początkowym. Kurs dziesiętny bez marży wynosi `1/p`. W razie niezgodności meczów kontrolnych trenuj na historii z bieżącej instancji PG. [REST API backendu](../../backend/README_backend.md#get-apiv1matchesid)

Bezpośrednie uruchomienie pozwala wyeksportować tabelę prognoz z ID i nazwami drużyn, czasami, prawdopodobieństwami oraz kursami. Rozszerzenie `.json` lub argument `--format json` wybiera JSON.

```bash
python3 -m engines.counter_strike_engine.runtime.predict \
    --api-url http://localhost:3000 \
    --model-state engines/counter_strike_engine/data/ml/local_pg/runtime/model_state.json \
    --output engines/counter_strike_engine/data/upcoming_predictions.csv
```

### Wysłanie prawdopodobieństw do PG

Do polecenia `runtime.predict` dodaj `--publish`, aby zapisać prognozy w tej samej instancji PG, z której pobrano terminarz. Silnik wysyła `match_id`, nazwę `Elo_CS2`, wersję `1.0` oraz `prob_home`, `prob_away` i `prob_draw` w skali od 0 do 1. Dla CS2 `prob_draw` ma wartość 0. PG przelicza prawdopodobieństwa na własne kursy `MARKET_AVG` z marżą. Ponowna publikacja aktualizuje predykcję tego samego modelu dla danego meczu. [Endpoint publikacji](../../backend/README_backend.md#post-apiv1predictions)

### Aktualizacja ratingów

```bash
python3 -m engines.counter_strike_engine.runtime.update \
    --api-url http://localhost:3000 \
    --model-state engines/counter_strike_engine/data/ml/local_pg/runtime/model_state.json
```

`update` odczytuje wszystkie strony meczów CS2, żeby wykrywać również starsze korekty i jawnie wycofane wyniki. Każdy mecz ma w stanie jeden wynik. Taki sam wynik z kolejnego odczytu pomija aktualizację Elo. Przy braku czasu dostępności nowy wynik staje się dostępny w chwili pierwszego odczytu. Gdy spóźniony wynik zmienia kolejność zdarzeń lub backend koryguje wynik, silnik odtwarza stan z historii. Korekta obowiązuje od chwili jej odczytania.

Stan w wersji 2 zawiera historię wyników obok ratingów. Przy pierwszej aktualizacji starszego stanu podaj przez `--history` CSV użyty do jego treningu. Domyślna ścieżka to `data/history_pg.csv` w katalogu silnika. Silnik sprawdza zgodność odtworzonego stanu przed migracją.

### Cykliczne działanie agenta

```bash
python3 -m engines.counter_strike_engine.runtime.agent \
    --api-url http://localhost:3000 \
    --model-state engines/counter_strike_engine/data/ml/local_pg/runtime/model_state.json \
    --monitor-db engines/counter_strike_engine/data/ml/local_pg/runtime/monitor.sqlite3 \
    --dry-run --interval-seconds 300
```

Agent odczytuje terminarz i wyniki przez REST. `--dry-run` ogranicza operacje zapisu do lokalnego stanu i archiwum. `--once` wykonuje jeden cykl i wyświetla tabelę. Pętla odczytuje zapisany stan po restarcie i ponawia cykl z wydłużaną przerwą po błędzie. `--publish` włącza wysyłkę przez REST po zapisie w archiwum. WebSocket `/ws/agent` służy agentom obstawiającym.

### Uruchomienie w Dockerze (Docker Compose / GHCR)

`docker-compose.yml` definiuje usługę `cs2-engine` z agentem Elo, backendem pod `http://backend:3000` i zapisem `model_state.json`, `history_pg.csv` oraz `monitor.sqlite3` w `./data/cs2`. Compose włącza automatyczną inicjalizację przez `CS2_BOOTSTRAP=true` i domyślnie ustawia `CS2_PUBLISH=true`. Do lokalnej próby ustaw `CS2_PUBLISH=false`. [Konfiguracja Compose](../../docker-compose.yml)

Jeśli brakuje stanu, agent w trybie `--bootstrap` pobiera historię i trenuje Elo. Używa `--best-params`, pliku `best_params.json` obok stanu lub wbudowanej konfiguracji `K=16` z wagą przewagi map `0,5`, w tej kolejności. `CS2_INTERVAL_SECONDS` domyślnie wynosi 300, a `CS2_RESULT_DELAY_HOURS` domyślnie 3. Uruchomienie modułu poza Compose domyślnie wymaga stanu i zapisuje prognozy lokalnie. Tryby można zmienić przez `CS2_BOOTSTRAP` i `CS2_PUBLISH`, a adres przez `CS2_API_URL`.

```bash
# Lokalny agent bez publikacji
CS2_PUBLISH=false docker compose up -d --build cs2-engine

# Na serwerze z przygotowanym docker-compose.yml i obrazami backendu
# Ustaw CS2_ENGINE_IMAGE_TAG zgodnie z tagiem obrazu w GHCR
docker compose pull cs2-engine
docker compose up -d --no-build cs2-engine
docker compose logs -f cs2-engine
```

Workflow buduje `ghcr.io/adam-kulwicki/bankrut-cs2-engine` dla `linux/amd64` i `linux/arm64`. Domyślnym tagiem w Compose jest `dev`. Po wymianie bazy zatrzymaj agenta i zarchiwizuj `./data/cs2` przed uruchomieniem z pustym katalogiem stanu, aby prognozy i wyniki z różnych baz miały osobne archiwa. [Workflow obrazu](../../.github/workflows/cs2-engine-build.yml)

### Monitoring rzeczywistych prognoz

```bash
python3 -m engines.counter_strike_engine.evaluation.monitor \
    --api-url http://localhost:3000 \
    --db engines/counter_strike_engine/data/ml/local_pg/runtime/monitor.sqlite3
```

Agent archiwizuje prognozy z czasem wygenerowania, datą startu z terminarza, wersją i konfiguracją modelu. Po wykryciu wyniku aktualizuje raport. Moduł `monitor` odczytuje go offline z lokalnej bazy SQLite. Użyj tego samego `--api-url`, który zapisano przy prognozach. Domyślnie bez `--db` moduł czyta `data/monitor.sqlite3`.

Do oceny wchodzi **ostatnia zapisana prognoza sprzed startu**, zgodna z ID meczu i parą drużyn. Musi poprzedzać start zarówno według planu znanego przy prognozie, jak i według rekordu zakończonego meczu. Przy jednakowym czasie wygrywa późniejszy zapis. Korekty zmieniają rozstrzygnięcie używane w raporcie. Archiwum zachowuje wcześniejsze prognozy.

Raport grupuje prognozy według konfiguracji i wersji. Liczy cztery metryki i kalibrację w dziesięciu przedziałach. Obecna pętla pobiera pełną listę meczów CS2 raz na cykl. Do wydajnego pobierania zmian przydałby się czas dostępności wyniku oraz kursor oparty na `updated_at` i ID meczu, obejmujący korekty oraz wycofania.

## Testy automatyczne

Uruchom `make -C engines/counter_strike_engine test`. Testy korzystają z kontrolowanych danych i plików tymczasowych. Obejmują matematykę Elo, chronologię, wybór parametrów bez użycia testu, symetrię i odczyt modeli ML, publikację, korekty wyników, restart agenta i ocenę prognoz w SQLite.

### Uruchamianie testów bezpośrednio

```bash
engines/counter_strike_engine/data/ml/.venv/bin/python -m unittest discover \
    -s engines/counter_strike_engine/tests -t engines -v
```

## Ocena skuteczności

- **Brier score** mierzy średni kwadrat różnicy między przewidywanym prawdopodobieństwem a wynikiem.
- **Log loss** mierzy średni ujemny logarytm prawdopodobieństwa przypisanego zwycięzcy. Silniej karze błędne prognozy o wysokiej pewności.
- **Accuracy** przyznaje 1 punkt za poprawne wskazanie zwycięzcy, 0 za błędne i pół punktu za prognozę dokładnie 50/50.
- **Brier skill score (BSS)** mierzy względną redukcję błędu według `1 - Brier / 0.25`. Prognoza 50/50 ma Brier równy `0,25`, log loss około `0,693147` i BSS równy `0%`.
- **Kalibracja** zestawia średnią prognozowaną szansę drużyny A z rzeczywistym odsetkiem jej wygranych w każdym z dziesięciu przedziałów. Raport JSON podaje liczebność przedziałów. Im mniej meczów w przedziale, tym mniej precyzyjny odsetek.

Niższe Brier i log loss oraz wyższe accuracy i BSS oznaczają lepszy wynik w danej metryce. Wykres kalibracji opisuje jakość istniejących prognoz. Dopasowanie kalibratora pozostaje w planie badań.

## Wyniki pierwszego backtestu na rzeczywistych danych

W teście integracyjnym pobrano 5832 zakończone mecze CS2 ze zdalnego backendu PG. Raport objął 2057 meczów rozpoczynających się od 1 stycznia 2026 r. (UTC). Wcześniejsze mecze posłużyły do inicjalizacji ratingów, a w okresie oceny ratingi były nadal aktualizowane po dostępności kolejnych wyników (backtest kroczący).

Każdy wariant używał `K=32` i ratingu początkowego 1500. Warianty rozszerzone korzystały z okresu półtrwania 90 dni, a wariant z formą z okna pięciu meczów. Dostępność wszystkich 5832 wyników oszacowano na trzy godziny po starcie.

| Model | Brier score ↓ | Log loss ↓ |
| --- | ---: | ---: |
| **Klasyczne Elo** | **0.234774** | **0.661935** |
| Elo z zanikiem (90 dni) | 0.240964 | 0.674519 |
| 50/50 | 0.250000 | 0.693147 |
| Elo + zanik + wynik map + forma N=5 | 0.241512 | 0.675473 |

Klasyczne Elo miało najniższe oba błędy. Względem prognozy 50/50 obniżyło Brier o 6,09% i log loss o 4,50%. Wariant rozszerzony testował formę i przewagę map łącznie z zanikiem ratingu. Wpływ przyjętego opóźnienia wyniku wymaga osobnego sprawdzenia.

## Wyniki optymalizacji modelu (optimize.py)

Po pierwszym backteście przeszukano 240 konfiguracji. Zapisany `data/best_params.json` wskazuje początek walidacji 1 lipca 2025 r. i testu 1 stycznia 2026 r. o północy UTC. Parametry wybrano według log loss na 588 meczach walidacyjnych, a wybrany wariant oceniono na 2057 meczach. Pierwotna optymalizacja z oceną zajęła 5,45 s w zapisanym przebiegu.

### Najlepsze konfiguracje na walidacji

Wszystkie poniższe konfiguracje mają wyłączony rating decay (`half_life_days=None`).

| Miejsce | K | Waga przewagi map | Okno formy | Waga formy | Brier score ↓ | Log loss ↓ | Accuracy ↑ |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 16 | 0.5 | 0 | 0 | **0.225920** | **0.641898** | 60,97% |
| 2 | 16 | 0.5 | 3 | 25 | 0.226229 | 0.642569 | 60,63% |
| 3 | 16 | 0.5 | 5 | 25 | 0.226326 | 0.642726 | 60,80% |
| 4 | 16 | 0.25 | 0 | 0 | 0.226381 | 0.642951 | 61,14% |
| 5 | 16 | 0.25 | 3 | 25 | 0.226695 | 0.643633 | 60,80% |
| 6 | 16 | 0.5 | 3 | 50 | 0.226761 | 0.643718 | 60,29% |
| 7 | 16 | 0.25 | 5 | 25 | 0.226773 | 0.643747 | 60,29% |
| 8 | 16 | 0.5 | 5 | 50 | 0.226892 | 0.643896 | 60,29% |
| 9 | 16 | 0 | 0 | 0 | 0.226956 | 0.644269 | 61,14% |
| 10 | 32 | 0.25 | 0 | 0 | 0.226973 | 0.644520 | 60,97% |

### Najlepsze hiperparametry

```json
{
    "k_factor": 16.0,
    "initial_rating": 1500.0,
    "elo_scale": 400.0,
    "score_margin_weight": 0.5,
    "form_elo_weight": 0.0,
    "half_life_days": null,
    "form_window": 0
}
```

Wybrana konfiguracja wykorzystuje klasyczne Elo ze współczynnikiem K = 16 i uwzględnia przewagę wygranych map. Zanik ratingu i korekta formy są wyłączone. Mniejszy współczynnik K powoduje, że pojedynczy wynik ma mniejszy wpływ na rating drużyny.

### Porównanie wyników

| Model / okres | Mecze | Brier score ↓ | Log loss ↓ | Accuracy ↑ | Brier skill ↑ |
| --- | ---: | ---: | ---: | ---: | ---: |
| Wybrany wariant – walidacja | 588 | 0.225920 | 0.641898 | 60,97% | 9,63% |
| **Wybrany wariant – test** | **2057** | **0.234663** | **0.661050** | **58,07%** | **6,13%** |
| Klasyczne Elo K=32 – test | 2057 | 0.234774 | 0.661935 | 57,63% | 6,09% |
| Prognoza 50/50 – test | 2057 | 0.250000 | 0.693147 | 50,00% | 0,00% |

### Wnioski

- Dziewięć z dziesięciu najlepszych konfiguracji walidacyjnych wykorzystuje `K=16`. Wszystkie mają wyłączony zanik ratingu.
- Na teście accuracy wzrosło z 57,63% do 58,07% (+0,44 p.p.), Brier spadł o `0,000111`, a log loss o `0,000885` względem klasycznego Elo.
- Brier skill względem 50/50 wyniósł 6,13%. Istotność poprawy względem klasycznego Elo wymaga osobnego sprawdzenia. Okres testowy był już analizowany w pierwszym backteście.

Ranking i konfigurację zapisano w `data/optimization_results.csv` oraz `data/best_params.json`.

## Eksperyment z modelami ML

Benchmark porównuje prognozę 50/50, klasyczne i zoptymalizowane Elo oraz cztery klasyfikatory. Regresja logistyczna i Random Forest używają pełnego zestawu cech, a XGBoost ma wariant z czterema cechami Elo i wariant pełny. Eksperymentalne klasyfikatory zapisują się jako `.pkl`. Agent używa stanu Elo w JSON.

### Cechy przedmeczowe

Każdy wiersz odpowiada jednemu meczowi. `a_won` jest etykietą, a ID meczu i drużyn oraz czasy służą do identyfikacji i podziału danych. W kolumnach cech prefiksy `a_` i `b_` wskazują stronę meczu.

| Grupa | Cechy |
| --- | --- |
| Elo | Ratingi obu drużyn, różnica ratingów i prognoza zwycięstwa A według Elo. Tych czterech kolumn używa wariant XGBoost Elo. |
| Forma | Łączne zwycięstwa i porażki, win rate z ostatnich 5, 10 i 20 meczów, aktualna seria ze znakiem i średnie odchylenie wyniku od prognozy Elo z ostatnich 20 meczów. |
| Mapy | Liczba meczów z pełnym wynikiem map, udział wygranych map ogółem i w ostatnich 20 meczach, średnia różnica map i udział serii wygranych bez straty mapy. |
| Aktywność | Dni od ostatniego meczu ze znanym wynikiem, liczba meczów w ostatnich 7, 30 i 90 dniach oraz łączna liczba rozegranych meczów ze znanym wynikiem. |
| Bezpośrednie spotkania | Liczba spotkań pary, odsetek zwycięstw A i wyniki do trzech ostatnich spotkań. |

Eksport zawiera wynik serii w mapach. Statystyki map wykorzystują mecze z pełnym wynikiem, a przy krótkiej historii okna formy obejmują dostępne spotkania. Dla nowej drużyny liczniki zaczynają od zera, rating od wartości początkowej, a niedostępne statystyki trafiają do CSV jako puste pola. Cechy map opisują wynik całej serii. Statystyki poszczególnych map, rund i zawodników pozostają w planie rozwoju.

### Metodologia

1. **Czas prognozy.** Replay liczy cechy na starcie spotkania z wyników dostępnych ściśle wcześniej. Gdy starty i wyniki mają ten sam znacznik czasu, najpierw powstają prognozy. Własny wynik meczu służy wyłącznie jako etykieta. Spóźniony wynik wpływa na stan po udostępnieniu, a okna formy porządkują znane spotkania według startu.
2. **Konfiguracja Elo dla cech.** `make features` i `make experiment` używają stałego `K=32` od początku historii. Te parametry są znane przed pierwszym spotkaniem, więc do zbioru cech weszły wszystkie 5832 mecze. Zoptymalizowane Elo jest osobnym benchmarkiem z parametrami wybranymi na walidacji.
3. **Podział i dobór parametrów.** Start meczu wyznacza okres, a etykieta z treningu musi być dostępna przed walidacją i etykieta z walidacji przed testem. Regresja i las trenują z imputacją medianą i wskaźnikami braków. Regresja dodatkowo skaluje cechy. Te operacje dopasowuje się na treningu. XGBoost obsługuje braki bezpośrednio. Log loss walidacji rozstrzyga dobór siły regularyzacji regresji, głębokości drzew lasu i XGBoost oraz liczby rund XGBoost. Brier rozstrzyga remis, a XGBoost zatrzymuje się po 25 rundach bez poprawy walidacyjnego log loss.
4. **Symetria.** Trening używa obu kolejności drużyn z odwróconą etykietą. Przy predykcji szansa A jest średnią prognozy dla A i dopełnienia prognozy dla B. Zamiana stron odwraca prawdopodobieństwa.
5. **Ocena.** Test służy do obliczenia metryk i kalibracji wybranych konfiguracji na wspólnych ID. W trakcie okresu testowego ratingi i historia cech nadal aktualizują się po dostępności kolejnych wyników. Parametry klasyfikatorów po walidacji są ustalone.

### Zapis i odczyt klasyfikatorów

`core.ml.load_model(path)` odczytuje estymator, listę kolumn, konfigurację Elo i datę gotowości do prognozowania. `model.predict_proba([row.values])` zwraca szanse zwycięstwa A, a `model.for_history(events, as_of)` tworzy adapter do prognozowania z historii znanej w danej chwili. Wczytuj artefakty z własnych eksperymentów w zgodnym środowisku zależności.

### Wyniki eksperymentów na historii PG

#### Pełny benchmark na 2057 meczach

W `data/history_test.csv` jest 5832 unikalnych meczów. Każdy ma czas dostępności wyniku oszacowany na trzy godziny po starcie. Z walidacją od 1 lipca 2025 r. i testem od 1 stycznia 2026 r. nie odpadł żaden przykład z powodu opóźnionej etykiety. Zakresy podają rzeczywiste czasy rozpoczęcia w UTC.

| Okres | Mecze | Pierwszy start (UTC) | Ostatni start (UTC) |
| --- | ---: | --- | --- |
| Trening | 3187 | 2023-01-10 09:30:00 | 2025-06-22 22:30:00 |
| Walidacja | 588 | 2025-07-14 12:00:00 | 2025-12-14 20:00:00 |
| Test | 2057 | 2026-01-13 14:00:00 | 2026-11-27 11:41:08 |

| Model | Mecze | Accuracy ↑ | Brier ↓ | Log loss ↓ | Brier skill ↑ |
| --- | ---: | ---: | ---: | ---: | ---: |
| 50/50 | 2057 | 50,00% | 0,250000 | 0,693147 | 0,00% |
| Klasyczne Elo `K=32` | 2057 | 57,63% | 0,234774 | 0,661935 | 6,09% |
| Zoptymalizowane Elo | 2057 | 58,07% | 0,234663 | 0,661050 | 6,13% |
| Regresja logistyczna | 2057 | 58,70% | 0,245091 | 0,698021 | 1,96% |
| Random Forest | 2057 | **61,42%** | **0,232036** | **0,656129** | **7,19%** |
| XGBoost (Elo) | 2057 | 59,67% | 0,234097 | 0,660165 | 6,36% |
| XGBoost (pełne cechy) | 2057 | 60,31% | 0,233195 | 0,658538 | 6,72% |

- Random Forest osiągnął najlepszy wynik w każdej metryce testowej, z accuracy o **3,35 p.p.** wyższym od zoptymalizowanego Elo.
- Pełny XGBoost poprawił accuracy względem zoptymalizowanego Elo o **2,24 p.p.** Dodatkowe cechy poprawiły wszystkie cztery wyniki XGBoost względem wariantu z samymi cechami Elo.
- Regresja logistyczna częściej trafiała zwycięzcę niż zoptymalizowane Elo. Wyższe Brier i log loss oraz niższy Brier skill wskazują na słabszą jakość jej prawdopodobieństw.

Wśród klasyfikatorów ML najniższy log loss na walidacji osiągnął XGBoost z cechami Elo (`0,647323`).

**Benchmark jest retrospektywny.** Wszystkie mecze testowe były już analizowane. Poprawę trzeba potwierdzić na nowych spotkaniach z okresem oceny ustalonym przed obejrzeniem wyników. Tabela pochodzi z lokalnego `data/ml/moja_proba/experiment/report.md`. Szczegóły metryk, prognoz i kalibracji są w `data/ml/moja_proba/experiment/ml/`.

#### Wcześniejszy eksperyment listopadowy na 698 meczach

W tym przebiegu zoptymalizowane Elo stanowiło podstawę cech. Mecze sprzed 1 stycznia 2026 r. budowały stan i nie tworzyły wierszy uczących, ponieważ konfigurację ustalono dopiero na granicy tego okresu. Powstało 2057 wierszy cech. Po wykluczeniu jednej etykiety dostępnej po początku walidacji podział objął 1078 meczów treningowych, 280 walidacyjnych i 698 testowych. Walidacja zaczynała się 1 września, a test 1 listopada 2026 r. w UTC. Te 698 meczów stanowi podzbiór pełnego testu. Metryki porównuj w obrębie jednego przebiegu, ponieważ różnią się okresy treningu i oceny oraz konfiguracja cech Elo.

| Model | Log loss walidacja ↓ | Brier test ↓ | Log loss test ↓ | Accuracy test ↑ | Brier skill test ↑ |
| --- | ---: | ---: | ---: | ---: | ---: |
| Zoptymalizowane Elo | 0,666118 | 0,247138 | 0,687107 | 51,36% | 1,14% |
| Regresja logistyczna | 0,667092 | 0,254233 | 0,705666 | 56,30% | −1,69% |
| Random Forest | 0,663458 | 0,244167 | 0,681494 | 55,80% | 2,33% |
| XGBoost (Elo) | 0,661707 | 0,246233 | 0,685369 | 52,29% | 1,51% |
| XGBoost (pełne cechy) | 0,660580 | 0,246358 | 0,685724 | 54,30% | 1,46% |

Pełny XGBoost miał najniższy log loss na walidacji. Random Forest miał najniższy Brier i log loss na teście oraz największą różnicę log loss między treningiem i walidacją (`0,095700`). Różnica ratingów i prawdopodobieństwo Elo zajęły pierwsze dwa miejsca pod względem `gain` w obu wariantach XGBoost. Raport i kalibrację zapisano w `data/ml/study_2026_nov/`.

Aby odtworzyć podział listopadowy po `make setup`, przekaż generatorowi oryginalny `best_params.json` i wybierz nowy katalog wynikowy.

```bash
CS2_DIR=engines/counter_strike_engine
CS2_PY="$CS2_DIR/data/ml/.venv/bin/python"
CS2_OUT="$CS2_DIR/data/ml/listopad_odtworzenie"
"$CS2_PY" -m engines.counter_strike_engine.features "$CS2_DIR/data/history_test.csv" \
    --best-params "$CS2_DIR/data/best_params.json" --output "$CS2_OUT/features.csv" &&
"$CS2_PY" -m engines.counter_strike_engine.training.experiment "$CS2_OUT/features.csv" \
    --validation-from 2026-09-01T00:00:00Z --test-from 2026-11-01T00:00:00Z \
    --output-dir "$CS2_OUT/results"
```

## Aktualny stan projektu

Agent Elo może działać cyklicznie jako proces lub usługa Compose. Dla każdej instancji PG stan ratingów i SQLite przechowują bieżącą historię. Niezależną próbę do oceny buduje monitoring prognoz zapisanych przed przyszłymi meczami. Dane i artefakty z benchmarków pozostają lokalne pod `data/`, zgodnie z regułą repozytoryjnego `.gitignore`.

## Cel projektu

Celem jest silnik CS2 generujący wiarygodne i dobrze skalibrowane prawdopodobieństwa, zintegrowany z PG i porównywany z rynkiem bukmacherskim na tych samych meczach.

### Docelowe metryki

Aktualne wyniki pochodzą z retrospektywnego benchmarku Random Forest na 2057 meczach.

| Metryka | Aktualny najlepszy wynik | Cel krótkoterminowy | Cel długoterminowy |
| --- | ---: | ---: | ---: |
| Accuracy | 61,42% | 63–65% | 68–70% |
| Brier score | 0,232036 | ≤ 0,220 | ≤ 0,200 |
| Log loss | 0,656129 | ≤ 0,630 | ≤ 0,580 |
| Brier skill score | 7,19% | ≥ 12% | ≥ 20% |

To cele badawcze do weryfikacji na nowych danych. Rentowność wymaga osobnej oceny przy rzeczywistych kursach i marży.

### Benchmark rynku bukmacherskiego

Kursy `MARKET_AVG` w PG powstają z prognoz modeli i marży. Do benchmarku rynku potrzebne jest niezależne źródło historycznych kursów na zwycięzcę meczu. Przed integracją trzeba zweryfikować pokrycie, koszt, licencję i znaczniki czasu danych.

- Dopasuj mecze według wspólnego ID albo nazw obu drużyn, czasu i turnieju, uwzględniając odwróconą kolejność stron. Pomiń niejednoznaczne dopasowania i podaj pokrycie próby.
- Wybierz kursy dostępne przed momentem prognozy i znormalizuj prawdopodobieństwa w celu usunięcia marży. Dla dwóch stron `p_A = (1/kurs_A) / (1/kurs_A + 1/kurs_B)`.
- Porównaj rynek i modele na tych samych meczach oraz w tej samej chwili dostępności informacji. Kursy najpierw służą jako punkt odniesienia do oceny prognoz sportowych.

## Dalszy rozwój

1. Rozszerzyć optymalizację hiperparametrów Random Forest i XGBoost.
2. Ujednolicić walidację walk-forward. Lokalny audyt `data/ml/audit_2026/` zawiera pierwsze trzy retrospektywne okna z 2025 r.
3. Sprawdzić ważność cech i przeprowadzić ich selekcję na walidacji.
4. Poprawić kalibrację i zbadać wrażliwość metryk na szacowany czas dostępności wyników.
5. Równolegle zapisywać prognozy kandydatów przed nowymi meczami i oceniać je po rozstrzygnięciu.
6. Wybrać model do wdrożenia na podstawie skuteczności i kalibracji na nowych meczach.

### Rozszerzenie modelu

7. Dodać format meczu (BO1, BO3, BO5) i poziom turnieju.
8. Zintegrować historyczne rankingi Valve Regional Standings (VRS).
9. Rozszerzyć dane o statystyki map i zawodników, w tym zmiany składów przy dostępnym czasie ich publikacji.
10. Porównać jakość prognoz z rynkiem bukmacherskim na wspólnej próbie.

Każdą nową cechę trzeba odtworzyć z informacji znanych przed prognozą i zweryfikować na walidacji. Końcową ocenę przeprowadź na nowym okresie ustalonym przed wyborem modelu.

### Docelowy tryb produkcyjny

Elo obsługuje bieżącą ścieżkę w PG. Następny etap to wspólny monitoring kandydatów ML i Elo, a ewentualne przełączenie agenta zależy od wyników z nowych spotkań.

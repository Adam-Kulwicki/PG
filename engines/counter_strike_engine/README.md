# CS Prediction Engine

Silnik predykcyjny meczów Counter-Strike 2 oparty na systemie rankingowym Elo. Projekt pozwala pobierać historię z backendu PG, oceniać i stroić Elo na lokalnym CSV oraz generować prognozy dla przyszłych meczów z aktualnego terminarza PG.

## Zaimplementowane funkcjonalności

- **Import danych historycznych** – pobieranie zakończonych meczów CS2 przez REST API backendu PG, z paginacją, walidacją i zapisem do CSV.
- **Klasyczne Elo** – każda nowa drużyna zaczyna z ratingiem 1500. Rating jest aktualizowany po udostępnieniu wyniku meczu (domyślnie K = 32).
- **Rating decay** – podczas nieaktywności rating drużyny stopniowo zbliża się do 1500. Okres półtrwania jest konfigurowalny.
- **Score margin** – przewaga w liczbie wygranych map wpływa na wielkość zmiany ratingu, np. przy domyślnej wadze 0,5 wynik 2:0 powoduje o 25% większą zmianę niż 2:1 przy tych samych ratingach i zwycięzcy.
- **Forma drużyny** – korekta prognozy na podstawie ostatnich N meczów i różnicy pomiędzy rzeczywistymi wynikami a oczekiwaniami klasycznego Elo.
- **Backtesting** – chronologiczne odtwarzanie historii. Prognozy powstają w momencie rozpoczęcia meczu, a ratingi są aktualizowane dopiero po udostępnieniu wyniku, co ogranicza ryzyko wykorzystania przyszłych wyników. Gdy czas dostępności wyniku nie jest znany, symulacja korzysta z jawnie oznaczonego przybliżenia.
- **Ocena modeli** – porównanie klasycznego Elo, Elo z zanikiem ratingu, prognozy 50/50 i opcjonalnie wariantu rozszerzonego o formę lub przewagę map.
- **Raportowanie** – zapis prognoz do CSV oraz wyświetlanie metryk Brier score i log loss w terminalu.
- **Optymalizacja hiperparametrów** – porównywanie konfiguracji Elo na chronologicznym okresie walidacyjnym, wybór najlepszej konfiguracji i ocena na późniejszym okresie testowym. Wyniki eksperymentu obejmują również accuracy oraz Brier skill score.
- **Lokalne prognozy nowych meczów** – trening na wynikach znanych przed zadaną chwilą, zapis stanu Elo i odczyt terminarza CS2 z PG. Wyniki prognoz można zapisać jako CSV lub JSON.
- **Aktualizacja i monitoring** – cykliczna synchronizacja wyników z PG, przyrostowa aktualizacja Elo i ocena prognoz zapisanych przed rzeczywistymi meczami.
- **Testy automatyczne** – weryfikacja obliczeń Elo, metryk, chronologii, wyboru hiperparametrów i zgodności z wcześniejszym raportowaniem.

## Struktura modułu

```text
counter_strike_engine/
├── __init__.py
├── README.md
├── dataloader.py
├── data/
├── core/
│   ├── __init__.py
│   ├── elo.py
│   └── model.py
├── training/
│   ├── __init__.py
│   ├── train.py
│   └── optimize.py
├── evaluation/
│   ├── __init__.py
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
    ├── test_live.py
    ├── test_monitor.py
    ├── test_optimize.py
    └── test_update.py
```

| Plik | Opis |
| --- | --- |
| `dataloader.py` | Pobieranie i walidacja historii meczów z API backendu PG oraz eksport do CSV. |
| `core/elo.py` | Obliczanie prawdopodobieństwa wygranej, aktualizacja ratingów, zanik ratingu i korekta formy. |
| `core/model.py` | Wspólny stan Elo oraz operacje na ratingach i formie używane przez replay, trening i predykcje. |
| `evaluation/replay.py` | Wczytywanie i walidacja CSV, odtwarzanie historii, generowanie prognoz i końcowego rankingu. |
| `evaluation/report.py` | Porównywanie wariantów modelu, obliczanie metryk i eksport raportu CSV. |
| `training/optimize.py` | Przeszukiwanie konfiguracji modelu, ocena walidacyjna i testowa, zapis wyników oraz najlepszych hiperparametrów. |
| `training/train.py` | Trening Elo z wybranymi parametrami i zapis pełnego stanu do JSON. |
| `runtime/predict.py` | Pobieranie terminarza, obliczanie prawdopodobieństw i kursów bez marży, lokalny eksport oraz opcjonalna publikacja prawdopodobieństw w PG. |
| `runtime/update.py` | Synchronizacja wyników, obsługa korekt i bezpieczny zapis zaktualizowanego stanu. |
| `runtime/agent.py` | Cykliczna aktualizacja, generowanie i archiwizacja prognoz, opcjonalna publikacja przez REST. |
| `evaluation/monitor.py` | Archiwum SQLite i raport skuteczności prognoz przedmeczowych. |
| `tests/test_optimize.py` | Automatyczne testy jednostkowe, integracyjne i regresyjne modelu, metryk oraz procesu optymalizacji. |
| `tests/test_live.py` | Testy zapisu i odczytu stanu, granic czasowych treningu, prognoz oraz kursów i eksportu. |
| `tests/test_update.py`, `tests/test_agent.py`, `tests/test_monitor.py` | Testy chronologii aktualizacji, awarii, restartu, archiwum i oceny prognoz. |

### Jak moduły współpracują

- **Trening i backtest**. `dataloader.py` zapisuje historię w `data/`. `training/train.py` oraz `training/optimize.py` korzystają z chronologicznego odtwarzania zdarzeń w `evaluation/replay.py` i ze stanu Elo z `core/model.py`. Optymalizator zapisuje wybraną konfigurację w `best_params.json`, a trening tworzy `model_state.json` z ratingami.
- **Bieżące prognozy**. `runtime/agent.py` najpierw aktualizuje stan przez `runtime/update.py`, potem liczy prognozy przez `runtime/predict.py`. `evaluation/monitor.py` zapisuje je w SQLite i ocenia po rozstrzygnięciu meczów. Opcjonalna publikacja do PG następuje po zapisie w archiwum.

## Wymagania

- Python 3.9 lub nowszy.
- Brak dodatkowych bibliotek – moduły korzystają z biblioteki standardowej Pythona.

## Format danych wejściowych

Historia meczów powinna być zapisana w pliku CSV, np. `history.csv`:

```csv
match_id,starts_at,result_available_at,team_a_id,team_b_id,winner_team_id,maps_won_a,maps_won_b
1,2026-01-01T12:00:00Z,2026-01-01T14:00:00Z,team_a,team_b,team_a,2,0
2,2026-01-02T12:00:00Z,2026-01-02T14:00:00Z,team_a,team_b,team_b,1,2
```

Identyfikator meczu musi być unikalny, daty muszą zawierać strefę czasową, a wynik musi być dostępny po rozpoczęciu meczu. Kolumny `maps_won_a` i `maps_won_b` są opcjonalne; umożliwiają użycie mechanizmu score margin. Dataloader zapisuje dodatkowo `season`, `game_version` i `result_time_source`. Ostatnia kolumna wskazuje, czy czas dostępności wyniku pochodzi z API (`reported`), czy jest szacowany (`estimated`).

## Uruchamianie

Poniższe przykłady uruchamiaj z katalogu `engines/` w repozytorium PG. Dataloader i predict wymagają dostępu do backendu zawierającego mecze CS2. Replay, report, optimize i train działają offline. Testy automatyczne korzystają z własnych danych.

Z głównego katalogu PG dodaj `engines.` na początku nazwy modułu i `engines/` na początku ścieżek do danych. Na przykład pomoc agenta wyświetlisz poleceniem `python3 -m engines.counter_strike_engine.runtime.agent --help`.

### Pobranie historii meczów

```bash
python3 -m counter_strike_engine.dataloader \
    --api-url http://localhost:3000 \
    --output counter_strike_engine/data/history_test.csv \
    --result-delay-hours 3
```

Adres `--api-url` można zastąpić adresem zdalnego backendu PG zawierającego dane CS2. Nie trzeba uruchamiać lokalnego Dockera, jeśli korzysta się ze zdalnego backendu. W przypadku lokalnej instancji bez danych CS2 może być potrzebna konfiguracja importera, w tym klucza `PANDASCORE_API_KEY`.

Dataloader pobiera strony po maksymalnie 500 rekordów z endpointu `/api/v1/matches` z filtrami `sport=CS2` i `status=FINISHED`. Eksport obejmuje mecze z rozpoznanym zwycięzcą. Brak danych lub niepoprawne rekordy objęte walidacją powodują zakończenie z błędem bez zastąpienia dotychczasowego pliku.

| Argument | Opis |
| --- | --- |
| `--api-url` | Bazowy adres backendu (domyślnie `http://localhost:3000`). |
| `--output` | Ścieżka do wynikowego CSV (wymagana). |
| `--result-delay-hours` | Szacowany czas od rozpoczęcia meczu do dostępności wyniku, używany tylko przy braku tej informacji w API. |
| `--date-from`, `--date-to` | Opcjonalne granice przedziału dat rozpoczęcia meczów. Obie są włączne i wymagają ISO 8601 ze strefą czasową. |

Wartość 3 godzin jest założeniem testowym, a nie zmierzonym czasem trwania wszystkich meczów.

### Klasyczne Elo

```bash
python3 -m counter_strike_engine.evaluation.replay counter_strike_engine/data/history_test.csv
```

### Elo z zanikiem ratingu, przewagą map i formą

```bash
python3 -m counter_strike_engine.evaluation.replay counter_strike_engine/data/history_test.csv \
    --half-life-days 90 --score-margin --form-window 5
```

Program wyświetla prognozy dla kolejnych meczów, faktycznych zwycięzców i końcowy ranking drużyn.

### Porównanie modeli i zapis raportu

```bash
python3 -m counter_strike_engine.evaluation.report counter_strike_engine/data/history_test.csv \
    --test-from 2026-01-01T00:00:00Z \
    --half-life-days 90 --score-margin --form-window 5 \
    --output counter_strike_engine/data/predictions.csv
```

| Argument | Opis |
| --- | --- |
| `--half-life-days` | Okres półtrwania odchylenia ratingu od 1500, w dniach. |
| `--score-margin` | Włącza uwzględnianie przewagi map przy aktualizacji Elo. |
| `--form-window` | Liczba ostatnich meczów uwzględnianych w formie (0 wyłącza). |
| `--test-from` | Początek okresu ocenianego w raporcie (z pełnej wcześniejszej historii budowane są ratingi). |
| `--output` | Ścieżka do wynikowego pliku CSV. |

### Optymalizacja hiperparametrów

Optymalizacja pozwala porównać wartości K-factor, okres półtrwania ratingu, wagę przewagi map oraz parametry formy drużyny. Każda konfiguracja jest oceniana na tym samym okresie walidacyjnym. Najlepszy wariant porównuje się później z klasycznym Elo i prognozą 50/50 na meczach testowych.

Dostępne argumenty aktualnej wersji modułu można wyświetlić poleceniem:

```bash
python3 -m counter_strike_engine.training.optimize --help
```

Przykładowy przebieg eksperymentu (daty i opcje należy dopasować do posiadanej historii oraz aktualnego interfejsu programu):

```bash
python3 -m counter_strike_engine.training.optimize \
    counter_strike_engine/data/history_test.csv \
    --validation-from 2025-07-01T00:00:00Z \
    --test-from 2026-01-01T00:00:00Z \
    --metric log-loss \
    --output counter_strike_engine/data/optimization_results.csv \
    --best-output counter_strike_engine/data/best_params.json
```

W procesie oceny rozróżniamy trzy okresy:

- **Training** – wcześniejsze mecze wykorzystywane do zbudowania początkowych ratingów.
- **Validation** – mecze służące do wyboru hiperparametrów.
- **Test** – późniejsze mecze wykorzystywane do oceny wybranego wariantu, a nie do doboru jego parametrów.

W każdym okresie Elo może aktualizować ratingi po dostępności kolejnych wyników. Jest to symulacja działania modelu w czasie, a nie jednorazowe trenowanie na całym zbiorze. Każda konfiguracja rozpoczyna od niezależnego stanu, a historia jest wczytywana i sortowana raz. Do metryk walidacyjnych wchodzą tylko mecze rozpoczęte w okresie walidacji, których wyniki były dostępne **przed** granicą okresu testowego. Po wyborze parametrów wybrany model jest oceniany na późniejszych meczach.

#### Domyślna przestrzeń hiperparametrów

| Argument | Domyślne wartości |
| --- | --- |
| `--k-factors` | `16,32,48,64` |
| `--half-life-days` | `none,60,90,180` |
| `--score-margin-weights` | `0,0.25,0.5` |
| `--form-windows` | `0,3,5` |
| `--form-elo-weights` | `25,50` |

Domyślna siatka obejmuje 240 unikalnych konfiguracji (4 × 4 × 3 × 5). Dla wyłączonej formy (`form_window=0` lub `form_elo_weight=0`) redundantne kombinacje są scalane. `none` wyłącza zanik ratingu, a zerowa waga przewagi map wyłącza score margin. Listy wartości można zmieniać z terminala.

| Pozostały argument | Opis |
| --- | --- |
| `--validation-from` | Początek walidacji (włącznie); wymagana data ISO 8601 ze strefą czasową. |
| `--test-from` | Początek testu (włącznie); musi być późniejszy od początku walidacji. |
| `--metric` | Kryterium wyboru: `log-loss` (domyślnie), `brier` lub `brier-score`. |
| `--output` | Ścieżka do CSV z rankingiem konfiguracji. |
| `--best-output` | Ścieżka do JSON z najlepszą konfiguracją i metadanymi eksperymentu. |

| Plik wynikowy | Opis |
| --- | --- |
| `data/optimization_results.csv` | Wyniki porównywanych konfiguracji na walidacji. |
| `data/best_params.json` | Najlepsze hiperparametry, metryki walidacyjne i testowe, okresy oraz ustawienia eksperymentu. Nie zawiera wytrenowanego stanu ratingów drużyn. |

### Trening modelu i prognozy nadchodzących meczów

Do prognoz używaj historii i terminarza z tej samej bazy PG. Identyfikatory meczów i drużyn są lokalne dla bazy. Polecenia poniżej odświeżają historię z tej samej instancji, zachowując dotychczasowy plik do backtestu.

```bash
python3 -m counter_strike_engine.dataloader \
    --api-url http://malinka.adamkulwicki.pl:53000 \
    --output counter_strike_engine/data/history_pg.csv \
    --result-delay-hours 3

python3 -m counter_strike_engine.training.train counter_strike_engine/data/history_pg.csv \
    --best-params counter_strike_engine/data/best_params.json \
    --output counter_strike_engine/data/model_state.json

python3 -m counter_strike_engine.runtime.predict \
    --api-url http://malinka.adamkulwicki.pl:53000 \
    --model-state counter_strike_engine/data/model_state.json \
    --output counter_strike_engine/data/upcoming_predictions.csv
```

`train` wczytuje konfigurację z `best_params.json` i przetwarza wyniki o `result_available_at` wcześniejszym niż granica treningu. Domyślna granica to chwila uruchomienia w UTC. Opcja `--as-of` przyjmuje datę ISO 8601 ze strefą czasową. Plik `model_state.json` zawiera parametry, granicę treningu, ratingi i daty aktualizacji, stan formy, ID i czasy przetworzonych wyników oraz próbkę meczów kontrolnych. Trening odtwarza historię od początku, a wynik służy do generowania prognoz.

`predict` weryfikuje mecze kontrolne przez [REST API backendu PG](../../backend/README_backend.md#get-apiv1matchesid). Jeśli dane kontrolne różnią się od zapisanych w stanie, ponów eksport i trening z bazą używaną przez `predict`. Terminarz jest pobierany przez [`GET /api/v1/matches`](../../backend/README_backend.md#get-apiv1matches) z filtrami `sport=CS2`, `status=SCHEDULED`, `date_from` oraz paginacją `limit` i `offset`. Do prognoz trafiają mecze z dwiema ustalonymi drużynami, rozpoczynające się po chwili wygenerowania prognozy.

W tabeli `*` oznacza drużynę bez historii, dla której model używa ratingu początkowego. Dla każdej strony kurs dziesiętny bez marży wynosi `1/p`. Zmień rozszerzenie na `.json` lub podaj `--format json`, aby zapisać JSON. Plik zawiera ID i nazwy drużyn, czas rozpoczęcia meczu, moment prognozy, prawdopodobieństwa i kursy. Domyślne uruchomienie `predict` wyświetla tabelę i zapisuje prognozy lokalnie, jeśli podano `--output`.

### Wysłanie prawdopodobieństw do PG

Dodaj `--publish`, aby zapisać prognozy w tej samej instancji PG, z której pobrano terminarz.

```bash
python3 -m counter_strike_engine.runtime.predict \
    --api-url http://malinka.adamkulwicki.pl:53000 \
    --publish
```

Silnik wykonuje [`POST /api/v1/predictions`](../../backend/README_backend.md#post-apiv1predictions) dla każdego meczu przed startem. Wysyła `match_id`, nazwę `Elo_CS2`, wersję `1.0` oraz liczby od 0 do 1 w polach `prob_home`, `prob_away` i `prob_draw` (0 dla CS2). Pola odpowiadają kolejno drużynie gospodarzy, gościom i remisowi. PG sam wylicza kursy `MARKET_AVG` z marżą. Ponowna publikacja aktualizuje predykcję tego samego modelu dla danego meczu.

### Aktualizacja ratingów

```bash
python3 -m counter_strike_engine.runtime.update \
    --api-url http://malinka.adamkulwicki.pl:53000
```

`update` odczytuje wszystkie strony meczów CS2, dzięki czemu wykrywa także starsze korekty i jawnie wycofane wyniki. Każdy mecz ma w stanie jeden wynik. Identyczny wynik z kolejnego odczytu nie powoduje aktualizacji Elo. Gdy API nie podaje czasu dostępności, nowy wynik staje się dostępny w chwili pierwszego odczytu. Jeżeli backend podał wcześniejszy czas, który zmienia kolejność znanych wyników, silnik odtwarza stan z lokalnej historii. Korekta treści wyniku powoduje odtworzenie stanu z poprawionym wynikiem dostępnym od chwili odczytania korekty.

Stan w wersji 2 zapisuje historię przetworzonych wyników obok ratingów. Przy pierwszej aktualizacji starszego stanu podaj przez `--history` CSV użyty do jego treningu. Domyślna ścieżka to `data/history_pg.csv` w katalogu silnika. Silnik sprawdza zgodność odtworzonego stanu przed migracją. Przy zmianie identyfikatorów w PG pobierz historię z bieżącej instancji i ponownie uruchom `train`. Możesz wskazać odrębny plik przez `--model-state`.

### Cykliczne działanie agenta

```bash
# Jeden cykl z tabelą prognoz w terminalu
python3 -m counter_strike_engine.runtime.agent \
    --api-url http://malinka.adamkulwicki.pl:53000 \
    --dry-run --once

# Ciągłe działanie co 300 sekund po zakończeniu poprzedniego cyklu
python3 -m counter_strike_engine.runtime.agent \
    --api-url http://malinka.adamkulwicki.pl:53000 \
    --dry-run --interval-seconds 300
```

W trybie `--dry-run`, który jest też domyślny, agent pobiera dane przez GET, zapisuje lokalny stan i archiwum. Możesz wskazać kopię stanu przez `--model-state` i osobne archiwum przez `--monitor-db`. Zatrzymaj pętlę skrótem Ctrl+C. Kolejne uruchomienie wczyta zapisany stan, a po błędzie agent ponowi cały cykl z wydłużaną przerwą.

Opcja `--publish` włącza wysyłkę do PG przez istniejący endpoint REST po lokalnym zapisie prognoz. Protokół `/ws/agent` służy agentom obstawiającym. Silnik predykcyjny pobiera terminarz i wyniki oraz publikuje prawdopodobieństwa przez REST.

### Uruchomienie w Dockerze (Docker Compose / GHCR)

Agent obsługuje opcję `--bootstrap` (oraz zmienne środowiskowe `CS2_API_URL`, `CS2_BOOTSTRAP`, `CS2_PUBLISH`, `CS2_INTERVAL_SECONDS`, `CS2_RESULT_DELAY_HOURS`). Gdy plik `model_state.json` nie istnieje, agent automatycznie pobiera historię z backendu, buduje początkowy stan Elo (z `best_params.json`, jeśli jest obecny, lub z domyślnej konfiguracji `K=16, score_margin=0.5`) i przechodzi do normalnych cykli z ponawianiem po błędach startu.

W głównym [docker-compose.yml](../../docker-compose.yml) usługa `cs2-engine` korzysta z obrazu wieloarchitekturowego `ghcr.io/adam-kulwicki/bankrut-cs2-engine` (`linux/amd64`, `linux/arm64`), startuje automatycznie z backendem i zapisuje pliki stanu (`model_state.json`, `history_pg.csv`, `monitor.sqlite3`) w katalogu `./data/cs2` obok `docker-compose.yml`.

```bash
# Pobranie i uruchomienie na serwerze (bez klonowania repozytorium)
docker compose pull cs2-engine
docker compose up -d --no-build
docker compose logs -f cs2-engine
```

Po wyczyszczeniu lub wymianie bazy PostgreSQL usuń plik `./data/cs2/model_state.json` i zrestartuj kontener `cs2-engine`, aby automatycznie odbudował stan dla nowych identyfikatorów meczów.

### Monitoring rzeczywistych prognoz

```bash
python3 -m counter_strike_engine.evaluation.monitor \
    --api-url http://malinka.adamkulwicki.pl:53000
```

Agent dopisuje każdą prognozę do `data/monitor.sqlite3`, razem z czasem wygenerowania, datą startu z terminarza, wersją i konfiguracją modelu. Po wykryciu wyniku agent automatycznie aktualizuje raport. Można go także odczytać offline poleceniem `monitor`, używając tego samego adresu PG i wskazując `--db`, jeśli archiwum powstało pod inną ścieżką. Po wymianie bazy PG i zmianie ID użyj osobnego archiwum.

Do oceny wchodzi **ostatnia zapisana prognoza sprzed startu**, zgodna z ID meczu i parą drużyn. Musi poprzedzać start zarówno według planu znanego przy prognozie, jak i według rekordu zakończonego meczu. Przy jednakowym czasie wygrywa późniejszy zapis. Korekty zmieniają rozstrzygnięcie używane w raporcie. Archiwum zachowuje wcześniejsze prognozy.

Raport grupuje wybrane prognozy według konfiguracji i wersji. Liczy accuracy, Brier score, log loss oraz Brier skill score względem 50/50. Kalibracja porównuje średnią prognozowaną szansę drużyny A z odsetkiem jej wygranych w każdym z dziesięciu przedziałów. Ocena zaczyna zbierać próbę od rzeczywistych prognoz zapisanych przez agenta.

PG zwraca bieżący stan meczów i filtruje po dacie startu. Do wydajnego pobierania samych zmian przydałby się czas udostępnienia wyniku oraz kursor zmian oparty na `updated_at` i ID meczu, obejmujący korekty i wycofania. Obecna pętla pobiera pełną listę meczów CS2 raz na cykl.

## Testy automatyczne

Moduł `tests/test_optimize.py` zawiera 9 metod testowych wykorzystujących bibliotekę `unittest`. Testy korzystają z kontrolowanych, sztucznych danych i tymczasowych plików CSV/JSON; nie wymagają połączenia z API, Dockera ani rzeczywistej historii CS2.

| Test | Zakres |
| --- | --- |
| `test_configurable_elo_functions` | Poprawność obliczeń Elo, zaniku ratingu, formy i przewagi map przy różnych parametrach. |
| `test_configurable_replay_preserves_default_state` | Niezależność przebiegów replay i zachowanie wartości domyślnych. |
| `test_equal_timestamp_filters_and_streams_predictions` | Kolejność zdarzeń o jednakowym czasie, filtrowanie i przekazywanie prognoz do funkcji zwrotnej. |
| `test_metrics_and_half_credit_for_ties` | Brier score, log loss, accuracy, Brier skill score oraz rozliczanie prognoz 50/50. |
| `test_validation_selection_is_independent_of_test_outcomes` | Zmiana wyników testowych nie wpływa na ranking walidacyjny ani wybrane parametry. |
| `test_result_available_at_test_start_is_excluded_from_validation` | Wykluczenie z walidacji wyników dostępnych na granicy testu lub później. |
| `test_validation_metric_changes_the_selected_configuration` | Wybór konfiguracji według wskazanej metryki. |
| `test_empty_training_period_is_rejected` | Odrzucenie pustego okresu treningowego bez generowania plików wynikowych. |
| `test_default_report_matches_previous_forecasts_and_metrics` | Test regresyjny prognoz i metryk wcześniejszego raportowania. |

### Uruchamianie testów

Moduł `tests/test_live.py` uzupełnia testy o chronologię treningu, zgodność z replay, zapis i odczyt stanu Elo, prognozy dla nowych drużyn, obliczanie kursów, eksport, kontrolę ID meczów oraz publikację prawdopodobieństw.

Testy aktualizacji, agenta i monitoringu sprawdzają m.in. powtórzone, opóźnione i skorygowane wyniki, zachowanie stanu po awarii oraz wybór prognozy przy zmianie daty rozpoczęcia.

Z katalogu `engines/` uruchom testy poleceniem

```bash
python3 -m unittest discover -s counter_strike_engine/tests -t . -v
```

Z głównego katalogu PG użyj polecenia

```bash
python3 -m unittest discover -s engines/counter_strike_engine/tests -t engines -v
```

`training/optimize.py` mierzy skuteczność i wybiera hiperparametry na historycznych meczach, natomiast `tests/test_optimize.py` weryfikuje poprawność implementacji. Wyniki skuteczności na rzeczywistych danych podano w dalszych sekcjach, nie są one wynikami testów `unittest`.

## Ocena skuteczności

- **Brier score** – średni kwadrat różnicy pomiędzy przewidywanym prawdopodobieństwem wygranej a rzeczywistym wynikiem.
- **Log loss** – średnia wartość ujemnego logarytmu prawdopodobieństwa przypisanego faktycznemu zwycięzcy. Mocniej karze błędne prognozy o wysokiej pewności.

- **Accuracy** – średni wynik wskazań zwycięzcy: poprawne wskazanie otrzymuje 1 punkt, błędne 0, a predykcja dokładnie 50/50 otrzymuje 0,5 punktu niezależnie od wyniku meczu.
- **Brier skill score (BSS)** – względna redukcja Brier score względem modelu odniesienia. Dla prognozy 50/50: `BSS = 1 - Brier / 0.25`. Dodatni wynik oznacza poprawę względem tego punktu odniesienia.
- **Kalibracja prawdopodobieństw (planowana)** – sprawdzenie, czy np. drużyny z przewidywaną szansą 70% faktycznie wygrywają około 70% takich spotkań.

Dla Brier score i log loss niższy wynik oznacza lepszą jakość prognoz. Dla accuracy i Brier skill score wyższy wynik jest lepszy. Punktem odniesienia jest model przypisujący obu drużynom po 50% szans (Brier score = 0,25; log loss ≈ 0,6931). W dalszym rozwoju ważniejszym punktem odniesienia będzie rynek bukmacherski oceniany na tych samych meczach.

## Wyniki pierwszego backtestu na rzeczywistych danych

W teście integracyjnym pobrano 5832 zakończone mecze CS2 ze zdalnego backendu PG. Raport objął 2057 meczów rozpoczynających się od 1 stycznia 2026 r. (UTC). Wcześniejsze mecze posłużyły do inicjalizacji ratingów, a w okresie oceny ratingi były nadal aktualizowane po dostępności kolejnych wyników (backtest kroczący).

Parametry: K = 32, rating początkowy = 1500, okres półtrwania = 90 dni, okno formy N = 5, szacowane opóźnienie wyniku = 3 godziny (jeśli brak czasu z API).

| Model | Brier score ↓ | Log loss ↓ |
| --- | ---: | ---: |
| **Klasyczne Elo** | **0.234774** | **0.661935** |
| Elo z zanikiem (90 dni) | 0.240964 | 0.674519 |
| 50/50 | 0.250000 | 0.693147 |
| Elo + zanik + wynik map + forma N=5 | 0.241512 | 0.675473 |

Klasyczne Elo osiągnęło najlepsze wyniki w obu metrykach: redukcję Brier score o 6,09% oraz log loss o 4,50% względem prognozy 50/50. Wszystkie warianty Elo przewyższyły punkt odniesienia, ale rozszerzenia w testowanej konfiguracji nie poprawiły klasycznego Elo.

Wyniki są wstępne. Nie pozwalają ocenić osobnego wpływu formy i przewagi map, ponieważ raport testuje je łącznie z zanikiem. Nie zweryfikowano udziału szacowanych czasów dostępności wyników ani wpływu założonego opóźnienia na ocenę. Metryki nie określają bezpośrednio odsetka poprawnie wytypowanych zwycięzców ani rentowności predykcji.

## Wyniki optymalizacji modelu (optimize.py)

Po pierwszym backteście przeprowadzono optymalizację hiperparametrów na 588 meczach walidacyjnych. Wybrany wariant oceniono następnie na 2057 meczach z okresu od 1 stycznia do 27 listopada 2026 r. Cały eksport historii zawierał 5832 mecze. Optymalizacja i ocena zajęły 5,45 s w środowisku testowym.

Poniżej przedstawiono wyniki eksperymentu wykonanego przez `training/optimize.py`, na podstawie zapisanego logu terminala. Dokładna data rozpoczęcia okresu walidacyjnego nie została podana w logu; przykładowe daty w instrukcji uruchamiania nie muszą odpowiadać temu eksperymentowi.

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

- Dziewięć z dziesięciu najlepszych konfiguracji walidacyjnych wykorzystuje K = 16, a wszystkie mają wyłączony zanik ratingu.
- Najlepszy wariant na walidacji uzyskał Brier score 0.225920 i log loss 0.641898. Nie miał najwyższego accuracy, dlatego wyboru nie należy opierać wyłącznie na liczbie poprawnie wskazanych zwycięzców.
- Na zbiorze testowym accuracy wzrosło z 57,63% do 58,07% (+0,44 punktu procentowego), Brier score spadł o 0.000111, a log loss o 0.000885 względem klasycznego Elo.
- Wybrany model zmniejszył Brier score o 6,13% względem prognozy 50/50. Poprawa względem klasycznego Elo jest jednak niewielka i nie wykazano jej istotności statystycznej.
- Okres testowy był wcześniej analizowany podczas pierwszego backtestu. Jest to ocena retrospektywna, a nie całkowicie niezależny test na wcześniej niewidzianych danych. Wynik walidacyjny pochodzi z innego okresu i nie jest bezpośrednio porównywalny z wynikiem testowym.
- Dalszego wzrostu jakości należy szukać przede wszystkim w nowych danych, lepszych cechach wejściowych i poprawnej kalibracji, zamiast zakładać, że kolejne strojenie samego Elo zapewni istotny wzrost skuteczności.

Wyniki zapisano w `data/optimization_results.csv` i `data/best_params.json`.

## Aktualny stan projektu

Silnik obsługuje eksperymenty na powtarzalnej historii i lokalne prognozy nowych spotkań. Replay buduje ratingi w pamięci, report zapisuje prognozy historyczne i metryki, a optimize wybiera konfigurację. Train zapisuje stan modelu po przetworzeniu historii, a predict używa tego stanu z bieżącym terminarzem PG. Agent automatyzuje aktualizację i zapis prognoz, a monitor ocenia je po rozstrzygnięciu.

Reguła `data/` w repozytoryjnym `.gitignore` obejmuje historię, hiperparametry, stan modelu i pliki z prognozami.

## Cel projektu

Celem projektu jest stworzenie silnika predykcyjnego CS2 generującego wiarygodne i dobrze skalibrowane prawdopodobieństwa wyników profesjonalnych meczów, konkurencyjnego względem prognoz rynku bukmacherskiego oraz zintegrowanego z backendem PG.

Model powinien przede wszystkim prawidłowo szacować prawdopodobieństwo wygranej. Docelowo nowe wyniki będą automatycznie aktualizowały stan i uruchamiały publikację prognoz.

### Docelowe metryki

| Metryka | Aktualny wynik testowy | Cel krótkoterminowy | Cel ambitny |
| --- | ---: | ---: | ---: |
| Accuracy ↑ | 58,07% | 63% | 68–70% |
| Brier score ↓ | 0.234663 | ≤ 0.220 | ≤ 0.200 |
| Log loss ↓ | 0.661050 | ≤ 0.630 | ≤ 0.580 |
| Brier skill score ↑ (względem 50/50) | 6,13% | ≥ 12% | ≥ 20% |
| Kalibracja | Nieoceniona | Zmierzyć | Dobra kalibracja na nowych danych, porównywalna z rynkiem |
| Benchmark rynku | Brak | Zbudować | Dorównać rynkowi lub uzyskać lepsze metryki |

Wartości docelowe są założeniami badawczymi projektu, a nie zweryfikowanymi średnimi branżowymi ani progami rentowności. Ostateczne kryterium sukcesu to porównanie z rynkiem na tych samych meczach, przy tej samej dostępności informacji, oraz stabilność wyników na nowych danych. Samo osiągnięcie określonego accuracy nie gwarantuje rentowności.

### Benchmark rynku bukmacherskiego

Pierwszym krokiem jest ustalenie, czy backend PG udostępnia historyczne kursy przedmeczowe, zewnętrzne identyfikatory meczów, nazwy drużyn i znaczniki czasu. Jeżeli danych brakuje, należy sprawdzić dostępność zewnętrznych API (np. [OddsPapi](https://oddspapi.io/) lub PandaScore) oraz historycznych zbiorów danych. Integracja wymaga weryfikacji pokrycia meczów, kosztów, limitów i warunków licencyjnych. Żaden dostawca nie został jeszcze wybrany ani zintegrowany.

Planowany moduł `market_benchmark.py` powinien:

- Dopasowywać mecze z różnych źródeł na podstawie wspólnego ID lub nazw drużyn, czasu i turnieju, uwzględniając odwróconą kolejność uczestników.
- Odrzucać niejednoznaczne dopasowania oraz raportować pokrycie danych i potencjalny błąd selekcji próby.
- Uwzględniać tylko kursy na zwycięzcę całego meczu dostępne przed zdefiniowanym momentem prognozy.
- Przeliczać kursy dziesiętne na prawdopodobieństwa i normalizować je w celu usunięcia marży (dla dwóch stron: `p_A = (1/kurs_A) / (1/kurs_A + 1/kurs_B)`).
- Porównywać klasyczne Elo, zoptymalizowane Elo i rynek na identycznych meczach za pomocą accuracy, Brier score, log loss i analizy kalibracji.

Kursy mają początkowo służyć jako niezależny punkt odniesienia, nie jako cecha wejściowa modelu. Pozwoli to zmierzyć jakość predykcji na podstawie samych danych sportowych.

## Dalszy rozwój

| Etap | Zadanie | Status |
| --- | --- | --- |
| 1 | Klasyczne Elo, rating decay, score margin i forma | Zaimplementowane |
| 2 | Backtesting i raportowanie metryk | Zaimplementowane |
| 3 | Pobieranie danych z backendu PG | Zaimplementowane |
| 4 | Optymalizacja hiperparametrów i testy automatyczne | Wykonana pierwsza optymalizacja; testy zaimplementowane |
| 5 | Weryfikacja jakości danych i dostępności czasów wyników | Planowane |
| 6 | Historyczne kursy i benchmark rynku | Planowane – następny priorytet |
| 7 | Walk-forward validation, kalibracja i mocniejsze modele odniesienia | Planowane |
| 8 | Rozszerzenie danych i cech wejściowych | Planowane |
| 9 | Rozszerzone modele predykcyjne | Planowane |
| 10 | Zapis stanu modelu i predykcje przyszłych spotkań | Zaimplementowane lokalnie |
| 11 | Automatyczne aktualizacje, agent i monitoring | Zaimplementowane lokalnie |

### Rozszerzenie modelu

Po zbudowaniu benchmarku rynku planowane jest sprawdzenie następujących cech, zależnie od dostępności danych historycznych:

- Elo osobno dla poszczególnych map i statystyki map oraz rund.
- Historyczne rankingi drużyn (HLTV, Valve VRS).
- Składy drużyn, zmiany zawodników i ich indywidualne statystyki.
- Format meczu (BO1, BO3, BO5) oraz poziom turnieju.
- Regresja logistyczna i modele drzewiaste, np. XGBoost lub LightGBM, porównywane z Elo na identycznych podziałach czasowych.

Należy zachować tylko rozszerzenia, których wpływ na jakość predykcji został potwierdzony na walidacji. Wszelkie dane wejściowe muszą być dostępne przed momentem predykcji, aby ograniczyć data leakage. W szczególności należy sprawdzić udział szacowanych czasów dostępności wyników i wrażliwość metryk na przyjęte opóźnienie (obecnie 3 godziny). Ostateczną ocenę modelu trzeba przeprowadzić na nowym okresie testowym, którego nie używano do wyboru cech i hiperparametrów.

### Docelowy tryb produkcyjny

Obecny tryb badawczy (CSV, replay, report, optimize) zostanie zachowany do eksperymentów. W przyszłości silnik produkcyjny będzie pobierał dane bezpośrednio z API backendu, bez konieczności ręcznego eksportu CSV przy każdej predykcji.

Lokalne polecenia realizują pobranie historii, zapis i odczyt stanu, obliczanie prognoz oraz publikację przez REST. Agent aktualizuje stan w miarę napływu wyników i zapisuje nowe prognozy do oceny. Aktualizacja ratingów i obliczanie prognoz korzystają ze wspólnej implementacji z backtestem. Wdrożenie ciągłego procesu na serwerze pozostaje kolejnym etapem.

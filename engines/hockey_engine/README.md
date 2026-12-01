# Hockey Prediction Engine (NHL)

Silnik predykcyjny meczów hokeja na lodzie oparty na systemie Elo. Struktura i styl są wzorowane na `counter_strike_engine`. Silnik odtwarza historię meczów z CSV, liczy prawdopodobieństwa i ocenia ich jakość (Brier score, log loss). Wymaga tylko biblioteki standardowej Pythona 3.9+.

## Jak działa model

- **Elo**: każda drużyna zaczyna od 1500 punktów. Po meczu zwycięzca zabiera punkty przegranemu, a im bardziej zaskakujący wynik, tym więcej.
- **Przewaga lodowiska**: przy liczeniu prognozy gospodarz dostaje `HOME_ADVANTAGE` punktów.
- **Dogrywka i karne**: wygrana po OT/SO jest bliska rzutowi monetą, więc liczy się jako 0.6 zamiast 1.0.
- **Różnica bramek**: wysoka wygrana daje większą zmianę ratingu. Rośnie logarytmicznie, więc pogromy nie psują ratingów.
- **Nowy sezon**: ratingi częściowo wracają do 1500 (`SEASON_CARRYOVER`), bo składy się zmieniają.
- **Rynek 1X2**: remis po 60 minutach jest najbardziej prawdopodobny przy wyrównanych drużynach (bazowo `BASE_DRAW_PROBABILITY`).
- **Rynek 12**: zwycięzca łącznie z dogrywką i karnymi, `prob_draw = 0`.

Wszystkie stałe na górze `elo.py` są wartościami startowymi **do dostrojenia na prawdziwych danych**.

## Struktura modułu

| Plik | Opis |
| --- | --- |
| `elo.py` | Prawdopodobieństwa (1X2 i 12), aktualizacja ratingów, powrót do średniej między sezonami. |
| `replay.py` | Wczytywanie i walidacja CSV, chronologiczne odtwarzanie historii, końcowy ranking. |
| `report.py` | Accuracy, Brier score i log loss w porównaniu z modelami odniesienia, eksport CSV. |
| `dataloader.py` | Pobieranie meczów z publicznego API NHL do CSV. **Pola API do sprawdzenia.** |
| `predict.py` | **MVP:** prognozy dla nadchodzących meczów, zapis do JSON w formacie `POST /api/v1/predictions` i opcjonalne wysyłanie. |
| `predictions_client.py` | Budowanie i wysyłanie prognoz na `POST /api/v1/predictions`. |
| `sample_history.csv` | Wymyślone dane (8 drużyn, 2 sezony), żeby można było pracować bez API. |
| `sample_upcoming.csv` | Wymyślone nadchodzące mecze do testowania `predict.py`. |
| `test_hockey_engine.py` | Testy jednostkowe (`unittest`). |

## Format danych wejściowych

```csv
match_id,starts_at,season,home_team,away_team,home_goals,away_goals,end_type
2024020001,2024-10-04T17:00:00Z,20242025,BUF,NJD,1,4,REG
2024020002,2024-10-05T17:00:00Z,20242025,NJD,BUF,3,1,REG
```

- `starts_at` musi zawierać strefę czasową
- `end_type`: `REG` (60 minut), `OT` (dogrywka) albo `SO` (karne)
- po OT/SO wynik zawiera zwycięską bramkę, więc różnica wynosi zawsze 1

## Uruchamianie

Wszystkie polecenia uruchamia się z katalogu `engines/`.

```bash
# testy
python -m unittest hockey_engine.test_hockey_engine -v

# odtworzenie historii (prognozy + końcowy ranking)
python -m hockey_engine.replay hockey_engine/sample_history.csv
python -m hockey_engine.replay hockey_engine/sample_history.csv --market 12

# ocena modelu: ratingi budowane na całej historii, ocena od --test-from
python -m hockey_engine.report hockey_engine/sample_history.csv \
    --test-from 2025-10-01T00:00:00Z --market 1x2 --output predictions.csv

# MVP: prognozy dla nadchodzących meczów -> JSON pod POST /api/v1/predictions
python -m hockey_engine.predict hockey_engine/sample_history.csv \
    --upcoming-csv hockey_engine/sample_upcoming.csv --output predictions.json

# to samo na prawdziwych danych, terminarz pobierany z API NHL
python -m hockey_engine.predict data/nhl_20242025.csv --fetch-upcoming --output predictions.json

# wysyłanie na serwer (gdy hokej będzie w backendzie)
# id_map.csv: kolumny nhl_id,backend_id
python -m hockey_engine.predict data/nhl_20242025.csv --fetch-upcoming \
    --id-map data/id_map.csv --send http://localhost:8080

# pobranie prawdziwego sezonu NHL (wymaga internetu)
python -m hockey_engine.dataloader 20242025 --output data/nhl_20242025.csv
```

## Prognozy dla serwera (MVP)

`predict.py` buduje ratingi z całej historii, a potem dla każdego nadchodzącego meczu tworzy payload:

```json
{
  "match_id": 2025020901,
  "model_name": "hockey_elo",
  "model_version": "0.1",
  "prob_home": 0.8098,
  "prob_draw": 0.0,
  "prob_away": 0.1902,
  "extra_metrics": {"nhl_game_id": "2025020901", "home_team": "...", "away_team": "...",
                    "home_elo": 1624.7, "away_elo": 1408.0, "market": "12"}
}
```

Domyślny rynek to `12` (bez remisu), tak jak koszykówka, tenis i CS2, więc backend nie wymaga zmian w liczeniu kursów. Dopóki hokeja nie ma w bazie, `match_id` to ID meczu z NHL. Do wysyłania (`--send`) potrzebna jest mapa `--id-map` z ID NHL na ID z bazy backendu.

## Ocena skuteczności

- **Accuracy**: odsetek meczów, w których faworyt modelu wygrał (łącznie z dogrywką i karnymi). Więcej = lepiej. Liczone tak samo dla obu rynków, więc da się je porównać z innymi silnikami. W NHL dobre modele trafiają ok. 55–60%, bo hokej jest bardzo losowy.
- **Brier score** i **log loss**: mierzą, jak trafne są same prawdopodobieństwa. Mniej = lepiej.

Elo musi pobić dwa punkty odniesienia:
- **równe szanse**: 1/3 dla każdego wyniku (Brier 0.667, log loss 1.099), a na rynku 12 50/50 (Brier 0.5, log loss 0.693),
- **częstości**: stałe częstości wyników z okresu treningowego.

Wynik na danych przykładowych (sezon testowy, 120 meczów):

| Rynek | Model | Accuracy | Brier | Log loss |
| --- | --- | --- | --- | --- |
| 1X2 | Elo | 67.5% | 0.579 | 0.976 |
| 1X2 | Równe szanse | 50.0% | 0.667 | 1.099 |
| 12 | Elo | 67.5% | 0.436 | 0.627 |
| 12 | 50/50 | 50.0% | 0.500 | 0.693 |

Dane przykładowe są wymyślone, więc te liczby pokazują tylko, że całość działa, a nie jak dobry jest model.

## Aktualny stan i TODO

- [ ] Sprawdzić `dataloader.py` na żywym API (nazwy pól w `_parse_game`).
- [ ] Pobrać 3–5 sezonów i dostroić stałe w `elo.py` (K, przewaga lodowiska, remis, carryover).
- [ ] Ustalić z zespołem rynek: `1X2` (wymaga zmiany w `backend/src/domain/odds.rs`) czy `12`.
- [ ] Backend: dodać sport `HOCKEY` (migracja `CHECK`, wariant `MatchDetails`, ingest w `src/ingest/`).
- [ ] Mapowanie ID meczów NHL na `match_id` w bazie backendu (`--id-map` w `predict.py` jest gotowe).
- [ ] Rozszerzenia modelu: xG (MoneyPuck), bramkarze, mecze dzień po dniu (back-to-back).

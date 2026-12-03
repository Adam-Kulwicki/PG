"""Generuje lokalne prognozy Elo dla przyszłych meczów CS2 z backendu PG."""

import argparse
import csv
import json
from collections.abc import Collection, Iterable
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from http import HTTPStatus
from math import isfinite
from pathlib import Path
from typing import Optional, TextIO
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ..dataloader import _timestamp, fetch_match, fetch_matches
from ..core.model import MatchProbabilityModel, ModelState, write_atomic
from ..training.train import load_model_state


MODEL_NAME = "Elo_CS2"
MODEL_VERSION = "1.0"


@dataclass(frozen=True)
class MatchPrediction:
    """Prognoza zwycięstwa w serii dla obu drużyn w kolejności zwróconej przez PG."""

    match_id: int
    starts_at: datetime
    predicted_at: datetime
    team_a_id: str
    team_a_name: str
    team_b_id: str
    team_b_name: str
    probability_a: float
    probability_b: float
    fair_odds_a: Optional[float]
    fair_odds_b: Optional[float]


def fair_odds(probability: float) -> Optional[float]:
    """Przelicza prawdopodobieństwo na kurs dziesiętny bez marży."""
    if not 0 <= probability <= 1:
        raise ValueError("Prawdopodobieństwo musi mieścić się w przedziale [0, 1]")
    if probability == 0:
        return None
    odds = 1 / probability
    return odds if isfinite(odds) else None


def _team_ids(match: dict) -> tuple[str, str]:
    team_a, team_b = match["home_participant_id"], match["away_participant_id"]
    if any(type(team) is not int or team <= 0 for team in (team_a, team_b)) or team_a == team_b:
        raise ValueError("Mecz wymaga dwóch różnych identyfikatorów drużyn")
    return str(team_a), str(team_b)


def verify_match_identity(model: ModelState, api_url: str) -> None:
    """Sprawdza próbkę meczów historycznych przed użyciem ratingów z lokalnego pliku."""
    refresh = "Pobierz historię z aktualnego backendu PG i uruchom ponownie train"
    if not model.identity_matches:
        raise ValueError(f"Stan modelu nie zawiera meczów do sprawdzenia ID. {refresh}")

    for anchor in model.identity_matches:
        match_id = int(anchor["match_id"])
        try:
            match = fetch_match(api_url, match_id)
        except HTTPError as error:
            if error.code == 404:
                raise ValueError(f"Backend PG nie ma historycznego meczu {match_id}. {refresh}") from error
            raise

        # Nazwy i kolejność uczestników mogą się zmienić. Ratingi są przypisane do ID.
        try:
            same_match = (
                match.get("id") == match_id
                and match.get("sport") == "CS2"
                and _timestamp(match["match_date"]) == _timestamp(anchor["starts_at"])
                and set(_team_ids(match)) == {anchor["team_a_id"], anchor["team_b_id"]}
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            same_match = False
        if not same_match:
            raise ValueError(f"Historyczny mecz {match_id} ma inne dane w backendzie PG. {refresh}")


def predict_matches(
    model: MatchProbabilityModel, matches: Iterable[dict], generated_at: datetime
) -> list[MatchPrediction]:
    """Oblicza wszystkie prognozy dla tego samego momentu wygenerowania."""
    if generated_at.utcoffset() is None:
        raise ValueError("Czas prognozy musi zawierać strefę czasową")
    if model.as_of is not None and generated_at < model.as_of:
        raise ValueError("Czas prognozy jest wcześniejszy niż data stanu modelu")

    predictions = []
    for match in matches:
        if match.get("sport") != "CS2" or match.get("status") != "SCHEDULED":
            continue
        try:
            starts_at = _timestamp(match["match_date"])
            team_a, team_b = _team_ids(match)
            name_a, name_b = match["home_name"].strip(), match["away_name"].strip()
            match_id = match["id"]
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if starts_at <= generated_at or type(match_id) is not int or any(
            name.casefold() in ("", "tbd") for name in (name_a, name_b)
        ):
            continue

        # Zegar prognozy dotyczy chwili odczytu terminarza. Służy również do liczenia zaniku Elo.
        probability_a = model.probability(team_a, team_b, generated_at)
        probability_b = 1 - probability_a
        predictions.append(
            MatchPrediction(
                match_id=match_id,
                starts_at=starts_at,
                predicted_at=generated_at,
                team_a_id=team_a,
                team_a_name=name_a,
                team_b_id=team_b,
                team_b_name=name_b,
                probability_a=probability_a,
                probability_b=probability_b,
                fair_odds_a=fair_odds(probability_a),
                fair_odds_b=fair_odds(probability_b),
            )
        )
    return sorted(predictions, key=lambda prediction: (prediction.starts_at, prediction.match_id))


def write_predictions(
    predictions: list[MatchPrediction], output: Path, *, output_format: Optional[str] = None
) -> None:
    """Zapisuje pełną precyzję prognoz w CSV lub JSON."""
    output_format = output_format or output.suffix.lower().lstrip(".")
    if output_format not in ("csv", "json"):
        raise ValueError("Wybierz CSV lub JSON przez rozszerzenie pliku albo --format")

    def write(stream: TextIO) -> None:
        rows = []
        for prediction in predictions:
            row = asdict(prediction)
            row["starts_at"] = prediction.starts_at.isoformat()
            row["predicted_at"] = prediction.predicted_at.isoformat()
            rows.append(row)
        if output_format == "json":
            json.dump(rows, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write("\n")
        else:
            writer = csv.DictWriter(stream, fieldnames=[field.name for field in fields(MatchPrediction)])
            writer.writeheader()
            writer.writerows(rows)

    write_atomic(output, write)


def publish_predictions(
    api_url: str,
    predictions: Iterable[MatchPrediction],
    *,
    model_name: str = MODEL_NAME,
    model_version: str = MODEL_VERSION,
) -> tuple[int, int]:
    """Zwraca liczbę potwierdzonych prognoz i meczów pominiętych po starcie."""
    endpoint = f"{api_url.rstrip('/')}/api/v1/predictions"
    published = skipped = 0
    for prediction in predictions:
        # Mecz mógł wystartować podczas wysyłania wcześniejszych prognoz.
        if prediction.starts_at <= datetime.now(timezone.utc):
            skipped += 1
            continue

        payload = {
            "match_id": prediction.match_id,
            "model_name": model_name,
            "model_version": model_version,
            "prob_home": prediction.probability_a,
            "prob_draw": 0.0,
            "prob_away": prediction.probability_b,
        }
        request = Request(
            endpoint,
            data=json.dumps(payload, allow_nan=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=30) as response:
                if response.status != HTTPStatus.CREATED:
                    raise OSError(f"Oczekiwano HTTP 201, otrzymano {response.status}")
        except OSError as error:
            raise OSError(
                f"Backend PG nie potwierdził zapisu prognozy dla meczu {prediction.match_id}. "
                f"Backend potwierdził wcześniej {published} prognoz. {error}"
            ) from error
        published += 1
    return published, skipped


def _print_table(predictions: list[MatchPrediction], known_team_ids: Collection[str]) -> None:
    if not predictions:
        print("Brak nadchodzących meczów CS2 z dwiema ustalonymi drużynami.")
        return

    def format_odds(odds: Optional[float]) -> str:
        return f"{odds:.2f}" if odds is not None else "—"

    def format_name(team_id: str, name: str) -> str:
        return name if team_id in known_team_ids else f"{name} *"

    rows = [("ID", "Start UTC", "Drużyna A", "Szansa A", "Kurs A", "Drużyna B", "Szansa B", "Kurs B")]
    rows.extend(
        (
            str(prediction.match_id),
            prediction.starts_at.strftime("%Y-%m-%d %H:%M"),
            format_name(prediction.team_a_id, prediction.team_a_name),
            f"{prediction.probability_a:.2%}",
            format_odds(prediction.fair_odds_a),
            format_name(prediction.team_b_id, prediction.team_b_name),
            f"{prediction.probability_b:.2%}",
            format_odds(prediction.fair_odds_b),
        )
        for prediction in predictions
    )
    widths = [max(map(len, column)) for column in zip(*rows)]
    for index, row in enumerate(rows):
        print("  ".join(value.ljust(width) for value, width in zip(row, widths)).rstrip())
        if index == 0:
            print("  ".join("-" * width for width in widths))
    if any(
        prediction.team_a_id not in known_team_ids or prediction.team_b_id not in known_team_ids
        for prediction in predictions
    ):
        print("* Drużyna bez ratingu historycznego korzysta z ratingu początkowego.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Policz prognozy Elo dla nadchodzących meczów CS2")
    parser.add_argument("--api-url", default="http://localhost:3000", help="Bazowy adres backendu PG")
    parser.add_argument(
        "--model-state",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data/model_state.json",
        help="Plik stanu zapisany przez train",
    )
    parser.add_argument("--output", type=Path, help="Opcjonalny plik z prognozami (.csv lub .json)")
    parser.add_argument("--format", choices=("csv", "json"), help="Format zapisu do --output")
    parser.add_argument("--publish", action="store_true", help="Wyślij prawdopodobieństwa do backendu PG")
    args = parser.parse_args()
    if args.format and args.output is None:
        parser.error("--format wymaga --output")
    if args.output is not None and args.output.resolve() == args.model_state.resolve():
        parser.error("Prognozy wymagają osobnego pliku")

    try:
        model = load_model_state(args.model_state)
        verify_match_identity(model, args.api_url)
        matches = list(fetch_matches(args.api_url, status="SCHEDULED", date_from=datetime.now(timezone.utc)))
        generated_at = datetime.now(timezone.utc)
        predictions = predict_matches(model, matches, generated_at)
        if args.output is not None:
            write_predictions(predictions, args.output, output_format=args.format)
    except (OSError, ValueError, OverflowError) as error:
        parser.error(str(error))

    print(f"Prognozy z {generated_at.isoformat()} ({len(predictions)} meczów)")
    _print_table(predictions, model.ratings.keys())
    if args.output is not None:
        print(f"Zapisano prognozy w {args.output}")
    if args.publish:
        try:
            published, skipped = publish_predictions(args.api_url, predictions)
        except OSError as error:
            parser.exit(1, f"{error}\n")
        print(f"Backend PG potwierdził zapis {published} prognoz.")
        if skipped:
            print(f"Pominięto {skipped} meczów, które już się rozpoczęły.")


if __name__ == "__main__":
    main()

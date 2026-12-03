"""Wspólny stan Elo używany przez replay, trening i predykcje."""

import os
import sqlite3
from bisect import insort
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Optional, Protocol, TextIO

from .elo import EloParameters, decay_rating, form_rating_bonus, update_ratings, win_probability


class MatchProbabilityModel(Protocol):
    """Interfejs modelu używany przy zamianie terminarza na prognozy."""

    @property
    def as_of(self) -> Optional[datetime]: ...

    def probability(self, team_a: str, team_b: str, at: datetime) -> float: ...


@dataclass(frozen=True)
class ModelConfiguration:
    parameters: EloParameters = EloParameters()
    half_life_days: Optional[float] = None
    score_margin: bool = False
    form_window: int = 0

    def __post_init__(self) -> None:
        if self.half_life_days is not None and (
            not isfinite(self.half_life_days) or self.half_life_days <= 0
        ):
            raise ValueError("Okres półtrwania musi być dodatnią, skończoną liczbą dni")
        if type(self.form_window) is not int or self.form_window < 0:
            raise ValueError("Okno formy musi być nieujemną liczbą meczów")


@dataclass
class ModelState:
    configuration: ModelConfiguration
    ratings: dict[str, tuple[float, datetime]] = field(default_factory=dict)
    recent_form: dict[str, list[tuple[datetime, str, float]]] = field(default_factory=dict)
    pending_expectations: dict[str, tuple[datetime, float]] = field(default_factory=dict)
    processed_results: dict[str, datetime] = field(default_factory=dict)
    as_of: Optional[datetime] = None
    identity_matches: list[dict[str, str]] = field(default_factory=list)
    result_history: Optional[dict[str, dict[str, str]]] = None

    def rating_at(self, team: str, at: datetime) -> float:
        initial = self.configuration.parameters.initial_rating
        rating, last_result_at = self.ratings.get(team, (initial, at))
        half_life = self.configuration.half_life_days
        if half_life is None:
            return rating
        idle_days = (at - last_result_at) / timedelta(days=1)
        return decay_rating(rating, idle_days, half_life, initial_rating=initial)

    def probability(
        self,
        team_a: str,
        team_b: str,
        at: datetime,
        *,
        match_id: Optional[str] = None,
        apply_form: bool = True,
    ) -> float:
        """Prognozuje na podaną chwilę i opcjonalnie zapamiętuje start w replay."""
        if at.utcoffset() is None:
            raise ValueError("Czas prognozy musi zawierać strefę czasową")
        if self.as_of is not None and at < self.as_of:
            raise ValueError("Czas prognozy jest wcześniejszy od granicy treningu stanu modelu")

        params = self.configuration.parameters
        rating_a, rating_b = self.rating_at(team_a, at), self.rating_at(team_b, at)
        window = self.configuration.form_window
        if window and match_id is not None:
            # Forma po wyniku porównuje go z oczekiwaniem Elo bez korekty formy.
            base = win_probability(rating_a, rating_b, elo_scale=params.elo_scale)
            self.pending_expectations[match_id] = (at, base)
            if not apply_form:
                return base
        if window and apply_form:
            rating_a += self._form_bonus(team_a)
            rating_b += self._form_bonus(team_b)
        return win_probability(rating_a, rating_b, elo_scale=params.elo_scale)

    def _form_bonus(self, team: str) -> float:
        return form_rating_bonus(
            (residual for _, _, residual in self.recent_form.get(team, [])),
            self.configuration.form_window,
            form_elo_weight=self.configuration.parameters.form_elo_weight,
        )

    def record_result(
        self,
        match_id: str,
        team_a: str,
        team_b: str,
        team_a_won: bool,
        at: datetime,
        map_score: Optional[tuple[int, int]],
    ) -> None:
        """Aktualizuje stan w chwili dostępności wyniku."""
        params = self.configuration.parameters
        updated_a, updated_b = update_ratings(
            self.rating_at(team_a, at),
            self.rating_at(team_b, at),
            team_a_won,
            map_score=map_score,
            k_factor=params.k_factor,
            elo_scale=params.elo_scale,
            score_margin_weight=params.score_margin_weight,
        )
        window = self.configuration.form_window
        if window:
            starts_at, expected = self.pending_expectations.pop(match_id)
            residual = float(team_a_won) - expected
            for team, adjustment in ((team_a, residual), (team_b, -residual)):
                history = self.recent_form.setdefault(team, [])
                # Opóźniony wynik zajmuje miejsce według rozpoczęcia meczu.
                insort(history, (starts_at, match_id, adjustment))
                if len(history) > window:
                    history.pop(0)
        self.ratings[team_a] = (updated_a, at)
        self.ratings[team_b] = (updated_b, at)
        self.processed_results[match_id] = at


@contextmanager
def lock_model(path: Path) -> Iterator[None]:
    """Chroni odczyt i zapis stanu bieżącego procesu przed równoległą aktualizacją."""
    resolved = path.resolve()
    lock_path = resolved.with_suffix(resolved.suffix + ".lock")
    # SQLite zwalnia blokadę także po awarii procesu. Plik blokady może pozostać na dysku.
    try:
        connection = sqlite3.connect(lock_path, timeout=0)
    except sqlite3.Error as error:
        raise OSError(f"Nie można otworzyć blokady pliku stanu {path}. {error}") from error
    with closing(connection):
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            raise OSError(f"Nie można zablokować pliku stanu {path}. {error}") from error
        yield


def write_atomic(path: Path, write: Callable[[TextIO], None]) -> None:
    """Podmienia plik dopiero po poprawnym zapisaniu całości."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as stream:
            temporary_path = Path(stream.name)
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

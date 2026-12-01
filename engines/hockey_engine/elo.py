"""Obliczenia Elo dla meczów hokeja na lodzie (NHL).

Różnice względem silnika CS2:
- przewaga własnego lodowiska (HOME_ADVANTAGE),
- mecz może skończyć się w czasie regulaminowym (REG), po dogrywce (OT) lub po karnych (SO),
- zwycięstwo po OT/SO jest bliskie rzutowi monetą, więc daje mniejszą zmianę ratingu,
- różnica bramek zwiększa zmianę ratingu (z ograniczeniem),
- na początku nowego sezonu ratingi częściowo wracają do średniej,
- prognoza 3-drogowa (1X2): gospodarz / remis po 60 minutach / gość.
"""

from math import log


# Nowa drużyna zaczyna od 1500 punktów.
INITIAL_RATING = 1500.0

# Przewaga 400 punktów Elo daje prawdopodobieństwo wygranej równe 10/11.
ELO_SCALE = 400.0

# W hokeju pojedynczy mecz jest bardzo losowy, więc K jest mniejsze niż w CS2.
# Do dostrojenia na prawdziwych danych.
K_FACTOR = 6.0

# Punkty Elo dodawane gospodarzowi przy liczeniu prognozy. Do dostrojenia.
HOME_ADVANTAGE = 35.0

# Wynik "rzeczywisty" zwycięzcy po dogrywce lub karnych (zamiast 1.0).
OT_SO_WIN_SCORE = 0.6

# Część odchylenia od średniej, która zostaje po przerwie między sezonami.
SEASON_CARRYOVER = 0.7

# Bazowa szansa remisu po 60 minutach przy równych drużynach.
# W NHL ok. 20-25% meczów idzie do dogrywki. Do dostrojenia.
BASE_DRAW_PROBABILITY = 0.23

END_TYPES = ("REG", "OT", "SO")


def win_probability(team_rating: float, opponent_rating: float) -> float:
    """Szansa, że pierwsza drużyna wygra mecz (łącznie z dogrywką i karnymi)."""
    rating_difference = opponent_rating - team_rating
    return 1.0 / (1.0 + 10.0 ** (rating_difference / ELO_SCALE))


def home_win_probability(home_rating: float, away_rating: float) -> float:
    """Szansa wygranej gospodarza z uwzględnieniem przewagi lodowiska."""
    return win_probability(home_rating + HOME_ADVANTAGE, away_rating)


def three_way_probabilities(
    home_rating: float, away_rating: float, draw_base: float = BASE_DRAW_PROBABILITY
) -> tuple[float, float, float]:
    """Zwraca (prob_home, prob_draw, prob_away) dla rynku 1X2 po 60 minutach.

    Remis jest najbardziej prawdopodobny przy wyrównanych drużynach,
    dlatego skalujemy go przez 4·p·(1-p), które wynosi 1 dla p = 0.5.
    Dogrywkę traktujemy jako rzut monetą, więc remis "zabiera" po połowie
    z szansy wygranej każdej drużyny.
    """
    p_home = home_win_probability(home_rating, away_rating)
    prob_draw = draw_base * 4.0 * p_home * (1.0 - p_home)
    prob_home = p_home - prob_draw / 2.0
    prob_away = (1.0 - p_home) - prob_draw / 2.0
    return prob_home, prob_draw, prob_away


def two_way_probabilities(home_rating: float, away_rating: float) -> tuple[float, float, float]:
    """Zwraca (prob_home, 0, prob_away) dla rynku 12 (z dogrywką i karnymi)."""
    p_home = home_win_probability(home_rating, away_rating)
    return p_home, 0.0, 1.0 - p_home


def regress_to_mean(rating: float, carryover: float = SEASON_CARRYOVER) -> float:
    """Przybliża rating do średniej między sezonami."""
    return INITIAL_RATING + (rating - INITIAL_RATING) * carryover


def margin_multiplier(goal_difference: int, end_type: str) -> float:
    """Mnożnik zmiany ratingu zależny od różnicy bramek.

    Po OT/SO różnica wynosi zawsze 1, więc mnożnik = 1.
    ln(różnica + 1) rośnie coraz wolniej, więc pogromy 7:0 nie psują ratingów.
    """
    if end_type != "REG":
        return 1.0
    return max(1.0, log(abs(goal_difference) + 1) / log(2))


def update_ratings(
    home_rating: float,
    away_rating: float,
    home_goals: int,
    away_goals: int,
    end_type: str,
) -> tuple[float, float]:
    """Zwraca nowe ratingi (gospodarz, gość) po zakończonym meczu."""
    if end_type not in END_TYPES:
        raise ValueError(f"Nieznany typ zakończenia meczu: {end_type}")
    if home_goals == away_goals:
        raise ValueError("Mecz NHL zawsze ma zwycięzcę (wynik po OT/SO nie może być remisem)")
    if end_type != "REG" and abs(home_goals - away_goals) != 1:
        raise ValueError("Po dogrywce lub karnych różnica bramek musi wynosić 1")

    expected_home = home_win_probability(home_rating, away_rating)
    home_won = home_goals > away_goals
    win_score = 1.0 if end_type == "REG" else OT_SO_WIN_SCORE
    actual_home = win_score if home_won else 1.0 - win_score

    change = (
        K_FACTOR
        * (actual_home - expected_home)
        * margin_multiplier(home_goals - away_goals, end_type)
    )
    return home_rating + change, away_rating - change

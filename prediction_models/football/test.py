import pandas as pd


def main():
    print("Football Match Prediction")

    sample = pd.DataFrame({
        "home_team": ["Arsenal", "Barcelona", "Bayern"],
        "away_team": ["Chelsea", "Real Madrid", "Dortmund"],
        "home_goals": [2, 3, 1],
        "away_goals": [1, 2, 1],
    })

    print(sample)


if __name__ == "__main__":
    main()
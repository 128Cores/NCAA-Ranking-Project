# Stable Winner Ranking

Stable Winner is a Python ranking system for all 138 NCAA Division I FBS football teams. It rewards sustained winning streaks and adjusts each game for opponent strength, scoring margin, and venue.

**Why does the order of games matter?** Imagine two teams that both finish 4–2. One goes `W W W W L L` and the other goes `W W L W W L`. The first team earns three pairs of consecutive wins and builds a four-game streak. The second earns two pairs and starts over after its first loss. Stable Winner gives the first team more credit when everything else is equal.

## Run the rankings

Use Python 3. The script uses only the standard library and was tested with Python 3.14. From the project folder, run

```bash
python stable_winner.py
```

To reproduce the full calculation with the included data, answer **Y**, **N**, **Y** in order. This calculates both rankings, includes every available game, and writes reports to [Output/](Output/). Choose a different output folder to keep earlier reports.

The included dataset covers **901 games through December 5, 2026**, including 16 neutral-site games. Game results were collected manually from [CBS Sports](https://www.cbssports.com/college-football/schedule/). The program runs offline.

## How scoring works

### 1. Rate each team's season

The program sorts each team's games by date and combines three measures into an initial rating from 0 to 100.

| Measure | Weight | Calculation |
| --- | ---: | --- |
| Win rate | 50% | Wins divided by games played |
| Consistency | 30% | Consecutive pairs of wins divided by all adjacent game pairs. A single game earns zero for consistency. |
| Scoring margin | 20% | Average points scored minus points allowed per game, capped at ±28 and scaled to 0–1 |

For the margin component, an average of −28 maps to 0, an even differential maps to 0.5, and +28 maps to 1.

### 2. Score each game

Each FBS opponent's strength is its initial rating divided by 100. The same rating applies to every meeting within the selected date range. All opponents outside the FBS receive a fixed strength of 0.10.

```text
Win  = (10 + 5 × √(streak − 1)) × (0.5 + strength) + margin + venue
Loss = −30 + 10 × strength + margin + venue
```

- **Streak** includes the current win. The square root makes each additional win increase the bonus by a smaller amount. A loss resets the streak to zero.
- **Margin** is the team's point differential for this game, capped at ±28 and divided by seven. A three-point loss costs about 0.43 points. A loss by 28 or more costs four.
- **Venue** adds one point away, subtracts one at home, and adds zero at a neutral site.

The final **SW rating** is the average of a team's game scores. Teams are ranked from highest to lowest, with exact ties sorted alphabetically. Averaging lets teams with different schedule lengths compete on a per-game basis.

### Example — Wake Forest vs. Miami (Florida)

On December 5, Wake Forest beat Miami 34–31 at a neutral site for its tenth straight win. Miami's initial rating was about 82.55.

```text
Streak reward     10 + 5 × √9        = 25
Opponent factor   0.5 + 0.82555      = 1.32555
Margin bonus      (34 − 31) / 7      ≈ 0.42857
Game score        25 × 1.32555 + 0.42857 + 0 ≈ 33.57
```

The same result as the first win after a loss would earn **13.68 points**. The difference shows how strongly this model rewards an uninterrupted run of wins.

## Data and reports

The script reads [team standings](Dataset/fbs_standings.csv), [game results](Dataset/games.csv), and, for final rankings, [neutral sites](Dataset/neutral_sites.csv). The weekly files in [AbstractData/](AbstractData/) are source material and are optional when running the program.

| Report | What to look for |
| --- | --- |
| `initial_rankings.csv` | Each team's record, scoring margin, and initial rating |
| `final_rankings.csv` | Initial and final ranks side by side |
| `game_scores.csv` | The streak, opponent strength, adjustments, and points behind each team's result |
| `non_fbs_opponents.csv` | Opponents assigned the fixed strength of 0.10 |
| `standings_discrepancies.csv` | Differences between calculated totals and the supplied standings |

## Limitations

The weights reflect a preference for consistency. A long run against weaker opponents can outweigh stronger individual wins, and the fixed non-FBS rating treats very different opponents alike. Because opponent ratings use the full selected period, later results can change the value of earlier games.

The December 5 snapshot has four point-total discrepancies involving Wisconsin, Minnesota, Buffalo, and Massachusetts. Rankings use the individual game results. Regenerate the reports before comparing scores because earlier exports may omit venue adjustments.

## License

This project is licensed under the [MIT License](LICENSE).

You may use, modify, and distribute the project as long as the original copyright and license notice are included.
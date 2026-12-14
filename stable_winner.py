"""Calculate NCAA FBS rankings from Dataset/ and write reports to Output/.

HOW THE PROGRAM WORKS (big picture)
-----------------------------------
1. LOAD     Read the standings (the list of 138 FBS teams) and the game results.
2. VALIDATE Reject bad data early (duplicates, unparsable scores, wrong teams).
3. INITIAL  Give every team an "initial rating" from its own season record:
            win rate, consistency (back-to-back wins) and average scoring margin.
4. FINAL    (optional) Re-score every game using the opponents' initial
            ratings, win streaks, margin of victory and game location (home,
            away or neutral, using Dataset/neutral_sites.csv). A team's final
            rating is the average of its per-game points.
5. REPORT   Write CSV files into Output/.

HOW TO RUN
----------
    python rankings.py

The program then asks questions in the terminal, for example:
    Calculate FINAL rankings as well as the initial ones? [y/N]
    Only include games up to a cutoff date? [y/N]
    Use the default Dataset and Output locations? [Y/n]

Colors are switched on automatically when the terminal supports them.
Set the NO_COLOR environment variable to turn them off.

                                                                            By D. Ming Sangtopo
"""

# We kinda need these imports, but the linter doesn't know that because we use them in f-strings.
import csv
import math
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

# ---------------------------------------------------------------------------
# File locations
# ---------------------------------------------------------------------------
# Paths are resolved relative to this script so it works from any directory.
PROJECT_DIR = Path(__file__).resolve().parent
DATASET_DIR = PROJECT_DIR / 'Dataset' # We need a folder named "Dataset" with the input CSVs in it.
NEUTRAL_SITES_FILE = DATASET_DIR / 'neutral_sites.csv' # Games played at neutral venues (columns Date,Away,Home; extra columns such as Venue are ignored).
OUTPUT_DIR = PROJECT_DIR / 'Output' # We write the output CSVs into a folder named "Output" (created if it doesn't exist).

EXPECTED_FBS_TEAMS = 138 # Number of expected FBS teams, duh. If this changes, the program will complain.
DECIMALS = 8  # Floats are written with this many decimal places for reproducibility.
PREVIEW_ROWS = 10  # How many teams the terminal ranking preview shows.

# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
# Matches results such as "Ohio State 42 - Michigan 27" or "A 30 - B 27 / 2OT".
#   group 1: winner name   group 2: winner score
#   group 3: loser name    group 4: loser score
# The optional tail allows an overtime marker ("/ OT", "/ 2OT") to be ignored.
# Please please don't ask what each regex symbol means. I don't remember and I don't want to know.
RESULT_PATTERN = re.compile(r'(.+?)\s+(\d+)\s+-\s+(.+?)\s+(\d+)(?:\s*/\s*(?:\d+)?OT)?')

# ---------------------------------------------------------------------------
# Initial rating: a weighted blend of three components (weights sum to 1.0)
# ---------------------------------------------------------------------------
WIN_WEIGHT = 0.5          # Share of games won
CONSISTENCY_WEIGHT = 0.3  # Share of adjacent game pairs that were both wins
MARGIN_WEIGHT = 0.2       # Average scoring margin, scaled to 0-1

# ---------------------------------------------------------------------------
# Final rating: points awarded for each game, then averaged
# ---------------------------------------------------------------------------
BASE_WIN_REWARD = 10      # Points for any win (before scaling)
STREAK_BONUS = 5          # Extra points per sqrt(streak length - 1)
BASE_LOSS_PENALTY = 30    # Points lost for any loss (before reduction)
LOSS_PENALTY_REDUCTION = 10  # Losing to a strong opponent hurts less
MARGIN_CAP = 28           # Margins beyond +/-28 points are not rewarded further
MARGIN_DIVISOR = 7        # Converts the capped margin to game points (max +/-4)
NON_FBS_STRENGTH = 0.1    # Fixed opponent strength for non-FBS opponents

# Home teams get a small penalty and away teams a small bonus (home-field advantage).
LOCATION_ADJUSTMENT = {'Home': -1, 'Neutral': 0, 'Away': 1}


# ===========================================================================
# Terminal colors and styled output
# ===========================================================================
# ANSI escape codes are special character sequences that terminals interpret as
# "switch to this color/style" instead of printing them. Every colored piece of
# text must end with ANSI_RESET, otherwise the color would leak into later text.

# The following function is adapted from https://stackoverflow.com/a/22254892/101923

def check_supports_color():
    """Return True when stdout supports ANSI color escape codes."""
    if os.environ.get('NO_COLOR') or os.environ.get('TERM') == 'dumb':
        return False
    if not hasattr(sys.stdout, 'isatty') or not sys.stdout.isatty():
        return False
    if os.name == 'nt':
        # Enable ANSI virtual terminal processing on Windows consoles when possible.
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
                return True
        except Exception:
            return False
    return True


USE_COLOR = check_supports_color()

# Style and color codes (the number after "[" selects the style).
ANSI_RESET = '\033[0m'
ANSI_BOLD = '\033[1m'
ANSI_DIM = '\033[2m'
ANSI_RED = '\033[31m'
ANSI_GREEN = '\033[32m'
ANSI_YELLOW = '\033[33m'
ANSI_MAGENTA = '\033[35m'
ANSI_CYAN = '\033[36m'

# Fancy symbols only work if the terminal can print Unicode, so fall back to
# plain ASCII lookalikes otherwise (older Windows consoles, for example).
UNICODE_OK = (getattr(sys.stdout, 'encoding', None) or '').lower().startswith('utf')
SYMBOL_OK, SYMBOL_WARN, SYMBOL_FAIL, SYMBOL_ARROW, RULE_CHAR = (
    ('✔', '⚠', '✖', '›', '─') if UNICODE_OK else ('OK', '!', 'X', '>', '-'))

# The horizontal rules adapt to the window width but never get too wide.
RULE_WIDTH = min(60, shutil.get_terminal_size((60, 20)).columns)


def colorize(text, *codes):
    """Wrap `text` in one or more ANSI codes, e.g. colorize('Hi', ANSI_BOLD, ANSI_RED).

    When the terminal does not support color, the text is returned unchanged so
    output redirected to a file never contains escape sequences.
    """
    if not USE_COLOR or not codes:
        return text
    return f'{"".join(codes)}{text}{ANSI_RESET}'


def print_title(text):
    """Print the program banner: a bold title with a rule under it."""
    print(colorize(text, ANSI_BOLD, ANSI_CYAN))
    print(colorize(RULE_CHAR * RULE_WIDTH, ANSI_DIM))


def print_step(number, total, text):
    """Print a numbered progress heading such as '[2/3] Calculating ratings'."""
    print()
    print(f'{colorize(f"[{number}/{total}]", ANSI_DIM)} {colorize(text, ANSI_BOLD)}')


def print_ok(text):
    """Print a green success line."""
    print(f'  {colorize(SYMBOL_OK, ANSI_GREEN)} {text}')


def print_warn(text):
    """Print a yellow warning line (something worth a look, but not like really bad that it blows up your computer)."""
    print(f'  {colorize(SYMBOL_WARN, ANSI_YELLOW)} {text}')


def print_error(text, indent='  '):
    """Print a red error line to stderr so it can be separated from normal output."""
    print(f'{indent}{colorize(SYMBOL_FAIL, ANSI_RED)} {colorize(text, ANSI_RED)}', file=sys.stderr)


def highlight(value, *codes):
    """Color a value (such as a count) so it stands out inside a sentence."""
    return colorize(str(value), ANSI_BOLD, *codes)


def prompt(question, hint=''):
    """Read one line of input using a colored question and a dim hint.

    The prompt is printed separately from input() because color codes inside
    input()'s own prompt can confuse the cursor position on some terminals.
    """
    hint_text = f' {colorize(hint, ANSI_DIM)}' if hint else ''
    print(f'{colorize("?", ANSI_BOLD, ANSI_MAGENTA)} {question}{hint_text} '
          f'{colorize(SYMBOL_ARROW, ANSI_CYAN)} ', end='', flush=True)
    return input().strip()


def print_ranking_table(title, rows, rank_field, rating_field, limit=PREVIEW_ROWS):
    """Print the top `limit` teams as an aligned table.

    Columns are padded BEFORE coloring: invisible ANSI codes count as characters,
    so padding colored text would misalign the columns.
    """
    top = rows[:limit]
    name_width = max(len(row['Team']) for row in top)
    print(f'\n  {colorize(f"{title} (top {len(top)})", ANSI_BOLD)}')
    header = f'{"Rank":>4}  {"Team":<{name_width}}  {"Record":>7}  {"Rating":>8}'
    print(f'  {colorize(header, ANSI_DIM)}')
    for row in top:
        rank = row[rank_field]
        # Podium places (top 3) get a gold-style highlight.
        rank_style = (ANSI_BOLD, ANSI_YELLOW) if rank <= 3 else (ANSI_CYAN,)
        rank_text = colorize(f'{rank:>4}', *rank_style)
        record_text = f'{row["Wins"]}-{row["Losses"]}'
        rating_text = colorize(f'{row[rating_field]:>8.2f}', ANSI_GREEN)
        print(f'  {rank_text}  {row["Team"]:<{name_width}}  {record_text:>7}  {rating_text}')


# ===========================================================================
# Small utilities
# ===========================================================================
def clamp(value, minimum, maximum):
    """Force `value` to stay within [minimum, maximum]."""
    return max(minimum, min(maximum, value))


def parse_date(text):
    """Convert an 'MM/DD/YYYY' string into a date object."""
    return datetime.strptime(text, '%m/%d/%Y').date()


def read_csv(path, required_columns):
    """Read a CSV into a list of row dictionaries.

    Raises ValueError if any required column is missing. The 'utf-8-sig'
    encoding silently strips the invisible BOM that Excel adds to CSV files.
    """
    with open(path, encoding='utf-8-sig', newline='') as file:
        reader = csv.DictReader(file)
        if not set(required_columns).issubset(reader.fieldnames or []):
            raise ValueError(f'{path}: required columns: {required_columns}')
        return list(reader)


def write_csv(path, rows, fields):
    """Write rows (a list of dicts) to a CSV, keeping only the columns in `fields`.

    Floats are written with 8 decimal places so results are reproducible.
    """
    with open(path, 'w', encoding='utf-8', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        for row in rows:
            writer.writerow({key: f'{value:.{DECIMALS}f}' if isinstance(value, float) else value
                             for key, value in row.items()})


# ===========================================================================
# Step 1-2: Loading and validating data
# ===========================================================================
def load_teams(path):
    """Read the standings file and return {team name: standings row}.

    The standings are the official list of FBS teams. Each row is also kept so
    its official totals can be compared with our own later (see reconcile()).
    """
    registry = {}
    for row in read_csv(path, ['Team']):
        name = row['Team'].strip()
        if not name or name in registry:
            raise ValueError(f'Empty or duplicate FBS team: {name!r}')
        registry[name] = row
    if len(registry) != EXPECTED_FBS_TEAMS:
        raise ValueError(f'Expected {EXPECTED_FBS_TEAMS} FBS teams, found {len(registry)}')
    return registry


def parse_result(text, away, home, line):
    """Parse a result string and return (winner, winner_score, loser, loser_score).

    The result always lists the WINNER first, which is not necessarily the away
    team, so we check that the two names match the away/home columns.
    """
    match = RESULT_PATTERN.fullmatch(text.strip())
    if not match:
        raise ValueError(f'Line {line}: cannot parse result {text!r}')
    winner, winner_score, loser, loser_score = match.groups()
    winner_score, loser_score = int(winner_score), int(loser_score)
    if {winner, loser} != {away, home} or winner_score <= loser_score:
        raise ValueError(f'Line {line}: inconsistent teams or winner')
    return winner, winner_score, loser, loser_score


def load_games(path, registry, cutoff=None):
    """Validate the results file and build a chronological game log per FBS team.

    Returns:
        teams    {team: [game dicts sorted by date]} for FBS teams only
        non_fbs  set of opponent names that are not in the FBS registry
        count    number of games read (after applying the cutoff)
        latest   date of the most recent game read
    Each game dict is written from ONE team's point of view (PF = points for,
    PA = points against).
    """
    teams = {name: [] for name in registry}
    seen_matchups = set()
    non_fbs = set()
    count = 0
    latest = None

    # Start numbering at 2 because line 1 of the file is the header.
    for line, row in enumerate(read_csv(path, ['Date', 'Away', 'Home', 'Result']), 2):
        day = parse_date(row['Date'])
        if cutoff and day > cutoff:
            continue  # ignore games after the cutoff date

        away, home = row['Away'].strip(), row['Home'].strip()
        key = (day, away, home)  # identifies this exact game (also used for neutral sites)

        # Sorting the names makes a swapped Away/Home row count as a duplicate too.
        duplicate_key = (day, tuple(sorted((away, home))))
        if not away or not home or away == home or duplicate_key in seen_matchups:
            raise ValueError(f'Line {line}: invalid or duplicate matchup: {key}')
        seen_matchups.add(duplicate_key)

        if away not in registry and home not in registry:
            raise ValueError(f'Line {line}: neither team is registered as FBS')

        winner, winner_score, loser, loser_score = parse_result(row['Result'], away, home, line)
        scores = {winner: winner_score, loser: loser_score}
        count += 1
        latest = day if latest is None else max(day, latest)

        # Record the game once for each side. Non-FBS teams are remembered by name
        # but do not get a game log, because only FBS teams are ranked.
        for name, opponent, location in [(away, home, 'Away'), (home, away, 'Home')]:
            if name not in registry:
                non_fbs.add(name)
                continue
            teams[name].append({
                'Date': day,
                'Opponent': opponent,
                'IsFBS': opponent in registry,
                'PF': scores[name],
                'PA': scores[opponent],
                'Location': location,
                'Key': key,
            })

    # Final checks per team, once every game has been read.
    for name, games in teams.items():
        games.sort(key=lambda game: game['Date'])
        if not games:
            raise ValueError(f'No games for {name}')
        # Two games on one date would make win streaks and "adjacent games" ambiguous.
        if len({game['Date'] for game in games}) != len(games):
            raise ValueError(f'Multiple games on the same date for {name}; chronology ambiguous')
    return teams, non_fbs, count, latest


def load_neutral_sites(path, teams, cutoff):
    """Read the neutral-site list and return a set of game keys (date, away, home).

    A game is matched by its date and the two team names, so it does not matter
    if the list has Away and Home in the opposite order from the results file.
    The returned keys are always the results file's own keys, which is what
    get_game_location() compares against.

    Every listed game must exist in the results and appear only once, otherwise
    the list is probably wrong (often a misspelled team name), so we stop with
    an error. Games after the cutoff date are skipped, like in load_games().
    """
    # Look up each real game by (date, both team names) -> its (date, away, home) key.
    known_games = {}
    for games in teams.values():
        for game in games:
            day, away, home = game['Key']
            known_games[(day, frozenset((away, home)))] = game['Key']

    neutral_sites = set()
    for row in read_csv(path, ['Date', 'Away', 'Home']):
        day = parse_date(row['Date'])
        away, home = row['Away'].strip(), row['Home'].strip()
        if cutoff and day > cutoff:
            continue
        game_key = known_games.get((day, frozenset((away, home))))
        if game_key is None or game_key in neutral_sites:
            raise ValueError(f'Unknown or duplicate neutral game: {(day, away, home)} '
                             f'(check the date and team spelling against the results file)')
        neutral_sites.add(game_key)
    return neutral_sites


# ===========================================================================
# Step 3: Initial rating
# ===========================================================================
def get_initial_rating(games):
    """Compute a team's season statistics and its 0-100 initial rating.

    rating = 100 * (0.5 * W + 0.3 * C + 0.2 * P)
        W = win rate
        C = consistency: fraction of adjacent game pairs that were both wins
        P = average scoring margin, clamped to +/-28 and scaled to 0-1
    """
    game_count = len(games)
    outcomes = [game['PF'] > game['PA'] for game in games]  # True = win
    win_count = sum(outcomes)
    points_for = sum(game['PF'] for game in games)
    points_against = sum(game['PA'] for game in games)

    # W: wins divided by games played.
    win_rate = win_count / game_count

    # C: count pairs of consecutive games that were BOTH wins, e.g. W W L W W
    # has pairs (W,W) (W,L) (L,W) (W,W) -> 2 of 4. One game has no pairs -> 0.
    consecutive_win_pairs = sum(first and second
                                for first, second in zip(outcomes, outcomes[1:]))
    consistency = consecutive_win_pairs / (game_count - 1) if game_count > 1 else 0

    # P: average the margin FIRST, clamp it, then shift/scale from [-28, 28] to [0, 1].
    average_margin = (points_for - points_against) / game_count
    clamped_margin = clamp(average_margin, -MARGIN_CAP, MARGIN_CAP)
    normalized_margin = (clamped_margin + MARGIN_CAP) / (2 * MARGIN_CAP)

    rating = 100 * (WIN_WEIGHT * win_rate
                    + CONSISTENCY_WEIGHT * consistency
                    + MARGIN_WEIGHT * normalized_margin)

    return dict(Games=game_count, Wins=win_count, Losses=game_count - win_count,
                PF=points_for, PA=points_against,
                W=win_rate, C=consistency, D=average_margin, P=normalized_margin,
                InitialRating=rating)


# ===========================================================================
# Step 4: Final ("stable winner") rating
# ===========================================================================
def get_opponent_strength(game, initial_ratings):
    """Return the opponent's strength on a 0-1 scale.

    FBS opponents use their initial rating / 100. Non-FBS opponents have no
    rating, so they all get the same small fixed strength.
    """
    if game['IsFBS']:
        return initial_ratings[game['Opponent']] / 100
    return NON_FBS_STRENGTH


def get_game_location(game, neutral_sites):
    """Return 'Home', 'Away' or 'Neutral'.

    The neutral-site list overrides the CSV's Away/Home columns, which cannot
    show that a game was played at a neutral venue.
    """
    return 'Neutral' if game['Key'] in neutral_sites else game['Location']


def get_stable_winner_rating(name, games, initial_ratings, neutral_sites):
    """Score every game for one team and return (average points, audit rows).

    Points for a WIN:
        (10 + 5 * sqrt(streak - 1)) * (0.5 + opponent strength)
        -> longer win streaks earn more (with diminishing returns) and
           beating strong opponents is worth more.
    Points for a LOSS:
        -30 + 10 * opponent strength
        -> losing to a strong opponent is penalized less. The streak resets to 0.
    Both cases then add:
        + capped margin / 7      (bigger wins/losses move the score slightly)
        + location adjustment    (home -1, neutral 0, away +1)

    The opponents' ratings are the FIXED initial ratings, so the result does not
    depend on the order in which teams are processed.
    """
    streak = 0
    audit = []  # one dict per game, written to game_scores.csv

    for game in games:  # games are already in date order
        won = game['PF'] > game['PA']
        strength = get_opponent_strength(game, initial_ratings)
        margin_adjustment = clamp(game['PF'] - game['PA'], -MARGIN_CAP, MARGIN_CAP) / MARGIN_DIVISOR

        location = get_game_location(game, neutral_sites)
        location_adjustment = LOCATION_ADJUSTMENT[location]

        if won:
            streak += 1
            points = (BASE_WIN_REWARD + STREAK_BONUS * math.sqrt(streak - 1)) * (0.5 + strength)
        else:
            streak = 0
            points = -BASE_LOSS_PENALTY + LOSS_PENALTY_REDUCTION * strength
        points += margin_adjustment + location_adjustment

        # Record the game in the audit log, which is written to game_scores.csv.
        audit.append(dict(
            Date=game['Date'].strftime('%m/%d/%Y'), Team=name, Opponent=game['Opponent'],
            PF=game['PF'], PA=game['PA'], Result='Win' if won else 'Loss', Streak=streak,
            OpponentStrength=strength, MarginAdjustment=margin_adjustment,
            Location=location,
            LocationAdjustment=location_adjustment, GamePoints=points))

    average_points = sum(row['GamePoints'] for row in audit) / len(games)
    return average_points, audit


# ===========================================================================
# Reporting helpers
# ===========================================================================
def reconcile(registry, stats):
    """Compare our calculated totals with the official standings.

    Only the columns that exist (and are non-empty) in the standings are
    compared. Differences are returned as warnings; nothing is changed.
    """
    comparisons = [('Wins', 'Overall_W'), ('Losses', 'Overall_L'),
                   ('PF', 'Overall_PF'), ('PA', 'Overall_PA')]
    warnings = []
    for name, standings_row in registry.items():
        for calculated_field, standings_field in comparisons:
            official_text = standings_row.get(standings_field, '')
            if official_text and int(official_text) != stats[name][calculated_field]:
                calculated = stats[name][calculated_field]
                warnings.append(dict(Team=name, Statistic=calculated_field,
                                     Calculated=calculated, Standings=int(official_text),
                                     Difference=calculated - int(official_text)))
    return warnings


def build_initial_rows(stats, registry):
    """Rank teams by initial rating (highest first) and return report rows.

    Ties are broken alphabetically so the order is the same on every run.
    """
    ordered = sorted(stats, key=lambda name: (-stats[name]['InitialRating'], name))
    return [dict(InitialRank=rank, Team=name,
                 Conference=registry[name].get('Conference', ''), **stats[name])
            for rank, name in enumerate(ordered, 1)]


def add_final_ratings(rows, teams, stats, neutral_sites):
    """Add SWRating and FinalRank to each row and return all per-game audit rows."""
    initial_ratings = {name: data['InitialRating'] for name, data in stats.items()}
    audits = []
    for row in rows:
        name = row['Team']
        row['SWRating'], audit = get_stable_winner_rating(
            name, teams[name], initial_ratings, neutral_sites)
        audits.extend(audit)

    # Highest final rating first; alphabetical tie-break for reproducibility.
    rows.sort(key=lambda row: (-row['SWRating'], row['Team']))
    for rank, row in enumerate(rows, 1):
        row['FinalRank'] = rank
    return audits


def save_report(saved_files, path, rows, fields):
    """Write one CSV report and remember its path for the final summary."""
    write_csv(path, rows, fields)
    saved_files.append(path)


# ===========================================================================
# Terminal prompts
# ===========================================================================
def ask_yes_no(question, default=False):
    """Ask a yes/no question and return True or False.

    Pressing Enter without typing anything picks the default answer, which is
    shown in capital letters, e.g. [y/N] means the default is "no".
    """
    hint = '[Y/n]' if default else '[y/N]'
    while True:
        answer = prompt(question, hint).lower()
        if not answer:
            return default
        if answer in ('y', 'yes'):
            return True
        if answer in ('n', 'no'):
            return False
        print_error('Please answer y or n.')


def ask_date(question):
    """Keep asking until the user types a valid MM/DD/YYYY date."""
    while True:
        answer = prompt(question, '(MM/DD/YYYY)')
        try:
            return parse_date(answer)
        except ValueError:
            print_error('Invalid date. Example: 10/31/2025')


def ask_file(question, default=None):
    """Ask for the path of a file that must exist.

    If a default is given, pressing Enter uses it. Surrounding quotes are
    removed because dragging a file into a terminal often adds them.
    """
    hint = f'[Enter = {default}]' if default else ''
    while True:
        answer = prompt(question, hint).strip('"')
        path = Path(answer) if answer else default
        if path is not None and Path(path).is_file():
            return Path(path)
        print_error('File not found. Please try again.')


def ask_folder(question, default):
    """Ask for a folder path. Pressing Enter uses the default."""
    answer = prompt(question, f'[Enter = {default}]').strip('"')
    return Path(answer) if answer else default


def ask_settings():
    """Ask the user every question in the terminal and return their answers.

    The answers are stored in a SimpleNamespace, a plain object whose fields are
    read like args.final, so the rest of the program does not need to know
    whether the settings came from prompts or from anywhere else.
    """
    print_title('NCAA FBS rankings calculator')
    print(colorize('Press Enter to accept the default shown in [brackets].', ANSI_DIM))
    print()

    # Which rankings to calculate.
    final = ask_yes_no('Calculate FINAL rankings as well as the initial ones?')

    # Optional cutoff: only games on or before this date are used.
    cutoff = None
    print()
    if ask_yes_no('Only include games up to a cutoff date?'):
        cutoff = ask_date('Cutoff date (inclusive)')

    # Input and output locations.
    games, standings, output = DATASET_DIR / 'games.csv', DATASET_DIR / 'fbs_standings.csv', OUTPUT_DIR
    # Neutral sites only matter for final ratings, so they are only needed then.
    neutral_sites = NEUTRAL_SITES_FILE if final else None
    print()
    if not ask_yes_no('Use the default Dataset and Output locations?', default=True):
        games = ask_file('Results CSV', games)
        standings = ask_file('Standings CSV', standings)
        if final:
            neutral_sites = ask_file('Neutral-site CSV', neutral_sites)
        output = ask_folder('Report folder', output)

    return SimpleNamespace(final=final, neutral_sites=neutral_sites, cutoff=cutoff,
                           games=games, standings=standings, output=output)


# ===========================================================================
# Main program
# ===========================================================================
def run(args):
    """Run the whole pipeline using the settings the user chose."""
    total_steps = 3 if args.final else 2
    saved_files = []  # every report written, listed at the end

    # --- Step 1: load and validate all input data ---
    print_step(1, total_steps, 'Loading and validating data')
    registry = load_teams(args.standings)
    teams, non_fbs, count, latest = load_games(args.games, registry, args.cutoff)
    print_ok(f'{highlight(count, ANSI_GREEN)} completed games, '
             f'{highlight(len(teams), ANSI_GREEN)} FBS teams, '
             f'latest game {highlight(latest, ANSI_CYAN)}')
    # Neutral venues are needed for the location adjustment in the final rating.
    neutral_sites = set()
    if args.final:
        neutral_sites = load_neutral_sites(args.neutral_sites, teams, args.cutoff)
        print_ok(f'{highlight(len(neutral_sites), ANSI_GREEN)} neutral-site games matched '
                 f'to the results')

    # --- Step 2: initial ratings and rankings ---
    print_step(2, total_steps, 'Calculating initial ratings')
    stats = {name: get_initial_rating(games) for name, games in teams.items()}
    rows = build_initial_rows(stats, registry)

    # Write the reports that are produced in every mode.
    args.output.mkdir(parents=True, exist_ok=True)
    save_report(saved_files, args.output / 'initial_rankings.csv', rows,
                ['InitialRank', 'Team', 'Conference', 'Games', 'Wins', 'Losses',
                 'PF', 'PA', 'W', 'C', 'D', 'P', 'InitialRating'])
    warnings = reconcile(registry, stats)
    save_report(saved_files, args.output / 'standings_discrepancies.csv', warnings,
                ['Team', 'Statistic', 'Calculated', 'Standings', 'Difference'])
    save_report(saved_files, args.output / 'non_fbs_opponents.csv',
                [{'Team': name} for name in sorted(non_fbs)], ['Team'])

    # Data-quality summary: green check when clean, yellow warning when not.
    discrepancy_teams = len({w['Team'] for w in warnings})
    if warnings:
        print_warn(f'{highlight(len(warnings), ANSI_YELLOW)} standings '
                   f'discrepanc{"ies" if len(warnings) != 1 else "y"} across '
                   f'{highlight(discrepancy_teams, ANSI_YELLOW)} teams '
                   f'(warnings only; check cutoff dates)')
    else:
        print_ok('No discrepancies against the standings')
    if non_fbs:
        print_warn(f'{highlight(len(non_fbs), ANSI_YELLOW)} opponent{"s" if len(non_fbs) != 1 else ""} '
                   f'outside FBS registry; '
                   f'review exported list for naming errors')
    else:
        print_ok('Every opponent was found in the FBS registry')
    print_ranking_table('Initial rankings', rows, 'InitialRank', 'InitialRating')

    # --- Step 3: final ratings (only when requested) ---
    if args.final:
        print_step(3, total_steps, 'Calculating final ratings')
        audits = add_final_ratings(rows, teams, stats, neutral_sites)
        save_report(saved_files, args.output / 'final_rankings.csv', rows,
                    ['FinalRank', 'Team', 'Conference', 'Games', 'Wins', 'Losses',
                     'InitialRank', 'InitialRating', 'SWRating'])
        save_report(saved_files, args.output / 'game_scores.csv', audits,
                    ['Date', 'Team', 'Opponent', 'PF', 'PA', 'Result', 'Streak',
                     'OpponentStrength', 'MarginAdjustment', 'Location',
                     'LocationAdjustment', 'GamePoints'])
        # Count the team-game scores by location so it is visible that the location
        # adjustment really was part of this calculation (see game_scores.csv).
        counts = {place: sum(1 for audit in audits if audit['Location'] == place)
                  for place in LOCATION_ADJUSTMENT}
        print_ok(f'Location adjustments applied to {highlight(len(audits), ANSI_GREEN)} team-game scores: '
                 + ', '.join(f'{highlight(counts[place], ANSI_GREEN)} {place.lower()}'
                             for place in LOCATION_ADJUSTMENT))
        print_ranking_table('Final rankings', rows, 'FinalRank', 'SWRating')

    # An initial-only run does not touch the final reports, so any copies already in
    # the output folder are left over from an earlier run (possibly an older version
    # of this program) and may not match the current calculation.
    if not args.final:
        stale = [name for name in ('final_rankings.csv', 'game_scores.csv')
                 if (args.output / name).exists()]
        if stale:
            print()
            print_warn(f'{" and ".join(stale)} in the output folder come from an earlier run '
                       f'and were NOT updated; run again with final rankings to refresh them')

    # --- Wrap-up: list every file that was written ---
    print()
    print(colorize(RULE_CHAR * RULE_WIDTH, ANSI_DIM))
    print(f'{colorize(SYMBOL_OK, ANSI_GREEN)} {colorize("Done.", ANSI_BOLD, ANSI_GREEN)} '
          f'Results saved to {colorize(str(args.output), ANSI_CYAN)}')
    for path in saved_files:
        print(f'    {colorize(path.name, ANSI_DIM)}')


def main():
    """Ask for settings, run the pipeline, and show friendly errors instead of tracebacks."""
    try:
        args = ask_settings()
        run(args)
    except (EOFError, KeyboardInterrupt):
        # Ctrl+C, or input ended unexpectedly (Ctrl+D / Ctrl+Z).
        print()
        print_error('Cancelled.', indent='')
        sys.exit(1)
    except (ValueError, OSError) as problem:
        # Bad data (ValueError) or a missing/unwritable file (OSError).
        print()
        print_error(f'Could not finish: {problem}', indent='')
        sys.exit(1)

# Check if the script is being run directly or imported as a module.
if __name__ == '__main__':
    main()
else:
    raise RuntimeError('What are you doing? This script is meant to be run, not imported.')
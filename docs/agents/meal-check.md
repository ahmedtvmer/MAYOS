# The Meal check

Builds training-day and rest-day meals for a fixed list of made-up Players,
through the same API requests the app sends (#1258). The Player check goes deep
on a few conversations; this one goes wide. No paid model is called, and only
temporary data is used.

```sh
release-runner test run <commit> tests/test_meal_check.py --label meals --wait
```

It runs on its own on the test server ([backend tests](backend-tests.md)), with 3
processors, and takes 10 to 12 minutes, depending on how busy the server is. Elsewhere, run `python scripts/meal_check.py` with
`MAYOS_FOOD_INPUTS` set to a folder that has production's `food_library.csv` and
`food_portions.csv`.

## Food values

They come, read only, from the folder production releases install from. Without
them the check fails; it never uses the sample in `tests/fixtures`. Approved
foods, allergens, prices and rules come from the commit being checked.

## Players

`tests/meal_check/players.py` holds the list. When a wrong meal is reported, the
fix adds a Player that shows it to `REPORTED` before it merges. Never copy a real
Player's data: this repository is public.

A Player with a safety rule (allergy, health condition, vegetarian or vegan)
always gets both builds, normal and Low budget. Low budget takes about four times
as long, so only a few ordinary Players get it. If the check gets too slow, take
Low budget from ordinary Players, never from these.

Two runs of the same commit print the same `Plans` code.

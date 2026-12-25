# The Player check

Made-up Players talk to MAYOS and use the app, and every reply is judged by
fixed rules (#1154). The unit tests say each part works; this check says the
answers make sense to a Player.

```sh
python scripts/player_check.py                        # everything
python scripts/player_check.py --show all             # also print the conversations that passed
python scripts/player_check.py --only cheapest-claim  # one of them, while fixing it
```

It runs `tests/test_player_check.py`, so run it where the backend tests run
([backend tests](backend-tests.md)), one server run at a time. It uses temporary
data only and never opens a staging or production database.

## Every reported logic bug adds a conversation

When a reply or a number is reported as wrong, the fix's pull request adds a
conversation or journey that fails without the fix. Don't merge the fix without it.

1. Add it to `tests/player_check/conversations.py` with the issue number.
2. Write the request in new words, the way another Player could say it: short,
   misspelled, Franco. This repository is public, so never paste a real
   conversation, name or number.
3. Use a made-up Player from `players.py`, or add one whose foods and prices
   show the bug.
4. If no rule catches the bug, add a check to `rules.py` and a test for it in
   `tests/test_player_check_rules.py`.

## The rules

- **True**: prices, totals, "nothing cheaper" and records match our own sums in
  `truth.py`, which never call the code that wrote the reply. A cheaper plan the
  app builds itself also follows the approved meals and food limits.
- **Understood**: a food message never gets a training reply, and the reverse.
- **Moves forward**: no repeated reply after the Player disagrees.
- **Did what it said**: after yes, the saved data is the preview. After anything
  else, nothing changed.

Only replies written by our own code are checked. Conversations that need the
paid model have `needs_paid_model=True`; they are skipped and the result says how
many. The check doesn't judge taste, and it doesn't replace Thomas's staging check.

## Releases

release-runner lets `stage` and `ship` continue only when this file passed on the
exact commit. It reads the sentence in `rr_note` and, for a failure, the
conversation in `rr_transcript`, so keep both names.

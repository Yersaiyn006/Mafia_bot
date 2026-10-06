# TrueMafia audit of the uploaded VIP Mafia Bot

## Fixed in this revision

- Removed Mayor and Bodyguard from active/current role surfaces and game mechanics.
- Current verified sequential role progression is fixed to Doctor → Commissioner → Suicide → Hobo → Hooker → Sergeant → Maniac → Lawyer → Journalist.
- Journalist defaults OFF.
- Night/day skip options default OFF.
- Removed random Mafia action generation on night timeout.
- Removed fabricated 50% Lucky survival probability instead of pretending it was canonical.
- Implemented real two-stage execution confirmation with 👍/👎.
- Tie in execution confirmation means no hanging.
- Majority skip cancels daytime execution when skip-voting is enabled.
- Suicide execution now awards a personal win and the main game continues.
- Kamikaze timeout no longer kills a random person.
- Removed the incorrect automatic "decisive three" Mafia victory shortcut.
- Protection now resolves before Doctor and can trigger only once per game.
- Documents can trigger only once per game and are shared between Commissioner/Journalist checks.
- Hooker blocking Don cancels the Mafia kill, while Hooker being the selected victim prevents her block.
- `/cancel` is an admin cancel alias; `/leave`, `/quit`, `/exit` are player-leave aliases.
- Active-game leave cooldown defaults to 60 minutes; lobby exits have no penalty.
- Private action callback data now includes group chat_id, eliminating cross-game target/action leakage for users playing in multiple groups.
- Removed arbitrary 99% gate from the Active Role buff.

## Preserved because verified

- Don promotion after Don death.
- Sergeant promotion after Commissioner death.
- Doctor self-heal once per game.
- Commissioner check-or-shoot choice.
- Lawyer masking.
- Hobo visitor tracking.
- Journalist double visit, solo-role comparisons and posthumous article.
- Kamikaze manually chooses victim after daytime execution.
- Mafia family visibility.

## Not claimed as exact yet

See `TRUE_MAFIA_SPEC.md` → "Still unverified / deliberately not invented".

## Regression guard

`verify_true_mafia_static.py` is included in the project. It checks syntax and several canonical invariants that must not silently regress, including Journalist/skip defaults, one-use Documents/Protection state, two-stage execution confirmation hooks, leave/cancel command separation, removal of obsolete Mayor/Bodyguard from the active carousel, and the absence of invented Lucky RNG.

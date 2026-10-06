# VIP Mafia Bot — TrueMafia compatibility specification

Updated: 2026-10-06

## Rule of the project

TrueMafia is the canonical source for game behavior. Other open-source Mafia bots may be used only as engineering references (state management, handlers, timers, persistence). Their role rules must never override verified TrueMafia behavior.

## Verified current role set

Core/current TrueMafia roles used by this project:

- Townie
- Don
- Mafia
- Commissioner / Detective Cattani
- Sergeant
- Doctor
- Maniac
- Hooker / Lover
- Lawyer
- Suicide
- Hobo
- Lucky
- Kamikaze
- Journalist

Mayor and Bodyguard are NOT part of the current TrueMafia role list and are kept only as legacy constants for old saved data; they are not offered or assigned by the game.

Sources:
- https://truemafia.online/roles/
- https://truemafia.online/blog/how-to-play/
- https://truemafia.online/blog/journalist/

## Verified role progression

For the sequential additional-role queue:

- 4 players: Doctor
- 6: Commissioner
- 8: Suicide
- 10: Hobo
- 12: Hooker
- 14: Sergeant
- 16: Maniac
- 18: Lawyer
- 20: Journalist

Disabled earlier roles shift the later roles two players earlier. Journalist is OFF by default. TrueMafia Black supports 20 players; ordinary TrueMafia is capped at 12.

Kamikaze is handled separately and is available from 8 players, based on the official update describing the extra town replacement.

Lucky is verified as a current TrueMafia role and is enabled in ordinary TrueMafia, but the official public material found so far does NOT disclose its exact deal threshold nor its exact survival probability. This project deliberately does not invent either number.

Sources:
- https://truemafia.online/blog/journalist/
- https://t.me/s/TrueMafiaNews?after=602
- https://truemafia.online/blog/how-to-play/

## Mafia / Don

- Mafia and Don choose the night victim collectively.
- Don has the decisive vote when the family disagrees.
- Don executes the verdict.
- If Don dies, a living Mafia member is promoted to Don.
- If Hooker successfully blocks Don, the family kill is cancelled. If Don's victim is Hooker herself that night, Hooker's block does not take effect and she dies.

Sources:
- https://truemafia.online/roles/
- https://truemafia.online/blog/how-to-play/
- Community TrueMafia Black guide corroborating the Don/Hooker edge case: https://telegra.ph/True-Mafia-Black-09-20

## Commissioner and Sergeant

- Commissioner chooses exactly one night mode: check OR shoot.
- A check normally returns the target's exact role in the newest official documentation.
- Sergeant receives Commissioner check results.
- When Commissioner dies, a living Sergeant becomes the new Commissioner.
- Don can separately search for the Commissioner when that setting is enabled.

Source:
- https://truemafia.online/blog/how-to-play/
- https://truemafia.online/blog/journalist/

## Doctor

- Chooses one player at night.
- Saves an attacked target.
- May self-heal only once per game.

Source: https://truemafia.online/blog/how-to-play/

## Hooker

- Chooses a player at night.
- If Hooker herself is not the victim, her guest's role is blocked for the whole night and the entire following day.
- A blocked player does not participate in the following daytime vote/confirmation.
- Blocking Don cancels the Mafia kill (see Mafia section).

Sources:
- https://truemafia.online/blog/how-to-play/
- https://telegra.ph/True-Mafia-Black-09-20

## Lawyer

- Mafia-aligned, but does not know Mafia members.
- Chooses a client.
- A protected client appears peaceful to Commissioner.
- Lawyer masking also affects Journalist's team comparison.
- Lawyer wins with Mafia, but does not count as an armed Mafia voter/killer.

Sources:
- https://truemafia.online/blog/how-to-play/
- https://truemafia.online/blog/journalist/

## Hobo

- Chooses one target to watch.
- Learns names of visitors to that target, not their roles.
- Visitors can include Mafia/Don, Doctor, Commissioner, Hooker, Lawyer, Journalist, etc.

Source: https://truemafia.online/blog/vagabond-howto/

## Journalist

- OFF by default.
- Chooses two living players; cannot choose self; action completes only after both choices.
- Gets only SAME SIDE / DIFFERENT SIDES, never exact roles.
- Town + Town => same.
- Mafia-aligned + Mafia-aligned => same.
- Town + Mafia => different.
- Maniac and Suicide are solo and therefore different from everyone, including each other.
- Lawyer and Documents can create a false peaceful appearance.
- Journalist makes two visits, visible to Hobo.
- If Hooker blocks Journalist: no result, visits or newspaper article.
- Newspaper setting can publish the result anonymously in the morning.
- If Journalist completed the action but died that night, the article can still publish posthumously.

Source: https://truemafia.online/blog/journalist/

## Suicide

- Has no night action.
- Personal victory occurs ONLY when executed by daytime vote.
- Night death or merely surviving to normal game end is a loss.
- Suicide's successful execution does NOT end the entire game. The city loses a day and the main match continues.
- If role reveal is disabled, the public Suicide-success announcement must not reveal the hidden role.

Source: https://truemafia.online/blog/samoubiitsa-bolshe-ne-prositsia-na-viselitsu/

## Kamikaze

- Town-aligned.
- If executed during the day, personally chooses one living player to take with them.
- The project does not invent a random victim if the Kamikaze fails to choose before timeout.

Source: https://truemafia.online/blog/how-to-play/

## Day voting

- First stage chooses the execution candidate.
- If execution confirmation is enabled, living eligible players receive 👍 execute / 👎 spare.
- Majority YES executes the candidate.
- Equal YES/NO means nobody is executed.
- Hooker's blocked guest cannot vote that day.
- If skip-vote is enabled and a majority of eligible residents skip, daytime execution is cancelled.
- Skip actions are OFF by default.

Sources:
- https://truemafia.online/blog/skip-your-turn/
- https://truemafia.online/blog/samoubiitsa-bolshe-ne-prositsia-na-viselitsu/
- TrueMafia Black guide corroboration: https://telegra.ph/True-Mafia-Black-09-20

## Victory

- Town: all armed Mafia and Maniac eliminated.
- Mafia: number of armed Mafia is at least the number of remaining non-Mafia players (subject to solo-role interactions; current public rule wording retained).
- Maniac: all other players eliminated.
- Suicide: personal win by daytime execution only.

The old project shortcut "1 Mafia + 2 peaceful = automatic Mafia win" was removed because it contradicted the current published rule.

Source: https://truemafia.online/blog/how-to-play/

## Buffs

### Protection
- At most one Protection can trigger for a player in one game.
- Protection is consumed before Doctor treatment matters.
- Protection alone does not save from multiple simultaneous attackers.

### Documents
- At most one Documents item can be consumed for a player in one game.
- Commissioner and Journalist share that same one-use document state: whichever relevant check consumes it first uses it up.
- Commissioner sees Mafia-like roles as peaceful under Documents; the existing TrueMafia Suicide-document behavior is preserved.

### Active role
- Official TrueMafia describes it as priority/guaranteed active-role assignment under its stated availability condition. The old arbitrary 99% gate was removed.

Sources:
- https://truemafia.online/blog/doc-vs-shield/
- https://truemafia.ru/blog/profile-money-buffs/
- https://truemafia.online/blog/journalist/

## Leaving / cancelling

- `/leave`, `/quit`, `/exit` leave the current game.
- Leaving during registration is unrestricted.
- Leaving during an active game applies the configured re-entry cooldown; TrueMafia default is 60 minutes.
- `/cancel` is an administrator game-reset/cancel action, not a personal leave alias.

Source: https://truemafia.ru/blog/leave-the-game/

## Engineering invariants added to prevent incorrect targets

These are not game-rule changes; they make the implementation reliably reproduce the rules:

- Night, vote and Kamikaze callback payloads include the originating group `chat_id`.
- A private callback resolves the exact game instead of grabbing the first active game containing the same user.
- Timed-out Mafia members no longer get random fabricated votes.
- Timed-out Kamikaze no longer gets a fabricated random victim.
- Telegram callbacks only submit player choices; outcome resolution stays centralized.

## Still unverified / deliberately not invented

1. Lucky exact survival probability.
2. Lucky exact automatic deal threshold / insertion rule.
3. Exact current TrueMafia re-vote procedure for a tied first-stage nomination (official current guide says "re-vote or nobody", so this project currently chooses nobody rather than inventing a re-vote flow).
4. Some rare multi-attack interactions involving Doctor + Protection + several attackers are only partially documented publicly.
5. Exact internal tie/abstention details of Mafia family voting beyond Don's documented decisive vote.
6. Exact automatic Mafia-count formula for every lobby size. The current public guide recommends roughly one Mafia member per 3–4 players, but the exact production allocation table has not been found in an authoritative source.
7. Exact voter-eligibility details for every confirmation edge case beyond the documented Hooker/day-block behavior.

Until a reliable TrueMafia source is found, these must remain marked as unresolved rather than filled with guessed percentages or rules.

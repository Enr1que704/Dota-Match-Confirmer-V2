# Dota AFK Draft Assistant: Status

Last updated: 2026-12-05

**Where it stands:** everything except draft chat is built, but nothing has pressed a key, clicked, or sent a Telegram message for real. All 35 offline tests pass, and one recorded Turbo match replays through the draft logic correctly.

Setup and usage are in [README.md](README.md).

## Steps to finish

Do these in order.

1. **Set up Telegram.** Create a bot with @BotFather, send it a message, then run:
   `.venv\Scripts\python -m dota_afk telegram-setup`
2. **Run a dry-run All Pick match.** Leave dry run ticked, accept and pick yourself, and compare the phone alerts with what happens in the draft. This should confirm:
   - Telegram messages and buttons work
   - round detection works in 2-2-1
   - the timer resets each round, which has only been seen in Turbo
   - the 4-second auto-pick would fire at the right moment
3. **Record an All Pick draft with chat in it.** Run `.venv\Scripts\python -m dota_afk record` and type in team chat. Dry run and `record` can't run at the same time, so this needs its own match.
4. **Check how hovers behave.** Use the recording to see whether a teammate's hover dims a hero in the grid (see Known risks).
5. **Test Enter on the Accept prompt.** Untick dry run for one unranked match. This is where the account risk starts.
6. **Test the click pick.** Check that the hero click and Lock In both land, ideally in a lobby or unranked match first.
7. **Build draft chat.** Read the bottom panel, forward messages to the phone, and use an LLM to flag the ones aimed at you. All-chat has no Allies tag, so the two can be told apart. Use the screenshots from step 3.
8. **Add a kill switch and package the app.** Both were in the original plan and aren't built. The Stop button only works from the PC.
9. **Run several unranked trials** with timing logs before using it in ranked.

## Status by feature

| Feature | Built | Tested on real data | Run live |
|---|---|---|---|
| Settings window | Yes | Yes (opens and renders) | No |
| Accept button detection | Yes | Yes (recorded screenshots) | No |
| Pressing Enter to accept | Yes | No (simulated only) | No |
| Hero grid and top bar reading | Yes | Yes (recorded Turbo screenshots) | No |
| Round tracking for 2-2-1 | Yes | No (simulated, based on your answers) | No |
| Matchup ranking | Yes | Yes (live OpenDota data) | No |
| Replacement suggestions | Yes | No (simulated only) | No |
| Telegram alerts and buttons | Yes | No (simulated only) | No |
| Auto-pick at 4 seconds | Yes | Replay only, in an earlier build | No |
| Clicking a hero and Lock In | Yes | No | No |
| Lock-in confirmation through GSI | Yes | Yes (recorded GSI data) | No |
| Draft chat | **No** | No | No |
| Kill switch and packaging | **No** | No | No |

## Limitations

**Account risk**
- Automated key presses and clicks may break Section 4.C of the Steam Subscriber Agreement, and Valve can restrict accounts without notice. No one outside Valve can say how likely a ban is.
- Dry run is the only mode that presses and clicks nothing, and it's on by default.

**While you're away**
- The PC must stay unlocked. The tool keeps it awake but can't prevent a lock set by Windows policy or by you.
- Dota must be in front. Screenshots only capture what's visible, and the tool can't see the Accept button if Dota is covered, so turn on "Bring Dota 2 to front when match found".

**Screen setup**
- The window must be 16:10, like the 1920x1200 it was measured at. Other shapes, such as 16:9, are refused. Other 16:10 sizes are scaled but untested.
- The hero grid must be sorted by Attributes. With any other sort, the tool won't read or click.
- A new hero or a Dota UI update could break the layout, the fixed positions, or the saved images in `cache`.

**Data**
- Dota's GSI feed doesn't share draft picks or bans with an active player, so those come from reading the screen.
- OpenDota's matchup samples are thin, around 150 games per matchup in the one hero checked, so low-sample matchups are pulled toward neutral. Advice uses win rates only, with no team synergy or reasoning.
- Replacements use OpenDota's general hero roles, so position fit is rough.
- Enemy picks stay hidden until a round ends, so pos 1 and 3 see at most 2 enemy heroes and pos 2 sees at most 4.

**Modes**
- Round logic assumes the usual pick order: pos 4/5, then 1/3, then 2.
- Turbo needs its checkbox ticked. The mode isn't detected automatically.

## Known risks to check

- **Hovers:** in the replay, Muerta was logged as a teammate's pick when only 2 picks were showing, and the cause is unknown. If hovers dim heroes, the tool could warn about a double pick that didn't happen, or treat a hero as gone when it's still available.
- **Picks at a reveal:** when both teams' picks appear at once, the tool can't always tell whose is whose, so a teammate's hero could be counted as an enemy and slightly skew the advice.
- **Timer running out:** behaviour during the 30-second gold penalty period is untested. Auto-pick is meant to fire before that starts.
- **Wrong hero:** the Attributes check protects against a re-sorted grid, but nothing confirms the selected hero before Lock In is clicked. GSI only reports it afterwards.

## Things left on this PC

- **Dota config:** `gamestate_integration_dota_afk.cfg` in Dota's `game\dota\cfg\gamestate_integration` folder. It only sends game data to this PC, and deleting it undoes it.
- **Launch option:** Dota was started with `-gamestateintegration` for this session only. It isn't saved in Steam yet, so add it for future launches (see README).
- **Recordings:** the `recordings` folder holds about 110 MB of screenshots and game data, including other players' names. The tests use one match from it, so those tests skip themselves if it's deleted.
- **Secrets:** `settings.json` stores the GSI token, and your Telegram token once it's set up. Don't share or commit it.
- **Saved images:** the Accept button, sort label and ban banner images are in `cache`. The tool needs them, so don't clear that folder.

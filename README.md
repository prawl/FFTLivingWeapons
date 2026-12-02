# FFTModGates

One rulebook for every FFT mod. Each mod carries a copy of this folder, runs the same checks on
every build, and keeps only its own starting numbers. From the day a mod takes it, no number a
gate measures can get worse, and the copy itself cannot drift from what was published.

## What is in here

| Folder | What it holds | What a mod supplies |
| --- | --- | --- |
| `Logging/` | The logger every mod writes through (ILogger, ModLogger, FileConsoleLogger, NullLogger, ScopedLogger), compiled into the mod's own DLL as linked source | Its `LogVerb.cs` in the `ModGates.Logging` namespace |
| `Tests/` | The shared contract tests and the helpers they read the repo through, compiled into the mod's test project | Its `rules.json` and the baselines under `docs/health` |
| `tools/health.py` | The code health report, the ratchet, the floor and the per-file rows | Nothing beyond `rules.json` |
| `tools/manifest.py` | The fingerprint list, so the copy cannot drift | Nothing |
| `tools/doc_check.py` | The doc check: the doc lines a repo's own list rejects, flagged before a review is asked for; the rule kinds sit in `doc_kinds.py` and the reader in `doc_tree.py`, with tests in `Tests/Python` | Its `docs/doc_check.json`, or none, and the check is skipped |
| `tools/style_scan.py` | The one second read of the comment and style rules, run after each edit by the shared setup's hook and by hand before `dotnet test`; the rules sit beside it in `style_rules.py` | Nothing beyond `rules.json` |
| `pipeline/gates.ps1` | The gate functions: manifest, format, unit tests, health, doc check, temp leftovers | Its own gates below the dot-source line |
| `Directory.Build.targets` | Warnings as errors and code style in the build | One import line |
| `.editorconfig` | The code style the build enforces | A byte-for-byte copy at its root |
| `MANIFEST.sha256` | A fingerprint per file, checked on every build | Nothing |
| `docs/GAME_FACTS.md` | A pointer. The game facts every mod reads moved to their own repo, `prawl/FFTGameFacts`, together with the rules that hold each fact's shape | Nothing. Its sessions send facts to that repo's keeper session |

`Selftest/` holds a stand-in mod library and a stand-in test project, so the package is compiled
here exactly the way a mod compiles it and is held to the rules it enforces. `docs/merge/`
records where every rule from the five original copies went.

## How a mod takes it

Everything below is one commit. No gameplay code moves.

1. Vendor the folder as a subtree at a tagged version, so worktrees and fresh clones need nothing
   extra and the mod decides when it moves:

   ```
   git subtree add --prefix gates https://github.com/prawl/FFTModGates.git v0.1.1 --squash
   ```

2. Add `rules.json` at the repo root. Three readers parse it, the gate script, health.py and the
   shared tests, so every key is listed here once:

   | Key | Read by | Meaning |
   | --- | --- | --- |
   | `prod` | all three | The production code folder |
   | `tests` | health.py, tests | The test folder; Python files under it count as test lines too |
   | `pythonProd` | all three | Optional. Folders whose Python counts as production code, `tools/lib` included; the day a folder is first listed is its line in the sand |
   | `ticketPrefix` | gate script, tests | The ledger id prefix |
   | `projects` | gate script | Every csproj `dotnet format` verifies |
   | `testProjects` | gate script | Every csproj `dotnet test` runs |
   | `modConfig` | health.py | The JSON whose `ModVersion` names the release, or a plain file holding the version |
   | `devDefine` | health.py | Optional. The `#if` that compiles a dev spike out of release builds |
   | `tempPrefixes` | gate script | The temp folder names the repo's tests create |
   | `tempKeep` | gate script | Any fixed temp folder a test rebuilds every run |
   | `loggingDoc` | tests | Optional. The verb table, default `docs/LOGGING.md` |
   | `docCheck` | gate script, doc check | Optional. The doc check's list, default `docs/doc_check.json`; a repo with no list skips the check |
   | `emDashScope` | tests | Optional. Folders and files where an em dash fails the style contract; left out, nothing is scanned, so data files with design notes stay out |

   ```json
   {
     "prod": "LivingWeapon/",
     "tests": "LivingWeapon.Tests/",
     "ticketPrefix": "LW",
     "projects": ["LivingWeapon/LivingWeapon.csproj", "LivingWeapon.Tests/LivingWeapon.Tests.csproj"],
     "testProjects": ["LivingWeapon.Tests/LivingWeapon.Tests.csproj"],
     "modConfig": "mod/ModConfig.json",
     "devDefine": "LWDEV",
     "tempPrefixes": ["lw_"],
     "tempKeep": []
   }
   ```

3. Compile the logger into the mod and the tests into the test project, as linked source:

   ```xml
   <ItemGroup>
     <Compile Include="..\gates\Logging\*.cs" Link="Gates\Logging\%(Filename)%(Extension)" />
   </ItemGroup>
   ```

   ```xml
   <ItemGroup>
     <Compile Include="..\gates\Tests\**\*.cs" Link="Gates\Tests\%(RecursiveDir)%(Filename)%(Extension)" />
   </ItemGroup>
   ```

   The traps the first mod hits, in order:

   - `LogVerb.cs` moves into the `ModGates.Logging` namespace, keeps a `Token()` extension
     giving each verb its bracket text, carries a `Trace` member, and has at least three
     members. `Selftest/Mod/LogVerb.cs` is the shape.
   - One file holds `global using ModGates.Logging;`.
   - The mod's assembly needs `[assembly: InternalsVisibleTo("<its test assembly>")]`. The logger
     types are internal.
   - `Mod.cs` calls `ModLogger.Init(modDir, "[Living Weapons]", "livingweapon")`. A mod with a
     flight recorder passes its flush as the `errorFlush` hook, and one that counts quiet faults
     passes `faultNote`.
   - The test project needs a module initializer that calls `ModLogger.UseNullLogger()` and
     turns off parallel test classes, since the facade is one static. `Selftest/Tests/TestSetup.cs`
     is the shape.
   - A csproj that sits at the repo root globs every `.cs` under it, including `gates/`. Add
     `<Compile Remove="gates\**" />` to that project.

4. Import the build settings from a root `Directory.Build.targets`:

   ```xml
   <Project>
     <Import Project="gates\Directory.Build.targets" />
   </Project>
   ```

   Then delete the same settings from the csproj files; the shared file owns them now. A repo
   still paying down warnings sets `ModGatesWarningsAsErrors` to false in that root file. The
   health gate then counts the build's warnings on every run and holds them to
   `docs/health/warnings.json`: the first run writes the record, a lower count moves it, a
   higher count is refused. Raising the record is the owner's call, with the ledger row named
   in its `card` field.

5. Load the gate functions at the top of `tools/pipeline.ps1`, keep the repo's own gates below,
   and run them inside the gates' own temp folder:

   ```powershell
   . "$PSScriptRoot\..\gates\pipeline\gates.ps1"
   ```

   ```powershell
   $gateTemp = Enter-GateTemp
   try {
       Invoke-ManifestGate -FailVerb DEPLOY
       Invoke-FormatGate -FailVerb DEPLOY
       Invoke-UnitTestGate -FailVerb DEPLOY
       Invoke-HealthGate -FailVerb DEPLOY
       Invoke-DocCheckGate -FailVerb DEPLOY
       Invoke-TempLeftoverGate -FailVerb DEPLOY -GateTemp $gateTemp
   }
   finally { Exit-GateTemp -State $gateTemp }
   ```

   The CI workflow sets `GATES_BASE_SHA` to the commit a push started from, so the health
   ratchet also judges against the memory on main, not only the last commit:

   ```yaml
   env:
     GATES_BASE_SHA: ${{ github.event_name == 'pull_request' && github.event.pull_request.base.sha || github.event.before }}
   ```

6. Copy `gates/.editorconfig` to the repo root. The style contract checks the two match.

7. Record today's numbers and commit them with the hookup, with
   `python gates/tools/health.py floor --write`. It writes `docs/health/floor.json`, the totals,
   and `docs/health/files.json`, one row per production file. From then on a build with no
   committed floor is refused, not warned about. Release records the repo wrote before that day
   stay in its trend and never set a bar; the first floor is the line in the sand. From then on
   the shared pre-commit (`install_git_hooks.sh <repo>` from the setup repo) runs the same
   command for every commit that touches production code and stages the two files, so a
   shrink, a new file or a gone file never reaches the ratchet unrecorded. A floor that would be
   worse refuses the commit with the row to paste, since widening stays the owner's call.

## The per-file rule

Every production file has a row in `docs/health/files.json`: comment lines, longest comment
block, code lines, silent catches and methods over 60 code lines. The health ratchet holds each
file to its row on every build.

- Comment lines and the longest block are frozen at the row. One more comment line fails.
- Code lines may grow up to 200, silent catches and long methods not at all. A file already over
  one of those lines on day one carries the debt as its row, and that row only shrinks.
- A file with no row is new and meets the full rule, under 200 code lines included. A rename is a
  new file.
- The parts of a `partial` type are summed under one row named `partial <Type>`, so splitting a
  file without a real seam changes nothing.
- Python under a folder `rules.json` lists in `pythonProd` gets the same row, keyed by its repo
  relative path, with a silent catch being an `except` whose body is only `pass` and a long
  method a `def` over 60 code lines. The day a folder is first listed, every file under it is
  debt rather than new, the line in the sand for that language. A repo that lists nothing sees
  no change, and a repo whose record holds no C# row at all is no longer refused for that alone.
  Listing a folder after the first floor moves the totals too, so that floor is the owner's,
  written with `floor --write --allow-worse --card <id>` citing the card that opted the folder in.
- When a file shrinks, or is new, or is gone, the row must follow before a build passes. The
  shared pre-commit writes it into the commit for you; by hand it is
  `python gates/tools/health.py floor --write`, committed with the change. The comment budget
  test reads the same rows, so `dotnet test` says the same thing earlier.
- Widening a row or a total is the owner's call. Every refusal ends with a Backlog row to paste
  that names the rule it wanted to bend and why, under the next free ledger id. The owner then
  runs `floor --write --allow-worse --card <id>` citing that row. The records remember the card,
  and the ratchet judges a widened key at HEAD alone, so the override survives CI's base ref. A
  pile of such rows against one rule says the rule is wrong, not the code.

## The doc check

Before a review is asked for, `tools/doc_check.py` reads the repo's docs and lists every line the
repo's own list says it does not want. It only reports and never edits. What it lists is what a
reviewer would otherwise spend a round on: a sentence still describing a retired plan, a pointer
to something gone, a page with no room left under its cap, or a line calling work unpublished
when the tip already holds it.

```
python gates/tools/doc_check.py check                 # the working tree, with HEAD as the tip
python gates/tools/doc_check.py check --rev 1f4d4e24  # one commit, read from git, no checkout
```

Each hit prints as `path:line: rule: why`. `Invoke-DocCheckGate` runs it in the pipeline. The
list's `mode` says what a hit does: `block` fails the gate, and `warn` prints every hit and
passes, for a repo still clearing its first hits. The exit is 1 on a blocking hit and 2 on a list
that cannot be read; `--mode` overrides the list for one run. A repo with no list is skipped.

The list is `docs/doc_check.json`, or the file rules.json names as `docCheck`:

```json
{
  "mode": "warn",
  "scope": ["docs/", "README.md"],
  "suffixes": [".md", ".txt"],
  "skip": ["docs/exam/"],
  "rules": [
    {"id": "owner-as-assignee", "kind": "term", "pattern": "^ +owner: ", "files": ["docs/TODO.md"],
     "why": "names an assignee, but owner means the owner alone", "seen": ["merge review 2", "merge review 3"]},
    {"id": "stale-location", "kind": "claim", "skip": ["docs/research/*_plan_????-??-??.txt"]},
    {"id": "rules-page-room", "kind": "cap", "file": "docs/OWNER_RULES.md", "max": 9900, "headroom": 100}
  ],
  "allow": [{"rule": "stale-location", "file": "docs/DOC_MAP.md", "text": "fixes-before-menu",
             "why": "names the branch the snapshot was taken on, a record of that day"}],
  "candidates": [{"kind": "count-vs-list", "seen": ["merge review 3"], "note": "a count its own list disagrees with"}],
  "judgment": []
}
```

`scope` is required, and a list without one is refused. `scope` and `skip` take a folder ending in
a slash, a glob or a file; `suffixes` defaults to `.md`.

| Kind | Flags | Takes |
| --- | --- | --- |
| `term` | a line matching a pattern the repo has retired | `pattern`, `why` |
| `path` | a repo path the tree lacks; a name followed by `*`, `<` or `{`, at once or after one slash, is a pattern and left alone | |
| `id` | a ledger id that neither docs/TODO.md nor docs/CHANGELOG.md holds | `prefix`, else rules.json's `ticketPrefix` |
| `hash` | a hash of 7 to 10 or 40 characters, with a digit and a letter, that names no commit; 11 to 39 are fingerprints | `notAfter`, words like `dll` or `sha256` whose hex is no commit, read past a list such as `dlls a1b2c3d4 and e5f6a7b8` |
| `cite` | a `path:N` or `path:N-M` past the file's end, or a `path:N` on a blank line | |
| `cap` | a page over `max` characters as a fresh Windows checkout counts them, or with less than `headroom` left | `file`, `max`, `headroom` |
| `claim` | a sentence calling a commit, branch or file unpublished, off main or on a branch, when the tip holds it | |

Every rule takes an `id` and a `kind`, and may take `why`, `files` (only these), `skip`, `seen`
and `note`. A claim is read as a whole sentence across wrapped lines and judged as if the tip were
main. A commit or branch the sentence names is the work it speaks of, so a file in it counts only
when it names neither. A claim that names nothing of its own takes the commits of the entry it
sits in, so "It stays on this branch" under a SHIPPED hash is judged by that hash. A branch counts
as merged only when every ref of its name is in the tip's history.

An `allow` entry quiets one kind of hit on one file's lines that hold its text, in the line or in
the hit's message, and says why. An entry that quiets nothing is itself a hit, so the list cannot
rot.

The nit loop: when a review raises a nit the check could have caught, its kind goes under
`candidates` with the review named in `seen`. A second sighting turns it into a rule. A nit only a
reader can judge goes under `judgment` and stays with the reviewers.

### Scoring a review

After each review round, `score` runs the check on the commit the review read, with today's list,
and matches every blocker and nit in the verdict against the hits. A finding counts as caught when
a hit sits inside a line range it cites, give or take one line, or when it names a capped page
that has a hit and speaks of its size (cap, characters, size, room, headroom, bytes). A cite that
names a file's exact repo path means that file alone; a shorter one means every file it is the
tail of. Any other cite is read as a full path and counts only when the folder just before the
repo path is the scored repo's own or one named with `--checkout`, so a cite into another repo, or
into a copy kept under `gates/`, never takes this repo's hit. A review that read a temporary
checkout cites full paths through it, such as `Temp\bb_wt_attacks\docs\TAPE_SPEC.md:108`, and
those miss unless the score names that folder: `--checkout bb_wt_attacks`, once per folder, the
name and not its path. A nit runs on over the lines it wraps onto until a blank
line, the next nit, a numbered item or a new part (a line starting `#`, `**`, THUMBS UP or DOWN,
or "not checked"). A finding that is part judgment and part checkable counts as caught.

```
python gates/tools/doc_check.py score --verdict review_r1.txt --rev a016470d --stage BB-merge-main-1202 \
    --round 1 --log ~/.claude/hooks/review-metrics.log
python gates/tools/doc_check.py summary --log ~/.claude/hooks/review-metrics.log
```

Each round appends one line to the log, its cells split by ` | `:

```
2026-12-02 03:36:18 | FFTBattleBrain | BB-merge-main-1202 | round 1 | FIX-NEEDED | a016470d |
blockers 2, caught 2 | nits 4, caught 0 | nit classes: comment-doc 1, hygiene 1, process 1,
test-missing 1 | caught by: stale-location 2 | list C:/Users/.../FFTBattleBrain.json
```

That is the review's time, the repo, the stage, the round, the verdict, the commit it read, its
blockers and how many the check would have caught, the same for its nits, the nits by class, the
rules that caught them, and the list it was scored with. `summary` reads the log back: rounds to
pass for each stage, blockers and nits caught, and nits by class and catches by rule for each repo.
The lines of the reviews a list was seeded from score that list against its own source, so they
mark the starting point, not a measure of it.

## Every frozen number

A refusal from a test that freezes a count names its baseline and what moves it, so the fix and
the baseline land in one edit. The same list, in one place:

| Baseline | Who reads it | What moves it |
| --- | --- | --- |
| `docs/health/files.json` | the health ratchet, the comment budget test, the silent catch test | `python gates/tools/health.py floor --write` for a shrink, a new file or a gone file, which the shared pre-commit runs for you; `floor --write --allow-worse --card <id>` when the owner widens a row |
| `docs/health/floor.json` | the health ratchet's totals | the same command |
| `docs/health/style.json` | the style contract's doc width and comment width counts | hand written, `"docs": {"docs/X.md": n}` and `"comments": {"File.cs": n}`; no command |
| `docs/health/warnings.json` | the warning ratchet in the health gate | the gate writes a lower count; the owner raises it by hand and names the ledger row in `card` |
| a mod's own counts (proof claims and the like) | that mod's own tests | its own README says |

## Taking a newer rulebook

```
git subtree pull --prefix gates https://github.com/prawl/FFTModGates.git v0.2.0 --squash
```

The commit is the moment the mod takes the new rules. `gates/VERSION` says which, every build
prints it, `/gates` in a session shows it beside the session gates, and the manifest gate refuses
a build when any file under `gates/` differs from the published list. A fix to the rules goes
upstream here, never into a mod's copy.

## Who is on it

| Mod | Rulebook | Since | Hookup commit |
| --- | --- | --- | --- |
| Treasure Master | v0.2.0 | 2026-11-03 | 2a41233 |
| Living Weapons | v0.2.0 | 2026-11-03 | 3d265cba |
| Offensive Chemist | v0.2.0 | 2026-11-03 | 9feffe2 |
| Color Customizer | v0.2.0 | 2026-11-03 | 83f64593 |
| The private mod | not yet | | |

The hookup commit is the one that took the version shown. Offensive Chemist runs the rulebook
without the health gate until its Python is opted in.

The paydown of the recorded debt starts when every row names a version.

## What stays in each mod

Tape tests, data pipeline gates, and the docs, readme, proof claim and pipeline manifest
contracts, because each one checks that mod's own files.

## Working on this repo

`.\Check.ps1` runs every gate here, under Windows PowerShell 5.1 and PowerShell 7 in CI. The
shared pre-commit rewrites `MANIFEST.sha256` on every commit here; without the shim, run
`python tools/manifest.py write` before committing, since a stale list fails the check. The
ledger is `docs/TODO.md` and `docs/CHANGELOG.md` with the MG id prefix.
`python tools/style_scan.py` answers the comment and style rules in a second, on the whole repo
or on the files named; the shared setup runs it after every edit, so a slip shows before the
gate does. The doc check's tests are Python, `python -m unittest discover -s Tests/Python`, and
`.\Check.ps1` runs them before the doc check reads this repo's own list.

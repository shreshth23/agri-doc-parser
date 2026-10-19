# Rule engine deck: what each slide says

Deck: `docs/rule_engine_explainer.html` (open in a browser, arrow keys to move). 9 slides, about 10 minutes.

## The story in four sentences

Climate similarity already ranks districts for a variety. We want to add **rules** that check one specific risk for that variety in each district, such as overheating at flowering. We propose building every rule out of small reusable **signals**, each of which measures one thing on the district's data. Rules, signals and data sources are all JSON files, kept per crop, so adding a new dataset or trait does not mean rewriting the engine.

## Words we use

| Word | Meaning |
|---|---|
| Rule | A check for one risk. Gives each district a status: excluded, flagged, passed, or not applicable. |
| Signal | One measurement that returns one number (or true/false). Example: "share of seasons where flowering Tmax is above a threshold". |
| Variable | One named column of data, e.g. flowering Tmax. |
| Source | A dataset that provides variables: ERA5 stage features, rainfall before flowering, computed day length. |
| Variety attribute | One trait of the variety, e.g. heat tolerance. |
| District's table | For one district, one row per season: 5 years × 3 sowing timings = up to 15 rows. Signals are measured on these rows. |
| Not applicable | The rule could not be judged (trait missing or no data). It is not the same as "passed". |

## Slide by slide

**1. Rule Engine: Rules Built from Signals**
Shows the four building blocks and how they connect: a rule uses a signal, a signal needs a variable, a source provides it, and the rule reads the variety's attributes.
Say: a rule does not read data itself. It combines signals. The same signal can be reused by another rule with a different threshold, and any dataset can be added as a source. Rules only mark districts; they never change the ranking order.

**2. System Architecture**
Shows where the rule engine sits: web pages on top, the API, the logic layer, the data layer.
Say: the flow is unchanged up to the ranking. The API ranks districts first, exactly as today, then hands each ranked district to the rule engine. The new parts are the catalogue (reads the JSON), the district table, and the source loaders. Point at the blue box: that is the only part this talk is about.

**3. Inside the Rule Engine**
Shows the engine alone as five steps: read the JSON once, then for every district build its table, measure the signals, apply the rule, give a result.
Say: datasets fill the columns of the table; the variety's traits set the threshold. The JSON is checked when it is loaded, so a typo in a file is reported by name before anything runs. If a trait or the data is missing the answer is "not applicable"; nothing is guessed.

**4. Example: One District, One Rule**
Shows slide 3 again with numbers, for the heat rule and a heat-sensitive variety.
Say: read it left to right. The table has 15 rows of flowering Tmax. The signal counts how many are above 33 °C: 13 of 15, so 0.87. The rule fires at 0.40 or more, so this district is excluded. The 33 °C came from the variety (sensitive → 33). A moderate variety would use 36 °C and a tolerant one 39 °C with the same signal.

**5. How One Rule Decides**
Shows the decision path as a flowchart with four ways to end in "not applicable".
Say: a rule only says passed or excluded after four checks: right crop, traits known, signals measurable, decision clear. This matters because only about 2% of rice records state heat tolerance. For the rest, the honest answer is "not applicable", not a false "passed".

**6. Signals in the First Set**
Shows the 8 signals we plan first, in four groups: heat, water, daylight, variety.
Say: two per group. Six are measured on the district's rows, two just read the variety record (tall stem, not drought tolerant). A district signal needs at least 3 usable rows out of 15, otherwise it is unknown. One signal (sunrise during flowering) has no rule yet; it is there for the morning-heat rule on slide 8.

**7. Which Signals Trigger Which Rule**
Shows traits on the left, signals in the middle, the three rules on the right.
Say: walk one line at a time.
- Heat at flowering: excludes when flowering Tmax is above the variety's threshold (33 / 36 / 39 °C) in 40% or more of seasons.
- Pre-flowering dryness: flags when the variety is tall, not drought tolerant, and rain before flowering is below the cut-off (210 / 225 / 210 mm for short / medium / long duration) in 40% or more of seasons.
- Day-length shift: a demonstration, off by default. Flags a photoperiod-sensitive variety when day length at panicle initiation differs by more than 0.5 h between source and target district.
Solid lines decide the rule; dashed lines are only shown in the reason text.

**8. Adding a New Variable: Hot Mornings at Anthesis**
Shows what it takes to add "flag if it is above 37 °C in the morning during flowering".
Say: our ERA5 data has only the daily maximum, so this needs a new hourly export (06–11 IST over the flowering window). After that it is three JSON files: one source that declares the new column, one signal that reads it, one rule that uses the signal. The engine, the API and the page do not change. This is the main reason for the design.

**9. Plan and Limits**
Shows what we build first, how we check it, the limits, and the order of work.
Say: first version is rice only, 3 rules, 8 signals. The check is simple: the two rules we have today must give the same answers in the new engine. Then state the limits before being asked: thresholds are calibration and not validated by an agronomist; trait coverage is thin (heat about 2%, drought 1.7%); the heat rule uses the daily maximum, not the temperature at the hour of anthesis.

## Questions that may come

- **Why JSON and not Python for rules?** So a rule can be read, reviewed and changed without touching code, and so every rule is checked the same way when loaded. Python is needed only when a new kind of dataset has to be read.
- **Where do 33 / 36 / 39 °C come from?** Mid-bands from Satake & Yoshida 1978, which we know secondhand. They are starting values to be calibrated, not validated thresholds.
- **Why 15 rows?** Five recent years, and for each year three sowing timings (0, 1, 2 weeks after monsoon onset), so one bad or lucky year does not decide the result.
- **Why 40%?** A starting value: the rule fires if the problem shows up in roughly two seasons out of five. It is a parameter in the rule's JSON.
- **Do rules change the ranking?** No. They add a status and a reason next to each district.
- **What about other crops?** JSON is split into `common/` and `crops/<crop>/`. A new crop gets its own folder; rice files are not touched.
- **Where do the numbers on slide 4 come from?** A quick trial of the heat rule on one district's ERA5 data, used here only as an example.
- **How is this like the landscape-diagnosis project?** Same idea of named signals feeding a decision. The difference we chose: missing data is never filled with a default; the rule says "not applicable" instead.

## If short on time

Slides 1, 3, 7 and 8 carry the whole argument. Slide 2 can be one sentence, slide 4 can be skipped if slide 3 was clear, and slide 6 can be shown without reading the cards.

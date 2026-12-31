# Changelog

All notable changes to this integration are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- The pace, speed and cadence of an iPhone workout leave its pauses out, as they do for an
  Android workout, once the app sends how long the workout was going: the optional
  `active_duration_seconds` of
  [protocol 1.5](https://github.com/owen282000/life-dashboard-protocol/blob/1.5.0/CHANGELOG.md).
  The length of the workout stays as it is, pauses included. A past workout that is sent again
  with it gets its pace worked out again and keeps its other details.

## [1.11.0] - 2026-12-28

### Added

- **Keep cycle tracking records**, an option under **Configure**, off by default. When it is
  on, the periods, flow, bleeding between periods, ovulation tests and cervical mucus that a
  phone sends are kept for 400 days. A record you edit or delete on the phone changes here too.
  The records are stored in the integration's file in `.storage`, so every Home Assistant
  backup contains them too, and every user of your Home Assistant can read them with the action
  below. Turning it off deletes what was kept, but not from backups made before. They never get
  a sensor or a statistic, and they stay out of the diagnostics, not even counted. Sexual
  activity is not kept. Asked for in discussion
  [#85](https://github.com/owen282000/life-dashboard-ha/discussions/85). Contributed by
  @kate-in-dev in [#141](https://github.com/owen282000/life-dashboard-ha/pull/141).
- The action `life_dashboard.get_cycle`, which returns those records for a phone as response
  data, one list per kind, oldest first, with an optional `start` and `end` date, for cards,
  templates and scripts that work out a cycle day or a phase themselves. With the option off, it
  returns an error that says where to turn it on.
  [docs/entities.md](docs/entities.md#cycle-tracking) has the details.

### Fixed

- A deletion whose type or record ID is not text is skipped. Before, it could make the whole
  payload fail with a `400`. The apps never send one.
- A phone that is removed while a sync or older history is still coming in no longer leaves its
  history file in `.storage`.
- A payload that comes in while the integration reloads or can't be set up is no longer lost.
  Home Assistant answered it with an empty `200`, which the app takes as delivered. It now gets a
  `503`, so the app keeps it and sends it again. While Home Assistant starts, it can still
  happen for some seconds, before any integration has been loaded.

## [1.10.1] - 2026-12-24

### Fixed

- The long-term statistic of blood glucose now carries Home Assistant's blood glucose unit class,
  so a statistics graph can show it in mg/dL as well as mmol/L. A glucose statistic you already
  have gets the class with the next sync, its history included. Asked for on the feedback board.

## [1.10.0] - 2026-12-14

### Added

- The rest of a meal's food label as day sums next to calories, protein, carbs and fat, each with
  its own long-term statistic: `dietary_fibre_today`, `sugars_today`, `saturated_fat_today`,
  `monounsaturated_fat_today`, `polyunsaturated_fat_today` and `trans_fat_today` in g,
  `cholesterol_today`, `sodium_today`, `potassium_today` and `caffeine_today` in mg. Unsaturated
  fat and the other vitamins and minerals, from calcium to vitamin K, get a sensor too, in g, mg
  or μg, but it starts disabled so a food app that writes all of them doesn't fill the device
  page; their statistics are kept either way. Each sensor appears once a meal carries its
  nutrient, so what you get depends on what your food app writes. Meals taken in before this
  only kept their calories, protein, carbs and fat; **Send history** in the app fills in their
  nutrients without counting anything twice. Asked for in discussion #126.

### Changed

- Pace, speed and cadence of a workout leave out the time it was paused or resting, so a run
  with 10 minutes at a traffic light gets the pace the watch shows instead of a slower one. The
  pauses and rests come from the segments the Android app sends inside a session; a pause and a
  rest at the same time count once, and only the part inside the session counts. The length of
  the workout stays the whole session. When the pauses leave less than a minute, the whole
  session counts as before. A workout without pauses, and every workout from an iPhone, is
  unchanged. A past workout that a backfill sends again with its pauses keeps its other details
  and gets the pace over its active minutes.

### Fixed

- A body that is not strict JSON is refused with `400`, as the Life Dashboard Protocol asks
  (R29, R39): `NaN` and `Infinity`, a number no double holds, half a surrogate pair in a
  string, a name twice in one object, text that is not UTF-8, and nesting deeper than 64
  levels. Before, `NaN` reached a sensor and very deep nesting gave a `500`. Only a body with a
  valid signature gets this far, so only the paired phone could send one, and the apps never do.

## [1.9.0] - 2026-12-05

### Added

- On an iPhone the latest `body_mass_index` and `waist_circumference` (m) from Apple Health, as
  the Health app or a scale's app wrote them, with mean, minimum and maximum per hour as a
  statistic. The body mass index is a plain number without a unit, as a BMI is usually read.
  Each sensor appears the first time the phone sends its type, so nothing changes on Android or
  before the iPhone app sends them. A deleted record leaves the sensor and the statistic as they
  were, as for weight. Needs iPhone app 1.16.0. Requested on the feedback board.

### Security

- `life_dashboard.zip` on the release comes with signed build provenance, so anyone can check it
  was built from this repository by its release workflow:
  `gh attestation verify life_dashboard.zip --repo owen282000/life-dashboard-ha`. The sigstore
  bundle and the in-toto statement are attached next to the zip.

## [1.8.1] - 2026-12-04

### Security

- Measurements for the phone only go out in answer to a request made within 10 minutes of
  Home Assistant's clock. A request's signature has no time in it, so one that someone
  captured on the way, behind a proxy that ends TLS or on a plain `http://` address,
  verified again later, and was answered with every reading waiting for the phone at that
  moment. A replay now gets the answer without readings. Nothing changes for the phone: it
  sends a request as soon as it makes it, and a sync from its outbox still has its
  confirmations taken, with the readings following on the next sync. Found while writing
  down the [Life Dashboard Protocol](https://github.com/owen282000/life-dashboard-protocol).

## [1.8.0] - 2026-11-29

### Added

- A workout uses the app's own figures for the session when the app sends them: `kcal` for
  `active_calories` and `meters` for `distance_km`, with the pace or speed that follows from that
  distance. They are the phone's figure for that one session, counted once however many apps
  wrote records during it, so they go before what the integration adds up from the records. That
  also ends the estimate for a watch that writes its calories per hour or per day, as Samsung
  Health and Coros do. A workout without them, and every other detail, is read from the records
  as before, and a figure that cannot be right is ignored. A past workout that is sent again
  with these figures keeps its other details. Needs Android app 1.36.0 or iPhone app 1.15.0,
  the versions that send the two fields. Thanks to @ak111pro, whose workout details in
  [#31](https://github.com/owen282000/life-dashboard-ha/pull/31) this builds on.
- Sensors and long-term statistics for the types the apps are adding. Each sensor appears the
  first time a phone sends its type, so nothing changes before the app version that does:
  Android app 1.36.0 and iPhone app 1.15.0.
  - Day totals, next to steps and distance: `floors_climbed_today`, and on Android
    `elevation_gained_today` (m) and `wheelchair_pushes_today`, on an iPhone
    `time_in_daylight_today` (min). Each has its day statistic.
  - An iPhone's activity rings: `move_ring_today` (kcal), `exercise_ring_today` (min) and
    `stand_ring_today` (h), with the goal as an attribute, and a statistic per day. A day that is
    sent again replaces itself. For a Move ring that counts time there is `move_ring_time_today`.
  - On Android the latest `power` (W), `cycling_pedaling_cadence` (rpm) and `steps_cadence`
    (steps/min) of a workout, with mean, minimum and maximum per hour.
  - On an iPhone the latest `walking_speed`, `walking_step_length`, `walking_asymmetry`,
    `walking_double_support`, `walking_steadiness` (with its classification) and
    `sleeping_wrist_temperature`, with mean, minimum and maximum per hour.
  - On an iPhone `breathing_disturbances` (events/h): Apple Health's Breathing Disturbances for
    the last night, the interruptions in your breathing per hour of sleep as an Apple Watch
    measures them. One value per night, at the moment you woke up, with mean, minimum and maximum
    per hour as a statistic. Needs iPhone app 1.15.0, iOS 18 and an Apple Watch Series 9,
    Ultra 2 or later.
  - Planned workouts from Health Connect are taken in and counted, and get no sensor: the phone
    sends only the plans that changed, so one payload can't say which workout is next.

## [1.7.0] - 2026-11-29

### Added

- Screen time per time slot. An app that sends `slots` with a screen time day, the use per
  quarter of an hour and per app, gets a sensor **Screen time timeline** on the phone's device.
  Its state is the start of the newest slot, and its attributes `slot_minutes`, `since` and
  `slots` are what a card such as the Life Dashboard Before Bed Card draws the evening from, with
  the apps of each slot by name. The integration keeps the slots of the last 31 days itself, so
  the sensor is whole after a restart and doesn't depend on the recorder, which the three
  attributes stay out of. To keep the state small it carries the last eight days whole and, of
  the older days, only the totals of the slots in the three hours before each main night. A phone
  whose app doesn't send slots yet is unchanged and gets no such sensor. Android app 1.35.0
  sends them. See [Per time slot](docs/entities.md#per-time-slot).
- The protocol vectors (version 2) have a screen time sync with slots.

## [1.6.0] - 2026-11-27

### Added

- A repair for a phone that has not sent anything a day after it was added. It says where to get
  the Life Dashboard app, how to show the phone's QR code again (Reconfigure), and links the
  troubleshooting guide for syncs that don't arrive. It goes away by itself with the first sync,
  and a phone that synced before never gets it.
- The dialog for adding a phone links to the app on Google Play and the App Store.

## [1.5.2] - 2026-11-26

### Fixed

- A night that one app wrote in several versions counts once. Samsung Health can write the same
  night three times from the same start: a part of it, the night it shows with its stages, and a
  rougher estimate with more time asleep but hardly any deep sleep or REM. The integration took
  the rough one as the main night, and `sleep_minutes` added up all three, 22 hours for one night.
  Now sessions from one app that overlap on the same date are versions of one night: the one with
  the most deep sleep and REM speaks for it, and only that one is in `sleep_minutes`. Naps and a
  second app's copy of the night count as before. The nights the integration keeps are written
  again once at the first start, so the dates already affected are right too. Reported by
  @therave79-stack in [#87](https://github.com/owen282000/life-dashboard-ha/issues/87), with the
  three records that showed what Samsung writes.

## [1.5.1] - 2026-11-25

### Fixed

- A day total without data for the new day yet no longer shows the day before. When the morning
  sync had steps for today but no active energy, **Active calories today** kept yesterday's value
  until the first record of the day; it reads 0 now. The four day totals also start again at 0 at
  midnight, like the exercise and nutrition sensors, so a quiet period overnight does not leave
  yesterday on the dashboard
  ([app discussion #257](https://github.com/owen282000/life-dashboard-companion-app/discussions/257)).

## [1.5.0] - 2026-11-23

### Added

- Workouts are kept after their two days. A workout that is no longer of yesterday or today stays
  with the details it had, for as long as the ledger keeps days, and one that arrives when it is
  already older, as with **Send history** in the app, is kept with the records the phone sends
  for it ([#82](https://github.com/owen282000/life-dashboard-ha/discussions/82)). The exercise
  sensors read what they always read.
- The action `life_dashboard.get_workouts`, which returns the workouts the integration keeps for
  a phone as response data, for other integrations, cards and scripts that build on them. Each
  workout has the format of an entry of the `sessions` attribute: the kind, start and end, the
  minutes and its details, oldest first, with an optional `start` and `end` date.
  [docs/entities.md](docs/entities.md#past-workouts-as-data) has the details. Contributed by
  @MulletBoy in [#83](https://github.com/owen282000/life-dashboard-ha/pull/83), for ActiveRings.

## [1.4.0] - 2026-11-22

### Added

- The action `life_dashboard.get_sleep_nights`, which returns the sleep sessions the integration
  keeps for a phone as response data, for other integrations, cards and scripts that build on
  them ([#77](https://github.com/owen282000/life-dashboard-ha/discussions/77)). Each night has
  the format of the `last_sleep_asleep` attributes: the wake date, start and end, the minutes
  per stage and the `stages` timeline, with an optional `start` and `end` date. Every session of
  a wake date is returned, so the reader picks the main night;
  [docs/entities.md](docs/entities.md#past-nights-as-data) has the details. Contributed by
  @MulletBoy in [#79](https://github.com/owen282000/life-dashboard-ha/pull/79), for SleepRings.

## [1.3.0] - 2026-11-22

### Added

- The integration's side of sending measurements to a phone paired through Home Assistant
  Cloud ([#39](https://github.com/owen282000/life-dashboard-ha/issues/39)). The cloud hands
  the phone the status, the body and the Content-Type of an answer and drops the `X-Signature`
  header, so the app refused the readings. A request that carries `"answer": "body"` in its
  `writeback` block is now answered with the signature inside the body:
  `{"life_dashboard_signed": 1, "answer": "<the answer as text>", "signature": "sha256=..."}`,
  signed with the same key over the same bytes as before. A request that doesn't ask gets the
  answer it always got, and an answer without a valid signature is still never taken. It works
  once the Android app asks for it; [docs/sending-to-the-phone.md](docs/sending-to-the-phone.md#through-home-assistant-cloud)
  has the details.
- `signed_body: 1` in the `life_dashboard` block of every answer, which tells the app that this
  integration knows the signed body.
- Protocol vectors in [protocol/vectors](protocol/vectors): requests with their signatures and
  the exact answer the integration gives, and answers with the decision the phone makes on
  them. The integration's tests run them, and the Android and iOS apps can run the same files.

### Changed

- The texts of adding a phone and of the three repairs about sending to a phone now say "the
  Life Dashboard app", the name the phone app goes by, instead of "the Life Dashboard Companion
  app". The model on the phone's device page says "Life Dashboard" too. Device names and entity
  ids stay as they are.

## [1.2.0] - 2026-11-18

### Added

- What you eat. The sensors `calories_eaten_today`, `protein_today`, `carbs_today` and
  `fat_today`, and per day the statistics `nutrition_calories`, `nutrition_protein`,
  `nutrition_carbs` and `nutrition_fat`, from the meals both apps already send. A meal sent
  again or edited replaces its own share, and the sensors start again at 0 at midnight. Asked for
  by @bhman792 in [#66](https://github.com/owen282000/life-dashboard-ha/discussions/66).
- Every app of the day on `screen_time_today` and `screen_time_yesterday`, as the attribute
  `apps`: a list of `package`, `name` and whole `minutes`, most used first. `top_apps` keeps the
  top five as text. The [Life Dashboard Screen Time cards](https://github.com/owen282000/life-dashboard-screen-time-card)
  draw it, so they show every app without switching on an app sensor for each. The list stays
  out of the recorder.

## [1.1.0] - 2026-11-09

### Added

- Sleep stages. Per phone, the statistics `sleep_deep`, `sleep_light`, `sleep_rem`, `sleep_awake`
  and `sleep_asleep`: hours of the main night of every wake date, one row each, for a bar chart
  per night, week or month. Naps and a second app that wrote the same night don't add up with
  it. [docs/entities.md](docs/entities.md#sleep-stages) says what counts. Asked for by @Av4K100
  in [#59](https://github.com/owen282000/life-dashboard-ha/issues/59).
- The sensor `last_sleep_asleep`, the hours asleep in the newest main night, with the night's
  stages as an attribute, and `last_sleep_deep`, `last_sleep_light`, `last_sleep_rem` and
  `last_sleep_awake`, which start disabled.
- Send history from the app also fills the stage statistics for old nights.
- The [Life Dashboard Sleep Card](https://github.com/owen282000/life-dashboard-sleep-card), a separate dashboard card, draws the same night from the sensor's `stages` attribute.

### Fixed

- A sleep record deleted on the phone stays out of `sleep_minutes` and the stage statistics. A
  deleted night used to stay in the running sum for good.
- A delete or a move that empties a day no longer leaves its old row standing above every later
  one; the day stays at 0 and moves with the sum.
- A workout, mindfulness session or drink deleted on the phone leaves `exercise_minutes`,
  `mindfulness_minutes` and `hydration_total`.
- A tile on `last_sleep_duration` or the screen time sensors reads the right minute: 386 minutes
  used to show as 6h 25m.

## [1.0.0] - 2026-11-06

The first stable version. Within 1.x an update keeps your entities, statistics, automations and
pairing working: [docs/compatibility.md](docs/compatibility.md) lists what that covers, and a
change to any of it waits for 2.0.0. The breaking changes below are the last ones before that
promise, so read them before you update.

### Breaking changes

Check these when you update. Anything else keeps working as it did.

- **Last sleep duration** is now in hours, so a tile reads 7h 30m instead of 450m. The state changes
  from `450` to `7.5`.
  - **What to do:** an automation or template that reads it as minutes needs an update. Multiply by
    60 to get minutes: `{{ states('sensor.your_phone_last_sleep_duration') | float(0) * 60 }}`. A
    trigger such as "below 360" becomes "below 6".
  - **What stays the same:** the entity ID and the long-term statistic `sleep_minutes`, so your
    statistics graphs are not affected.
  - The history graph of this sensor can show old values in minutes next to new ones in hours for a
    while. That clears up on its own.
- **Screen time today, Screen time yesterday and the per-app screen time sensors** are now in hours
  too, so a tile reads 2h 51m instead of 171m. The state changes from `171` to `2.85`.
  - **What to do:** an automation or template that reads them as minutes needs an update, the same
    way: multiply by 60, or change a trigger such as "above 120" to "above 2".
  - **What stays the same:** the entity IDs, the attributes in minutes (`top_apps`, `minutes`,
    `week_minutes`, `all_apps_minutes`).
- **Distance today** is now in km, as its statistic and the graphs are, so a tile reads 6.45 km
  instead of 6450 m. The state changes from `6450` to `6.45`.
  - **What to do:** an automation or template that reads it in metres needs an update: multiply by
    1000, or change a trigger such as "above 5000" to "above 5".
  - **What stays the same:** the entity ID.
- **The long-term statistics of distance, sleep, workouts, mindfulness and screen time** are now in
  km and hours instead of m and minutes, so a statistics graph reads 42 km and 7.5 h. Home Assistant
  can't convert an external statistic in a graph, so they are stored that way.
  - **What to do:** nothing for your graphs: the first start after the update rewrites the history
    you have in km and hours, and the totals carry on. A template or automation that reads these
    statistics as m or minutes needs an update.
  - **What stays the same:** the statistic IDs, also `sleep_minutes` and the other `_minutes` ones,
    which now hold hours. Steps, calories, water and weight keep their units.

### Added

- An example Health dashboard to copy, with a theme in the colors of the apps: today, recovery,
  sleep, training, heart, activity and body, plus a screen time view and a view for two phones, all
  from Home Assistant's own cards. [docs/dashboard.md](docs/dashboard.md) shows how to set it up.
  It replaces the old `examples/dashboard.yaml`, whose `owen_s_pixel` became `your_phone` and
  `<entry>`.
- A repair when the phone stops asking for a type you mapped for three syncs in a row, because it was
  switched off under Receive or lost its permission. Before, the readings waited unnoticed for up to
  90 days. A type that is on but has nothing new to send, such as a scale you haven't used in a while,
  raises nothing.
- History older than 400 days that arrives later, such as a longer backfill or a second phone, now
  lands in the statistics instead of being ignored. A day with no row yet is added, and the running
  totals after it move up to match. A day or hour that already has a row is left alone.
- Every app whose screen time sensor you enable gets a long-term statistic with its time per day in hours,
  so a statistics graph shows the app over weeks or a year. The sensor itself only shows the newest
  day.
- The statistics of distance, energy, sleep and the other minutes, water and weight carry the
  recorder's unit class, so the recorder knows what kind of unit each is. The stored values and the
  statistic IDs stay the same; the class is added the next time the phone sends that type.
- Adding a phone offers to take over the statistics of a phone you removed, so its graphs and
  running totals carry on instead of starting again. They're copied and checked before the old ones
  are removed; make a backup first if you want a way back.

### Changed

- An iPhone has no Receive, so for a phone the integration knows is an iPhone, from the source of
  its health payloads, the options show only the shortest workout, the **Send history to phone**
  button is removed, nothing is queued and the `queue_history` action says why. A mapping made for an
  Android phone stays in the options and works again if the phone goes back to Android.
- The install steps name **Settings > Marketplace**, part of Home Assistant from 2026.11, with HACS
  for older versions. A new install from the Marketplace needs no restart.

### Fixed

- A statistic card for a period, such as steps this week or this month, left out the first day of
  the period when that day had an amount. Home Assistant reads a period's start from the hour before
  it, where there was no row; now each day has a row on the evening before it. The first start after
  the update adds those rows to the history you have.
- The repairs for a refused reading told you to use **Send history to phone**, which doesn't offer those
  readings again. They now say that new readings go through once you've fixed the cause, and that the
  refused ones stay out of Health Connect.

## [0.12.1] - 2026-11-04

For everyone who paired through Home Assistant Cloud: your data now arrives.

### Fixed

- Payloads sent through Home Assistant Cloud are no longer lost. A cloudhook hands the integration
  a request without `read()`, so every payload raised an error that Home Assistant answered with a
  200, and the app counted it as delivered. Reported by @Kiiiddd in
  [#35](https://github.com/owen282000/life-dashboard-ha/issues/35). If you paired through Home
  Assistant Cloud, run a backfill in the app after updating: each day lands on its own date.
- A payload that cannot be read is now refused with an error status, not a silent 200.

## [0.12.0] - 2026-10-28

Every workout now says what happened during it, read from the records the phone already sends.

### Added

- Workout details. **Last workout**, and every session in the `sessions` of **Exercise today**
  and **Exercise yesterday**, carry what was recorded during the workout: `active_calories`
  and `total_calories`, `distance_km`, `pace_min_per_km` and `pace` (such as `5:12`) for
  running, walking and hiking, `speed_kmh` for biking, `heart_rate_avg`, `heart_rate_min` and
  `heart_rate_max`, `steps` and, on foot, `cadence_spm`, and the `laps`, `sets`, `repetitions`
  and `exercises` the recording app wrote, each exercise by name (`squat`, `bench_press`) with
  its `type_code`; rests and pauses are not sets. A key is left out when nothing was recorded for it.
  Calories, distance and steps come from one app only, the workout's own when it wrote them,
  so a walk that the phone and the watch both recorded is not counted twice; a record that is
  partly inside the workout counts for its part. Records that come later, such as a watch
  that uploads hours after the workout, fill the details in; one sent again or edited replaces
  itself, and one deleted on the phone leaves them. Buckets from a data resolution are read
  too. The ledger keeps the records of the workouts of yesterday and today, and those of the
  last 6 hours for a workout still to come, and is now stored as version 1.4, which an
  earlier release still reads; the details it kept are then gone. Contributed by @ak111pro
  in #31.

## [0.11.1] - 2026-10-27

Only documentation: HACS shows the README of the latest release, which still said Google Play was
next and that building the iPhone app is free.

### Changed

- The README puts the stores first: the Android app on Google Play, with its badge next to the
  App Store one, and the iPhone app on the App Store. The Android app stays free from GitHub, on
  F-Droid or through Obtainium.
- The Android app is on F-Droid, and building the iPhone app yourself needs a paid Apple Developer
  Program membership, because a free Apple Account can't sign an app that reads Apple Health.
- The Sponsor button offers GitHub Sponsors next to Ko-fi.

## [0.11.0] - 2026-10-22

### Added

- A speed sensor in m/s, with hourly mean, minimum and maximum in the long-term statistics, from
  the `speed` samples that Android app 1.29.0 will send from Health Connect
  ([owen282000/life-dashboard-companion-app#180](https://github.com/owen282000/life-dashboard-companion-app/issues/180)).
  It works like heart rate, also when the app sends speed as 1, 5 or 15 minute averages. Until
  then a payload with speed was answered 200 and the speed left out.
  The sensor appears the first time a phone sends speed, so nothing changes before that app
  version.

### Changed

- The README says the iPhone app is on the App Store, with the App Store badge where HACS shows
  it, and has the same header and How it works section as the other three Life Dashboard parts.

## [0.10.4] - 2026-10-19

### Fixed

- A sensor's state no longer carries the tail of a 32-bit float. An app that stores a reading
  that way sends 126.2 kg as 126.199996948242, and the weight sensor showed exactly that
  ([owen282000/life-dashboard-companion-app#165](https://github.com/owen282000/life-dashboard-companion-app/issues/165)).
  A decimal value is now rounded to two decimals more than the sensor displays, grams for a
  weight, which keeps everything the phone measured. Whole numbers such as steps and heart
  rate stay as they are, and the long-term statistics are unchanged.

### Changed

- The example dashboard has a weight graph in its History section: the mean per day over a
  year, from the `weight` statistic.
- Troubleshooting explains why a sensor's history puts a whole backfill on today: a sensor
  holds only its newest value, and its history shows when each one arrived. The readings on
  their own dates are in the long-term statistics, with a **Statistics graph** card for weight
  as the example. The README says the same in one line.

## [0.10.3] - 2026-10-19

### Changed

- The README shows the four Life Dashboard parts again as cards, the Android app, the iPhone
  app, this integration and the stack, in a short **Part of Life Dashboard** section that also
  renders in HACS.

## [0.10.2] - 2026-10-19

### Changed

- The integration is in the default HACS list, so it installs by searching for **Life Dashboard**
  in HACS, without a custom repository.
- The README renders in HACS: images and links by absolute URL, no `<picture>` elements. It says
  up front that the Life Dashboard Companion app on the phone is needed, and that it is not the
  Home Assistant Companion app; which watches and apps work through Health Connect, Fitbit
  included; reaching Home Assistant from away, a VPN included; and what does and doesn't leave
  your Home Assistant. Half as long, with the Quick start before the details.
- **Add a phone** says the next step needs the Life Dashboard Companion app, that Android wants
  the IP address rather than `homeassistant.local`, and that a VPN to your home network keeps
  the home address working everywhere. In English and German.

## [0.10.1] - 2026-10-15

### Fixed

- The ledger behind a phone's statistics no longer grows without end. It keeps the 400 days
  before the newest one, more than a backfill of a year plus a week in the app's outbox, so
  a backfill sent again still replaces itself instead of counting twice. Older days stay in
  the statistics, and the ledger keeps their sum, so the days after them still add up to the
  right total; a figure that arrives for one of those older days is ignored rather than
  counted again. Diagnostics show from which day the ledger keeps, never what it carries.
  The file is now stored as version 1.3, which an earlier release still reads. After days
  were let go, though, an earlier release leaves their sum out of the totals it writes, so
  those fall back by what the days held, and once it has saved the ledger that sum is gone,
  also after upgrading again.
- **Options** and the repair for a missing write permission name the app's **Health** tab,
  which they called the Health Connect tab.
- The pairing dialog says **Sync Now**, as the apps do.

## [0.10.0] - 2026-10-14

### Added

- Workout sensors. **Last workout** holds the kind of the newest workout, such as running,
  walking, strength training or yoga, with its `start`, `end`, `duration_minutes`, the
  `type_code` the phone sent and the app that wrote it as `source`. **Exercise today** and
  **Exercise yesterday** hold the minutes of the day, with every session of that day as the
  `sessions` attribute: its kind, start, end and minutes. Time covered by more than one session,
  such as the same run written by the phone and the watch, counts once, and a workout deleted
  on the phone, or replaced by an edit on an iPhone, no longer counts. The Android app sends the kind as
  a Health Connect exercise type number and the iOS app as a name; both end up as one of
  62 kinds with a name in English and in German, and a type this integration doesn't know
  reads as other, with the number still in `type_code`. A workout that crosses midnight
  counts for the part on each day, so a run from 23:30 to 00:30 is half an hour on both.
  The day sensors move on at midnight without waiting for a sync. Like the other sensors,
  they come with the first workout the phone sends. Contributed by @ak111pro in #13, a first contribution to the project.
- **Shortest workout (minutes)** under **Configure**, 0 by default. Workouts that are
  shorter are left out of the three sensors, which is how you keep the short walks the
  phone notices by itself out of them. Changing it takes effect at once for the two day
  sensors, because the sessions are kept whole; Last workout follows it from the next workout
  on. The `exercise_minutes` statistic doesn't follow it and still
  counts every session, on the day it ended.
- The ledger keeps the sessions of yesterday and today (their kind, start, end and length,
  under their record ID, so a repeat or an edit replaces itself) for the day sensors. It is
  stored as version 1.2: a ledger written by 0.9.0 is taken over with everything in it and
  starts with no sessions, and a release before this one still reads the file.
- Diagnostics count the kept workouts, never what they were.

### Changed

- **Configure** is titled Options now, as it holds more than the measurements for the phone.

## [0.9.0] - 2026-10-04

### Added

- A screen time sensor per app, with the app's minutes today, named after the app (such
  as YouTube screen time). They are created disabled, so the device page stays as it was:
  enable the apps you want a sensor for. A new app gets its sensor at the next sync,
  without a reload, and an enabled sensor shows today's minutes as soon as Home Assistant
  has reloaded. The sensor belongs to the app's package, so a renamed app keeps its
  sensor. An app that is missing from a newer day, unused or left out with the app filter
  since, reads 0 for that day instead of keeping the day before, and an app the filter
  leaves out never gets one. An app needs 5 minutes over the days a sync carries before it
  gets a sensor, and a phone gets 50 app sensors at most, the most used apps first. A
  sensor you delete stays deleted, also after a restart, and frees its slot.

### Fixed

- Removing a phone now deletes what was stored for it: the ledger behind its statistics
  and the queue of measurements for the phone went nowhere before. The long-term
  statistics themselves stay in the recorder. Phones removed earlier left theirs in
  `config/.storage` as `life_dashboard.<id>.history` and `life_dashboard.<id>.writeback`,
  which can be deleted by hand.

## [0.8.0] - 2026-10-04

### Added

- The screen time sensors follow the app's new app filter (Android app 1.23.0, issue #63 of the
  app): with some apps left out, or only a few sent, Screen Time Today, Screen Time Yesterday
  and the screen time statistics count the apps that are sent (`filtered_screen_time_minutes`),
  and the day sensors carry the real total of every app as the attribute `all_apps_minutes`.
  The top app is the most used one that is sent, and "none" when the filter leaves no app of
  today, so a sensor never keeps naming an app that was just left out. Without a filter
  nothing changes.

## [0.7.2] - 2026-09-30

### Fixed

- A backfill no longer moves **Last health sync**. The app sends a backfill as one POST
  per chunk, a second or two apart, and every chunk set the timestamp again, so a year
  of backfill filled the logbook and the recorder with a line per chunk. The chunks
  still fill the day totals and the long-term statistics as before; the next regular
  sync moves the timestamp.

## [0.7.1] - 2026-09-30

### Added

- The iOS app through this integration
  ([#1](https://github.com/owen282000/life-dashboard-ha/issues/1)), as 0.1.0 promised:
  health sensors, day totals from HealthKit's statistics, history in long-term statistics
  and pairing by QR code, with the iOS app 1.4.0 or newer. It signs the way the Android
  app does, so nothing changed in what this integration accepts. An iPhone has no screen
  time to send and does not receive measurements from Home Assistant.

### Changed

- The pairing dialog's paste-by-hand text, the new-secret hint and the Configure text no
  longer assume the Android app; the warning for a backfill without day totals names the
  version of both apps.

## [0.7.0] - 2026-09-26

### Added

- Measurements from Home Assistant to the phone
  ([app #62](https://github.com/owen282000/life-dashboard-companion-app/issues/62)).
  **Configure** on the integration
  maps an entity per Health Connect type (weight, height, body fat, lean body mass,
  bone mass, body water mass, blood pressure) to a phone; the app writes them to
  Health Connect once **Receive** is on there, per type, with the app 1.20 or newer.
  Every accepted payload is now answered with a signed JSON body that carries the
  readings waiting for that phone; the phone confirms them in its next request.
  Readings are identified by entity and measured moment, so a lost delivery or a
  reinstalled app costs nothing and a corrected value replaces the earlier one.
- A **Send history to phone** button on the device and a `life_dashboard.queue_history`
  service, which read the recorder's past states of the mapped entities and queue
  them the same way.
- A repair on the entry when the phone refuses a type for a missing permission or
  because the app is too old, gone as soon as that type is written again.
- Diagnostics list the mapped entities and how many readings wait or were written,
  never a value.

### Changed

- Records the app wrote to Health Connect on Home Assistant's behalf come back at
  the next sync with the app's own package as source. They no longer feed a sensor or
  the history: the weight that went out through Home Assistant is already in Home
  Assistant.
- The answer to a payload is a JSON body with `Content-Type: application/json`,
  signed in `X-Signature` with a key derived from the secret. Apps before 1.20 never
  read it and see no difference.

## [0.6.0] - 2026-09-16

### Added

- Diagnostics: *Download diagnostics* on the integration gives a bug report the
  sensors that exist, when each last updated and how much history the ledger holds,
  with the secret and the webhook id redacted and no health data in it. The bug
  report template asks for it.
- `examples/dashboard.yaml`, a view for one phone to start from.

### Changed

- README: an entity table with units and attributes, how data arrives, a debug logging
  snippet, and a correction: the raw records (workouts, meals, cycle tracking) are not
  fired as events by this integration; the plain webhook route or MQTT carries them.

## [0.5.3] - 2026-09-16

### Changed

- The pairing dialog puts the code on the left in its own frame and the three steps
  beside it, with the pasting fallback folded away underneath. Everything fits without
  scrolling on a laptop; on a phone the steps move below the code.

## [0.5.2] - 2026-09-16

### Changed

- "Or paste by hand" in the pairing dialog is folded away until you open it, so the
  dialog is the code and three steps, and the URL and the secret are there for
  whoever cannot scan.

## [0.5.1] - 2026-09-16

### Changed

- The pairing dialog reads as three steps: scan, check and pair, sync. Pasting by hand
  moved under the code with the URL and the secret in their own blocks, and the note
  about an unreachable address is a footnote instead of a paragraph.

## [0.5.0] - 2026-09-16

### Changed

- The pairing dialog no longer asks to choose between the internal and the external
  URL. It shows the address your browser is using at that moment in a text field, and
  you change it when the phone should use another one. The choice depended on
  Settings > System > Network being filled in, which it often is not, and produced "No
  external URL is set" on a Home Assistant that was plainly reachable at the address
  in the browser's own address bar. Home Assistant Cloud stays a checkbox, shown with
  a subscription. Existing pairings keep working; Reconfigure shows the address they
  resolved to and lets you keep or change it.

## [0.4.0] - 2026-09-16

### Added

- Screen time in long-term statistics: minutes on the phone per day, next to the
  step and sleep statistics. Every screen time sync carries the last seven days, so a
  day that was still running when it was sent is corrected by the next sync, and the
  statistics graph card can show a year of phone use once there is a year of syncs.

### Changed

- The README is written as the listing: badges, real screenshots, and a plain
  statement of what works on Android and what iOS still needs.

## [0.3.0] - 2026-09-16

### Added

- History. Every payload now also feeds long-term statistics, so a backfill lands on
  the days it came from instead of on today. Day sums for steps, distance, active and
  total calories, sleep, exercise, mindfulness and hydration; hourly mean, minimum and
  maximum for heart rate, weight, blood pressure and the other measured values. They
  appear under **life_dashboard:** in the statistics graph card and the energy-style
  history views, and are stored per phone so a running sum continues across restarts.
  Step, distance and calorie history for a backfill needs app 1.17.0, which sends the
  day totals for every window; older apps only fill today's.

### Changed

- The sensors no longer carry a state class. The recorder would otherwise compile a
  second history from their states, and for a latest-value sensor that history is
  wrong: "61 bpm, held for an hour". Graphs of the sensors themselves in History are
  unchanged; use the statistics above for anything over days.

## [0.2.1] - 2026-09-16

### Fixed

- The pairing code was dense enough that a phone often could not read it off a screen. The `sources` field is gone from the link: it named both sections, which is what the app already assumes when a code does not say, so it cost four modules to state the default. The symbol is a version smaller, which is what a camera focusing through blur needs

## [0.2.0] - 2026-09-15

### Added

- A QR code in the pairing dialog, in Reconfigure, and after a secret rotation. Scan
  it with the phone's camera: with the app installed it opens the app, without it
  the page explains where to get the app. From version 1.16.0 the app also scans it
  from the Webhook card and from the wizard. The URL and secret stay below the code
  for pasting by hand.
- The code is an ordinary https link with everything sensitive after the `#`, which
  a browser never sends to a server. No QR library is needed: Home Assistant's own
  frontend draws it, in the theme's colours.

## [0.1.0] - 2026-09-15

First release. Installable from HACS as a custom repository.

### Added

- Pairing through a config flow: name the phone, pick internal, external or Home
  Assistant Cloud, and get a webhook URL and an HMAC secret to paste into the app.
  Reconfigure shows them again, changes the address, or rotates the secret.
- Signature verification on every request. HMAC-SHA256 over the raw body, the same
  scheme the Android and iOS apps already use, so an unsigned or mis-signed payload
  is refused with 401 and the app reports it as a permanent error rather than
  retrying.
- 30 sensors, created as the data arrives so you only get the types you sync: four
  day totals resetting at local midnight, 21 latest readings, three screen time
  sensors, and two diagnostic timestamps. All under one device per phone, with
  device and state classes set so they land in long-term statistics.
- Values survive a restart, and the moment each value describes is restored with
  it, so a backfill arriving right after startup cannot overwrite a newer reading.
- iPhone support through the same flow. The iOS app sends no day totals and has no
  screen time API, so those sensors stay absent; everything else is identical.

### Notes

- Needs Home Assistant 2026.3 or newer.
- The app also publishes to MQTT with Discovery, using the same sensor names. Pick
  one of the two, or you get two devices holding the same numbers.

[0.12.1]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.12.1
[0.12.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.12.0
[0.11.1]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.11.1
[0.11.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.11.0
[0.10.4]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.10.4
[0.10.3]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.10.3
[0.10.2]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.10.2
[0.10.1]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.10.1
[0.10.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.10.0
[0.9.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.9.0
[0.8.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.8.0
[0.7.2]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.7.2
[0.7.1]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.7.1
[0.7.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.7.0
[0.6.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.6.0
[0.5.3]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.5.3
[0.5.2]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.5.2
[0.5.1]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.5.1
[0.5.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.5.0
[0.4.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.4.0
[0.3.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.3.0
[0.2.1]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.2.1
[0.2.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.2.0
[0.1.0]: https://github.com/owen282000/life-dashboard-ha/releases/tag/0.1.0

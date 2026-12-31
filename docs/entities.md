# Sensors and statistics

Each phone is one device, with a sensor for every value it sends and long-term statistics for the past. This page lists all of them, with the attributes, the screen time sensors per app, an example dashboard and a few automations.

- [What you get](#what-you-get)
- [Exercise](#exercise)
- [Sleep stages](#sleep-stages)
- [Cycle tracking](#cycle-tracking)
- [Screen time](#screen-time)
- [A dashboard to start from](#a-dashboard-to-start-from)
- [History](#history)
- [In automations](#in-automations)

## What you get

Sensors appear as data arrives, so you only get the types you actually sync. Each sensor holds the latest value; the past lives in the [statistics](#history).

The tables give the last part of each entity ID. The first part is the device name, so a phone named "Owen's Pixel" gives `sensor.owen_s_pixel_steps_today`.

The device's firmware field shows the app version the phone last reported, so you can see which version each phone runs.

### Day totals

These come from Health Connect's own deduplicated figures, or HealthKit's statistics on an iPhone. Each covers one local day from midnight and carries that day as a `date` attribute. At midnight they start again at 0, without waiting for a sync, and a metric the new day has no data for yet stays at 0 until it does, rather than showing the day before.

| Sensor | Unit |
|---|---|
| `steps_today` | steps |
| `distance_today` | km |
| `active_calories_today` | kcal |
| `total_calories_today` | kcal |
| `floors_climbed_today` | floors |
| `elevation_gained_today` (Android) | m |
| `wheelchair_pushes_today` (Android) | pushes |
| `time_in_daylight_today` (iPhone) | min |

### Activity rings

iPhone only. The three rings of the Activity app for today, each with the day as `date` and its goal as `goal`. The goal is left out when Apple Health has none for that day, and a day on which the rings were paused carries `paused: true`.

| Sensor | Unit | What it holds |
|---|---|---|
| `move_ring_today` | kcal | Active energy toward the Move goal |
| `exercise_ring_today` | min | Minutes toward the Exercise goal |
| `stand_ring_today` | h | Hours with at least a minute of standing |
| `move_ring_time_today` | min | Move minutes, for someone whose Move ring counts time instead of energy; it takes the place of `move_ring_today` |

The phone sends a day again whenever its rings changed, and the newer figures replace the day's. Like the day totals they start again at 0 at midnight, without waiting for a sync; the goal comes back with the day's first figures.

```yaml
# How far the Move ring is, as a percentage.
template:
  - sensor:
      - name: Move ring
        unit_of_measurement: "%"
        state: >-
          {% set goal = state_attr('sensor.owen_s_iphone_move_ring_today', 'goal') %}
          {{ (states('sensor.owen_s_iphone_move_ring_today') | float(0) / goal * 100) | round
             if goal else none }}
```

### Latest reading

Each holds the newest record, with the time it describes as `measured_at`, the app that wrote it as `source` and the record ID as `uuid`. A series that the app sends in time buckets (an average per 1, 5 or 15 minutes, or per hour) carries `sample_count`, `min`, `max` and `sources` instead.

| Sensor | Unit | | Sensor | Unit |
|---|---|---|---|---|
| `heart_rate` | bpm | | `body_temperature` | °C |
| `resting_heart_rate` | bpm | | `skin_temperature_delta` | °C |
| `heart_rate_variability` | ms | | `basal_body_temperature` | °C |
| `last_sleep_duration` | h | | `respiratory_rate` | breaths/min |
| `weight` | kg | | `last_drink` | L |
| `blood_pressure_systolic` | mmHg | | `body_fat` | % |
| `blood_pressure_diastolic` | mmHg | | `lean_body_mass` | kg |
| `blood_glucose` | mmol/L | | `bone_mass` | kg |
| `oxygen_saturation` | % | | `body_water_mass` | kg |
| `basal_metabolic_rate` | kcal/d | | `vo2_max` | mL/min/kg |
| `height` | m | | `speed` | m/s |
| `body_mass_index` (iPhone) | no unit | | `waist_circumference` (iPhone) | m |

The body mass index and the waist circumference come from Apple Health, as the Health app or a scale's app wrote them, and need iPhone app 1.16.0. The body mass index is in kg/m², shown as a plain number the way a BMI is usually read.

Three more come from the samples a bike computer, a power meter or a watch writes during a workout on Android:

| Sensor | Unit |
|---|---|
| `power` | W |
| `cycling_pedaling_cadence` | rpm |
| `steps_cadence` | steps/min |

And seven from what an iPhone or an Apple Watch measures by itself. Each covers a stretch of time, and `measured_at` is the end of it:

| Sensor | Unit | What it is |
|---|---|---|
| `walking_speed` | m/s | How fast you walk on level ground |
| `walking_step_length` | m | The length of a step |
| `walking_asymmetry` | % | The share of steps where one foot is faster than the other |
| `walking_double_support` | % | The share of a walk with both feet on the ground |
| `walking_steadiness` | % | Apple's score for how steady you walk, with its `classification` (`ok`, `low` or `very_low`) as an attribute |
| `sleeping_wrist_temperature` | °C | The temperature at the wrist during the night. `skin_temperature_delta` is a difference from your baseline; this is the temperature itself |
| `breathing_disturbances` | events/h | Apple Health's Breathing Disturbances for the last night: how often the watch saw your breathing interrupted, per hour of sleep. One value per night, and `measured_at` is when you woke up. A few a night is common; the Health app marks a night as elevated or not elevated, and the sensor holds the figure behind that. Needs an Apple Watch Series 9, Ultra 2 or later, worn to bed |

**Heart rate variability** is the measure each phone's health store keeps: RMSSD from Health Connect on Android, SDNN from Apple Health on an iPhone. Both are in milliseconds, but they are calculated differently, so compare a phone with itself rather than with the other kind. Every phone has its own entry, so the two never mix. Only if you move from Android to an iPhone and keep using the same entry does the line jump at the switch; add the new phone as a new entry to keep them apart.

### Exercise sensors

[Exercise](#exercise) below explains them.

| Sensor | State | Attributes |
|---|---|---|
| `last_workout` | the kind of the newest workout, such as `running` | `start`, `end`, `duration_minutes`, `type_code`, `source`, `uuid`, `measured_at`, and its [details](#workout-details) |
| `exercise_today` | min | `date`, `sessions` |
| `exercise_yesterday` | min | `date`, `sessions` |

### Nutrition sensors

What you ate today, from the meals the app you log food in writes to Health Connect or Apple Health. They appear once the phone sends its first meal, and start again at 0 at midnight, without waiting for a sync.

| Sensor | State | Attributes |
|---|---|---|
| `calories_eaten_today` | kcal | `date` |
| `protein_today` | g | `date` |
| `carbs_today` | g | `date` |
| `fat_today` | g | `date` |
| `dietary_fibre_today`, `sugars_today`, `saturated_fat_today`, `monounsaturated_fat_today`, `polyunsaturated_fat_today`, `trans_fat_today` | g | `date` |
| `cholesterol_today`, `sodium_today`, `potassium_today`, `caffeine_today` | mg | `date` |

Besides these, the rest of a food label gets a sensor that starts disabled: `unsaturated_fat_today` (g), the minerals `calcium_today`, `chloride_today`, `copper_today`, `iron_today`, `magnesium_today`, `manganese_today`, `phosphorus_today` and `zinc_today` (mg), `chromium_today`, `iodine_today`, `molybdenum_today` and `selenium_today` (μg), and the vitamins `vitamin_b6_today`, `vitamin_c_today`, `vitamin_e_today`, `thiamin_today`, `riboflavin_today`, `niacin_today` and `pantothenic_acid_today` (mg), `vitamin_a_today`, `vitamin_b12_today`, `vitamin_d_today`, `vitamin_k_today`, `biotin_today`, `folate_today` and `folic_acid_today` (μg). Open the device, show the disabled entities and enable the ones you follow.

Each of these appears once a meal carries it, so a food app that only writes calories gives you `calories_eaten_today` and nothing else. Which ones arrive depends on what your food app writes. An iPhone doesn't send unsaturated fat, trans fat or folic acid: Apple Health has no place for them. Meals the integration took in before it knew these nutrients only had their calories, protein, carbs and fat kept; to fill the earlier days, use **Send history** in the app, and each meal adds its nutrients without counting its calories twice.

Each meal counts on the local day it ended, once: a meal sent again, or edited in the food app, replaces its own share. A meal without a fat figure still counts toward the calories, and the same goes for every other nutrient. On Android, Health Connect doesn't tell the app which meals were deleted, so a meal you remove in the food app stays counted; on an iPhone it leaves the sums.

### Last sleep

The newest night with stages, so not always the newest session: `last_sleep_duration` is the latest session of any kind, including a nap, while these are the newest main night ([what that means](#sleep-stages)).

| Sensor | State | Attributes |
|---|---|---|
| `last_sleep_asleep` | Hours actually asleep | `night` (wake date), `start`, `end`, `source`, the minutes of the night as `asleep_minutes`, `deep_minutes`, `light_minutes`, `rem_minutes`, `awake_minutes`, `stages` and `measured_at` |
| `last_sleep_deep`, `last_sleep_light`, `last_sleep_rem`, `last_sleep_awake` | Hours of that stage, `unknown` when the night has none to report | `night`, `measured_at` |

The `last_sleep_` sensors other than `last_sleep_asleep` start disabled. A sensor in this table appears with the first night that has stages, and the chart as well; before that there is nothing to draw and no entity.

### Screen time sensors

Android only. [Screen time](#screen-time) below explains them.

| Sensor | Unit | Attributes |
|---|---|---|
| `screen_time_today` | h | `date`, `app_count`, `top_apps` (the top five with their minutes), `apps` (every app, see below) |
| `screen_time_yesterday` | h | `date`, `app_count`, `top_apps`, `apps` |
| `most_used_app_today` | the app's name | `package`, `minutes`, `date` |
| `<app>_screen_time`, one per app, [disabled](#per-app) until you enable it | h | `app`, `package`, `date`, `week_minutes` |
| `screen_time_timeline`, once the app sends use per time slot | timestamp of the newest slot | `slot_minutes`, `since`, `slots` (see [Per time slot](#per-time-slot)) |

When **Apps to send** in the app leaves some apps out, `screen_time_today` and `screen_time_yesterday` count only the apps that are sent, and carry the total of every app as `all_apps_minutes`.

### Diagnostics

`last_health_sync` and `last_screen_time_sync` are timestamps of the last payload of each kind. `last_health_sync` also carries the app version and how many records the payload held; `last_screen_time_sync` carries the app version and the phone's manufacturer and model.

**Send test** in the app updates the one for its tab, which is the quickest way to see that pairing worked. A backfill doesn't; the next regular sync does.

### What gets no sensor

Eight of the 41 Health Connect types are event-like: mindfulness sessions, sexual activity, the cycle tracking types (period, flow, intermenstrual bleeding, ovulation tests, cervical mucus) and planned workouts. A single value can't represent them honestly, so they get no sensor. A planned workout is a plan rather than a measurement, and the phone sends only the plans that changed, so one payload can't say which workout is next. Mindfulness does count toward the [day statistics](#history). The cycle tracking records are kept for the action [`life_dashboard.get_cycle`](#cycle-tracking) when you turn on **Keep cycle tracking records**, which is off by default; while it's on, they are in the integration's file in `.storage` and so in every Home Assistant backup. Meals are event-like too, and get [sensors](#nutrition-sensors) for what was eaten today. Workouts are event-like too, and get [sensors](#exercise) that show the last one and the sessions of the last two days.

For the raw records of the others, add a second webhook URL in the app that points at your own backend or at an automation with a webhook trigger. Neither this integration nor MQTT passes them on.

## Exercise

The phone sends every workout as a session: its kind, when it started and ended, and how long it was. Three sensors come out of that:

| Sensor | What it holds |
|---|---|
| `last_workout` | The kind of the newest workout, such as `running`, `walking`, `strength_training` or `yoga`. The attributes give its `start` and `end` and `duration_minutes`, the `type_code` as the phone sent it (`56` on Android, `running` on an iPhone) and the app that wrote it as `source`. |
| `exercise_today` | The minutes of workouts since local midnight. |
| `exercise_yesterday` | The finished total for the day before. |

Both minutes sensors carry the day as `date`, and every session of that day in `sessions`: its `type`, `start`, `end` and `minutes`, oldest first, and its [details](#workout-details). Times are in Home Assistant's time zone.

- **Time counts once.** The state is the time of the day that had a workout going, rounded once. When two sessions overlap, as when the phone and the watch both write the same run, or two apps do, that time counts once: the run is 60 minutes, while `sessions` lists both copies. Ten short sessions of 40 seconds make 7 minutes, so the state can differ by a minute from the minutes in the list, which are rounded per session.
- **Deleted and edited workouts.** A workout you delete on the phone leaves both sensors at the next sync. On an iPhone an edit arrives as the old workout deleted and a new one written, so a run shortened from 60 to 45 minutes counts as 45.

- **Kinds.** There are 62, such as `running`, `biking`, `biking_stationary`, `strength_training`, `weightlifting`, `hiit`, `yoga`, `swimming_pool`, `hiking`, `rowing_machine`, `soccer` and `other`, each with an English and a German name. Health Connect's exercise types and HealthKit's activities are mapped to the same ones. A type that has none, or one that a newer Health Connect or iOS added, reads as `other`, and `type_code` still says what it was.
- **Midnight.** A workout that crosses midnight counts for the part on each day: 23:30 to 00:30 is 30 minutes in `exercise_yesterday` and 30 in `exercise_today`, and the session is listed on both days with its real start and end. The two minutes sensors move on at midnight, without waiting for a sync.
- **Two days.** The sensors read the sessions of yesterday and today. They're stored by record ID, so a session that arrives again or is edited replaces itself, and one the app reports as deleted goes. `last_workout` has no such limit: it keeps the newest workout until a newer one comes. A workout from before those two days is kept as well, as [data](#past-workouts-as-data).
- **Shortest workout.** **Configure** on the integration has **Shortest workout (minutes)**, 0 by default. A workout that is shorter is left out of all three sensors. A phone or a watch that notices a walk by itself gives sessions of 10 or 15 minutes, and a value like 20 keeps them out. The sessions are kept whole, so changing it applies to today and yesterday at once. `last_workout` follows it from the next workout on.
- **The statistic is different.** The long-term statistic `exercise_minutes` counts every session whatever its length, and books it on the day it ended, as before. It is a day sum for a graph; the sensors say what happened on the day.
- A phone that sends no workouts gets no exercise sensors.

### Workout details

`last_workout`, and every entry of `sessions`, also carry what the other records of the workout's time say about it. A key is left out when nothing was recorded for it.

| Attribute | What it is |
|---|---|
| `active_calories`, `total_calories` | kcal during the workout. `active_calories` is the app's own figure for the session when it sends one |
| `distance_km` | The app's own figure for the session when it sends one, else from the distance records, or the sum of the laps when there are none |
| `pace_min_per_km`, `pace` | Running, treadmill, walking and hiking: minutes per km as a number (`5.2`) and as `5:12`, over the minutes the workout was going (see below) |
| `speed_kmh` | Biking and stationary biking, over the minutes the workout was going |
| `heart_rate_avg`, `heart_rate_min`, `heart_rate_max` | bpm, from every sample during the workout |
| `steps`, `cadence_spm` | Steps during the workout; for running, walking and hiking also steps per minute of the minutes it was going |
| `laps` | How many laps the recording app wrote |
| `sets`, `repetitions`, `exercises` | For a workout with sets: how many (rests and pauses not counted), the repetitions in total, and per exercise its `type` (such as `squat`, `bench_press` or `pull_up`, from Health Connect's exercise segment types; `other` for one it does not know), the `type_code` as sent, `sets` and `repetitions` |

```yaml
# What the last workout's attributes can look like.
start: "2026-10-04T09:00:00+02:00"
end: "2026-10-04T09:50:00+02:00"
duration_minutes: 50
type_code: "56"
source: org.example.watch
active_calories: 400
distance_km: 10.0
pace_min_per_km: 5.0
pace: "5:00"
heart_rate_avg: 140
heart_rate_min: 130
heart_rate_max: 149
steps: 8000
cadence_spm: 160
```

- **One app's figures.** Calories, distance and steps are never added up across apps, because a phone and a watch often both write the same walk. The app that wrote the workout counts; when it wrote none, the app with the most. Heart rate takes every app's samples, since two copies of a sample do not change an average.
- **The session's own figures.** An app that sends them, which is Android app 1.36.0 and iPhone app 1.15.0 and newer, puts `kcal` (active calories) and `meters` (distance) on the workout itself: the phone's own figure for that session, counted once however many apps wrote records during it. When they are there, `active_calories` and `distance_km` are those figures, and the pace or speed follows from that distance. Everything else, and a workout without them, is read from the records as described below. A figure that cannot be right, such as a negative one, is ignored, and so is 0: the records count then.
- **Pauses and rests.** On Android the recording app can write when a session was paused or resting, as segments inside it. An app that sends `active_duration_seconds` says how long the session was going without its pauses, on an iPhone too. Pace, speed and cadence leave the paused time out, so a run of 50 minutes with 10 minutes at a traffic light gets its pace over 40 minutes, as the watch shows it. A pause and a rest at the same time count once, and only the part inside the session counts. The session's length, `minutes` and `duration_minutes` stay the whole session. When the pauses leave less than a minute, the whole session counts, as for a session without pauses. When an app sends neither, the pace is over the whole session; the iPhone app does not send the active duration yet.
- **Records across the edges.** A record that is partly inside the workout counts for the part that is: 100 kcal from 06:40 to 07:20 is 50 kcal for a run that started at 07:00. For a watch that writes its calories per hour or per day, as Samsung Health and Coros do, that makes the workout's calories an estimate: a run of 50 minutes gets 50 minutes' worth of the hour, whatever part of it was really burned while running. With the session's own `kcal` there is no estimate, because the figure is used as it is.
- **Late records.** A watch can upload a workout's heart rate hours later, and a phone that syncs every 15 minutes sends the first part of a run before the run itself. The details follow whenever the records come: the integration keeps the records of the kept workouts, and those of the last 6 hours for a workout still to come. A record sent again or edited replaces itself, and one the phone reports as deleted leaves the details.
- **Buckets.** With a [data resolution](https://github.com/owen282000/life-dashboard-companion-app/blob/main/docs/webhook.md#data-resolution) set for heart rate or for calories, distance and steps, the buckets are read instead, a heart rate bucket weighted by its samples.
- **Older workouts.** On `last_workout`, the details of a workout older than yesterday, such as from a backfill, come from the records in the same payload only. As a [past workout](#past-workouts-as-data) it also gets the records of the payloads around it.

```yaml
# Today's workouts in a card.
type: markdown
title: Today's workouts
content: |-
  {% for s in state_attr('sensor.owen_s_pixel_exercise_today', 'sessions') -%}
  - {{ s.minutes }} min {{ s.type | replace('_', ' ') }}{% if s.distance_km is defined %}, {{ s.distance_km }} km{% endif %}{% if s.heart_rate_avg is defined %}, {{ s.heart_rate_avg }} bpm{% endif %}
  {% endfor %}
```

```yaml
# Nothing counted by evening.
triggers:
  - trigger: time
    at: "19:00:00"
conditions:
  - condition: numeric_state
    entity_id: sensor.owen_s_pixel_exercise_today
    below: 1
actions:
  - action: notify.mobile_app_owen_s_pixel
    data:
      message: "No workout today."
```

### Past workouts as data

The sensors show the workouts of yesterday and today. From 1.5.0 the integration keeps the ones from before too, and the action `life_dashboard.get_workouts` returns them all, as response data. It is meant for other integrations, cards and scripts that build on the workouts, so they don't have to read the integration's own files.

```yaml
action: life_dashboard.get_workouts
data:
  start: "2026-10-01"
  end: "2026-10-07"
response_variable: exercise
```

| Field | What it does |
|---|---|
| `config_entry` | Which phone to read. Only needed with more than one phone. |
| `start` | The first day to return, by the day a workout ended. Everything kept when left out. |
| `end` | The last day to return, included. Up to the newest workout when left out. |

The response has one list, `workouts`, oldest first. Each workout has the format of an entry of `sessions`:

```yaml
workouts:
  - type: running
    start: "2026-10-04T09:00:00+02:00"
    end: "2026-10-04T09:50:00+02:00"
    minutes: 50
    active_calories: 400
    distance_km: 10.0
    pace_min_per_km: 5.0
    pace: "5:00"
    heart_rate_avg: 140
    heart_rate_min: 130
    heart_rate_max: 149
    steps: 8000
    cadence_spm: 160
```

- **One list.** The workouts of yesterday and today are in it with their details as they are now, and the ones from before as they were when they left those two days. Each workout is in it once, with all its minutes, on the day it ended in Home Assistant's time zone: a run from 23:30 to 00:30 is one entry of 60 minutes on the second day, where `sessions` lists it on both days with 30 each.
- **Every workout is in it**, also one that is shorter than **Shortest workout**, which is a setting of the sensors. Leave out what you don't want by its `minutes`.
- **Details.** A workout keeps the [details](#workout-details) it had when it left the two days, and a key is left out when nothing was recorded for it. The records they are read from are let go at that moment, as they always were, so a record that arrives or is deleted later no longer changes them.
- **Send history.** A workout that arrives when it is already older than yesterday is kept too, such as with **Send history** in the app. Its records can come in other payloads, so it waits 6 hours for them, and until then the action reads its details as they are. In a backfill the records of the 3-day window that is being sent wait for its workouts, so the order within a window doesn't matter. In a regular sync a record older than yesterday that comes before its workout isn't kept, and the workout is listed without it. With more than 50 workouts waiting, as in a backfill of a year, the ones that waited longest get their details at once. A workout whose records aren't sent has `type`, `start`, `end` and `minutes`, and sending the same window again changes nothing.
- **Deleted and edited workouts.** A workout you delete on the phone leaves the list at the next sync. An edit replaces it: on Android under the same record ID, on an iPhone as the old workout deleted and a new one written. An edited workout from before yesterday waits for its records again, and has only the details of the records that are sent with it or after it.
- **How far back.** The integration keeps the workouts of the last 400 days, counted from the newest day it has anything for, and returns those. Workouts that had left the two days before this action existed weren't kept; **Send history** brings them in.

## Sleep stages

A night's stages become sensors and statistics by the rules of the wake date, the date the session ended on in Home Assistant's time zone.

**The main night.** A date gets one main night: the session with the most time asleep, then the longest, and a stable tie-break on the record ID. Naps and a second app that wrote the same night don't add up with it; they stay in the statistic `sleep_minutes`, which counts every session whole on the day it ended.

**Versions of one night.** Sessions from the same app that overlap on the same date are versions of one night, since nobody sleeps twice at once. Samsung Health, for one, can write a night up to three times: a part of it, the night it shows with its stages, and a rougher estimate next to it. Of such versions only one counts: the one with the most deep sleep plus REM, then the most time asleep. It is the candidate for the main night, and the only one of them in `sleep_minutes`. A session without a source, from an iOS app older than 1.5.0, is never a version of another. That is why `sleep_minutes` and the stage statistics differ: `sleep_minutes` is the record's duration including time in bed and awake, and the stages are the stages.

**Which one to use.** For how much you slept, use `sleep_asleep`. `sleep_minutes` adds up the full length of every session that ended that day, so it also holds time awake during the night, any part of a session before its first stage, and naps, and it usually reads higher, often by an hour or more. It stays for existing dashboards and automations.

**Counting.** A stage counts only when its source is the session's source, or it has no source of its own; an older iOS app that doesn't send a session source has no filter, and every stage is taken. `in_bed` never counts, and where stages overlap each moment goes to the most specific one, in the order deep, REM, light, sleeping, awake, unknown, so nothing counts twice. `sleeping` is time asleep with no detail; `awake`, `awake_in_bed` and `out_of_bed` are awake; `unknown` is in no sum, but is drawn. A night with at least one of deep, light and REM counts the others, and awake, as 0. A night with only `sleeping` has time asleep and awake but no deep, light or REM. A night that only has `in_bed`, `unknown` or `awake` has nothing to report: no main night, no row and no sensor update.

**`stages`.** The `stages` attribute of `last_sleep_asleep` is the night's timeline, a list of objects with `stage`, `start` and `end` (ISO 8601 in the local time zone), sorted, not overlapping, and adjacent equal stages merged. `stage` is one of `awake`, `light`, `deep`, `rem`, `sleeping`, `out_of_bed` and `unknown`; `awake_in_bed` is listed as `awake` and `in_bed` is left out. It can be long, so the recorder doesn't keep it, but it is on the state and it comes back after a restart. The [dashboard page](dashboard.md#drawing-the-night) shows how to draw it in other cards.

**Corrections.** A record that arrives again changes nothing; an edit replaces the night by its record ID, and an older copy of a night that was edited or deleted since doesn't undo that. A deleted night leaves the statistics of its date and the running sum, and the sensors fall back to the night before. A day that ends up with no sleep keeps a row at 0 in `sleep_minutes`, because that row already exists and has to move with the running sum. An iPhone deletes a stage rather than a night: the integration takes it out, and a night with no stages left goes away. Older than the last 14 nights the stages are no longer kept, so a stage deleted there changes nothing.

**A night under a new record ID.** An iPhone's session ID follows its earliest sample, so a night that gains an earlier sample, or two sessions that merge, can arrive under a new ID with no deletion of the old one. The integration notices when the two share a stage and drops the old one. Without a stage in common, as for a night older than the last 14, the two stand next to each other: the stage statistics still count only the main session, but `sleep_minutes` counts both.

**Old nights.** Nights from before the update don't have their stages kept. To fill the stage statistics, use **Send history** in the app, on the **Health** tab under **What to send**: every sent night lands on its own date, and sending the same window again changes nothing. A new phone that [took over](pairing.md#taking-over-the-history-of-a-removed-phone) a removed phone's statistics can do the same. A night more than 400 days older than the newest one the integration keeps is no longer taken in; its row stays as it was.

**MQTT.** Over MQTT the apps publish one sleep sensor, the session's duration. The stage sensors and the stage statistics are this integration's.

### Past nights as data

The sensors show the newest night. For the nights before it, the action `life_dashboard.get_sleep_nights` (from 1.4.0) returns what the integration keeps, as response data. It is meant for other integrations, cards and scripts that build on the sleep data, so they don't have to read the integration's own files.

```yaml
action: life_dashboard.get_sleep_nights
data:
  start: "2026-11-01"
  end: "2026-11-08"
response_variable: sleep
```

| Field | What it does |
|---|---|
| `config_entry` | Which phone to read. Only needed with more than one phone. |
| `start` | The first wake date to return. Everything kept when left out. |
| `end` | The last wake date to return, included. Up to the newest night when left out. |

The response has one list, `nights`, oldest first. Each night has the format of the attributes of `last_sleep_asleep`:

```yaml
nights:
  - night: "2026-11-08"                    # the wake date
    start: "2026-11-07T23:30:00+01:00"
    end: "2026-11-08T07:00:00+01:00"
    source: com.watch
    asleep_minutes: 440.0
    deep_minutes: 60.0
    light_minutes: 350.0
    rem_minutes: 30.0
    awake_minutes: 10.0
    stages:
      - stage: light
        start: "2026-11-07T23:30:00+01:00"
        end: "2026-11-08T00:30:00+01:00"
```

- **Every session is in it**, not only the [main night](#sleep-stages): a nap, and a second app that wrote the same night, are entries of their own under the same `night`. For the night the sensors and statistics use, take of the entries from one `source` that overlap the one with the most `deep_minutes` plus `rem_minutes`, and of what is left the one with the most `asleep_minutes`.
- **Only what the phone could say.** `source` and each of the minutes are left out when a session doesn't have them, as on the sensor: a session without stages has only its times, and a night with only `sleeping` has `asleep_minutes` and no deep, light or REM.
- **`stages` is kept for the last 14 nights.** Older nights keep their minutes and return an empty list, as does a session that came without stages.
- **How far back.** The integration keeps the nights of the last 400 days, counted from the newest one, and returns those.

## Cycle tracking

Periods, flow, bleeding between periods, ovulation tests and cervical mucus get no sensor: each is an event, and no single value says where in a cycle you are. With **Keep cycle tracking records** on, the integration keeps the records themselves, and the action `life_dashboard.get_cycle` returns them as response data, for cards, templates and scripts that work out a cycle day or a phase themselves.

**Off by default.** Keeping cycle data is a choice, so **Configure** on the integration has **Keep cycle tracking records**, off until you turn it on for a phone. When it is off, the records the phone sends are dropped, as before this option existed, and the action returns an error that says where to turn it on. While it's on:

- The records are in the integration's file in `.storage`, and so in every Home Assistant backup made in that time.
- Every user of your Home Assistant can call the action, not only administrators, as with the sensors.
- An automation or script that calls the action keeps the response in its [trace](https://www.home-assistant.io/docs/automation/troubleshooting/), and Home Assistant saves traces in `.storage` too.

Turning it off deletes the records from the integration's file at once. A backup made before and a trace keep what they had. Turning it on again starts empty: records from before come in with **Send history** in the app. Removing the phone deletes the records with it.

```yaml
action: life_dashboard.get_cycle
data:
  start: "2026-09-01"
  end: "2026-10-31"
response_variable: cycle
```

| Field | What it does |
|---|---|
| `config_entry` | Which phone to read. Only needed with more than one phone. |
| `start` | The first day to return. Everything kept when left out. |
| `end` | The last day to return, included. Up to the newest record when left out. |

The response has one list per kind, oldest first, each one there also when it's empty:

```yaml
periods:
  - start: "2026-10-01T00:00:00+02:00"
    end: "2026-10-05T00:00:00+02:00"
    source: com.example.cycleapp
flow:
  - time: "2026-10-02T00:00:00+02:00"
    flow: medium                 # light, medium, heavy or unknown
    source: com.example.cycleapp
intermenstrual_bleeding:
  - time: "2026-10-10T10:00:00+02:00"
    source: com.example.cycleapp
ovulation_tests:
  - time: "2026-10-14T08:00:00+02:00"
    result: positive             # positive, high, negative, inconclusive or unknown
    source: com.example.cycleapp
cervical_mucus:
  - time: "2026-10-13T08:00:00+02:00"
    appearance: egg_white        # dry, sticky, creamy, watery, egg_white, unusual or unknown
    sensation: medium            # light, medium, heavy or unknown
    source: com.example.cycleapp
```

- **The records as the phone sent them.** The times are in Home Assistant's time zone, and `source` is the app that wrote the record, left out when the phone didn't say. A value the apps don't send reads as `unknown`. A later version can add values, so treat one you don't know as `unknown`. Nothing is added: no cycle day, no phase and no prediction, because those depend on choices that are yours to make.
- **The last day of a period.** `end` lies on the last day, and that day counts: the length in days is the date of `end` minus the date of `start`, plus 1. How the day is written depends on the app: `end` can be the start of that day, as on an iPhone, or a later moment. An app that ends its last day at midnight has its `end` on the day after.
- **The window.** A record is in it by its local day. A period is in it when any day from its start to its end is, so one that began before `start` is in it too. A period that is still going has the `end` the phone last sent, not an open one, so leave some days before today in the window to find it.
- **Time zones and more than one app.** A record logged while the phone was in another time zone can fall on the day before or after. On Android, two apps that log the same period each have their own entry; pick one by its `source`.
- **Deleted and edited records.** A record you delete on the phone leaves the list at the next sync, and on Android an edit replaces it under the same record ID, such as a period that grows by a day. A copy from before a deletion that arrives later, from the app's outbox, doesn't bring the record back. When the app can't tell what was deleted for a kind (it names it in [`deletions_unavailable`](https://github.com/owen282000/life-dashboard-companion-app/blob/main/docs/webhook.md#deletions)), a record deleted then stays, and **Send history** doesn't remove it either, as it sends only the records that exist. Turning **Keep cycle tracking records** off and on again, then **Send history**, starts over from what the phone has.
- **A late edit on Android.** The app finds a record by its start, so a change to a period more than about a week after it began doesn't come with a sync. **Send history** brings it in.
- **On an iPhone** Apple Health has no record for a period. The app builds one from the flow days, and names only a flow day as deleted. So the integration keeps the flow days and the periods the app sent, and works out the list when you call the action: flow days at most 48 hours apart are one period, as in the app, and `end` is the last of them. A flow day you add, change or delete changes the period with it, also when that makes it start earlier, splits it in two or leaves nothing of it. Use **Send history** right after you turn the option on: the flow days from before that are missing until then, and deleting one of them may not change its period. A deletion that arrives before an older payload, from the app's outbox, can also leave a period too long. Turning the option off and on again, then **Send history**, puts either right.
- **How far back.** The integration keeps the records of the last 400 days, counted from today, also when the phone stops sending. Records from before you turned it on weren't kept; **Send history** in the app brings them in. A record dated more than a day in the future is left out.
- **Nowhere else.** The records are in no sensor, no statistic and not in the diagnostics file, not even as a count. They are in the history file in `.storage`, with the rest of the [health data](troubleshooting.md#where-does-the-integration-keep-its-data). Sexual activity is not kept at all.

```yaml
# The day of the cycle, counted from the start of the last period. Unavailable when there was
# no period in the last 60 days, or when Keep cycle tracking records is off.
template:
  - triggers:
      - trigger: time_pattern
        hours: "/1"
      - trigger: homeassistant
        event: start
    actions:
      - action: life_dashboard.get_cycle
        continue_on_error: true
        data:
          # With more than one phone, add config_entry with the phone's entry ID.
          start: "{{ (now() - timedelta(days=60)).date() }}"
        response_variable: cycle
    sensor:
      - name: "Cycle day"
        unique_id: life_dashboard_cycle_day
        availability: "{{ cycle is defined and cycle.periods | count > 0 }}"
        state: >
          {% set start = (cycle.periods | last).start | as_datetime | as_local %}
          {{ (now().date() - start.date()).days + 1 }}
```

This sensor is a copy that the option doesn't manage. Its states go to the recorder, which keeps them for 10 days by default, and from there into backups, and every user of your Home Assistant can see it. Turning **Keep cycle tracking records** off doesn't delete its history. With the option off, the sensor is unavailable and Home Assistant logs an error every hour, as the action refuses; remove the sensor when you don't need it any more. To keep it out of the recorder:

```yaml
recorder:
  exclude:
    entities:
      - sensor.cycle_day
```

## Screen time

The Android app reads Android's usage statistics, the same numbers as the Digital Wellbeing screen, and sends them on their own schedule, separate from the health sync. Three sensors come out of it:

| Sensor | What it holds |
|---|---|
| `screen_time_today` | Time on the phone in the foreground, in hours, since the day boundary, which you set in the app (a "day" can end at 4 AM if that's when you sleep). |
| `screen_time_yesterday` | The finished total for the day before, for a daily automation that doesn't race the clock. |
| `most_used_app_today` | The app with the most minutes today, with its package name and minutes as attributes. It reads `none` when **Apps to send** leaves out every app used today. The top five with their minutes are the `top_apps` attribute of both minutes sensors, and every app of the day is their `apps` attribute: a list of `package`, `name` and whole `minutes`, most used first, for a card such as the [Life Dashboard Screen Time cards](https://github.com/owen282000/life-dashboard-screen-time-card). Home Assistant keeps that list out of the recorder; the history per app is in the app sensors' statistics. |

Both sensors carry the day they describe as an attribute, and update as the number grows, so a dashboard shows the phone's day as it happens. Every day also goes into long-term statistics, so a year from now the statistics graph still shows your heaviest phone weeks.

Two things people do with it:

```yaml
# Say something when the phone passes three hours in a day.
triggers:
  - trigger: numeric_state
    entity_id: sensor.owen_s_pixel_screen_time_today
    above: 3
actions:
  - action: notify.mobile_app_owen_s_pixel
    data:
      message: >-
        Three hours on the phone today.
        Top app: {{ states('sensor.owen_s_pixel_most_used_app_today') }}.
```

```yaml
# Yesterday's total and its top five apps in a card.
type: markdown
title: Yesterday on the phone
content: >-
  {{ (states('sensor.owen_s_pixel_screen_time_yesterday') | float(0) * 60) | round }} minutes.
  {{ state_attr('sensor.owen_s_pixel_screen_time_yesterday', 'top_apps') }}
```

Screen time is Android only: iOS has no API that lets an app read it and send it anywhere. Which apps count is decided on the phone, so Home Assistant only ever sees what you chose to send.

### Per app

The apps you use also get a sensor each with their time today, such as `sensor.owen_s_pixel_youtube_screen_time`. They're created disabled, so the device page stays as it was. Open the device, show the disabled entities, and enable the apps you want a sensor for. Home Assistant reloads the integration about 30 seconds later, and the sensor shows today's minutes right away.

- The sensor belongs to the app's package, not its name, so a renamed app keeps its sensor and entity ID. The new name shows up in the `app` attribute right away, and the entity name follows at the next restart.
- An app that's missing from a newer day reads 0 for that day, even when you leave it out of **Apps to send**: it never keeps yesterday's minutes. `week_minutes` holds its minutes over the days the last sync carried, up to seven.
- An app gets a sensor once it has 5 minutes over those days, so an app opened once for a moment gets none. A phone gets 50 app sensors at most, disabled ones included, the most used apps first. An app keeps its sensor when you stop using it, so automations built on it keep working.
- A sensor you delete stays deleted, even after a restart and while the phone keeps sending the app, and it frees its slot. Removing the phone and adding it again is the only way to get it back.
- An app you leave out of **Apps to send** never reaches Home Assistant and gets no sensor.
- Like `screen_time_today` they have no state class, so the sensor itself shows only the newest day. Each enabled app also gets a long-term statistic of its own, `life_dashboard:<entry>_app_<package>` (the package with its dots as underscores, such as `app_com_google_android_youtube`), with its time per day in hours. Put it in a statistics graph to see the app over weeks or a year. It starts when you enable the sensor, with the days the next sync carries, up to seven back.

```yaml
# Turn the TV off after an hour of a game on a school day.
triggers:
  - trigger: numeric_state
    entity_id: sensor.kids_tablet_minecraft_screen_time
    above: 1  # hours since 1.0.0
conditions:
  - condition: time
    weekday: [mon, tue, wed, thu, fri]
actions:
  - action: media_player.turn_off
    target:
      entity_id: media_player.living_room_tv
```

### Per time slot

The day sensors say how long the phone was used, not when. An app that sends the use per quarter of an hour, which is Android app 1.35.0 and newer, gets one more sensor, `screen_time_timeline`, for a card that draws when the phone was in use, such as the [Life Dashboard Before Bed Card](https://github.com/owen282000/life-dashboard-before-bed-card). It appears with the first sync that carries slots; a phone whose app doesn't send them yet has no such sensor.

Its state is the start of the newest slot with use. What a card reads is in three attributes:

| Attribute | What it holds |
|---|---|
| `slot_minutes` | How long a slot is, 15 unless the app says otherwise. |
| `since` | Where the slots start: the beginning of the oldest day that is kept. An evening after it without slots had no use; an evening before it is unknown. |
| `slots` | The slots with use, oldest first. Each has `start` (an instant in Home Assistant's time zone, with its offset), `minutes` to one decimal, and `apps`: a list of `package`, `name` and `minutes`, most used first. |

```yaml
slot_minutes: 15
since: "2026-10-20T00:00:00+02:00"
slots:
  - start: "2026-11-19T23:15:00+01:00"
    minutes: 12.4
    apps:
      - package: com.google.android.youtube
        name: YouTube
        minutes: 9.1
      - package: com.whatsapp
        name: WhatsApp
        minutes: 3.3
```

- **The last eight days are whole**, today included, with the apps of every slot.
- **Older days, up to 31 back, keep only the evening**: the slots in the three hours before each [main night](#sleep-stages) the integration knows, with their `minutes` and without `apps`. A day no night followed, or a phone that sends no sleep, has nothing older than the eight days. That keeps the state small: a phone in use ten hours a day comes to 65 to 90 KB, a lighter one to less than 50.
- **The integration keeps the slots itself**, 31 days of them, so the sensor is whole again after a restart and doesn't depend on how many days the recorder keeps. The three attributes stay out of the recorder; the sensor's history holds its state only.
- **Every sync replaces the days it carries.** A day the app sends without slots leaves the ones that are kept alone, and a row that isn't a time and a number is left out, like an app row is.
- An app you leave out of **Apps to send** is in no slot, since it never reaches Home Assistant. The slot's `minutes` still count all use, so they can be more than its apps add up to.
- The app sends a slot's apps by package. The name comes from the day's app list; an app with less than a minute that day isn't in that list, and gets the name it had before or one made from its package.
- Removing the phone removes its slots.

## A dashboard to start from

The [Health dashboard](dashboard.md) puts these sensors and statistics on one page, with a theme in the colors of the apps and a view for two phones side by side. It uses only Home Assistant's own cards: copy it, replace your phone's name, and remove what you don't sync.

## History

A sensor can only hold now, so on its own a year of backfilled readings would all land on today. Instead every payload also feeds long-term statistics, which carry their own dates. The sensors themselves have no state class, so the recorder doesn't compile a second set of statistics from them, except for the [last sleep](#last-sleep) sensors: the measurement of a night, which the recorder may keep as such. A sensor's own history shows when each value arrived, so after a backfill [it puts everything on today](troubleshooting.md#why-does-a-sensors-history-put-a-whole-backfill-on-today); chart the statistic instead.

| Statistic | What it holds |
|---|---|
| `steps`, `distance` (km), `active_calories`, `total_calories` (kcal) | The day's total, from the app's daily totals. |
| `floors_climbed` (floors), `elevation_gained` (m), `wheelchair_pushes` (pushes), `time_in_daylight` (h) | The day's total, from the app's daily totals as well. Elevation and wheelchair pushes are Android's, time in daylight is the iPhone's. |
| `move_ring` (kcal), `exercise_ring` (h), `stand_ring` (h), `move_ring_time` (h) | An iPhone's [activity rings](#activity-rings) per day. A day that is sent again replaces itself. |
| `sleep_minutes`, `exercise_minutes`, `mindfulness_minutes` | The day's total in hours (the IDs keep their old names), from the sessions that ended that day. A workout that crosses midnight counts whole on the day it ended here, where the [exercise sensors](#exercise) split it. |
| `hydration_total` | Liters drunk that day. |
| `nutrition_calories` (kcal), `nutrition_protein`, `nutrition_carbs`, `nutrition_fat` (g) | What was eaten that day, from the meals that ended that day. |
| `nutrition_dietary_fibre`, `nutrition_sodium`, `nutrition_vitamin_c` and the other [nutrients](#nutrition-sensors), each in the unit of its sensor (g, mg or μg) | The same for each nutrient, as soon as a meal carries it, also for a nutrient whose sensor is disabled. |
| `screen_time` | Hours on the phone that day. Every sync carries the last seven days, so a day that was still running when it was sent is corrected by the next one. |
| `app_<package>` | Hours in one app that day, for each app whose [sensor](#per-app) you enabled. |
| `sleep_deep`, `sleep_light`, `sleep_rem`, `sleep_awake`, `sleep_asleep` | Hours of the [main night](#sleep-stages) of a wake date, one row per date as a mean: chart them with `stat_types: mean`, per day, week or month. A date with no main night, or a stage its source doesn't report, has no row. |
| `heart_rate`, `weight`, `blood_pressure_systolic`, `blood_pressure_diastolic` and every other value in the [latest reading](#latest-reading) tables except sleep and the last drink | Mean, minimum and maximum per hour. An iPhone's walking measures, wrist temperature and breathing disturbances count in the hour their stretch ended, which for a night is the hour you woke up. |

A day without data has no row, rather than a zero. Each statistic's ID is `life_dashboard:<entry>_<statistic>`, where `<entry>` is the phone's config entry ID in lowercase, and its name is the device name followed by the statistic, such as "Owen's Pixel steps".

They show up in the entity picker of the **Statistics graph** card under the phone's name, next to the sensors. The steps chart in the screenshot is this card:

```yaml
type: statistics-graph
title: Steps per week
chart_type: bar
period: week
days_to_show: 90
stat_types:
  - change
entities:
  - life_dashboard:<entry>_steps   # pick "Owen's Pixel steps" from the picker
```

Distance is stored in km, and sleep, workouts, mindfulness, screen time, time in daylight and the Exercise ring in hours, so a statistics graph reads 42 km and 7.5 h without any setting. Home Assistant can't convert the unit of an external statistic in a graph, which is why they are stored that way. Steps, calories, water and weight keep steps, kcal, L and kg, and the nutrients the g, mg or μg the phone sends them in.

<p align="center">
  <img src="screenshots/statistics.png" alt="Two statistics graph cards fed by the integration: steps per week as bars, and heart rate per day as a line with its min and max band" width="520">
</p>

A backfill from the app fills the statistics for the whole window it covers, and sending the same window again changes nothing. [How it works](how-it-works.md#why-nothing-is-double-counted) explains why. When you remove the phone, its statistics stay in the recorder.

## In automations

The sensors are ordinary sensors. Two that people set up first:

```yaml
# A goal for the day.
triggers:
  - trigger: numeric_state
    entity_id: sensor.owen_s_pixel_steps_today
    above: 10000
actions:
  - action: notify.mobile_app_owen_s_pixel
    data:
      message: "10,000 steps. Done for today."
```

```yaml
# The phone hasn't synced for a day, so something is off with the app or the network.
triggers:
  - trigger: template
    value_template: >-
      {{ now() - (states('sensor.owen_s_pixel_last_health_sync') | as_datetime)
         > timedelta(hours=24) }}
actions:
  - action: notify.mobile_app_owen_s_pixel
    data:
      message: "No health sync from the phone for a day."
```

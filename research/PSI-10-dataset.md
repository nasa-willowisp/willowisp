# PSI-10 dataset — parameters, outputs, and how they are stored

**Written for:** the Willowisp team, as the ingest spec for PSI-10 (ACME / Flame Design).

> Compiled 2026-11-14 by reading the live PSI API and downloading 16 files from the record
> (both experimental tables, two full `data.csv` time series, the per-test text files, a GC
> `.asc`, an `.mdipsug` image index, the ISA metadata zip, the Final Report and the SRD).
> Record: `PSI-10`, DOI `10.60555/w4zy-bt45`, version 1, released 20 Nov 2025.
> Companion background notes: [../../NASA/research/PSI-10.md](../../NASA/research/PSI-10.md).

**One-line summary:** the two `Experimental table` CSVs are 100% parameters — not a single
output column. Outputs are split across raw time-series CSVs (uncalibrated volts), terabyte
image archives, a per-test text timeline, and prose in the report PDFs.

---

## 1. File downloads are open — no login required

Earlier notes (including this repo's README before 2026-11-14) said downloads need a signed-in
PSI session. They do not. The `remote_url` field in the manifest is a dead end, but the SPA
calls a presign endpoint that works unauthenticated. The `file` parameter is the **bare
filename**, not the `remote_path`:

```bash
# 1. ask for a presigned S3 URL (no auth, returns a bare URL as text)
curl -sG 'https://psi.nasa.gov/geode-py/ws/studies/PSI-10/download' \
  --data-urlencode 'file=PSI-10_Experimental table_Flame Design_Normal Flame.csv' \
  --data-urlencode 'version=1' \
  --data-urlencode 'redirect=false'
# -> https://psi-repo-prod.s3.amazonaws.com/psi-data/PSI-10/...&Signature=...

# 2. fetch it
```

As a reusable helper:

```bash
#!/bin/bash
# psi-get <accession> <bare-file-name> <out-dir>
url=$(curl -sG "https://psi.nasa.gov/geode-py/ws/studies/$1/download" \
  --data-urlencode "file=$2" --data-urlencode "version=1" --data-urlencode "redirect=false")
case "$url" in https://*) curl -s -o "$3/$2" "$url" ;; *) echo "FAIL $2 :: $url" >&2; exit 1 ;; esac
```

Gotchas:

- Study id must be the **accession** (`PSI-10`). The Mongo `study_id` oid returns
  `{"message": "Invalid Identifier"}`.
- Passing a path (`psi-data/PSI-10/.../x.csv` or `/Home/psi-data/...`) returns
  `{"message": "File not found"}`. Bare filename only.
- Filenames in the manifest are not always consistent — `as run19115A1.txt` is listed in some
  forms that 404. Always take the exact `file_name` string from the manifest.
- The presigned URL is short-lived; presign immediately before fetching.

The full manifest comes from the open metadata endpoint (2.8 MB of JSON, no auth):

```bash
curl -s 'https://psi.nasa.gov/geode-py/ws/repo/investigations/PSI-10'
```

Relevant keys: `added[]` (3,807 file entries with `file_name`, `file_size`, `remote_path`,
`s3_path`), `experimentalTable[]` (2 entries), `images[]` (5), `publications[]` (33),
`contacts[]` (5), `totalFileSize` (2,180,435,304,347 B ≈ 2.18 TB).

---

## 2. Record layout

| Category | Files | Size | Notes |
|---|---:|---:|---|
| `Raw Data/` | 3,792 | 2,180.42 GB | per-test data, images, video, GC |
| `Engineering Documents/` | 1 | 7.5 MB | ACME engineering implementation report |
| `Reports/` | 3 | 4.5 MB | **Final Report — the only source of derived results** |
| `Science Documents/` | 3 | 2.6 MB | SRD, ACME_SORD, ACME_ISRD |
| `Representative Image(s)/` | 5 | 0.9 MB | flame photos, hardware, logo |
| `Experimental table/` | 2 | 44 KB | **the per-test parameter matrix — start here** |
| `metadata/` | 1 | 17 KB | ISA-Tab (`i_Investigation.txt`, `s_PSI-10.txt`) |

By extension: 1,184 `.zip` (2,103.85 GB), 993 `.txt`, 636 `.csv` (1.25 GB), 490 `.mdipsug`,
317 `.ts` (75.06 GB), 76 `.pdf`, 66 `.asc`, 35 `.log`, 5 `.jpg`, 2 `.xlsx`, 2 `.png`,
1 `.errors`.

### The join key

Test ID `YYDDDXn` — 2-digit year + day-of-year + burner/run letter + sequence number
(`19115A1` = 2019 day 115, run A1). It is the **only** link between the experimental tables and
the raw files. Match with `(?<![0-9])([0-9]{5}[A-Z][0-9]+)`; a `\b`-anchored regex fails because
filenames wrap the id in underscores.

Coverage, measured against the 327 tabled tests:

| Per-test file | Present |
|---|---|
| `<TESTID>_data.csv` | 307 / 327 |
| `<TESTID>_mfcSetpoints.csv` | 307 / 327 |
| `<TESTID>_Comments.txt` | 303 / 327 |
| `<TESTID>_ACME.zip` | 303 / 327 |
| `<TESTID>_ACME_Converted*.zip` | 303 / 327 |
| `vlc-record-*_<TESTID>.ts` | 306 / 327 |
| `<TESTID>_TP.txt` | 300 / 327 |
| `<TESTID>_INTNS_ALL.zip` | 292 / 327 |
| `{ACME,INTNS}_<TESTID>.mdipsug` | 246 / 327 |
| `<TESTID>A_HiBMS.zip` | 140 / 327 |

308 of 327 tabled tests have at least one raw file. 19 tabled tests have none (mostly
`19206*`). 12 raw-file test IDs appear in no table (`19115C1`, `19115D1`, `19115H1`, `19115P1`,
`19123H1`, `19123L8`, `19124H1`, `19142B1`, `19175B2`, `19175D5`, `19196N2`, `22024M1`).

---

## 3. Parameters

### 3.1 Per-test conditions — `Experimental table/*.csv`

Two files, 44 KB total, 327 tests. **The schemas differ between them** — do not union blindly.

`PSI-10_Experimental table_Flame Design_Normal Flame.csv` — 207 rows, 15 columns
`PSI-10_Experimental table_Flame Design_Inverse Flame.csv` — 120 rows, 14 columns

| Concept | Normal column(s) | range | Inverse column(s) | range |
|---|---|---|---|---|
| flame type | `Flame Type` | `Normal` | `Flame Type` | `Inverse` |
| test day index | `Day` | 0–13 | `Day` | 1–8 |
| fuel | `Fuel` | C2H4 (187), C3H8 (20) | — (always C2H4) | — |
| test id | `Test` | 207 unique | `Test` | 120 unique |
| burner-side composition | `Xfuel` | 0.0498–1.0 | `XO2` | 0.2120–0.8500 |
| burner mass flows (mg/s) | `mfuel (mg/s)` | 0.313–2.521 | `mO2 (mg/s)` | 1.524–9.799 |
| | `mN2 (mg/s)` | 0–20.240 | `mN2 (mg/s)` | 0.235–9.611 |
| | `mtot (mg/s)` | 0.313–21.541 | `mtot (mg/s)` | 1.759–13.760 |
| ambient composition | `XO2 (init)` | 0.1980–0.4000 | `XC2H4 initial` | 0.0803–0.6581 |
| | `XO2 (final)` | 0.1975–0.3972 | `XC2H4 final` | 0.0801–0.6571 |
| pressure (atm) | `pinit`/`pfinal`/`pmean` | 0.932–1.324 | `pinit`/`pfinal`/`pmean` | 0.425–3.029 |
| derived | `mean Zst` | 0.0609–0.7154 | `mean Zst` | 0.0953–0.7585 |
| derived | `Tad (K)` | 1682.7–2830.7 | `Tad (K)` | 2074.4–2974.5 |

`mean Zst` (stoichiometric mixture fraction) and `Tad` (adiabatic flame temperature) are
**computed, not measured** — see the two `Final ACME Chamber Calculator*.xlsx` files in
`Raw Data/` for the derivation.

**Sentinel strings instead of numbers.** Flow was swept during some runs, so no single value
exists and the cell holds a string:

| Sentinel | Normal | Inverse | Affected columns |
|---|---:|---:|---|
| `RAMP` | 57 rows | 9 rows | flows, `Xfuel`/`XO2`, `mean Zst`, `Tad` |
| `RAMPED` | 3 rows | — | same |
| `LOW O2` | — | 2 rows | same |
| `""` (empty) | 20 rows | — | `XO2 (final)`, `pfinal`, `pmean` |

The 20 empty-`XO2 (final)` rows are exactly the 20 C3H8 rows, all on `Day 13` (`21301*`) — the
propane thin-filament-pyrometry calibration day in round 2.

**`Day` maps 1:1 onto the test-id date prefix**, which is a useful integrity check:

- Normal, Day 0–12 → `19115 19123 19137 19142 19150 19156 19171 19175 19182 19189 19196 19200 19206`
- Normal, Day 13 → `21301` (the propane day, run in round 2 in the normal configuration)
- Inverse, Day 1–8 → `21328 21340 21349 21361 22018 {22024,22042} 22027 22035`

Inverse `Day 6` maps to two prefixes (`22024` and `22042`); treat the prefix as authoritative
over `Day`.

### 3.2 Per-test commanded setup — `Raw Data/<TESTID>.txt`

~2 KB, plain `key:value,` lines, ~70 settings per test. Not a results file — this is what was
commanded. Includes:

- camera exposures per phase (`dataCameraPreIgnitionExposureUs`, `...IgnitionExposureUs`,
  `...TestExposureUs`, `...ExtinctionExposureUs`), analog shutter steps,
  `intensifierGainAmplitude`, bracketing settings
- igniter (`igniterIgnitionPosition`, `igniterIgnitionPowerV`, `igniterIgnitionDurationMs`,
  `igniterDelayBeforeRetractMs`, `igniterRetractVelocityCountsPerSec`)
- `pmt1Gain`, `pmt2Gain`, `pmt3Gain` — **needed to interpret the PMT channels**
- SiC fiber traverse (`fiberIgnitionPosition`, `fiberTestPosition`, `fiberMoveDuringTest`,
  `fiberSegmentDistance`, `fiberVelocity`, `fiberCycles`)
- flow schedule (`fuelBottleTestFlowRateN2Slpm`, `constantFlowTimeSec`, `useRampFlowToZero`,
  `rampFlowToZeroSec`, post-extinction flow-change percentages)
- control flags (`useIgnitionDetection`, `extinctionDetectionStopsTest`, `useFoma`)

### 3.3 Commanded flow trace — `Raw Data/<TESTID>_mfcSetpoints.csv`

~2–5 KB, ~100 rows. Line 1 is a config banner (same format as `data.csv`), line 2 the header
`Time,MFCA1Setpoint(V),MFCA2Setpoint(V),MFCA3Setpoint(V)`, then setpoints **in volts** against
an `HH:MM:SS:mmm` timestamp. Scale with the `MFCA* Full Scale` values and `MFCA* Gas` codes
from the banner.

### 3.4 Chamber composition derivation — `Raw Data/Final ACME Chamber Calculator*.xlsx`

Two files (471 KB, 535 KB), one per round: `2019-04-09 to 2019-08-13` and
`2021-10-28 to 2022-02-04`. These are how `XO2`, `Zst` and `Tad` in the experimental tables
were produced. Not yet opened — worth doing before trusting the derived columns.

---

## 4. Outputs

### 4.1 Sensor time series — `Raw Data/<TESTID>_data.csv`

317 files, 1.25 GB total, 1.9–41 MB each. Structure:

- **line 1** — config banner: date, day-of-year, timestamp, `Test Point`, `MFCA1-3 Gas`,
  `MFCA1-3 Full Scale`, `EField`, `EFieldPol`, `Igniter`, `Burner`, `Thermocouple`,
  `Radiometer` (array version), `IPSU 1-6`, `Fiber`, `PMT 1-3 Gain`
- **line 2** — channel header, 36 columns
- **lines 3+** — samples at ~125 Hz (11,086 rows over 88.7 s in `19115A1`)

**All values are raw volts. Nothing is in engineering units.**

Channels (36), round 1 (2019) layout:

```
Time, MFCA1StaticMixerFlow, MFCA2BypassFlow, MFCA3FuelFlow, IonCurrent,
PTA1, PTA2, PTA3, EfieldVoltage, PMT1, PMT2, PMT3,
TCA, TCB, TCC, TCD, TC200A, TC200B, TCBurner,
Radiometer+60, Radiometer+60CJ, Radiometer+30, Radiometer+30CJ,
RadiometerCenter, RadiometerCenterCJ, Radiometer-30, Radiometer-30CJ,
Radiometer-60, Radiometer-60CJ, RadiometerOffset, RadiometerOffsetCJ,
TCE, Ch20, Ch21, TCCJ, EfieldSetpointOut
```

What they are:

| Channel group | Measurement |
|---|---|
| `PMT1/2/3` | photomultipliers, 230–700 nm. PMT1 310 nm bandpass (OH\*), PMT2 430 nm bandpass (CH\*, both 10 nm FWHM), PMT3 neutral density. Purpose: detect quenching of dim flames. Gains in `<TESTID>.txt` and the banner. |
| `Radiometer*` | thermopile radiometers on a crew-exchangeable linear array, views orthogonal to the chamber axis. `*CJ` are cold-junction references. `RadiometerOffset` is a fixed wide-view unit. |
| `TCA`–`TCD` | 4-thermocouple rake. Short (far) rake tips nominally 45/60/100/100 mm from burner centre; long (near) rake 13/25/50/100 mm. Two closest to the burner are type B, the rest type K, 0.2 mm wire. |
| `TC200A`, `TC200B` | two lone thermocouples at nominally 200 mm from burner centre, installed throughout |
| `TCBurner` | burner surface temperature — the limiter on test duration for small flames |
| `TCE`, `TCCJ` | extra TC + cold junction |
| `PTA1/2/3` | chamber pressure transducers |
| `IonCurrent`, `EfieldVoltage`, `EfieldSetpointOut` | E-FIELD Flames channels; idle in Flame Design tests (`EfieldSetpointOut` sits at 9.99) |
| `MFCA1/2/3` | mass-flow readbacks (vs. the setpoints in `_mfcSetpoints.csv`) |
| `Ch20`, `Ch21` | unassigned |

**The header is not stable across rounds.** Round 2 (2021–22) used the CFI-G radiometer array
and the columns change while the count stays at 36:

```
..., TCBurner,
Radiometer3+60LoGain, Radiometer3+60HiGain, Radiometer3+30LoGain, Radiometer3+30HiGain,
Radiometer3-10LoGain, Radiometer3-10HiGain, Ch13, Ch14, Ch15, Ch16,
RadiometerOffset, RadiometerOffsetCJ, TCE, Ch20, Ch21, TCCJ, EfieldSetpointOut
```

Parse the header per file. Do not assume a fixed schema or positional indexing.

Format detail: the official description is in the Software Interface Design Description
`ACME-DOC-010 Rev. D`, which is **not in the PSI-10 record**.

### 4.2 Flame images — the `.zip` archives

2.10 TB across 1,184 files. **This is where flame size, shape, colour, soot volume fraction and
the thin-filament-pyrometry temperature field actually live** — none of it is tabulated anywhere.

| Pattern | Count | Camera / content |
|---|---:|---|
| `<TESTID>_ACME.zip` | 313 | ACME DataCam raw, Halcon Iconic Object `.hobj`, BayerRG12, 1360×1024, clear fused-silica filter |
| `<TESTID>_ACME_Converted*.zip` | ~311 | same frames demosaiced to TIFF |
| `<TESTID>_INTNS_ALL.zip` / `_INTNS.zip` | 402 | CFI intensified camera, generally a CH\* filter, TIFF |
| `<TESTID>A_HiBMS.zip` | 150 | High-Bitdepth Multispectral, red filter matched to the CIR illumination package, TIFF |

Single archives reach 30.4 GB (`21328D1_INTNS_ALL.zip`) and 23.4 GB
(`21328D1_ACME.zip`). Budget accordingly — a single test can be >55 GB.

**Index without downloading the archives:** `Raw Data/{ACME,INTNS}_<TESTID>.mdipsug`
(490 files, 2.8 KB–4.1 MB, plain CSV), one row per image:

```
Timestamp, Filename, DeltaMilliseconds, CalculatedRate, BinningX, BinningY, BlockId,
BufferIncomplete, BufferIncompleteTotal, BuffersNum, ExposureManual, FrameRate,
GainManual, Height, PixelFormat, RegionX, RegionY, TickTimestamp, Width
```

This gives per-frame timing, exposure and resolution — enough to build an image browser and to
align frames to the `data.csv` clock before committing to any bulk download.

Also 317 `vlc-record-*_<TESTID>.ts` files (75 GB) — analog ops video recorded **on the ground**
in Transport Stream format. Useful for previews, not for measurement.

**Known image-quality caveats** (from the Final Report, Appendix M): NASA's post-processing was
done *without* colour balancing, dark-frame subtraction, or hot-pixel removal; and the
demosaicing is standard bilinear, which the report flags as "detrimental when determining
temperature profiles via TFP because it will average pixels both on and off the glowing fibers."

### 4.3 Event timeline — `Raw Data/<TESTID>_TP.txt`

~1 KB, 300 of 327 tests. **This is the only place burn time and extinction exist, and it is
only in prose text.** 22 labelled timestamps, with `***` where a phase did not occur:

```
Script start / Script paused #1 / Script resumed #1 / Pre-ignition data /
Pre-ignition images / Preheat igniter / MFCs on for priming / Ignition and retraction /
Flame stabilization #1 / Dilution of fuel and inert / Flame stabilization #2 /
Ramp coflow to match test cond / Flame stabilization #3 / Ramp to final velocity /
Constant flow / MFCs off / Post-flame images / Post-flame data / Script complete /
Extinction detected / Script paused #2 / Script resumed #2
```

Then a camera table — `Camera, Archived, Start Image, End Image` for IPSU1, IPSU2, ACME and
Intensified (counts are comma-formatted, e.g. `1,473`).

`Extinction detected` is populated when the flame went out during the script (`19115A1`:
`2019-04-25 19:22:11`) and `***` when it did not (`21328D1`). Burn time = `Extinction detected`
minus `Ignition and retraction`, falling back to `Flame stabilization #1` where ignition is
`***`. **Extracting this into a column is the single highest-value ingest step in the dataset.**

### 4.4 Gas composition — `Raw Data/moduleDataACD_*.asc`

66 files, ~430–534 KB. CIR Gas Chromatograph Instrumentation Package (GCIP) chromatograms in
EZIQ ASCII, used on a limited number of test days only. 13-line header then interleaved
channel data:

```
Version: 3 / Maxchannels: 3 / Sample ID / Data File / Method / User Name: fcfops
Acquisition Date and Time: _02_20190425_1747
Sample Rate: 100 100 100
Total Data Points: 25500 25500 25500
X Axis Title: Seconds ... / Y Axis Title: microvolts_(uV) ...
X Axis Multiplier: 0.01 ... / Y Axis Multiplier: 100 ...
```

3 channels (A, C, D) × 25,500 points at 100 Hz = 255 s per channel, in microvolts. Filename
encodes module number and `YYYYMMDD_HHMM`, **not** a test ID — join by timestamp against the
`data.csv` banner date.

### 4.5 Derived science results — PDFs only

This is the dataset's biggest gap. **There is no per-test results table anywhere in PSI-10.**
Everything below is prose in `Reports/PSI-10_Reports_FinalRpt_ACMEFlameDesign.pdf` (109 pages)
and in the three Combustion Institute papers:

- **Critical extinction temperature: 1130 K.** Every ISS flame in the project extinguished at
  this peak-temperature threshold, across the whole condition range.
- **Critical reactant mass flux at extinction:** 0.2 g/m²·s fuel-based for normal flames,
  0.68 g/m²·s oxygen-based for inverse flames.
- **A closed-form equation for flame size at extinction** (location of peak temperature) for any
  atmospheric-pressure ethylene spherical diffusion flame, given only reactant mass flow rate.
- **Burn times: 28–336 s** (2021 paper). Steady-state behaviour observed for up to **870 s**.
- **Flame growth mechanism** — radiation-induced growth; all flames grow monotonically after
  ignition, peak gas temperature generally decreases with time.
- **Pre-extinction oscillatory mode** — part of the flame partially extinguishes and reforms,
  oscillations growing until complete extinction.
- **Steady-state existence criterion** — possible iff steady-state flame size < radiative-
  extinction flame size and the flame develops fast enough to stay above 1130 K. Characteristic
  time to true steady state ~10⁵ s.

Condition ranges as stated in the report abstracts (useful as a cross-check on the tables):
normal flames ambient XO₂ 0.2–0.38, burner fuel mole fraction 0.13–1, `mtot` 0.6–12.2 mg/s,
`Tad` 2000–2800 K; inverse flames ambient fuel 0.08–0.12, burner XO₂ 0.4–0.85, `mtot`
2.3–11.3 mg/s, `Tad` 2080–2590 K.

The report closes by pointing at a *"forthcoming ACME/Flame Design Data Interpretation
document"* — **not in the repository**. Likewise `ACME-DOC-010` (data format),
`ACME-RPT-011` (radiometer calibration) and `ACME-RPT-013` (PMT calibration) are referenced
but absent.

Key papers:

- P.H. Irace, K.A. Waddell, D. Constales, P.B. Sunderland, R.L. Axelbaum, *Critical temperature
  and reactant mass flux for radiative extinction of ethylene microgravity spherical diffusion
  flames at 1 bar*, Proc. Combust. Inst. (2023).
- P.H. Irace et al., *On the existence of steady state gaseous microgravity spherical diffusion
  flames in the presence of radiation heat loss*, Proc. Combust. Inst. (2023).
- P.H. Irace, H. Lee, K. Waddell, L. Tan, D.P. Stocker, P.B. Sunderland, R.L. Axelbaum,
  *Observations of Long Duration Microgravity Spherical Diffusion Flames Aboard the
  International Space Station*, Combustion and Flame 229 (2021) 111373.

### 4.6 Housekeeping — not science

- `Raw Data/<TESTID>_Comments.txt` (303 files) — downlink completeness notes and
  missing-image lists (`of 242 images files, there are 1 missing: ...`). Operational
  provenance; useful for flagging incomplete image sets, nothing more.
- `Raw Data/GC_Coverter_*.log` (35 files) — ZIN Technologies GC_Converter software logs.
  Contains the `Y_Axis_Scale_Factor` and `Detector sensitivity` actually applied to each `.asc`
  channel, so worth keeping for GC calibration.
- `Raw Data/INTNS_19123L6.mdipsug.ERRORS` (1 file, 184 KB) — image-index errors for one test.

---

## 5. Gotchas for the dashboard

1. **No calibration data.** Every value in `data.csv` is raw volts. Converting radiometer, PMT
   and thermocouple volts to W/m², intensity and K requires `ACME-RPT-011` and `ACME-RPT-013`,
   neither of which is in PSI-10. Present these channels as relative/normalised traces, or
   source the reports separately before claiming physical units.
2. **Radiometers saturated.** The Final Report states they saturated in most of round-1 Flame
   Design testing. Confirmed in `19115A1`: all six radiometer channels clip at ~4.87 V. Detect
   and mark clipping rather than plotting it as signal.
3. **Thermocouples are often not installed.** In `19115A1`, `TCA`–`TCE` vary by <0.001 V over
   the entire run — the rake was absent. The banner's `Thermocouple:` code and a flatline check
   should both gate any temperature display.
4. **PMT saturation.** Gains were adjustable per test and the report notes signals "sometimes
   saturated when the gains were set too high." Read `pmt*Gain` from `<TESTID>.txt` alongside
   the trace.
5. **Schema drift between rounds.** Round 1 and round 2 `data.csv` files have different
   radiometer channel sets (see §4.1). Same column count, different meanings. Parse headers.
6. **Burner geometry is a constant, not a variable.** A single 6.35 mm porous stainless-steel
   sphere for all ISS tests, despite the SRD planning 6.35–12.7 mm spheres plus coflow and flat
   burners. Do not expose burner diameter as a filter.
7. **No CH₄ and no CO₂, despite the objectives.** The record's objectives text promises CH₄ as
   a fuel and CO₂ as a diluent. The Final Report confirms these "were slated for the test matrix
   by the investigators, but not allowed." Actual fuels: C₂H₄ (187 normal tests) and C₃H₈ (20,
   one calibration day). Diluent: N₂ only. **Populating a dashboard filter from the objectives
   text would misrepresent the dataset** — derive filters from the experimental tables.
8. **Coflow flames were never flown.** Objective A mentions inverse and normal coflow flames;
   the report lists coflow burner tests as a follow-on, not an accomplishment.
9. **Safety-limited O₂ range.** Normal-flame XO₂ was capped at 0.40 and inverse-flame C₂H₄ at
   0.65 for safety. The inverse table does reach **XO₂ = 0.85**, but that is oxygen flowing
   *out of the burner* into a fuel atmosphere — an inside-out flame, not a habitat atmosphere.
   For elevated-O₂ habitat questions the relevant records remain PSI-159 (ACME CFI-G) and the
   normal-flame subset here, capped at 40% O₂ near 1 atm.
10. **Sentinel strings break naive numeric parsing** — `RAMP`, `RAMPED`, `LOW O2`, and empty
    cells (§3.1). 71 of 327 rows are affected in at least one column.

---

## 6. Recommended ingest order

1. Fetch the manifest (`/geode-py/ws/repo/investigations/PSI-10`) and persist `added[]`.
2. Download the two `Experimental table` CSVs (44 KB). Normalise the two schemas into one long
   table with a `configuration` column (`normal`/`inverse`) and a nullable sentinel flag.
3. Download the 300 `<TESTID>_TP.txt` files (~300 KB total) and extract the event timeline;
   derive `burn_time_s` and `extinguished` (boolean). This yields the dataset's only measured
   output as a column.
4. Download the 327 `<TESTID>.txt` files (~650 KB) for commanded setup, especially PMT gains.
5. Download the `.mdipsug` indices (490 files, ~110 MB) to build an image catalogue with
   per-frame timing — without touching the 2.1 TB of archives.
6. Optionally pull a representative sample of `data.csv` files for trace plots. The full set is
   1.25 GB, which is tractable; the image archives are not.
7. Treat §4.5 as curated prose: hand-enter the handful of headline numbers (1130 K, the two mass
   fluxes, the 28–336 s burn-time range) as annotated findings with citations, rather than
   pretending they are data.

Total for steps 1–5: roughly 112 MB, covering every parameter and the one real output — about
0.005% of the record's 2.18 TB.

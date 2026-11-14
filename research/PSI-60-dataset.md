# PSI-60 dataset — parameters, outputs, and how they are stored

**Written for:** the Willowisp team, as the ingest spec for PSI-60 (Computational and Experimental
Analysis of SPICE Data Sets).

> Compiled 2026-11-14 by reading the live PSI API and downloading the record's only file (a 7,743-byte
> ISA-Tab zip), plus PSI-107's metadata and experimental table for the cross-reference, and Crossref
> for the publication.
> Record: `PSI-60`, DOI `10.60555/mzjm-yv57`, version 1, released 30 Sep 2025.
> Landing page: https://psi.nasa.gov/physci/repo/data/investigations/PSI-60

**One-line summary:** there is nothing to ingest. PSI-60 is a 7.7 kB metadata stub with zero
machine-readable data; all parameters and observations for the work it describes live in
[PSI-107](PSI-107-dataset.md), and the derived results live only in a paywalled paper.

---

## 1. Verdict first

**PSI-60 contains no scientific data.** Not thin — empty. `totalFileSize` is **7,743 bytes**: a single
ZIP holding two ISA-Tab text files, one of which reads literally `Do not use this`. It is a metadata
stub documenting a Yale re-analysis of **PSI-107 (SPICE)** whose results were never deposited here.

**Treat it as a citation/provenance node, not a dataset.** If it appears in a data-source inventory, the
honest entry is: *"metadata stub, 7.7 kB, no data — documents the Yale soot pyrometry/CFD re-analysis of
SPICE, results published in CST 195(15):3882–3907."*

## What the work actually was

Smooke's group took the 1,600-plus raw Nikon `.NEF` DSLR frames from the SPICE ISS runs, decoded them
into R/G/B channels, and applied **color-ratio pyrometry** to recover soot temperature fields. SPICE's
absolute light calibration converted those to **soot volume fractions**. The measured temperature fields
then constrained a coupled flow–species–soot CFD model — extended with radiation re-absorption and
discrete-sectional aggregate formation — run for both the **Yale** and **ACME** burner geometries at 1g
and 0g.

All of that exists as four prose paragraphs in the API record plus one paywalled article.

## Record fields

| Field | Value |
|---|---|
| Accession | **PSI-60** |
| Title | Computational and Experimental Analysis of SPICE Data Sets |
| Principal Investigator | **Mitchell D. Smooke**, Yale University |
| Co-Investigator | **Marshall B. Long**, Yale University |
| Project Scientist | **Daniel L. Dietrich**, NASA Glenn Research Center |
| Project type | **Ground Investigation** |
| Experiment hardware | *(empty)* |
| Flight platform / mission / program | *(all empty)* — no flight; it re-analyzes PSI-107's flight data |
| Managing center | NASA Glenn Research Center (GRC) |
| Research area | Combustion Science / **Gaseous** |
| Investigation dates | 2019-06-05 → 2022-08-29 |
| Versions | 1 (`versionReason: "New data release"`) |
| Files | 1 (containing 2 inner files) |
| Total size | **7,743 bytes** |
| Funding | NASA grant **80NSSC19K1634** |
| License | CC0-1.0, `restricted: false` |
| `related_glds` | **`PSI-107`** (one-way — PSI-107's own is empty) |
| `sourceAccession` / `sourceLink` | both empty |
| `experimentalTable` | `[]` — empty |
| `images`, `payloads`, `assays`, `experiments`, `factors`, `identifiers` | all empty arrays |
| `description`, `acknowledgments`, `projectTitle` | all empty strings |
| Study design descriptors | SPICE · Flames · Soot · Laminar diffusion flames · Coflow |

## Storage layout — the complete file list

```
/Home/psi-data/PSI-60/
└── metadata/
    └── PSI-60_metadata_NEWID-5_Computational and Ex.zip      7,743 B   <- the whole record
        ├── i_Investigation.txt                               7,451 B   ISA-Tab, tab-separated
        └── s_PSI-60.txt                                          56 B   "Do not use this"

no Raw Data/ · no Experimental table/ · no Reports/ · no Analysis/
```

- `s3_path`: `psi-data/PSI-60/metadata/PSI-60_metadata_NEWID-5_Computational and Ex.zip`
- bucket `psi-repo-prod`, md5 `4dc6f3d147b0d373f4f106a44a3b68c6`, stored uncompressed
- `i_Investigation.txt` is **byte-for-byte redundant with the JSON API** — every populated field appears
  identically in the metadata endpoint, so downloading the ZIP gains nothing.
- Its `STUDY FACTORS`, `STUDY ASSAYS` and `STUDY PROTOCOLS` sections are present but **completely
  empty** — even the metadata standard's slots for declaring independent variables are blank.
- `s_PSI-60.txt` is a deliberate placeholder: header `Source Name\tSample Name`, one row
  `Do not use this\tDo not use this`. There is no sample or assay layer to this record at all.

## Parameters (independent variables)

None are stored in PSI-60 as anything but a phrase in prose. Quantitative values come from PSI-107.

| Parameter | Units | Values observed | Where stored | Machine-readable? |
|---|---|---|---|---|
| Gravity level | 1g / 0g | "normal and microgravity conditions" | PSI-60 `approach` + `hypothesis` — prose | **No** |
| Burner configuration | categorical | Yale, ACME | PSI-60 `approach` — named, no geometry or mesh | **No** |
| Fuel type | categorical | Ethylene 47 · Propane 50 · Methane 4 · Propylene 122 · 75% 135 · 50% 111 | PSI-107 `Experimental table/PSI-107_Experimental table_Spice.csv` → `Fuel` | Yes, in **PSI-107** |
| Nozzle diameter | mm | 0.4064 · 0.762 · 1.6002 | PSI-107 CSV → `Nozzle (mm)` | Yes, in **PSI-107** |
| Fuel flow rate | sccm | 0.0 – 231.6 | PSI-107 CSV → `Fuel Rate (sccm)` | Yes, in **PSI-107** |
| Fuel flow rate (mass) | mg/s | 0.0 – 4.397 | PSI-107 CSV → `Fuel Rate (mg/s)`, `HC Fuel Rate (mg/s)` | Yes, in **PSI-107** |
| Coflow air velocity | cm/s | −5.92 – 85.28 | PSI-107 CSV → `Air Rate (cm/s)` | Yes, in **PSI-107** |
| Run identity / timing | GMT DOY, hh:mm:ss | days 45, 48, 52, 55, 58, 119, 136, 167, 168, 173, 174 | PSI-107 CSV → `GMT date`, `GMT ignition`, `GMT  Flame Off ` | Yes, in **PSI-107** |
| Chemical mechanism / soot model | categorical | described, never named; no species or section count | PSI-60 `approach` — prose | **No** |
| Grid / solver settings | — | absent entirely: no mesh, no solver, no input decks, no source | nowhere | **No** |
| Sensitivity-study knobs | categorical | radiation, scattering, BCs, burner heat transfer — named, no ranges | PSI-60 `approach` — prose | **No** |
| Pressure | — | absent from both records; ISS cabin ambient implicit *(inferred)* | nowhere | **No** |

## Outputs (measured / computed results)

Every one is absent from PSI-60 as data. The derived fields were never deposited in PSI at all.

| Output | Units | Method | Where stored | Machine-readable? |
|---|---|---|---|---|
| Soot temperature field | K | color-ratio pyrometry on NEF channels | **Nowhere in PSI.** 2022 CST paper only; source images in PSI-107 `Raw Data/` | **No** |
| Soot volume fraction field | ppm | SPICE absolute light calibration | **Nowhere in PSI.** Paper only | **No** |
| Computed T / species / soot fields | K, mole frac, ppm | coupled flow–species–soot CFD | **Nowhere.** No solution files, plots or tables | **No** |
| Smoke point | sccm or mg/s | visual / photographic determination on ISS | PSI-107 `Raw Data/` → `PSI-107_Raw Data_SmokePointReview-0g-3.xlsx`, `…GMT0NNnikon.xls` | Partly, in **PSI-107** (Excel) |
| Flame length at smoke point | mm | image analysis of DSLR stills / video | PSI-107 `…Spice_Flight_Flamelength.xls`, plus an assembled-slides `.pptx` | Partly, in **PSI-107** |
| Lift-off height | mm | — | not mentioned in PSI-60; only recoverable from PSI-107 imagery if at all | **No** |
| Model-parameter sensitivity | dimensionless | parameter sweeps | **Nowhere.** Record only claims to "provide a framework" | **No** |
| Narrative conclusion | — | — | PSI-60 `hypothesis`: microgravity gives longer, more diffuse, cooler, sootier flames | Prose only |

## Relationship to PSI-107 / SPICE

- **PSI-107 = the primary data record.** *Smoke Point In Co-flow Experiment*, a Microgravity
  Investigation on ISS, hardware **Microgravity Science Glovebox (MSG)**, DOI `10.60555/9kbh-e962`,
  version 4, **186 files, 6,946,864,573 B (~6.95 GB)**. Holds **all** the parameters (469-row CSV), all
  raw observation (NEF image zips, mp4, Excel workbooks) and all reports.
- **PSI-60 = the analysis-side record** for the same experiment, contributed by the Yale
  theory/diagnostics group under its own grant. A ground investigation with no hardware because its
  "experiment" was computation performed on PSI-107's images.
- **The link is asymmetric:** PSI-60's `related_glds` = `"PSI-107"`; PSI-107's is `""`. You can only
  discover the pairing starting from PSI-60.
- **There is no join key, because PSI-60 has no rows.** Build on PSI-107 alone, keyed on
  `GMT date` + `GMT ignition` — that pair matches the `GMT045`, `GMT048`, `GMT136`… tokens embedded in
  PSI-107's `Raw Data/` filenames (e.g. `PSI-107_Raw Data_SPICE_GMT045_2009_NikonD100_PictureBook.ppt`,
  `PSI-107_Raw Data_SPICE_GMT136_Ign7.mp4`). *That filename correspondence is inferred from consistent
  patterns; it is not documented in either record.* Attach PSI-60 as a provenance card only.

### The one publication

Dobbins, Tinjero, Squeo, Zhao, Hall, Colket, Long & Smooke, *"A Combined Experimental and Computational
Study of Soot Formation in Normal and Microgravity Conditions,"* **Combustion Science and Technology
195(15):3882–3907** — DOI [10.1080/00102202.2022.2041621](https://doi.org/10.1080/00102202.2022.2041621).
Paywalled, no abstract in Crossref. It is the only route to the actual numbers. It is also listed among
PSI-107's nine publications, which independently corroborates that PSI-60 and PSI-107 are two archive
entries for one body of work.

## Gaps & gotchas

1. **No data of any kind.** 7,743 bytes of ISA-Tab boilerplate. Nothing to plot, tabulate or ingest.
2. `experimentalTable`, `images`, `assays`, `payloads`, `experiments`, `factors` are all empty arrays.
3. **One of the two files is an explicit placeholder** reading `Do not use this` twice. The archiving was
   never completed.
4. For a record whose title leads with "Computational," there is **not one line of source, input deck or
   solver setting**, and no mechanism name.
5. The `/preview` endpoint fails on this file — returns
   `{"message": "The file 'preview' is not a valid TSV or CSV file"}`, quoting the literal word
   `preview`, which suggests it also mis-parses the `file=` parameter. Use `/download`.
6. Requesting `?version=2` **silently returns version 1** rather than 404 — a successful response is not
   evidence that a later version exists.
7. The filename is truncated mid-word (`…Computational and Ex.zip`) and contains spaces, so it must go
   through `--data-urlencode`. `remote_path` differs from `file_name`, and the download parameter needs
   the bare `file_name`.
8. **If you join into PSI-107, its table is dirty:** `Fuel` has two spellings of one condition
   (`75 % Propylene` n=119 vs `75% Propylene` n=16); `Air Rate (cm/s)` goes negative to −5.92; 12 of 469
   rows have blank fuel rates and 25 blank air rates; the header `GMT  Flame Off ` carries a double
   internal space and a trailing space; and rows are duplicated, so 469 rows is **not** 469 distinct
   conditions.

## Machine access

```bash
# metadata (6,505 B) and version history (889 B) — 1 version, 1 added, 0 removed
curl -s 'https://psi.nasa.gov/geode-py/ws/repo/investigations/PSI-60'          -o meta.json
curl -s 'https://psi.nasa.gov/geode-py/ws/repo/investigations/PSI-60/versions' -o versions.json

# the one and only file; `file=` takes the BARE file_name, not remote_path
curl -s -L -G --data-urlencode "file=PSI-60_metadata_NEWID-5_Computational and Ex.zip" \
  'https://psi.nasa.gov/geode-py/ws/studies/PSI-60/download' -o psi60.zip
unzip -l psi60.zip && unzip -o -q psi60.zip -d unzipped
cat -A unzipped/s_PSI-60.txt   # reveals "Do not use this" x2
```

No authentication is needed. See [README.md](../README.md) for the general access recipe.

# psi-N_preprocess.csv 안내

PSI 데이터셋 22개를 각각 `psi-N_preprocess.csv` 하나로 정리했습니다. 열은 **id → input → output → check** 순서로 놓여 있고, 각 열의 역할·단위·출처·설명은 옆의 `psi-N_preprocess_columns.csv`에 있습니다. 출처가 값을 주지 않는 칸은 비워 두었습니다.

데이터셋마다 만든 과정, 검증 수치, 비워 둔 이유, PSI 원본의 오류는 `out/psiN/REPORT.md`에 있습니다(PSI-10·159·23은 이 문서 아래쪽).

## 전체 데이터셋

| PSI | 실험 | 행 × 열 | 한 행의 단위 | 결과(output)의 주된 출처 |
|---|---|---|---|---|
| 10 | ACME Flame Design | 355 × 54 | 시험점 | 원시 센서 파일, 챔버 계산기 |
| 159 | ACME CFI-G | 343 × 62 | 시험점 | PSI 표 + 원시 센서 + 학위논문 표 |
| 23 | ACME s-Flame | 287 × 56 | 시험점 (표는 일 단위) | 원시 센서 파일 |
| 20 | ACME BRE | 230 × 89 | 시험점 (표는 일 단위) | 원시 센서, 챔버 계산기, 논문 표 |
| 21 | ACME CLD Flame | 384 × 88 | 시험점 (표는 일 단위) | 원시 센서, 운영 로그 |
| 22 | ACME E-FIELD | 233 × 117 | 시험점 (표는 일 단위) | 원시 센서(이온 전류), 운영 로그 |
| 25 | BASS-II | 129 × 67 | 시료 연소 1회 | PSI 표 + 보고서 부록의 관찰 기록 |
| 26 | BASS | 122 × 65 | 연소 시도 1회 | PSI 표 + 운영 기록 |
| 39 | CFI 액적 (FLEX 장비) | 227 × 99 | 액적 시험 | 연구팀 요약 스프레드시트, 장비 로그 |
| 47 | DAFT | 8 × 69 | 입자 계수기 시험점 | 계측기 로그 (연소 실험 아님) |
| 68 | FLEX-2 | 651 × 59 | 액적 시험 | 장비 로그, 복사계 |
| 69 | FLEX | 404 × 129 | 액적 시험 | PSI 표 + 연구팀 시험 기록지 + 영상 이력 |
| 98 | Saffire-I | 4 × 115 | 연소 1회 | 센서 워크북, 논문 |
| 99 | Saffire-II | 11 × 98 | 시료 연소 1회 | 센서 워크북, 논문 |
| 100 | Saffire-III | 2 × 109 | 연소 1회 | 센서 워크북, 발표 자료 |
| 101 | SAME-R | 109 × 107 | 연기 측정 1회 | 연구팀 결과 워크북, 원시 로그 |
| 102 | SAME | 72 × 124 | 연기 측정 1회 | PSI-101에 들어 있는 결과 워크북 |
| 106 | SLICE | 737 × 65 | 유량 조건 하나 | 운영 로그(PDF), 사진 색인 |
| 107 | SPICE | 581 × 75 | 화염 기록 / 연기점 | 연구팀 마스터 시트, 연기점 시트 |
| 115 | 연기 입자 시뮬레이션 | 8 × 94 | 시뮬레이션 케이스 | 유동장·입자 분포 파일, 최종 보고서 |
| 117 | 액적 냉염 시뮬레이션 | 35 × 94 | 시뮬레이션 케이스 | 논문 그림을 디지털화한 CSV |
| 142 | 대향류 냉염 | 6741 × 44 | 곡선 위의 점 하나 | 논문 그림 워크북 |

PSI-60과 PSI-62는 PSI에 파일이 없어 만들지 않았습니다.

### 쓰기 전에 알아 둘 점

- **행의 뜻이 데이터셋마다 다릅니다.** 여러 파일을 합쳐 쓸 때는 위 표의 "한 행의 단위"를 먼저 확인하세요. PSI-142는 6,741행 중 조건–결과 점이 118개이고 나머지는 공간 분포 곡선입니다.
- **PSI 원본 표 열은 오타까지 그대로**이고, 바로잡은 값은 별도 열에 있습니다(예: PSI-107 `fuel_rate_sccm_corr`, PSI-99 `flow_speed_cm_s`).
- **결과처럼 보이지만 입력인 열**: PSI-101·102의 `Rt/R0`는 히터 설정값입니다. PSI-102의 PSI 표 8행은 비행 전 계획이라 별도 행(`row_type = planned matrix`)으로 두었습니다.
- **행 수가 아주 작은 것**: PSI-47(8), 98(4), 99(11), 100(2), 115(8)는 학습용이라기보다 참고용입니다.
- **제목과 내용이 다른 것**: PSI-117은 제목의 3차원 CFD 데이터가 PSI에 없고, 이전 1차원 액적 논문의 그림 데이터만 있습니다. PSI-142는 측정값만 있고 시뮬레이션 곡선은 없습니다.
- **단위가 보정되지 않은 것**: FLEX 계열 복사계는 볼트 단위입니다. PSI-20 열유속은 센서 제조사 환산식이라 논문 값의 0.6–0.8배입니다. PSI-106·107의 연료 유량은 N₂ 환산 표시값 기준입니다(PSI-107은 보정 열 있음).
- **한 칸에 값이 여러 개**면 `;`로 이어져 있습니다(예: PSI-117의 `exp_*` 열).
- **원본 표를 셀 단위로 옮기지 않은 것**: PSI-68(표가 연료별 범위만 있어 시험에 붙일 수 없음), PSI-159 Inverse Flames 표의 켈빈 온도 열(같은 값의 섭씨 열이 있어 생략), PSI-22·23의 각주 줄.
- **받지 못한 논문**: ScienceDirect에만 있는 논문은 자동으로 받을 수 없어 빠졌습니다. 해당 데이터셋의 REPORT.md에 목록이 있습니다.

아래는 처음 만든 세 데이터셋(PSI-10, 159, 23)의 상세 설명입니다. 이 셋은 **한 행 = 시험점(test point) 하나**입니다.

| 파일 | 행 | 열 (id / input / output / check) | 비고 |
|---|---|---|---|
| psi-10_preprocess.csv | 355 | 9 / 18 / 24 / 3 | PSI 표 327행 + 표에 없는 시험점 28 |
| psi-159_preprocess.csv | 343 | 10 / 14 / 33 / 5 | PSI 표 333행 + 표에 없는 시험점 10 |
| psi-23_preprocess.csv | 287 | 7 / 23 / 22 / 4 | PSI 표가 일 단위(18행)뿐이라 전부 원시 파일에서 만든 행 |

## input과 output을 가른 기준

- **input**: 실험자가 정했거나 화염이 생기기 전에 이미 정해진 것. 모델에 넣어 줄 값입니다.
- **output**: 시험에서 일어난 일. 모델이 맞혀야 할 값입니다.
- **id**: 시험점을 식별하거나 파일 위치를 알려 주는 열.
- **check**: 품질 표시, 교차 검증, 메모. 물리량이 아닙니다.

시험 전후 값을 평균한 열(`pmean`, `mean Zst`)은 input으로 두고 설명에 그 사실을 적었습니다.

### PSI-10 (ACME Flame Design)

- **input (18)**: 화염 종류, 연료, 버너 기체 조성(`X_burner`), 버너 유량(`m_reactant`, `mN2`, `mtot`), 시험 전 챔버 조성·압력(`X_ambient (init)`, `pinit`, `calc_*_start`), `pmean`, `mean Zst`, `Tad`, 버너 일련번호, 시작 시 버너 온도, 유량 프로파일(`flow_profile`), 화염 시작 시 실측 유량.
- **output (24)**: 점화 여부(`ignited_raw`, `ops_ignite`), 연소 시간과 재점화 구간, 유량 지속 시간, 소화 유형과 근거, 버너 최고온도·소화 시 온도, 시험 후 챔버 조성·압력, 버너로 보낸 기체량, **소화 직전 실측 유량**(RAMP 시험의 소화 유량).

### PSI-159 (ACME CFI-G)

- **input (14)**: 화염 종류, 연료, 시험 전 챔버 조성, 압력, 버너 기체 조성, 버너 유량, TFP 사용 여부, `Tad`, `Zst`, 시작 시 버너 온도, 계산기의 시험 전 값.
- **output (33)**: 원본 표의 결과 8열(`Cool flame?`, `Hot ignition`, `burn time`, `Self-ext or flow term`, `Peak burner T`, 색, 코멘트, 시험 후 조성) + 원시 데이터에서 다시 구한 결과 + 논문의 cool flame 값(`paper_*`).

### PSI-23 (ACME s-Flame)

- **input (23)**: 일 단위 표의 라운드·대기·연료 병, 희석 기체, 공칭 O₂ 농도, 연료 병 조성, 연료 병 유량과 N₂ 희석 유량(명령값), 버너 유량과 연료 농도(두 가지 환산 기준), 램프 프로그램(`ramp_*`, `hold_s`, `constant_flow_s`), 버너 온도 한계, 시작 시 버너 온도와 챔버 압력.
- **output (22)**: 점화 등급, 연소 시간, 소화 유형과 근거, 버너 온도, 중앙 복사계 최대값, 시험 후 챔버 압력, **소화 시 유량과 시작 대비 증감**(`flow_at_out_vs_start`), 최종 보고서의 일별 서술(`report_day_note`).

## 값의 출처

| source | 뜻 |
|---|---|
| table | PSI Experimental table의 값 그대로 (오타 포함, 셀 단위로 보존 확인) |
| raw | 시험별 원시 파일(`data.csv` 125 Hz 센서, `TP.txt`, `mfcSetpoints.csv`, as-run)을 분석한 값 |
| calc | Raw Data 안의 `Final ACME Chamber Calculator` 엑셀 (운영팀 기록) |
| paper | Kim et al., Proc. Combust. Inst. 39 (2023) 1647 / Kim, UMD 학위논문(2022) |
| report | PSI Final Report (PSI-23은 §4.C의 일별 서술) |
| summary / sheet | 연구팀 요약 워크북이나 시험별 기록지 (PSI-39, 69, 101, 102, 107 등) |
| log | 운영 로그 (PSI-21, 22, 106 등) |
| sim | 시뮬레이션 출력이나 디지털화한 그림 데이터 (일부 데이터셋은 raw로 표기) |
| derived | 위 값들로 계산한 값 (설명에 계산식) |

출처가 값을 주지 않는 칸은 비워 두었습니다.

## 주요 결과 열

| 열 | 뜻 |
|---|---|
| `ignited_raw` | `yes` = 지속 화염. `brief` = 몇 초짜리 화염. `no` = 화염 없음. `no or brief` = 섬광인지 점화기 불빛인지 구분 불가(CFI-G 복사계를 쓴 시험) |
| `flame_duration_s` | 가장 긴 연속 발광 구간. 점화기 불빛 1–2 s가 섞일 수 있어 `brief`에서는 상한값 |
| `n_flame_segments`, `flame_span_s`, `dark_gaps_s` | 꺼졌다 다시 붙은 경우의 구간 수, 전체 시간, 구간 사이 암흑 시간 |
| `end_type_raw`, `end_detail` | `SE` = 유량이 흐르는 중에 꺼짐. `FT` = 유량을 끊을 때까지 탐. 근거(버너 온도 한계 등) |
| `burner_T_peak_C`, `burner_T_at_flame_out_C` | 버너 열전대(K형) 최고온도, 소화 순간 온도 |
| `m_*_at_out_mg_s` (PSI-10), `Q_at_out_hastings_cc_s` (PSI-23) | 소화 직전 실측 유량 |
| `table_vs_raw` (PSI-159) | 표와 원시 데이터가 어긋나는 행의 내용 |

## 검증

방법은 PSI-159 표에 이미 있던 결과 열과 비교해 확인했습니다 (`out/assemble_report.txt`).

- 버너 최고온도(251행): 차이 중앙값 +0.1 °C, 90 %가 −1.1…+0.9 °C 안.
- 연소 시간(246행): 차이 중앙값 +0.4 s, 224행이 2 s 안, 10행이 5 s 넘게 차이.
- SE/FT: 1행을 빼고 일치.
- PSI-10 유량: 일정 유량 237행에서 실측/표 = +0.2 %.
- PSI-10 점화: 원시 파일이 있는 표 행 308개 중 307개가 운영팀 판정과 일치(1개는 기록 없음).
- PSI-23 점화: `yes` + `brief` = 284건, 표의 Flames Ignited 합계는 276건. 18일 중 13일이 일별로 정확히 일치.

## PSI-23 유량의 두 가지 기준 (주의)

PSI-23의 유량은 전부 N₂ 기준 slpm이라 기체 환산 계수(GCF)를 적용해야 하는데, 방향이 자료마다 다릅니다.

- **보고서 기준** (`Q_report_basis_cc_s`, `X_fuel_report_basis_pct`): 지시값 ÷ GCF. 최종 보고서의 유량·농도 값(3, 5, 10 cc/s, C₂H₄ 20 % 등)이 이 기준으로만 딱 떨어집니다.
- **Hastings 기준** (`Q_hastings_cc_s`, `X_fuel_hastings_pct`): 지시값 × GCF. 유량계 제조사 관례이고 PSI-10 표도 이 기준입니다.

점화되지 않은 CFI-G 시험 38건에서 챔버 압력 상승을 넣어 준 기체량과 비교하면 Hastings 기준이 더 잘 맞습니다(기울기 1.09 대 0.85, `scripts/gcf_check.py`). 그렇다면 s-Flame의 실제 유량은 보고서 값보다 작습니다. 예: 19254A1은 보고서 기준 5.0 cc/s·C₂H₄ 20 %, Hastings 기준 4.1 cc/s·13.8 %. 압력 검증은 N₂ 희석 유량이 큰 시험이 많아 변별력이 크지 않으므로 확정은 아닙니다. 20132·20136·20142일은 어느 기준으로도 보고서 값이 재현되지 않아 보고서 기준 칸을 비웠습니다.

## 넣지 못한 것

- **화염 반지름, 화염 온도, 그을음 여부**: 영상(TB 단위 zip) 분석이 필요합니다.
- **PSI-10 논문 값**: Irace et al. (2021, 2023), Waddell et al.은 ScienceDirect 캡차 때문에 받지 못했습니다. PDF를 `papers/`에 넣어 주시면 반영할 수 있습니다.
- **PSI-23 시험별 대기 조성**: 챔버 계산기 파일이 PSI에 없어 일 단위 공칭값만 있습니다. 하루에 두 대기를 쓴 5일은 어느 시험이 어느 쪽인지 알 수 없습니다.
- **복사 열유속**: PSI-23은 중앙 복사계 값을 넣었지만 235건 중 184건이 포화라 하한값입니다. CFI-G 복사계는 보정 계수가 PSI에 없습니다.
- 일별 `test sheets.pdf` 등은 스캔 이미지라 읽지 못했습니다.

## 다시 만들기

```
python -I scripts/psi_download.py PSI-10 PSI-159 PSI-23     # 영상·이미지 zip 제외, 약 3.8 GB
python -I scripts/xlsx_dump.py out/xlsx "data/psi/PSI-10/Raw Data/"*.xlsx "data/psi/PSI-159/Raw Data/"*.xlsx
python -I scripts/build_cache.py       # data.csv → 25 Hz 캐시
python -I scripts/derive.py            # 시험별 특징값
python -I scripts/assemble.py          # psi-10, psi-159
python -I scripts/assemble23.py        # psi-23
python -I scripts/verify.py            # 원본 표 값 보존 확인
```

다른 데이터셋은 `scripts/psiN/`의 스크립트로 만들었습니다. 원시 데이터는 CSV를 만든 뒤 지웠기 때문에, 대부분 다시 받아야 재실행됩니다(각 REPORT.md의 "Files" 항목에 필요 용량이 있습니다). 완성된 CSV 하나를 점검하려면:

```
python -I scripts/check.py 107
```

새 PSI 데이터셋을 같은 방식으로 만들려면 `psi-preprocess` 스킬(`.claude/skills/psi-preprocess/`)을 쓰면 됩니다. 22개를 만들면서 얻은 요령은 스킬의 `references/other-datasets.md`에 정리돼 있습니다.

# psi-10.csv / psi-159.csv — 열 설명

두 파일 모두 **한 행 = 시험점(test point) 하나**입니다. 앞쪽 열은 PSI 원본 Experimental table의 조건 값을 그대로 옮긴 것이고, 뒤쪽 열이 이번에 채운 결과입니다. 원본 CSV는 `data/psi/<PSI-n>/Experimental table/`에 그대로 있습니다.

결과 열의 출처는 세 가지입니다.

| 접두/이름 | 출처 | 신뢰도 |
|---|---|---|
| `*_raw`, `flame_*`, `burner_T_*`, `flow_*`, `m_*` | 시험별 원시 파일(`data.csv` 125 Hz 센서, `TP.txt` 이벤트 로그, `mfcSetpoints.csv`)을 직접 분석 | PSI-159 표의 기존 값으로 검증(아래 "검증") |
| `ops_ignite`, `calc_*` | Raw Data 안의 `Final ACME Chamber Calculator` 엑셀(운영팀 기록) | 운영팀이 적은 값 그대로 |
| `paper_*` | Kim et al., Proc. Combust. Inst. 39 (2023) 1647, Table 2 / Kim, UMD 학위논문(2022) Table 4.2, E.1 | 논문 표에서 직접 |

출처가 값을 주지 않는 칸은 비워 두었습니다.

## 공통 결과 열

| 열 | 뜻 |
|---|---|
| `test_id` | 공백을 뺀 시험점 ID (YYDDD + 문자 + 숫자) |
| `date` | ID의 YYDDD를 날짜로 바꾼 값 (GMT 기준 시험일) |
| `raw_folder` | PSI Raw Data의 분류 폴더 / 날짜 폴더 |
| `in_table` | 원본 표에 있는 행이면 `yes`. `no`는 원시 파일이나 Chamber Calculator에만 있는 시험점 |
| `raw_data_csv`, `raw_tp_txt` | 해당 원시 파일이 있는지 |
| `ops_ignite` | 운영 중 점화 판정 (Chamber Calculator의 Ignite 열) |
| `calc_reactant_SL`, `calc_N2_SL` | 시험 중 버너로 보낸 기체량 (표준 리터, 0 °C·760 torr). 정상 화염은 연료, 역화염은 산화제 |
| `calc_p_start_psia`, `calc_p_end_psia` | 시험 전·후 챔버 압력 |
| `calc_X_ambient_start`, `calc_X_ambient_final` | 시험 전·후 챔버 조성 계산값. 정상 화염은 O₂ 몰분율, 역화염은 연료 몰분율 |
| `calc_burn_fraction` | 계산기에서 "연소된 것으로 본 비율" (점화 Yes면 1) |
| `ignition_gmt` | TP.txt의 "Ignition and retraction" 시각 |
| `ignited_raw` | 원시 데이터로 본 점화 여부. `yes` = 광센서(PMT)에 화염이 점화기 가동 시간보다 뚜렷이 오래 보이고 버너 열전대가 올라감. `no sustained flame` = 빛이 점화기 가동 시간 정도만 보이고 버너가 데워지지 않음(점화 실패이거나 3–4 s 이하의 섬광. PMT로는 둘을 구분하지 못함). `brief or igniter only` = 그 중간 |
| `flame_duration_s` | 가장 긴 연속 발광 구간의 길이(고온 화염 연소 시간). 시작 쪽에 점화기 불빛 1–2 s가 섞일 수 있음 |
| `n_flame_segments`, `flame_span_s`, `dark_gaps_s` | 화염이 꺼졌다 다시 붙은 경우: 구간 수, 첫 점화부터 마지막 소화까지의 시간, 구간 사이 암흑 시간들 |
| `flow_duration_s` | 버너 유량 설정값이 0보다 컸던 시간 |
| `flame_out_minus_flow_off_s` | 마지막 소화 시각 − 유량 차단 시각. 음수면 유량이 흐르는 중에 꺼진 것 |
| `end_type_raw` | `SE` = 유량이 흐르는 중에 스스로 꺼짐(1 s 이상 먼저). `FT` = 유량을 끊을 때까지 탐 |
| `end_detail` | 위 판정의 근거 (버너 온도 한계로 차단, 소프트웨어 소화 감지 등) |
| `software_extinction_detected` | TP.txt에 "Extinction detected"가 찍혔는지 |
| `tp_failure_reason` | TP.txt의 Test Point Failure 사유 |
| `burner_T_start_C`, `burner_T_peak_C`, `burner_T_at_flame_out_C` | 버너 열전대(K형) 온도: 기록 시작, 최고, 마지막 소화 순간 |
| `burner_T_peak_s_after_flame_on` | 화염이 보이기 시작한 뒤 최고온도까지 걸린 시간 |
| `pmt_saturated` | 화염 구간의 절반 이상에서 포화된 PMT |
| `raw_notes` | 파일명 오타, TP.txt 없음, 소화 순간이 기록에 없음 등 주의 사항 |

## psi-10.csv 전용

원본 표는 정상/역화염 두 개라서 열 이름을 하나로 맞췄습니다.

| 열 | 정상 화염 | 역화염 |
|---|---|---|
| `X_burner` | Xfuel | XO2 |
| `m_reactant (mg/s)` | mfuel | mO2 |
| `X_ambient (init/final)` | 챔버 XO2 | 챔버 XC2H4 |

- `burner_sn`: Raw Data 폴더 이름에 적힌 버너 일련번호(1002 / 1003).
- `flow_profile`: 화염 후반부의 실측 유량이 일정했으면 `constant`, 5 % 넘게 변했으면 `ramped`(표에 RAMP로 적힌 시험).
- `m_reactant_start_mg_s`, `m_reactant_at_out_mg_s`, `m_N2_start_mg_s`, `m_N2_at_out_mg_s`, `m_total_at_out_mg_s`: 화염 시작 2 s 뒤와 소화 직전 1 s의 실측 유량. **표에 RAMP 등 글자로만 적힌 71행 가운데 원시 파일이 있는 64행의 실제 유량이 여기 들어갑니다.** 유량계 전압 → mg/s 환산 계수는 일정 유량 행의 표 값에 맞춰 구했습니다. 역화염의 N₂에는 산화제 병(O₂ 약 85 %)에 섞여 들어오는 N₂를 더했습니다.
- Day 13(21301)은 원본 표에 XO2 final·pfinal이 비어 있는데, `calc_X_ambient_final`·`calc_p_end_psia`에 운영팀 계산값이 있습니다.
- 표의 `22042 M1`은 원시 파일·계산기의 `22024M1`과 같은 시험으로 보고 연결했습니다(`raw_notes`에 표시).

## psi-159.csv 전용

- 원본 표의 `Hot ignition`, `burn time (sec)`, `Self-ext or flow term`, `Peak burner T (C)`는 그대로 두었고, 같은 양을 원시 데이터에서 다시 구한 값이 `ignited_raw`, `flame_duration_s`(재점화 시험은 `flame_span_s`), `end_type_raw`, `burner_T_peak_C`입니다.
- `table_vs_raw`: 표와 원시 데이터가 어긋나는 행에만 내용이 있습니다(예: 표는 hot ignition = No인데 22 s 동안 탄 21106F4).
- `paper_*`: cool flame이 관찰된 7개 시험점(논문의 Test A–E, F1–F5, G1–G5). 한 시험점에서 cool flame이 여러 번 나온 경우 값을 `;`로 이어 적었습니다.
  - `paper_cool_flame_duration_s`, `paper_r_hot_flame_mm`, `paper_r_cool_flame_mm`, `paper_rhf_over_rcf`, `paper_Z_cf`.
  - 이 시험점들의 `dark_gaps_s`(고온 화염 사이에 PMT가 어두웠던 시간)는 논문의 cool flame 지속 시간보다 0.6–1.2 s 깁니다. 재점화까지의 지연이 포함되기 때문입니다.

## 검증

분석 방법은 PSI-159 표에 이미 있는 값과 비교해 확인했습니다. 최신 수치는 `out/assemble_report.txt`에 있습니다.

- 버너 최고온도(251행): 표와의 차이 중앙값 +0.1 °C, 90 %가 −1.1…+0.9 °C 안, 10 °C 넘게 어긋난 행 없음.
- 연소 시간(246행): 차이 중앙값 +0.4 s(점화기 불빛 포함), 224행이 2 s 안, 10행이 5 s 넘게 차이(`table_vs_raw`에 표시).
- SE/FT(246행): 245행 일치.
- PSI-10 유량: 일정 유량 237행에서 실측/표 = +0.2 % (90 %가 −0.1…+0.6 %).

PSI-10에는 비교할 결과 열이 없으므로, 같은 장치·같은 방법이라는 점과 운영팀 점화 판정(`ops_ignite`)과의 일치(원시 파일이 있는 표 행 308개 중 307개 일치, 나머지 1개는 계산기에 기록이 없음)로만 확인됩니다. `calc_X_ambient_*`는 운영팀 계산값이라 표의 XO2와 0.005 안팎 다른 날이 있습니다.

## 넣지 못한 것

- **화염 반지름, 화염 온도, 그을음 여부** — 영상(TB 단위 zip)을 분석해야 나옵니다. 받지 않았습니다.
- **복사 열유속** — 복사계 전압은 있지만 보정 계수(ACME-RPT-011, CIR-RPT-4600)가 PSI에 없습니다. 2019년 시험은 복사계가 대부분 포화돼 있습니다.
- **PSI-10 논문 값** — Irace et al. (Combust. Flame 2021, PROCI 2023 두 편)과 Waddell et al.은 ScienceDirect 캡차 때문에 받지 못했습니다. PDF를 `papers/`에 넣어 주시면 반영할 수 있습니다.
- 일별 `test sheets.pdf`, `daily test point log.pdf`는 스캔 이미지라 텍스트를 읽지 못했습니다.

## 다시 만들기

```
python -I scripts/psi_download.py      # 영상·이미지 zip을 뺀 파일만 받음 (약 3 GB)
python -I scripts/xlsx_dump.py out/xlsx "data/psi/PSI-10/Raw Data/"*.xlsx "data/psi/PSI-159/Raw Data/"*.xlsx
python -I scripts/build_cache.py       # data.csv → 25 Hz 캐시
python -I scripts/derive.py            # 시험별 특징값
python -I scripts/assemble.py          # psi-10.csv, psi-159.csv
```

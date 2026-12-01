# VLM 플래너 아레나 실험 기록 (2026-11-30 ~ 12-01)

연구실 서버 `~/arena`에 있던 실험 기록 전체입니다. 모델 가중치, Unity 빌드, 렌더 이미지(png), Unity player.log, 플래너 임시 이미지는 뺐습니다. 렌더 이미지에는 서드파티 에셋이 찍혀 있어 올리지 않습니다.

코드는 브랜치 `arena/vlm`에 있습니다(`python/planner_server/arena.py`, `scripts/arena/`). 이 브랜치(`arena/records`)는 `arena/vlm` 위에 기록만 더한 것입니다.

## 연구 질문과 결론

VLM이 처음 보는 환경에서, 하위 실행이 강건하다고 가정할 때 상위 플래너가 기존 지식만으로(사전학습·미세조정 없이) 일반화되는가. 일반화는 관찰되지 않았습니다. 원인은 (1) 환경 설계가 전제를 지키지 못함(하위 실행이 강건하지 않고, 결정에 필요한 가림·경로 정보가 마스크 뷰에 없음), (2) 소형 VLM의 공간 인지 부족(거리 지각이 우연 수준), (3) 지시와 행동 결과의 정렬 부재(규칙은 아는데 선택에 반영되지 않음)입니다. 오라클 정보 없이 효과가 있었던 것은 이 환경에서 측정한 경험 통계 메모리 + 짧은 추론(M3) 하나였습니다(val 144 중 108, 무작위 피부 고정 85 대비 p=0.001).

## 평가

- val 분할: 방 16개 × 3에피소드 = 시드당 48에피소드, 시드 1~3 = 144. 같은 시드는 모든 후보가 같은 에피소드를 풉니다(짝비교, McNemar).
- 기준선(val 144): 오라클 규칙 99, 무작위 피부 고정 85, 가장 가까운 피부 83, 마스크 정보 규칙 72, 원래 VLM 62(이미지) / 67(글만).

## 폴더

| 폴더 (`runs/`) | 내용 |
| --- | --- |
| R1 | 1라운드: 텍스트 T00~T29, 이미지 I01~I24, 기준선. 시드 1. **렌더 결함 빌드라 이미지 결과는 무효** |
| R2 | 2라운드: 상위 텍스트 후보 + T30~T34, A7. 시드 1~3 |
| R3, R3a | 경험 메모리 M1~M5 (R3a = familiar 분할로 메모리 통계 생성) |
| N1 | 렌더 수정 빌드에서 이미지·이력 후보 재평가 |
| B8 | Qwen3-VL-8B |
| H1 | Holi-Spatial-8B |
| AG | 다른 환경 체크포인트 전이(G-Skill, AgentLM, Cosmos-Reason1, Qwen2.5-VL, Qwen3-4B) |
| LN | 관대한 파서로 재실행 |
| WD | 세계 카드 + 메모리 |
| OWN, OWNa | 모델이 직접 쓴 경험 교훈 (36개 중 23개에서 중단) |
| ALF_v0 | ALFWorld(verl-agent) 템플릿 루프, `<action>` 보정 전 (무효 29%) |
| ALF | ALFWorld 루프, 보정 후 (Qwen3-VL-4B 89/144, G-Skill 시드 2~3 44/96) |
| smoke, ALFsmoke* | 스모크 테스트 |

각 작업 폴더 `runs/<라운드>/<후보>/<split>_s<seed>/`에는 `result.json`(요약), `cfg.json`(후보 설정), `decisions.jsonl`(판단별 입력·출력), `eval/.../episodes.csv`가 있습니다. 라운드별 `summary.csv`, `jobs.json`, `arena_log.txt`도 있습니다.

그 밖에:
- `rules_quiz/`: 규칙 확인 퀴즈 12문항 결과(모델별 `summary.txt`)
- `probe_perception2/`: 라벨 지운 이미지 지각 프로브 v2 결과(`probe_perception/`은 답 쏠림이 있던 v1)
- `own_mem/`: 모델별 경험 통계표(`stats_*`)와 모델이 쓴 교훈(`written_*`)
- `mem_ko.txt`, `mem_en.txt`: M3가 쓴 경험 통계 메모리
- `chain*.sh`, `jobs_*.json`, `*.log`: 서버 실행 체인과 로그
- `server_check.txt`: 11/30 서버 점검 결과

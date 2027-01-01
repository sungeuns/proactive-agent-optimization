# 실험 원본 CSV를 로컬에 압축 보관하기

지난 실험의 가격 자료는 기본 테스트와 웹페이지에 포함되지 않는다. 새 컴퓨터에서 Git으로 받는 내용에도 원본이나 압축본은 없다. 전체 자료를 다시 읽는 실험을 할 때는 **자료를 보관한 컴퓨터에서 먼저 필요한 CSV를 복원**한다. 예를 들어 `optional.grocery`, `optional.voucher_history`와 일부 연구 모듈의 `--raw`, `--replay` 옵션은 기존 파일 경로를 직접 읽는다.

## 보관 상태 확인

Linux에서 Python 3.10 이상과 `zstd` 실행 파일을 사용한다. 저장소 루트에서 실행한다. 인자 없이 실행하면 남아 있는 보관본을 읽고 압축 전후 지문과 원래 크기를 검산한다. 복원본이 있으면 수정 시각과 권한, 본문도 비교한다. 보관본이 하나도 없으면 확인한 수는 0이다. 파일별 보관 폴더 전체가 사라진 경우에는 개별 지문으로 확인할 수 없으므로 이전 작업의 파일 수와 총량도 대조한다.

```sh
python3 -B -S tools/offerwatch_local_archive.py
```

## 원본을 꺼내 쓰고 다시 정리하기

`--file`에는 `artifacts/` 아래의 폴더와 파일 이름을 쓴다. 여러 개를 지정할 때는 `--file`을 반복한다. 복원 후에도 보관본은 유지되며, 같은 경로에 다른 파일이 있으면 작업이 중단된다.

```sh
python3 -B -S tools/offerwatch_local_archive.py --restore --file prices-grocery/pricecatcher_2026-11.csv
python3 -B -S tools/offerwatch_local_archive.py --pack --file prices-grocery/pricecatcher_2026-11.csv
```

전체 재생에 필요한 공간이 충분하면 `--restore`로 일괄 복원한다. 표시되는 `raw_bytes`는 압축 전 바이트 수다. 복원한 파일을 사용하는 실험이 끝난 뒤에만 `--pack`을 실행한다. 동시에 수정하거나 이동하지 않는다.

```sh
python3 -B -S tools/offerwatch_local_archive.py --restore
python3 -B -S tools/offerwatch_local_archive.py --pack
```

## 대상과 실패 처리

- [보관 도구](../tools/offerwatch_local_archive.py)의 `FOLDERS`에 명시한 14개 폴더 바로 아래의 일반 CSV가 대상이다. 크기는 1,000,000바이트 이상 512MiB 이하다. 하위 폴더, 별도 모델, 패키지, WooCommerce 환경, 다른 원본 형식은 대상에서 제외된다.
- 보관 위치는 `artifacts/local-archive-v1/원래폴더/원래파일.csv.pack/`이다. `data.zst`와 `metadata`를 함께 보존한다. 공개 저장소에 올리지 않는다. 압축과 복원은 네트워크를 쓰지 않는다.
- 도구가 SHA-256, 바이트 수, 마지막 수정 시각의 나노초 값, 권한 비트를 기록한다. 압축본을 실제로 풀어 지문이 일치하고 디스크의 원본도 그대로인지 확인한 파일만 원본 경로에서 제거한다. 복원 시 새 파일을 먼저 검산하고 원래 경로가 비어 있을 때만 연결한다. 그룹, ACL, 확장 속성과 생성 시각은 복구 대상이 아니다.
- 저장 공간 부족 등으로 중단되면 원인을 해결하고 같은 명령을 다시 실행한다. 이미 완성된 보관본은 유지된다. 압축본과 원본이 함께 있으면 두 파일이 일치해야 정리할 수 있다. 갑자기 종료되면 `.staging-` 또는 `.restore-`로 시작하는 임시 경로가 남을 수 있다. 지문 오류가 있으면 양쪽 자료를 그대로 두고 신뢰할 수 있는 별도 사본과 대조한다. 같은 SSD에 저장하는 보관본은 SSD 고장에는 대비할 수 없다.

회귀 시험은 `python3 -B -S -m unittest discover -s tests -p test_local_archive.py`로 실행한다. 실제 원본 대신 임시 폴더에 시험 데이터를 만든다.

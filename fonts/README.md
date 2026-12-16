# fonts

만화 말풍선·제목에 쓰는 한글 폰트를 두는 폴더입니다. 이 폴더의 `.ttf` / `.otf` 파일을 가장 먼저 사용합니다.

- **Gamdasal.ttf — 감다살체** (제작·배포: 디셋 Disset, https://noonnu.cc/font_page/2009)
  - SIL Open Font License 1.1 (NAVER 나눔고딕 기반 수정본). 라이선스 전문과 저작권 표기는 폰트 파일 내부 메타데이터에 들어 있습니다.
  - 눈누에서 받은 웹폰트(woff2)를 Pillow가 읽을 수 있도록 ttf 로 변환한 파일입니다. 폰트 파일 자체를 단독으로 판매할 수 없습니다.
- 다른 폰트를 쓰려면 `.ttf` / `.otf` 파일을 이 폴더에 넣거나 `.env` 의 `FONT_PATH` 로 지정하세요.

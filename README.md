# AIfactory-WLM

## 1. 기술 스택
- Python 3.13
- FastAPI
- SQLAlchemy


## 2. 가상환경 설정 및 접속
### 패키지 매니저 (uv) 설치
```
# Windows
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# macOS
brew install uv
```

### 접속
```
uv sync
source .venv/bin/activate
```

## 3. 서버 실행
```
# main.py로 실행
uv run main.py

# 혹은
python main.py

# uvicorn으로 실행
uvicorn app:app --host 0.0.0.0 --port 8888 --workers 1
```


## License

Apache License 2.0. See [LICENSE](LICENSE).

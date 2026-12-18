"""backend 설정. 환경 변수만 읽는다(.env는 실행 환경이 주입한다).

서비스 경로에는 외부 LLM 키 설정을 두지 않는다(D41).
"""
import os
from dataclasses import dataclass

from app.core.clock import parse_clock_start


@dataclass(frozen=True)
class Settings:
    app_mode: str = "dev"  # dev | prod. dev에서만 더미 적재를 켠다. 시간 이동 · 리마인더 강제 실행은 demo_tools
    database_url: str = "sqlite:///./ax.db"  # backend/ 에서 실행하면 backend/ax.db (.gitignore *.db)
    ai_service_url: str = "http://localhost:8001"
    # ai 백그라운드 호출(분류 · 문맥 기억 · 신호)을 기다리는 초(AI-28 · AI-D24 정확도 우선). 대화형(명령 · 다듬기)은 화면 140초에
    # 맞춰 130초 고정이다(ai_client TIMEOUT_S). ai의 LLM_BACKGROUND_TIMEOUT_S(기본 300)보다 10초 이상 길게 둔다
    ai_background_timeout_s: float = 310.0
    memory_extract: bool = False  # 문맥 기억(모델, BE-D21). 엑사원을 연결한 뒤 켠다. 켜면 분류 뒤 메일마다 ai를 한 번 더 부른다
    mail_source: str = "dummy"  # dummy | outlook_graph
    # BE-7 Outlook 로그인 대상(Microsoft identity platform 테넌트 값). 개인 Outlook.com = consumers(기본), 회사 · 학교도 받으려면 common
    ms_graph_tenant: str = "consumers"
    # Outlook 로그인을 마치고 돌아갈 화면 주소의 앞부분. 비면 같은 출처(/#/settings) — 리디렉션 주소를 화면 프록시(5173)로 받을 때
    app_url: str = ""
    clock_start: str = ""  # 시연 시작 시각(ISO 8601, 시간대 없으면 KST). 비면 실제 시각. app/core/clock.py
    # 사용자 찾는 방식(INF-11 11-25). header: X-User-Id(개발 · 테스트, 지금까지와 같음) | session: 브라우저 쿠키 세션.
    # 운영 공개 주소는 session — 헤더 값만 바꿔 남의 메일을 보는 길을 막는다. app/core/user.py · app/api/session.py
    auth_mode: str = "header"
    # session 모드에서 GET /api/session/demo로 이 사용자(시연 더미 메일)에 붙는다. 비면 그 경로는 404
    demo_share_user_id: int = 0
    # session 모드에서 IP당 1분 동안 새로 만들 수 있는 익명 세션(User) 상한. 0이면 제한 없음, 비우면 30
    session_create_rate_limit: int = 30
    demo_tools: bool = False  # 시연 도구(시간 이동, BE-14 · BE-D23). APP_MODE와 관계없이 이 값만 본다. app/api/demo.py


def _seconds(raw: str) -> float:
    """비면 기본값, 숫자가 아니면 NaN(check_settings가 잡아 서버를 띄우지 않는다)."""
    raw = raw.split("#")[0].strip()
    if not raw:
        return Settings.ai_background_timeout_s
    try:
        return float(raw)
    except ValueError:
        return float("nan")


def _int(raw: str, default: int = 0) -> int:
    """비면 default, 숫자가 아니면 -1(check_settings가 잡는다)."""
    raw = raw.split("#")[0].strip()
    if not raw:
        return default
    return int(raw) if raw.isdigit() else -1


def get_settings() -> Settings:
    env = os.environ
    return Settings(
        app_mode=env.get("APP_MODE", Settings.app_mode).strip().lower(),
        database_url=env.get("DATABASE_URL", Settings.database_url).strip(),
        ai_service_url=env.get("AI_SERVICE_URL", Settings.ai_service_url).rstrip("/"),
        ai_background_timeout_s=_seconds(env.get("AI_BACKGROUND_TIMEOUT_S", "")),
        memory_extract=env.get("MEMORY_EXTRACT", "").strip().lower() in ("1", "on", "true"),
        mail_source=env.get("MAIL_SOURCE", Settings.mail_source).strip().lower(),
        ms_graph_tenant=env.get("MS_GRAPH_TENANT", "").strip() or Settings.ms_graph_tenant,
        app_url=env.get("APP_URL", "").strip().rstrip("/"),
        clock_start=env.get("CLOCK_START", Settings.clock_start).strip(),
        demo_tools=env.get("DEMO_TOOLS", "").strip().lower() in ("1", "on", "true"),
        auth_mode=env.get("AUTH_MODE", "").strip().lower() or Settings.auth_mode,
        demo_share_user_id=_int(env.get("DEMO_SHARE_USER_ID", "")),
        session_create_rate_limit=_int(env.get("SESSION_CREATE_RATE_LIMIT", ""), Settings.session_create_rate_limit),
    )


APP_MODES = ("dev", "prod")
AUTH_MODES = ("header", "session")
BG_TIMEOUT_RANGE = (30.0, 1800.0)  # 백그라운드 ai 대기: 너무 짧으면 분류가 늘 끊기고, 너무 길면 멈춘 작업을 늦게 찾는다
# IMAP은 이번 단계 범위 밖이다(docs/30_backend/plan.md 2절). 커넥터가 생기면 꼭 있어야 하는 값과 함께 여기에 다시 넣는다
MAIL_SOURCES = ("dummy", "outlook_graph")
# 메일 원본별로 꼭 있어야 하는 값. 비밀값이라 Settings에 담지 않고 있는지만 본다(값은 메시지 · 로그에 넣지 않는다)
# 켜고 끄는 환경 변수(1 · on · true면 켬). 리마인더 스케줄러 · 신호(BE-12). 값은 각 모듈이 읽는다(jobs/scheduler.py · jobs/signals.py)
FLAGS = ("REMINDER_SCHEDULER", "REMINDER_SIGNALS")
FLAG_VALUES = ("", "0", "1", "on", "off", "true", "false")
REQUIRED_BY_MAIL_SOURCE = {
    "outlook_graph": ("MS_GRAPH_CLIENT_ID", "MS_GRAPH_CLIENT_SECRET", "MS_GRAPH_REDIRECT_URI", "TOKEN_ENCRYPTION_KEY"),
}


def check_settings(s: Settings | None = None) -> list[str]:
    """시작할 때 설정을 검사한다(INF-4, infra/plan.md 3-4). 문제마다 한 줄, 없으면 빈 목록."""
    s = s or get_settings()
    env = os.environ
    errors = []
    if s.app_mode not in APP_MODES:
        errors.append(f"APP_MODE={s.app_mode!r}: {' | '.join(APP_MODES)} 중 하나여야 한다")
    if s.auth_mode not in AUTH_MODES:
        errors.append(f"AUTH_MODE={s.auth_mode!r}: {' | '.join(AUTH_MODES)} 중 하나여야 한다(비우면 header)")
    if s.demo_share_user_id < 0:
        errors.append("DEMO_SHARE_USER_ID: 사용자 번호(숫자)여야 한다(비우면 끔)")
    if s.session_create_rate_limit < 0:
        errors.append("SESSION_CREATE_RATE_LIMIT: 0 이상 숫자여야 한다(0이면 끔, 비우면 30)")
    if s.mail_source not in MAIL_SOURCES:
        errors.append(f"MAIL_SOURCE={s.mail_source!r}: {' | '.join(MAIL_SOURCES)} 중 하나여야 한다")
    # 지금은 SQLite만 쓴다. 배포 방식(INF-11)이 정해지면 이 검사와 기본값이 바뀔 수 있다
    if not s.database_url.startswith("sqlite"):
        errors.append("DATABASE_URL: SQLite 주소(sqlite:///...)여야 한다")
    if not BG_TIMEOUT_RANGE[0] <= s.ai_background_timeout_s <= BG_TIMEOUT_RANGE[1]:  # NaN도 여기서 걸린다
        errors.append(f"AI_BACKGROUND_TIMEOUT_S: {BG_TIMEOUT_RANGE[0]:.0f}~{BG_TIMEOUT_RANGE[1]:.0f}초 숫자여야 한다(비우면 310)")
    if not s.ai_service_url.startswith(("http://", "https://")):
        errors.append("AI_SERVICE_URL: http:// 또는 https://로 시작해야 한다")
    for name in FLAGS:  # 켜고 끄는 값(BE-12). 오타(예: REMINDER_SCHEDULER=yes)로 조용히 꺼진 채 뜨지 않게
        if env.get(name, "").strip().lower() not in FLAG_VALUES:
            errors.append(f"{name}={env.get(name)!r}: 비우거나 {' | '.join(v for v in FLAG_VALUES if v)} 중 하나여야 한다")
    for name in REQUIRED_BY_MAIL_SOURCE.get(s.mail_source, ()):
        if not env.get(name, "").strip():
            errors.append(f"{name}: MAIL_SOURCE={s.mail_source}이면 값이 있어야 한다(.env)")
    if s.mail_source == "outlook_graph" and env.get("TOKEN_ENCRYPTION_KEY", "").strip():
        from app.mail.tokens import valid_key  # 값은 메시지에 넣지 않는다

        if not valid_key(env["TOKEN_ENCRYPTION_KEY"].strip()):
            errors.append("TOKEN_ENCRYPTION_KEY: Fernet 키여야 한다(만들기: python -c \"from cryptography.fernet import Fernet;"
                          " print(Fernet.generate_key().decode())\")")
    try:
        parse_clock_start(s.clock_start)
    except ValueError:
        errors.append(f"CLOCK_START={s.clock_start!r}: ISO 8601 시각이어야 한다(예: 2026-10-20T09:00, 비우면 실제 시각)")
    # 오타(DEMO_TOOLS=yes)로 조용히 꺼진 채 떠서 시연 중에 시간 이동이 404가 되지 않게(BE-14)
    if env.get("DEMO_TOOLS", "").strip().lower() not in ("", "0", "1", "on", "off", "true", "false"):
        errors.append(f"DEMO_TOOLS={env.get('DEMO_TOOLS')!r}: 비우거나 1 | on | true | 0 | off | false 중 하나여야 한다")
    return errors


def ensure_settings() -> None:
    """설정이 틀리면 서비스를 띄우지 않는다. 잘못된 값으로 떠서 나중에 조용히 실패하는 것보다 낫다."""
    if errors := check_settings():
        raise RuntimeError("backend 설정 오류 — .env를 고친다(.env.example 참고):\n  - " + "\n  - ".join(errors))

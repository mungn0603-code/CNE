"""브라우저 세션 (AUTH_MODE=session, INF-11 11-25). 비밀번호 없이 브라우저마다 사용자 하나를 만든다.

- POST /api/session: 화면이 시작할 때 부른다. 쿠키 세션이 있으면 그 사용자, 없으면 새 사용자 + 새 세션(httpOnly 쿠키).
  각자 설정 → 메일에서 자기 Outlook을 연결하면 그 사용자의 계정이 된다(accounts.py는 이미 사용자별).
  AUTH_MODE=header면 아무것도 만들지 않는다(개발 · 테스트는 X-User-Id 그대로).
- GET /api/session/demo: DEMO_SHARE_USER_ID가 있을 때만. 이 브라우저를 시연 사용자(더미 메일)에 붙이고 화면으로 보낸다.
  주소를 아는 사람은 모두 그 사용자로 들어오므로 시연 사용자에 실제 메일을 연결하지 않는다.
쿠키를 지우거나 다른 브라우저로 들어오면 새 사용자다(메일을 다시 연결한다). 계정 로그인은 BE-6 이후.
"""
from collections import deque
import secrets
import threading
import time

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.user import SESSION_COOKIE, session_user_id, token_hash
from app.models import User, WebSession

router = APIRouter(prefix="/api")
MAX_AGE = 60 * 60 * 24 * 180  # 180일. 지나면 새 사용자(메일 다시 연결)
RATE_WINDOW_S = 60.0
_rate_lock = threading.Lock()
_create_hits: dict[str, deque[float]] = {}


def reset_rate_limit() -> None:
    """테스트 격리용: 익명 세션 생성 속도 제한 기록을 비운다."""
    with _rate_lock:
        _create_hits.clear()


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if xff:
        return xff
    return request.client.host if request.client else "unknown"


def _check_create_rate_limit(request: Request, *, now: float | None = None) -> None:
    limit = get_settings().session_create_rate_limit
    if limit <= 0:
        return
    ip = _client_ip(request)
    ts = time.monotonic() if now is None else now
    cutoff = ts - RATE_WINDOW_S
    with _rate_lock:
        if len(_create_hits) > 1024:
            stale = [k for k, q in _create_hits.items() if not q or q[-1] <= cutoff]
            for k in stale:
                del _create_hits[k]
        q = _create_hits.setdefault(ip, deque())
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= limit:
            retry_after = max(1, int(RATE_WINDOW_S - (ts - q[0])) + 1)
            raise HTTPException(
                429,
                "세션 생성 요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
                headers={"Retry-After": str(retry_after)},
            )
        q.append(ts)


class SessionView(BaseModel):
    mode: str  # header | session
    user_id: int | None
    created: bool


def _set_cookie(response: Response, db: Session, user_id: int) -> None:
    token = secrets.token_urlsafe(32)
    db.add(WebSession(token_hash=token_hash(token), user_id=user_id))
    db.commit()
    response.set_cookie(SESSION_COOKIE, token, max_age=MAX_AGE, path="/", httponly=True, samesite="lax",
                        secure=get_settings().app_mode == "prod")


@router.post("/session", response_model=SessionView)
def start_session(request: Request, response: Response, cne_session: str | None = Cookie(default=None),
                  db: Session = Depends(get_db)) -> SessionView:
    if get_settings().auth_mode != "session":
        return SessionView(mode="header", user_id=None, created=False)
    uid = session_user_id(db, cne_session)
    if uid is not None and db.get(User, uid) is not None:
        return SessionView(mode="session", user_id=uid, created=False)
    _check_create_rate_limit(request)
    user = User(name="사용자")
    db.add(user)
    db.flush()
    _set_cookie(response, db, user.id)
    return SessionView(mode="session", user_id=user.id, created=True)


@router.get("/session/demo", include_in_schema=False)
def demo_session(db: Session = Depends(get_db)) -> RedirectResponse:
    s = get_settings()
    if s.auth_mode != "session" or s.demo_share_user_id <= 0 or db.get(User, s.demo_share_user_id) is None:
        raise HTTPException(404)
    back = RedirectResponse(f"{s.app_url}/", status_code=303)
    _set_cookie(back, db, s.demo_share_user_id)
    return back

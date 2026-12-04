"""Multi-user authentication, scrypt password hashing, sessions & library ACLs."""

import hashlib
import hmac
import secrets
import time
from typing import Any

from .config import AUTH_ENABLED_ENV, SESSION_TTL_SECONDS
from .db import FolioDB


def hash_password(password: str) -> str:
    pw = str(password or "")
    if len(pw) < 4:
        raise ValueError("密码长度至少需要 4 个字符")
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, dk_hex = str(stored or "").split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        got = hashlib.scrypt(str(password or "").encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(got, expected)
    except Exception:
        return False


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(str(raw_token).encode("utf-8")).hexdigest()


class AuthManager:
    """Manages optional multi-user authentication with safe single-user default."""

    def __init__(self, db: FolioDB) -> None:
        self.db = db

    def is_auth_enabled(self) -> bool:
        kv = self.db.get_kv("auth_enabled")
        if kv is None or kv == "":
            return bool(AUTH_ENABLED_ENV)
        return str(kv) == "1"

    def set_auth_enabled(self, enabled: bool) -> bool:
        flag = bool(enabled)
        if flag and self.db.count_active_admins() == 0:
            raise ValueError("请先创建至少一个启用的管理员账号后再开启账号登录保护")
        self.db.set_kv("auth_enabled", "1" if flag else "0")
        return flag

    def status_payload(self, user: dict[str, Any] | None) -> dict[str, Any]:
        enabled = self.is_auth_enabled()
        user_cnt = self.db.count_users()
        return {
            "enabled": enabled,
            "has_users": user_cnt > 0,
            "needs_setup": enabled and user_cnt == 0,
            "user": self.sanitize_user(user) if user else None,
        }

    @staticmethod
    def sanitize_user(user: dict[str, Any] | None) -> dict[str, Any] | None:
        if not user:
            return None
        return {
            "id": int(user["id"]),
            "username": user["username"],
            "display_name": user.get("display_name") or user["username"],
            "role": user["role"],
            "enabled": bool(user.get("enabled", 1)),
            "created_at": float(user.get("created_at") or 0),
            "last_login_at": user.get("last_login_at"),
            "library_permissions": user.get("library_permissions") or {},
        }

    def setup_admin(self, username: str, display_name: str, password: str, enable_auth: bool = True) -> tuple[dict[str, Any], str]:
        if self.db.count_users() > 0:
            raise ValueError("已存在用户，请使用管理员账号登录后在设置中添加新用户")
        clean_user = self._validate_username(username)
        pw_hash = hash_password(password)
        u = self.db.create_user(
            username=clean_user,
            display_name=(display_name or clean_user).strip(),
            password_hash=pw_hash,
            role="admin",
            enabled=True,
        )
        if enable_auth:
            self.db.set_kv("auth_enabled", "1")
        token = self._issue_session(int(u["id"]), user_agent="setup")
        full = self.db.get_user_with_perms(int(u["id"])) or u
        return full, token

    def login(self, username: str, password: str, user_agent: str = "") -> tuple[dict[str, Any], str] | None:
        u = self.db.get_user_by_username((username or "").strip())
        if not u or not u.get("enabled"):
            return None
        if not verify_password(password, u.get("password_hash") or ""):
            return None
        uid = int(u["id"])
        self.db.touch_user_login(uid)
        token = self._issue_session(uid, user_agent=user_agent)
        full = self.db.get_user_with_perms(uid) or u
        return full, token

    def _issue_session(self, user_id: int, user_agent: str = "") -> str:
        raw_token = secrets.token_urlsafe(32)
        now = time.time()
        self.db.create_user_session(
            token_hash=hash_session_token(raw_token),
            user_id=user_id,
            created_at=now,
            expires_at=now + SESSION_TTL_SECONDS,
            user_agent=(user_agent or "")[:200],
        )
        return raw_token

    def get_user_by_token(self, raw_token: str | None) -> dict[str, Any] | None:
        if not raw_token:
            return None
        th = hash_session_token(raw_token)
        sess = self.db.get_valid_user_session(th)
        if not sess:
            return None
        u = self.db.get_user_with_perms(int(sess["user_id"]))
        if not u or not u.get("enabled"):
            return None
        return u

    def logout(self, raw_token: str | None) -> None:
        if raw_token:
            self.db.delete_user_session(hash_session_token(raw_token))

    def change_password(self, user_id: int, old_password: str, new_password: str) -> None:
        u = self.db.get_user_by_id(int(user_id))
        if not u:
            raise FileNotFoundError("用户不存在")
        if not verify_password(old_password, u.get("password_hash") or ""):
            raise ValueError("当前原密码不正确")
        pw_hash = hash_password(new_password)
        self.db.update_user(int(user_id), password_hash=pw_hash)

    def admin_create_user(
        self,
        username: str,
        display_name: str,
        password: str,
        role: str = "user",
        enabled: bool = True,
        library_permissions: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        clean_user = self._validate_username(username)
        clean_role = "admin" if str(role).strip().lower() == "admin" else "user"
        pw_hash = hash_password(password)
        u = self.db.create_user(
            username=clean_user,
            display_name=(display_name or clean_user).strip(),
            password_hash=pw_hash,
            role=clean_role,
            enabled=bool(enabled),
        )
        uid = int(u["id"])
        if library_permissions is not None and clean_role != "admin":
            self.db.set_user_library_permissions(uid, library_permissions)
        return self.db.get_user_with_perms(uid) or u

    def admin_update_user(
        self,
        actor_id: int,
        target_id: int,
        patch: dict[str, Any],
    ) -> dict[str, Any]:
        target = self.db.get_user_by_id(int(target_id))
        if not target:
            raise FileNotFoundError("用户不存在")
        updates: dict[str, Any] = {}
        if "display_name" in patch:
            dn = str(patch["display_name"] or "").strip()
            if not dn:
                raise ValueError("显示名称不能为空")
            updates["display_name"] = dn
        if "password" in patch and patch["password"]:
            updates["password_hash"] = hash_password(str(patch["password"]))
        new_role = target["role"]
        if "role" in patch:
            new_role = "admin" if str(patch["role"]).strip().lower() == "admin" else "user"
            updates["role"] = new_role
        new_enabled = bool(target["enabled"])
        if "enabled" in patch:
            new_enabled = bool(patch["enabled"])
            updates["enabled"] = 1 if new_enabled else 0

        # Guard against disabling/demoting the last active admin or self
        if target["role"] == "admin" and target["enabled"] and (new_role != "admin" or not new_enabled):
            if self.db.count_active_admins() <= 1:
                raise ValueError("必须至少保留 1 个启用的管理员账号")
            if int(actor_id) == int(target_id) and not new_enabled:
                raise ValueError("不能停用当前正在使用的管理员账号")

        if updates:
            self.db.update_user(int(target_id), **updates)
        if not new_enabled:
            self.db.delete_sessions_for_user(int(target_id))
        if "library_permissions" in patch and isinstance(patch["library_permissions"], list):
            self.db.set_user_library_permissions(int(target_id), patch["library_permissions"])
        return self.db.get_user_with_perms(int(target_id)) or target

    def admin_delete_user(self, actor_id: int, target_id: int) -> bool:
        if int(actor_id) == int(target_id):
            raise ValueError("不能删除当前登录的管理员账号")
        target = self.db.get_user_by_id(int(target_id))
        if not target:
            raise FileNotFoundError("用户不存在")
        if target["role"] == "admin" and target["enabled"] and self.db.count_active_admins() <= 1:
            raise ValueError("必须至少保留 1 个启用的管理员账号")
        return self.db.delete_user(int(target_id))

    @staticmethod
    def _validate_username(username: str) -> str:
        s = (username or "").strip()
        if not s or len(s) < 2 or len(s) > 40:
            raise ValueError("用户名长度需在 2~40 个字符之间")
        if any(ch.isspace() for ch in s):
            raise ValueError("用户名不能包含空格")
        return s

    def allowed_library_ids(self, user: dict[str, Any] | None) -> set[int] | None:
        """Return None for unrestricted access (single-user mode or admin), or set[int] for regular users."""
        if not self.is_auth_enabled():
            return None
        if not user:
            return set()
        if user.get("role") == "admin":
            return None
        perms = user.get("library_permissions") or {}
        return {int(lid) for lid in perms.keys()}

    def can_write_library(self, user: dict[str, Any] | None, lib: dict[str, Any] | None) -> bool:
        if not lib or not lib.get("writable"):
            return False
        if not self.is_auth_enabled():
            return True
        if not user:
            return False
        if user.get("role") == "admin":
            return True
        perms = user.get("library_permissions") or {}
        return bool(perms.get(int(lib["id"]), False))
